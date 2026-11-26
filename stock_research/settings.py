"""Configuration and regular US market sessions used by the paper monitor."""

import json
import math
import os
from dataclasses import dataclass
from datetime import date, time, timedelta
from pathlib import Path

from .engine import Costs

PROJECT = Path(__file__).resolve().parent
RUNTIME = PROJECT / ".runtime"
PORT = 8765
BASE_URL = f"http://127.0.0.1:{PORT}"

# Published NYSE US equities core-session calendar, 2026 to 2028.
# https://www.nyse.com/trade/hours-calendars
_HOLIDAYS = {
    2026: "01-01 01-19 02-16 04-03 05-25 06-19 07-03 09-07 11-26 12-25",
    2027: "01-01 01-18 02-15 03-26 05-31 06-18 07-05 09-06 11-25 12-24",
    2028: "01-17 02-21 04-14 05-29 06-19 07-04 09-04 11-23 12-25",
}
_EARLY_CLOSES = {2026: "11-27 12-24", 2027: "11-26", 2028: "07-03 11-24"}
MARKET_OPEN = time(9, 30)


def market_close(day: date) -> time | None:
    if day.year not in _HOLIDAYS:
        raise ValueError("盘中模拟的交易日历覆盖 2026–2028 年。请更新交易日历。")
    month_day = day.isoformat()[5:]
    if day.weekday() >= 5 or month_day in _HOLIDAYS[day.year].split():
        return None
    return time(13) if month_day in _EARLY_CLOSES[day.year].split() else time(16)


def previous_market_day(day: date) -> date:
    day -= timedelta(days=1)
    while market_close(day) is None:
        day -= timedelta(days=1)
    return day


def sessions_held(opened: date, today: date) -> int:
    return sum(
        market_close(opened + timedelta(days=offset)) is not None
        for offset in range((today - opened).days + 1)
    )


def local_env() -> dict[str, str]:
    values = {}
    custom_path = os.environ.get("STOCK_RESEARCH_ENV_FILE")
    path = Path(custom_path).expanduser() if custom_path else PROJECT / ".env"
    if custom_path and not path.is_file():
        raise ValueError("STOCK_RESEARCH_ENV_FILE 指定的凭证文件不存在。")
    if path.is_file():
        for number, line in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            name, sep, value = line.partition("=")
            name = name.strip()
            if not sep or not name.isascii() or not name.replace("_", "").isalnum():
                raise ValueError(f".env 第 {number} 行应为 NAME=value。")
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
                value = value[1:-1]
            values[name] = value
    values.update(os.environ)
    return values


@dataclass(frozen=True)
class Settings:
    mode: str
    csv_path: Path
    history_start: date | None
    history_end: date | None
    lookback_years: int
    train_fraction: float
    minimum_train_trades: int
    starting_cash: float
    trade_budget: float
    poll_seconds: int
    max_quote_age_seconds: int
    notifications_enabled: bool
    costs: Costs

    def history_range(self, last_completed: date) -> tuple[date, date]:
        end = min(self.history_end or last_completed, last_completed)
        if self.history_start:
            start = self.history_start
        else:
            start = date(end.year - self.lookback_years, end.month, min(end.day, 28) if end.month == 2 else end.day)
        if start >= end:
            raise ValueError("历史起始日必须早于结束日。")
        return start, end


def _number(data: dict, name: str, minimum: float, maximum: float, *, integer: bool = False):
    value = data[name]
    valid_type = type(value) is int if integer else type(value) in (float, int)
    if not valid_type or not math.isfinite(value) or not minimum <= value <= maximum:
        raise ValueError(f"{name} 须在 {minimum} 至 {maximum} 之间。")
    return int(value) if integer else float(value)


def load_settings() -> Settings:
    defaults = json.loads((PROJECT / "config.example.json").read_text(encoding="utf-8"))
    local_path = PROJECT / "config.json"
    if local_path.is_file():
        local = json.loads(local_path.read_text(encoding="utf-8-sig"))
        if not isinstance(local, dict) or local.keys() - defaults.keys():
            raise ValueError("config.json 包含无法识别的设置。")
        if "costs" in local:
            costs = local["costs"]
            if not isinstance(costs, dict) or costs.keys() - defaults["costs"].keys():
                raise ValueError("config.json costs 包含无法识别的设置。")
            local["costs"] = defaults["costs"] | costs
        defaults.update(local)
    if defaults["mode"] not in ("sample", "market", "csv"):
        raise ValueError("mode 须为 sample、market 或 csv。")
    if not isinstance(defaults["csv_path"], str) or not defaults["csv_path"].strip():
        raise ValueError("csv_path 须为 CSV 文件路径。")
    if type(defaults["notifications_enabled"]) is not bool:
        raise ValueError("notifications_enabled 须为 true 或 false。")
    parsed_dates = {}
    for name in ("history_start", "history_end"):
        value = defaults[name]
        try:
            parsed_dates[name] = date.fromisoformat(value) if value is not None else None
        except (TypeError, ValueError) as error:
            raise ValueError(f"{name} 须为 YYYY-MM-DD 或 null。") from error
    cash = _number(defaults, "starting_cash", 1, 1_000_000)
    budget = _number(defaults, "trade_budget", 1, cash)
    return Settings(
        mode=defaults["mode"],
        csv_path=PROJECT / defaults["csv_path"],
        **parsed_dates,
        lookback_years=_number(defaults, "lookback_years", 1, 10, integer=True),
        train_fraction=_number(defaults, "train_fraction", 0.50, 0.85),
        minimum_train_trades=_number(defaults, "minimum_train_trades", 1, 500, integer=True),
        starting_cash=cash,
        trade_budget=budget,
        poll_seconds=_number(defaults, "poll_seconds", 15, 900, integer=True),
        max_quote_age_seconds=_number(defaults, "max_quote_age_seconds", 10, 900, integer=True),
        notifications_enabled=defaults["notifications_enabled"],
        costs=Costs(**{name: _number(defaults["costs"], name, 0, 1000) for name in defaults["costs"]}),
    )
