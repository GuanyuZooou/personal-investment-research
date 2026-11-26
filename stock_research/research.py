"""Backtest jobs and the background paper-monitor loop."""

from dataclasses import asdict
from datetime import date, datetime, timedelta, timezone
from threading import Event, RLock, Thread
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .engine import Params, analyze_symbol, net_sale_proceeds, position_quantity
from .market_data import (
    ALPACA_HISTORY_SOURCE, ALPACA_QUOTE_SOURCE, DEFAULT_SYMBOLS, DEMO_SOURCE,
    AlpacaMarketData, DataError, demo_history, new_york_time, read_daily_csv,
)
from .paper import PaperLedger, atomic_json
from .settings import MARKET_OPEN, RUNTIME, market_close, previous_market_day, sessions_held


def utc_now():
    return datetime.now(timezone.utc)


def source_details(mode: str) -> dict:
    if mode == "market":
        return {
            "name": "Alpaca Market Data Basic",
            "history": ALPACA_HISTORY_SOURCE,
            "intraday": ALPACA_QUOTE_SOURCE,
            "delay": "历史 SIP 请求避开最近 15 分钟并截到纽约前一日；IEX 无固定延时，另有轮询与报价年龄。",
            "cost": "Basic $0/月，需要 Alpaca 数据凭证。",
        }
    if mode == "csv":
        return {
            "name": "本地 CSV", "history": "导入的美元日线", "intraday": "未接入",
            "delay": "截至输入文件最后一日", "cost": "工具不收取数据费；源数据成本由提供方决定。",
        }
    return {
        "name": DEMO_SOURCE, "history": "确定性的合成日线", "intraday": "加速运行的合成报价场景",
        "delay": "虚拟行情，每 15 秒推进一幕", "cost": "$0，无需凭证。",
    }


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class PushNotifier:
    def __init__(self, env: dict):
        self.token = env.get("PUSHOVER_APP_TOKEN", "").strip()
        self.user = env.get("PUSHOVER_USER_KEY", "").strip()

    @property
    def configured(self):
        return bool(self.token and self.user)

    def send(self, title: str, message: str) -> None:
        if not self.configured:
            raise ValueError("请在本地 .env 填好两个 Pushover 参数。")
        body = urlencode({"token": self.token, "user": self.user, "title": title, "message": message}).encode()
        request = Request("https://api.pushover.net/1/messages.json", data=body, method="POST")
        try:
            with build_opener(_NoRedirect()).open(request, timeout=10) as response:
                if response.status != 200:
                    raise ValueError(f"Pushover 返回 HTTP {response.status}。")
        except HTTPError as error:
            raise ValueError(f"Pushover 返回 HTTP {error.code}。") from None
        except (OSError, URLError):
            raise ValueError("Pushover 网络连接失败。") from None


def _display_result(result: dict) -> dict:
    test = result["out_of_sample"]
    training = result["training"]
    split = result["split"]
    return {
        "symbol": result["symbol"], "params": result["params"],
        "train_return_pct": training["net_return_pct"], "return_pct": test["net_return_pct"],
        "net_pnl": test["net_pnl"], "benchmark_pct": test["benchmark"]["net_return_pct"],
        "max_drawdown_pct": test["max_drawdown_pct"], "trades": test["trades_closed"],
        "win_rate_pct": test["win_rate_pct"], "fill_rate_pct": test["fill_rate_pct"],
        "average_trade_pct": test["mean_trade_return_pct"], "missed_orders": test["unfilled_orders"],
        "orders": test["orders"], "exit_counts": test["exit_counts"],
        "test_sessions": split["test_sessions"], "train_sessions": split["train_sessions"],
        "trade_budget": result["trade_budget"], "grid_size": result["grid_size"],
        "open_position": test["open_position"],
        "equity": [
            {"date": day, "value": point["equity"], "benchmark": point["benchmark_equity"]}
            for day, point in test["timeline"].items()
        ],
    }


def run_analysis(history: dict, settings) -> tuple[list[dict], list[str], dict]:
    analyses = []
    errors = []
    session_sets = {symbol: {bar.date for bar in history[symbol]} for symbol in DEFAULT_SYMBOLS}
    reference = max(session_sets.values(), key=len)
    if reference:
        first, last = min(reference), max(reference)
        reference = {day for days in session_sets.values() for day in days if first <= day <= last}
    for symbol in DEFAULT_SYMBOLS:
        missing = reference - session_sets[symbol]
        if not session_sets[symbol] or missing:
            errors.append(f"{symbol} 缺少共同窗口中的 {len(missing)} 个交易日或没有日线，暂不参与排名。")
            continue
        aligned = [bar for bar in history[symbol] if bar.date in reference]
        try:
            result = analyze_symbol(
                symbol, aligned, settings.costs, train_fraction=settings.train_fraction,
                trade_budget=settings.trade_budget, minimum_train_trades=settings.minimum_train_trades,
            )
        except ValueError as error:
            errors.append(f"{symbol} {error}")
            continue
        if result["status"] == "ok":
            analyses.append(result)
        else:
            reasons = {
                "insufficient_data": "训练期或样本外日线不足。",
                "insufficient_train_trades": f"训练期合格策略均未达到 {settings.minimum_train_trades} 笔平仓。",
            }
            errors.append(f"{symbol} {reasons.get(result['status'], '回测未完成。')}")
    analyses.sort(key=lambda row: (-row["out_of_sample"]["net_return_pct"], row["symbol"]))
    split = analyses[0]["split"] if analyses else {}
    return analyses, errors, {
        "train_start": split.get("train_first"), "train_end": split.get("train_last"),
        "test_start": split.get("test_first"), "test_end": split.get("test_last"),
    }


