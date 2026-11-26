"""Normalize published FirstRate Data sample ZIPs for a limited RTH resolution audit."""

import argparse
import csv
import hashlib
import io
import json
import re
import zipfile
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlparse
from urllib.request import urlopen

from ..market_data import new_york_time
from .sessions import regular_sessions


CATALOG = "https://firstratedata.com/free-intraday-data"
TERMS = "https://firstratedata.com/about/license"
DEFAULT_SYMBOLS = ("AAPL", "AMD", "AMZN", "META", "MSFT", "NVDA", "QQQ", "SPY", "TSLA")
OHLCV_FIELDS = ("open", "high", "low", "close", "volume")
BAR_FIELDS = ("symbol", "date", "timestamp", *OHLCV_FIELDS)
_CATALOG_DATA = re.compile(r'<script id="frd-free-data" type="application/json">(.*?)</script>', re.DOTALL)


def _fetch(url, attempts=2):
    for attempt in range(attempts):
        try:
            with urlopen(url, timeout=25) as response:
                return response.read(10_000_001)
        except HTTPError as error:
            if error.code not in (429, 500, 502, 503, 504) or attempt + 1 == attempts:
                raise
        except OSError:
            if attempt + 1 == attempts:
                raise


def _aware(wall):
    # These RTH times never occur in the DST transition hour. Infer Eastern
    # offset at UTC noon using the same Windows fallback as the live provider.
    local_noon = new_york_time(wall.replace(hour=12, minute=0, tzinfo=timezone.utc))
    return wall.replace(tzinfo=local_noon.tzinfo).astimezone(timezone.utc)


def _read_minutes(data, member, schedule):
    minutes = defaultdict(dict)
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        with archive.open(member) as source:
            rows = csv.reader(io.TextIOWrapper(source, encoding="utf-8-sig", newline=""))
            for row in rows:
                if not row or row[0].lower() in ("datetime", "timestamp"):
                    continue
                if len(row) != 6:
                    raise ValueError(f"Invalid FirstRate row width in {member}.")
                wall = datetime.strptime(row[0], "%Y-%m-%d %H:%M:%S")
                day = wall.date()
                if day not in schedule:
                    continue
                open_et, close_et = schedule[day]
                if not open_et <= wall.strftime("%H:%M") < close_et:
                    continue
                prices = tuple(Decimal(value) for value in row[1:5])
                open_, high, low, close = prices
                size = Decimal(row[5])
                if (not all(price.is_finite() and price > 0 for price in prices) or
                        not low <= min(open_, close) <= max(open_, close) <= high or
                        not size.is_finite() or size <= 0 or size != size.to_integral_value() or
                        wall.second or wall in minutes[day]):
                    raise ValueError(f"Invalid or repeated minute in {member} at {wall}.")
                minutes[day][wall] = (*prices, int(size))
    return minutes


def _aggregate(rows):
    return (rows[0][0], max(row[1] for row in rows), min(row[2] for row in rows), rows[-1][3],
            sum(row[4] for row in rows))


def _write_csv(path, fields, rows):
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(fields)
        writer.writerows(rows)


