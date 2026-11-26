"""Strict CSV input for daily or regular-session intraday research."""

from __future__ import annotations

import csv
import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from functools import lru_cache
from math import isfinite
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .simulator import PriceBar


_SYMBOL = re.compile(r"[A-Z0-9][A-Z0-9.-]{0,19}")
_PRICE_FIELDS = ("open", "high", "low", "close")


@lru_cache(maxsize=1)
def _exchange_zone() -> ZoneInfo:
    try:
        return ZoneInfo("America/New_York")
    except ZoneInfoNotFoundError as error:
        raise ValueError("intraday import requires the IANA America/New_York zone (install tzdata on Windows)") from error


def _date(value: str) -> date:
    day = date.fromisoformat(value)
    if day.isoformat() != value:
        raise ValueError("date must use YYYY-MM-DD")
    return day


def _symbol(value: str) -> str:
    symbol = value.strip().upper()
    if not _SYMBOL.fullmatch(symbol):
        raise ValueError("invalid security symbol")
    return symbol


def _positive(value: str) -> float:
    number = float(value)
    if not isfinite(number) or number <= 0:
        raise ValueError("prices must be finite and positive")
    return number


def _volume(value: str) -> int:
    number = int(value)
    if number < 0:
        raise ValueError("volume must be a nonnegative integer")
    return number


def _timestamp(value: str) -> datetime:
    instant = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if instant.utcoffset() is None:
        raise ValueError("intraday timestamp must include an offset")
    return instant.astimezone(timezone.utc)


def _reader(source, required: set[str]) -> csv.DictReader:
    reader = csv.DictReader(source)
    names = reader.fieldnames or []
    if len(names) != len(set(names)) or required - set(names):
        raise ValueError(f"CSV header must uniquely contain {', '.join(sorted(required))}")
    return reader


@dataclass(frozen=True)
class PriceInput:
    bars_by_symbol: dict[str, tuple[PriceBar, ...]]
    raw_turnover: dict[str, dict[date, float]]
    first_session: date
    last_session: date
    interval_minutes: int | None
    turnover_basis: str