class ResearchApp:
    def __init__(self, settings, env):
        self.settings = settings
        self.source = source_details(settings.mode)
        self.mode = settings.mode
        self.lock = RLock()
        self.stopping = Event()
        self.wake_monitor = Event()
        self.market = None
        self.provider_error = None
        if self.mode == "market":
            try:
                self.market = AlpacaMarketData.from_env(RUNTIME / "cache", env)
            except DataError as error:
                self.provider_error = str(error)
        self.notifier = PushNotifier(env)
        self.push_enabled = self.mode == "market" and settings.notifications_enabled and self.notifier.configured
        self.ledger = PaperLedger(RUNTIME / f"paper-{self.mode}.json", settings.starting_cash)
        self.params = {}
        self.demo_anchors = {}
        self.daily_anchors = {}
        self.action_flags = {}
        self.anchor_day = None
        self.backtest = {"running": False, "results": [], "errors": [], "source": self.source,
                         "sample": self.mode == "sample", "updated_at": None}
        self.monitor = {
            "active": self.mode != "csv", "interval_seconds": 15 if self.mode == "sample" else settings.poll_seconds,
            "last_check": None, "next_check": None, "error": None,
            "notifications_enabled": self.push_enabled,
            "notification_channel": "Pushover" if self.push_enabled else None,
            "last_notification_error": (
                "Pushover 参数缺失。" if self.mode == "market" and settings.notifications_enabled
                and not self.notifier.configured else None
            ),
        }
        self.opportunities = self.ledger.idle({}, {}, "pending", "等待初始化。")
        self.worker = None

    def start(self):
        self.start_backtest(refresh=False)
        self.worker = Thread(target=self._monitor_loop, name="paper-monitor", daemon=True)
        self.worker.start()

    def stop(self):
        self.stopping.set()
        self.wake_monitor.set()

    def status(self):
        with self.lock:
            return {
                "mode": self.mode, "source": self.source, "updated_at": self.monitor["last_check"],
                "monitoring": self.monitor.copy(), "costs": asdict(self.settings.costs),
                "opportunities": self.opportunities, "paper": self.ledger.snapshot(),
            }

    def start_backtest(self, *, refresh=True):
        with self.lock:
            if self.backtest["running"]:
                return False
            self.backtest = self.backtest | {"running": True}
        Thread(target=self._backtest, args=(refresh,), name="historical-backtest", daemon=True).start()
        return True

    def run_once(self):
        self._backtest(refresh=True)
        return self.backtest | {
            "results": [{key: value for key, value in row.items() if key != "equity"}
                        for row in self.backtest["results"]],
        }

    def _history(self, refresh):
        yesterday = new_york_time(utc_now()).date() - timedelta(days=1)
        start, end = self.settings.history_range(yesterday)
        if self.mode == "sample":
            return demo_history(DEFAULT_SYMBOLS, start, end), start, end
        if self.mode == "csv":
            return read_daily_csv(self.settings.csv_path, DEFAULT_SYMBOLS, start, end), start, end
        if self.market is None:
            raise DataError(self.provider_error or "行情连接未配置。")
        return self.market.history(DEFAULT_SYMBOLS, start, end, refresh=refresh), start, end

    def _backtest(self, refresh):
        try:
            history, start, end = self._history(refresh)
            analyses, errors, dates = run_analysis(history, self.settings)
            response = {
                "running": False, "updated_at": utc_now().isoformat(), "sample": self.mode == "sample",
                "source": self.source, "results": [_display_result(item) for item in analyses], "errors": errors,
                "period_start": start.isoformat(), "period_end": end.isoformat(), **dates,
            }
            if self.stopping.is_set():
                return
            atomic_json(RUNTIME / f"backtest-{self.mode}.json", {
                "dashboard": response, "analysis": analyses, "costs": asdict(self.settings.costs),
            })
            with self.lock:
                self.params = {row["symbol"]: Params(**row["params"]) for row in analyses}
                self.demo_anchors = {symbol: bars[-1] for symbol, bars in history.items() if bars}
                self.backtest = response
            self.wake_monitor.set()
        except (DataError, OSError, ValueError) as error:
            with self.lock:
                self.backtest = self.backtest | {"running": False, "errors": [str(error)]}
        except Exception:
            with self.lock:
                self.backtest = self.backtest | {"running": False, "errors": ["回测发生内部错误；请查看后台日志。"]}
            raise

    def _market_quotes(self, now):
        eastern = new_york_time(now)
        day = eastern.date()
        close = market_close(day)
        if close is None or not MARKET_OPEN <= eastern.time() < close:
            return day, None, False, "美股常规交易时段已关闭或尚未开始。"
        if self.market is None:
            raise DataError(self.provider_error or "行情连接未配置。")
        if self.anchor_day != day:
            prior = previous_market_day(day)
            position_refs = {
                symbol: (date.fromisoformat(position["reference_date"]), position["reference_close"])
                for symbol, position in self.ledger.data["positions"].items() if "reference_date" in position
            }
            earliest = min([prior] + [value[0] for value in position_refs.values()])
            history = self.market.history(DEFAULT_SYMBOLS, earliest, prior, refresh=True)
            anchors = {symbol: bars[-1] for symbol, bars in history.items()
                       if bars and bars[-1].date == prior and bars[-1].volume != 0}
            self.action_flags = {}
            for symbol, (reference_date, previous_price) in position_refs.items():
                reference = next((bar for bar in history[symbol] if bar.date == reference_date), None)
                if reference is None or abs(reference.close / previous_price - 1) > 0.01:
                    self.action_flags[symbol] = "持仓参考日线缺失或复权价格改动超过 1%。暂停该持仓的估值和模拟成交。"
            if anchors:
                self.daily_anchors = anchors
                self.anchor_day = day
            else:
                self.daily_anchors = {}
        quotes = {}
        for symbol, quote in self.market.quotes(DEFAULT_SYMBOLS).items():
            quote_time = new_york_time(quote.timestamp)
            if quote_time.date() == day and MARKET_OPEN <= quote_time.time() < close:
                quotes[symbol] = quote
        close_at = datetime.combine(day, close, tzinfo=eastern.tzinfo)
        exit_window = timedelta(seconds=max(300, self.settings.poll_seconds + self.settings.max_quote_age_seconds))
        return day, quotes, close_at - eastern <= exit_window, None

    def _monitor_tick(self, now):
        if self.mode == "csv":
            self.opportunities = self.ledger.idle({}, {}, "unavailable", "CSV 模式只运行历史回测。")
            return []
        if self.mode == "sample":
            with self.lock:
                if not self.demo_anchors:
                    self.opportunities = self.ledger.idle({}, {}, "pending", "等待生成演示行情。")
                    return []
                day, quotes, time_exit = self.ledger.demo_quotes(self.demo_anchors, self.params, self.settings.costs)
                self.opportunities, _ = self.ledger.tick(
                    day, quotes, self.demo_anchors, self.params, self.settings, sample=True,
                    held_sessions=lambda opened, today: (today - opened).days + 1, time_exit=time_exit,
                )
                return []
        day, quotes, time_exit, idle_reason = self._market_quotes(now)
        with self.lock:
            anchors = self.daily_anchors if self.anchor_day == day else {}
            if quotes is None:
                self.opportunities = self.ledger.idle(self.params, anchors, "wait", idle_reason)
                return []
            self.opportunities, alerts = self.ledger.tick(
                day, quotes, anchors, self.params, self.settings,
                held_sessions=sessions_held, time_exit=time_exit, blocked=self.action_flags,
            )
            return alerts

    def _notify(self, alert):
        costs = self.settings.costs
        budget = self.settings.trade_budget
        quantity = position_quantity(budget, alert["entry"], costs)
        target_gain = net_sale_proceeds(quantity, alert["target"], costs) - budget
        self.notifier.send(
            f"{alert['symbol']} · 模拟成交信号",
            f"IEX 报价中点 ${alert['price']:.2f}\n"
            f"候选限价 ${alert['entry']:.2f} · 止盈 ${alert['target']:.2f} · 止损触发 ${alert['stop']:.2f}\n"
            f"虚拟投入 ${budget:.2f}。若止盈成交，模型净盈亏 ${target_gain:+.2f}。\n"
            "仅供研究，已写入本地模拟账本。",
        )

    def _monitor_loop(self):
        if self.mode == "csv":
            self._monitor_tick(utc_now())
            return
        interval = self.monitor["interval_seconds"]
        while not self.stopping.is_set():
            now = utc_now()
            error = None
            try:
                alerts = self._monitor_tick(now)
            except (DataError, OSError, ValueError) as failure:
                error = str(failure)
                alerts = []
                with self.lock:
                    self.opportunities = self.ledger.idle(self.params, {}, "unavailable", error)
            with self.lock:
                self.monitor.update(last_check=now.isoformat(), error=error,
                                    next_check=(utc_now() + timedelta(seconds=interval)).isoformat())
            if self.push_enabled and alerts:
                failures = []
                for item in alerts:
                    if self.stopping.is_set():
                        break
                    try:
                        self._notify(item)
                    except ValueError as failure:
                        failures.append(f"{item['symbol']} {failure}")
                with self.lock:
                    self.monitor["last_notification_error"] = "；".join(failures) or None
            self.wake_monitor.wait(interval)
            self.wake_monitor.clear()