def export(output, start, end, symbols=DEFAULT_SYMBOLS):
    schedule = regular_sessions(start, end)
    output.mkdir(parents=True, exist_ok=True)
    raw = output / "vendor-zips"
    raw.mkdir(exist_ok=True)
    catalog_path = output / "catalog.json"
    if catalog_path.is_file():
        spec = json.loads(catalog_path.read_text(encoding="utf-8"))
    else:
        catalog = _fetch(CATALOG)
        match = _CATALOG_DATA.search(catalog.decode("utf-8"))
        if not match:
            raise ValueError("FirstRate sample links could not be verified in the publisher catalog.")
        spec = json.loads(match.group(1))
        catalog_path.write_text(json.dumps(spec, ensure_ascii=False) + "\n", encoding="utf-8")
    instruments = {ticker: entry for entry in spec["instruments"] if entry["key"] in ("stock", "etf")
                   for ticker, _ in entry["tickers"]}
    active = sorted(set(symbols) & instruments.keys())
    missing_symbols = sorted(set(symbols) - instruments.keys())
    archive_records, exclusions, daily, coverage = {}, [], [], []
    frames = {5: [], 15: []}

    def retrieve(symbol):
        entry = instruments[symbol]
        url = entry["zip"].format(ticker=symbol)
        parsed_url = urlparse(url)
        if parsed_url.scheme != "https" or parsed_url.hostname != "x01.frd-data.com":
            raise ValueError("Unexpected FirstRate sample download host.")
        path = raw / f"{symbol}.zip"
        data = path.read_bytes() if path.is_file() else _fetch(url)
        if len(data) > 10_000_000:
            raise ValueError("ZIP exceeds the public-sample size cap.")
        member = entry["member"].format(ticker=symbol, timeframe="1min")
        minutes = _read_minutes(data, member, schedule)
        if not path.is_file():
            path.write_bytes(data)
        return minutes, {"url": url, "sha256": hashlib.sha256(data).hexdigest(), "member": member}

    with ThreadPoolExecutor(max_workers=6) as pool:
        tasks = {symbol: pool.submit(retrieve, symbol) for symbol in active}
        for symbol, task in tasks.items():
            try:
                minute_days, archive_records[symbol] = task.result()
            except (OSError, KeyError, ValueError, zipfile.BadZipFile) as error:
                exclusions.append({"symbol": symbol, "reason": f"{type(error).__name__}: {error}"})
                continue
            for day, (open_et, close_et) in schedule.items():
                first = datetime.fromisoformat(f"{day}T{open_et}")
                last = datetime.fromisoformat(f"{day}T{close_et}")
                length = int((last - first).total_seconds() / 60)
                minutes = minute_days.get(day, {})
                coverage.append((symbol, day, length, len(minutes), int(len(minutes) == length)))
                if len(minutes) != length:
                    continue
                daily.append((symbol, day, *_aggregate([minutes[wall] for wall in sorted(minutes)])))
                for interval, bars in frames.items():
                    for offset in range(0, length, interval):
                        wall = first + timedelta(minutes=offset)
                        prices = [minutes[wall + timedelta(minutes=minute)] for minute in range(interval)]
                        bars.append((symbol, day, _aware(wall).isoformat(), *_aggregate(prices)))
    for interval, bars in frames.items():
        _write_csv(output / f"bars-{interval}m.csv", BAR_FIELDS, bars)
    _write_csv(output / "daily-rth.csv", ("symbol", "date", *OHLCV_FIELDS), daily)
    _write_csv(output / "coverage.csv", ("symbol", "date", "expected_1m", "observed_1m", "complete"), coverage)
    _write_csv(output / "sessions.csv", ("date", "open_et", "close_et"), ((day, *hours) for day, hours in schedule.items()))
    provenance = {
        "publisher": "FirstRate Data", "catalog": CATALOG, "publisher_license_page": TERMS,
        "sample_terms": "Local research sample; do not redistribute the vendor data or these normalized copies.",
        "downloaded_at_utc": datetime.now(timezone.utc).isoformat(),
        "catalog_window": [spec.get("windowStart"), spec.get("windowEnd")],
        "requested_window": [start.isoformat(), end.isoformat()],
        "missing_from_catalog": missing_symbols, "download_or_parse_exclusions": exclusions,
        "archives": archive_records, "symbols_with_complete_days": sorted({row[0] for row in daily}),
        "complete_symbol_sessions": len(daily), "normalized_bar_counts": {str(m): len(bars) for m, bars in frames.items()},
        "transform": "Publisher split-only adjusted trade OHLCV. Retained NYSE regular-session [open, close) minutes only, excluded incomplete symbol-days without filling gaps, aggregated anchored 5/15-minute windows and companion RTH daily bars, timestamps UTC and mark bar open. Data are observations, not bid/ask or order-book data.",
        "hashes_sha256": {name: hashlib.sha256((output / name).read_bytes()).hexdigest() for name in
                          ("catalog.json", "bars-5m.csv", "bars-15m.csv", "daily-rth.csv", "coverage.csv", "sessions.csv")},
    }
    (output / "intraday.provenance.json").write_text(json.dumps(provenance, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"complete_symbol_sessions": len(daily), "symbols": provenance["symbols_with_complete_days"],
                      "window": provenance["requested_window"], "catalog_window": provenance["catalog_window"],
                      "missing_from_catalog": missing_symbols, "failed": exclusions}, ensure_ascii=False))
    return len(daily)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("stock_research/.runtime/research_data/intraday-sample"))
    parser.add_argument("--start", type=lambda s: datetime.fromisoformat(s).date(), required=True)
    parser.add_argument("--end", type=lambda s: datetime.fromisoformat(s).date(), required=True)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--symbols", nargs="+", default=DEFAULT_SYMBOLS)
    modes.add_argument("--universe", type=Path, help="Read the symbol column from the prepared daily universe.csv")
    args = parser.parse_args()
    symbols = args.symbols
    if args.universe:
        with args.universe.open(encoding="utf-8", newline="") as stream:
            symbols = tuple(row["symbol"] for row in csv.DictReader(stream))
    return 0 if export(args.output, args.start, args.end, symbols) else 1


if __name__ == "__main__":
    raise SystemExit(main())
