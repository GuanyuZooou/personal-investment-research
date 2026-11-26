"""Prepare 5- or 15-minute historical SIP bars using local Alpaca credentials."""

import argparse
import csv
import hashlib
import json
from collections import Counter
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

from ..market_data import AlpacaMarketData, DataError, _bar, _parse_timestamp, _symbols, new_york_time
from ..settings import RUNTIME, local_env
from .dolthub_daily import _groups
from .sessions import CALENDAR_SOURCES, regular_sessions


BAR_FIELDS = ("symbol", "date", "timestamp", "open", "high", "low", "close", "volume")
PROVIDER_DOCS = (
    "https://docs.alpaca.markets/us/docs/about-market-data-api",
    "https://docs.alpaca.markets/us/docs/market-data-faq",
    "https://docs.alpaca.markets/us/reference/stockbars",
    "https://docs.alpaca.markets/us/docs/paper-trading",
)


def _partition(client, days, sessions, interval, symbols):
    params = {
        "symbols": ",".join(symbols), "timeframe": f"{interval}Min", "feed": "sip", "adjustment": "split",
        "currency": "USD", "asof": "-", "limit": "10000",
        "start": datetime.combine(days[0], time.min, timezone.utc).isoformat(),
        "end": datetime.combine(days[-1], time.max, timezone.utc).isoformat(),
    }
    allowed_days = set(days)
    records = {}
    pages = 0
    tokens = set()
    while True:
        page = client._get("bars", params)
        pages += 1
        series = page.get("bars")
        if not isinstance(series, dict) or series.keys() - symbols:
            raise DataError("Alpaca returned an unexpected bars schema or ticker.")
        for symbol, bars in series.items():
            for raw in bars:
                utc = _parse_timestamp(raw["t"])
                local = new_york_time(utc)
                day = local.date()
                if day not in allowed_days:
                    continue
                open_et, close_et = sessions[day]
                if not open_et <= local.strftime("%H:%M") < close_et:
                    continue
                key = symbol, day, utc
                if local.minute % interval or local.second or local.microsecond or key in records:
                    raise DataError(f"Duplicate or misaligned Alpaca bar: {symbol} {utc.isoformat()}.")
                bar = _bar(day, [raw[field] for field in ("o", "h", "l", "c")], raw["v"])
                records[key] = (*key, bar.open, bar.high, bar.low, bar.close, bar.volume)
        token = page.get("next_page_token")
        if token is None:
            return [records[key] for key in sorted(records)], pages
        if not isinstance(token, str) or not token or token in tokens:
            raise DataError("Alpaca returned an invalid or repeated page token.")
        tokens.add(token)
        params["page_token"] = token


def _writer(stream, columns):
    writer = csv.writer(stream, lineterminator="\n")
    writer.writerow(columns)
    return writer


def _sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def export(client, output, start, end, minutes, requested_symbols):
    now = datetime.now(timezone.utc)
    if minutes not in (5, 15):
        raise ValueError("Supported download intervals are 5 and 15 minutes.")
    if end >= new_york_time(now).date():
        raise ValueError("Choose an end date before today's New York date to query completed sessions.")
    schedule = regular_sessions(start, end)
    symbols = set(_symbols(requested_symbols))
    output.mkdir(parents=True, exist_ok=True)
    stem = f"bars-{minutes}m"
    partial = output / f"{stem}.partial.csv"
    bar_counts = Counter()
    request_count = row_count = 0
    with partial.open("w", encoding="utf-8", newline="") as stream:
        writer = _writer(stream, BAR_FIELDS)
        for days in _groups(schedule):
            rows, pages = _partition(client, days, schedule, minutes, symbols)
            request_count += pages
            for symbol, day, timestamp, *bar in rows:
                writer.writerow((symbol, day, timestamp.isoformat(), *bar))
                bar_counts[symbol, day] += 1
                row_count += 1
            print(f"Alpaca through {days[-1]}: {row_count:,} regular-session bars.", flush=True)
    if not row_count:
        raise DataError("No bars downloaded. Check Alpaca permissions and symbol/date coverage.")
    coverage_path = output / f"coverage-{minutes}m.csv"
    with coverage_path.open("w", encoding="utf-8", newline="") as stream:
        writer = _writer(stream, ("symbol", "date", "expected_bars", "observed_bars", "complete"))
        for symbol in sorted(symbols):
            for day, (open_et, close_et) in schedule.items():
                start_at = datetime.combine(day, time.fromisoformat(open_et))
                end_at = datetime.combine(day, time.fromisoformat(close_et))
                expected = (end_at - start_at) // timedelta(minutes=minutes)
                observed = bar_counts[symbol, day]
                writer.writerow((symbol, day, expected, observed, int(expected == observed)))
    session_path = output / "sessions.csv"
    with session_path.open("w", encoding="utf-8", newline="") as stream:
        _writer(stream, ("date", "open_et", "close_et")).writerows((day, *hours) for day, hours in schedule.items())
    path = output / f"{stem}.csv"
    partial.replace(path)
    metadata = {
        "provider": "Alpaca Market Data", "endpoint": "https://data.alpaca.markets/v2/stocks/bars",
        "docs": PROVIDER_DOCS, "calendar_sources": CALENDAR_SOURCES, "fetch_started_utc": now.isoformat(),
        "start": start.isoformat(), "end": end.isoformat(), "session_count": len(schedule),
        "symbols": sorted(symbols), "bar_count": row_count, "market_data_requests": request_count,
        "feed": "sip", "adjustment": "split", "symbol_mapping": "asof=- (provider's date-effective ticker strings)",
        "minutes": minutes, "currency": "USD", "timestamp_semantics": "UTC timestamp at bar start",
        "session": "NYSE cash-equity schedule [regular open, regular close); no missing bars synthesized",
        "redistribution": "Use the downloaded bars locally subject to applicable market-data terms.",
        "sha256": {file.name: _sha256(file) for file in (path, coverage_path, session_path)},
    }
    (output / f"{stem}.provenance.json").write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start", type=date.fromisoformat, required=True)
    parser.add_argument("--end", type=date.fromisoformat, required=True)
    parser.add_argument("--minutes", type=int, choices=(5, 15), default=5)
    parser.add_argument("--symbols", nargs="+", required=True)
    parser.add_argument("--output", type=Path, default=RUNTIME / "research_data" / "alpaca-sip")
    args = parser.parse_args()
    try:
        client = AlpacaMarketData.from_env(args.output, local_env())
        export(client, args.output, args.start, args.end, args.minutes, args.symbols)
    except (DataError, OSError, ValueError) as error:
        parser.exit(1, f"Historical download failed: {error}\n")


if __name__ == "__main__":
    main()