@dataclass(frozen=True)
class CalendarInput:
    sessions: tuple[date, ...]
    hours: dict[date, tuple[time, time]]

    def expected_bar_times(self, interval_minutes: int) -> dict[date, tuple[datetime, ...]]:
        if interval_minutes not in (5, 15):
            raise ValueError("intraday interval must be 5 or 15 minutes")
        if len(self.hours) != len(self.sessions):
            raise ValueError("intraday validation requires calendar open_et and close_et")
        step = timedelta(minutes=interval_minutes)
        expected = {}
        for day in self.sessions:
            opens, closes = self.hours[day]
            eastern = _exchange_zone()
            start = datetime.combine(day, opens, eastern).astimezone(timezone.utc)
            end = datetime.combine(day, closes, eastern).astimezone(timezone.utc)
            if (end - start) % step:
                raise ValueError(f"calendar session length does not fit interval on {day}")
            expected[day] = tuple(start + step * index for index in range((end - start) // step))
        return expected


def load_prices(path: Path | str, *, interval_minutes: int | None = None) -> PriceInput:
    """Load regular bars. Intraday granularity is explicit so gaps cannot set the clock."""
    if interval_minutes not in (None, 5, 15):
        raise ValueError("intraday interval must be 5 or 15 minutes")
    series = {}
    turnover = {}
    seen = set()
    sessions = set()
    with open(path, encoding="utf-8-sig", newline="") as source:
        reader = _reader(source, {"symbol", "date", *_PRICE_FIELDS})
        names = set(reader.fieldnames)
        raw_fields = {"raw_close", "raw_volume"}
        if ("timestamp" in names) != (interval_minutes is not None):
            raise ValueError("timestamp CSV requires --interval 5 or 15")
        if names & raw_fields and not raw_fields <= names:
            raise ValueError("raw_close and raw_volume must be supplied together")
        has_raw = raw_fields <= names
        for row in reader:
            try:
                if None in row or None in row.values():
                    raise ValueError("row does not match the header")
                symbol = _symbol(row["symbol"])
                day = _date(row["date"])
                prices = [_positive(row[key]) for key in _PRICE_FIELDS]
                open_, high, low, close = prices
                if not low <= min(open_, close) <= max(open_, close) <= high:
                    raise ValueError("OHLC violates low ≤ open/close ≤ high")
                volume = _volume(row["volume"]) if row.get("volume") else None
                timestamp = _timestamp(row["timestamp"]) if interval_minutes else None
                if timestamp is not None and timestamp.astimezone(_exchange_zone()).date() != day:
                    raise ValueError("timestamp does not belong to the supplied New York session")
                key = (symbol, day, timestamp)
                if key in seen:
                    raise ValueError("duplicate symbol/bar timestamp")
                seen.add(key)
                if has_raw:
                    dollars = _positive(row["raw_close"]) * _volume(row["raw_volume"])
                else:
                    dollars = close * volume if volume is not None else None
                if dollars is not None:
                    if not isfinite(dollars):
                        raise ValueError("dollar turnover overflows")
                    daily = turnover.setdefault(symbol, {})
                    daily[day] = daily.get(day, 0.0) + dollars
                elif interval_minutes:
                    # A session with a missing intraday volume cannot prove its total turnover.
                    turnover.setdefault(symbol, {})[day] = float("nan")
                series.setdefault(symbol, []).append(PriceBar(day, *prices, volume, timestamp))
                sessions.add(day)
            except (KeyError, TypeError, ValueError, OverflowError) as error:
                raise ValueError(f"input CSV row {reader.line_num}: {error}") from error
    if not sessions:
        raise ValueError("price input contains no bars")
    return PriceInput(
        {symbol: tuple(sorted(bars, key=lambda bar: (bar.session, bar.timestamp)))
         for symbol, bars in series.items()},
        {symbol: {day: total for day, total in values.items() if isfinite(total)}
         for symbol, values in turnover.items()},
        min(sessions), max(sessions), interval_minutes,
        "as-traded close × as-traded volume" if has_raw else "supplied close × supplied volume",
    )


def load_calendar(path: Path | str) -> CalendarInput:
    sessions = []
    hours = {}
    with open(path, encoding="utf-8-sig", newline="") as source:
        reader = _reader(source, {"date"})
        hour_names = {"open_et", "close_et"}
        names = set(reader.fieldnames)
        if names & hour_names and not hour_names <= names:
            raise ValueError("calendar open_et and close_et must be supplied together")
        has_hours = hour_names <= names
        for row in reader:
            try:
                day = _date(row["date"])
                if sessions and day <= sessions[-1]:
                    raise ValueError("calendar dates must be unique and strictly ordered")
                sessions.append(day)
                if has_hours:
                    opens, closes = time.fromisoformat(row["open_et"]), time.fromisoformat(row["close_et"])
                    if not time(9, 30) <= opens < closes <= time(16):
                        raise ValueError("regular US cash-equity hours must be within 09:30–16:00 ET")
                    hours[day] = (opens, closes)
            except (KeyError, TypeError, ValueError) as error:
                raise ValueError(f"calendar CSV row {reader.line_num}: {error}") from error
    if not sessions:
        raise ValueError("calendar contains no sessions")
    return CalendarInput(tuple(sessions), hours)


def load_primary_candidates(path: Path | str) -> tuple[str, ...]:
    candidates = {}
    seen = set()
    with open(path, encoding="utf-8-sig", newline="") as source:
        reader = _reader(source, {"symbol", "anchor_rank"})
        for row in reader:
            try:
                symbol = _symbol(row["symbol"])
                if symbol in seen:
                    raise ValueError("duplicate symbol")
                seen.add(symbol)
                if row["anchor_rank"]:
                    rank = int(row["anchor_rank"])
                    if rank < 1 or rank in candidates:
                        raise ValueError("anchor rank must be positive and unique")
                    candidates[rank] = symbol
            except (KeyError, TypeError, ValueError) as error:
                raise ValueError(f"universe CSV row {reader.line_num}: {error}") from error
    if not candidates:
        raise ValueError("universe CSV contains no ex-ante cohort members")
    return tuple(symbol for _, symbol in sorted(candidates.items()))
