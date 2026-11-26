"""A local virtual cash ledger and quote-driven paper execution."""

import json
import os
import tempfile
from copy import deepcopy
from dataclasses import asdict, replace
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from .engine import (
    Costs, Params, buy_limit_fill, market_sell_price, net_sale_proceeds,
    order_levels, position_quantity, sell_limit_fill,
)
from .market_data import DEFAULT_SYMBOLS, Quote


def atomic_json(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as output:
        temporary = Path(output.name)
        try:
            json.dump(value, output, ensure_ascii=False, allow_nan=False)
            output.flush()
            output.close()
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)


def quote_costs(quote: Quote, costs: Costs) -> Costs:
    displayed_spread = (quote.ask - quote.bid) / quote.price * 10_000
    return replace(costs, spread_bps=max(costs.spread_bps, displayed_spread))


class PaperLedger:
    def __init__(self, path: Path, starting_cash: float):
        self.path = path
        if path.is_file():
            self.data = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(self.data, dict) or self.data.get("version") != 1:
                raise ValueError("模拟账本版本无法读取。请先保留原账本，然后检查文件。")
        else:
            self.data = {
                "version": 1, "starting_cash": starting_cash, "cash": starting_cash,
                "realized_pnl": 0.0, "positions": {}, "marks": {}, "last_entry": {},
                "trades": [], "sample_step": 0,
            }

    def snapshot(self) -> dict:
        data = self.data
        positions = []
        equity = data["cash"]
        for symbol, position in data["positions"].items():
            mark = data["marks"].get(symbol)
            price = mark["price"] if mark else position["entry"]
            costs = Costs(**position["costs"])
            if mark:
                costs = replace(costs, spread_bps=max(costs.spread_bps, mark["spread_bps"]))
            value = net_sale_proceeds(position["quantity"], market_sell_price(price, costs), costs)
            equity += value
            positions.append({
                "symbol": symbol, "quantity": position["quantity"], "entry": position["entry"],
                "price": price, "pnl": value - position["budget"], "stop": position["stop"],
                "target": position["target"], "opened_at": position["opened_at"],
                "quote_at": mark["at"] if mark else None,
            })
        return {
            "starting_cash": data["starting_cash"], "cash": data["cash"], "equity": equity,
            "pnl": equity - data["starting_cash"], "realized_pnl": data["realized_pnl"],
            "return_pct": 100 * (equity / data["starting_cash"] - 1),
            "positions": positions, "trades": list(reversed(data["trades"][-40:])),
        }

    def demo_quotes(self, anchors: dict, params: dict, costs: Costs) -> tuple[date, dict, bool]:
        step = self.data["sample_step"]
        epoch = self.data.get("sample_epoch")
        base = date.fromisoformat(epoch) if epoch else max(bar.date for bar in anchors.values()) + timedelta(days=1)
        session, phase = divmod(step, 7)
        day = base + timedelta(days=session)
        now = datetime.now(timezone.utc)
        quotes = {}
        for index, (symbol, bar) in enumerate(anchors.items()):
            policy = params.get(symbol)
            position = self.data["positions"].get(symbol)
            price = bar.close
            if position and phase in (0, 3):
                price = position["stop"] * 0.99 if index % 3 == 0 else position["target"] * 1.01
            elif position:
                price = position["entry"] * 1.001
            elif policy:
                entry, _, _ = order_levels(bar.close, policy)
                discount = (costs.spread_bps / 2 + costs.slippage_bps + costs.limit_buffer_bps + 10) / 10_000
                if phase == 0:
                    price = entry * 1.003
                elif phase == 1 + index % 2 and index % 4 != 3:
                    price = entry * (1 - discount)
            quotes[symbol] = Quote(symbol, now, price * 0.9999, price * 1.0001, "synthetic")
        return day, quotes, phase == 6

    @staticmethod
    def _summary(symbol: str, state: dict, policy: Params | None, anchor) -> dict:
        position = state["positions"].get(symbol)
        mark = state["marks"].get(symbol, {})
        entry = target = stop = None
        if position:
            entry, target, stop = position["entry"], position["target"], position["stop"]
        elif policy and anchor:
            entry, target, stop = order_levels(anchor.close, policy)
        return {
            "symbol": symbol, "price": mark.get("price"), "quote_at": mark.get("at"),
            "bid": mark.get("bid"), "ask": mark.get("ask"),
            "entry": entry, "target": target, "stop": stop,
            "reference_date": anchor.date.isoformat() if anchor else None,
            "reference_close": anchor.close if anchor else None,
        }

    def idle(self, params: dict, anchors: dict, status: str, reason: str) -> list[dict]:
        return [self._summary(symbol, self.data, params.get(symbol), anchors.get(symbol))
                | {"status": status, "reason": reason} for symbol in DEFAULT_SYMBOLS]

    def tick(self, day, quotes, anchors, params, settings, *, held_sessions, time_exit=False, sample=False,
             blocked=None):
        state = deepcopy(self.data)
        histories = state.setdefault("quote_history", {})
        opportunities = []
        alerts = []
        now = datetime.now(timezone.utc)
        for symbol in DEFAULT_SYMBOLS:
            policy = params.get(symbol)
            anchor = anchors.get(symbol)
            quote = quotes.get(symbol)
            summary = self._summary(symbol, state, policy, anchor)
            if blocked and symbol in blocked:
                opportunities.append(summary | {"status": "unavailable", "reason": blocked[symbol]})
                continue
            status, reason = "stale", "缺少本轮有效买卖报价。"
            if quote:
                age = (now - quote.timestamp).total_seconds()
                if -5 <= age <= settings.max_quote_age_seconds:
                    previous = state["marks"].get(symbol)
                    timestamp = quote.timestamp.isoformat()
                    fresh = previous is None or quote.timestamp > datetime.fromisoformat(previous["at"])
                    if fresh:
                        mark = {
                            "at": timestamp, "price": quote.price, "bid": quote.bid, "ask": quote.ask,
                            "spread_bps": (quote.ask - quote.bid) / quote.price * 10_000,
                        }
                        state["marks"][symbol] = mark
                        histories[symbol] = (histories.get(symbol, []) + [mark])[-120:]
                        summary = self._summary(symbol, state, policy, anchor)
                        status, reason, alert = self._execute(
                            state, summary, quote, day, policy, anchor, settings,
                            held_sessions, time_exit,
                        )
                        if alert:
                            alerts.append(summary.copy())
                    else:
                        status, reason = "wait", "沿用上次报价。等待新事件后判定。"
                else:
                    reason = "报价超过时效限制或时间异常。"
                    summary["observed_quote_at"] = quote.timestamp.isoformat()
            opportunities.append(summary | {"status": status, "reason": reason})
        if sample:
            state.setdefault("sample_epoch", (day - timedelta(days=state["sample_step"] // 7)).isoformat())
            state["sample_step"] += 1
        state["trades"] = state["trades"][-1000:]
        if state != self.data:
            atomic_json(self.path, state)
            self.data = state
        return opportunities, alerts

    def _execute(self, state, row, quote, day, policy, anchor, settings, held_sessions, time_exit):
        symbol = row["symbol"]
        position = state["positions"].get(symbol)
        if position:
            opened = date.fromisoformat(position["day"])
            costs = quote_costs(quote, Costs(**position["costs"]))
            sell = reason = None
            if quote.price <= position["stop"]:
                sell, reason = market_sell_price(quote.price, costs), "止损触发"
            elif day > opened:
                sell = sell_limit_fill(quote.price, position["target"], costs)
                if sell is not None:
                    reason = "模拟止盈"
            if sell is None:
                held = held_sessions(opened, day)
                if held > position["max_hold"] or (held == position["max_hold"] and time_exit):
                    sell, reason = market_sell_price(quote.price, costs), "持仓期限退出"
            if sell is None:
                return "holding", "已有模拟持仓。盘中报价继续用于风险判断。", False
            proceeds = net_sale_proceeds(position["quantity"], sell, costs)
            pnl = proceeds - position["budget"]
            state["cash"] += proceeds
            state["realized_pnl"] += pnl
            del state["positions"][symbol]
            state["trades"].append({
                "symbol": symbol, "side": "sell", "at": row["quote_at"], "price": sell,
                "quantity": position["quantity"], "reason": reason, "pnl": pnl,
            })
            return "wait", reason + "。该标的本轮已退出。", False
        if not policy or not anchor:
            return "unavailable", "缺少训练合格参数或上一交易日收盘价。", False
        if time_exit:
            return "wait", "临近收盘，暂停新增模拟持仓。", False
        session = day.isoformat()
        if state["last_entry"].get(symbol) == session:
            return "wait", "本交易日已有一次模拟买入。", False
        if quote.price <= row["stop"]:
            return "wait", "报价已跌至候选止损价，跳过新入场。", False
        costs = quote_costs(quote, settings.costs)
        entry = buy_limit_fill(quote.price, row["entry"], costs)
        if entry is None:
            if quote.price <= row["entry"] * 1.005:
                return "near_entry", "接近限价，等待报价越过成交缓冲。", False
            return "wait", "报价尚未接近候选买价。", False
        if state["cash"] < settings.trade_budget:
            return "candidate", "报价达到模拟门槛，虚拟现金不足。", False
        quantity = position_quantity(settings.trade_budget, entry, costs)
        state["cash"] -= settings.trade_budget
        state["last_entry"][symbol] = session
        state["positions"][symbol] = {
            "day": session, "opened_at": row["quote_at"], "quantity": quantity, "entry": entry,
            "budget": settings.trade_budget, "costs": asdict(settings.costs),
            "target": row["target"], "stop": row["stop"], "max_hold": policy.max_hold_sessions,
            "reference_date": anchor.date.isoformat(), "reference_close": anchor.close,
        }
        state["trades"].append({
            "symbol": symbol, "side": "buy", "at": row["quote_at"], "price": entry,
            "quantity": quantity, "reason": "候选限价达到模拟成交门槛",
        })
        return "candidate", "报价越过成交缓冲，已记入一笔模拟买入。", True
