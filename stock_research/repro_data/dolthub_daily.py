"""Download the pinned DoltHub daily-bar cohort and audit its session coverage."""

import argparse
import csv
import hashlib
import json
import re
import time
import uuid
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from .sessions import CALENDAR_SOURCES, regular_sessions


SOURCE = "https://www.dolthub.com/repositories/post-no-preference/stocks"
ENDPOINT = "https://www.dolthub.com/api/v2/databases/post-no-preference/stocks/sql"
LEGACY_ENDPOINT = "https://www.dolthub.com/api/v1alpha1/post-no-preference/stocks/master"
PIN = "njs8j85h7atjqje4ldfu4c4lillpka3t"
LICENSE = "https://creativecommons.org/licenses/by-sa/4.0/"
LEGACY = ("NVDA", "GOOGL", "AMD", "TSM", "AMZN", "MSFT", "SBUX", "QQQ")
BENCHMARK = "SPY"
START = date(2022, 1, 3)
END = date(2026, 11, 23)
ANCHOR = tuple(regular_sessions(date(2021, 12, 27), date(2021, 12, 31)))
ANCHOR_COUNT = 32
META_RENAME = date(2022, 6, 9)
META_RENAME_SOURCE = "https://www.nasdaqtrader.com/TraderNews.aspx?id=ECA2022-125"

_AMZN_SPLIT = "https://www.sec.gov/Archives/edgar/data/1018724/000110465922065872/tm2215904d1_8k.htm"
_ALPHABET_SPLIT = "https://www.sec.gov/Archives/edgar/data/1652044/000119312522167375/d294315d8k.htm"
_SPLIT_VERIFICATION = {
    ("AMZN", "2022-05-26"): (False, _AMZN_SPLIT),
    ("AMZN", "2022-06-06"): (True, _AMZN_SPLIT),
    ("GOOG", "2022-06-30"): (False, _ALPHABET_SPLIT),
    ("GOOG", "2022-07-18"): (True, _ALPHABET_SPLIT),
    ("GOOGL", "2022-06-30"): (False, _ALPHABET_SPLIT),
    ("GOOGL", "2022-07-18"): (True, _ALPHABET_SPLIT),
    ("LCID", "2025-09-02"): (True, "https://ir.lucidmotors.com/news-releases/news-release-details/lucid-group-inc-announces-effective-date-reverse-stock-split"),
    ("NVDA", "2024-06-10"): (True, "https://investor.nvidia.com/files/doc_downloads/2024/06/nvidia-2024-stock-split_faq_investors.pdf"),
    ("TQQQ", "2022-01-13"): (True, "https://www.proshares.com/press-releases/proshares-announces-etf-share-splits-122021"),
    ("TQQQ", "2025-11-20"): (True, "https://www.proshares.com/press-releases/proshares-announces-etf-share-splits5"),
    ("TSLA", "2022-08-25"): (True, "https://ir.tesla.com/press-release/tesla-announces-three-one-stock-split"),
}
BAR_FIELDS = (
    "symbol", "date", "open", "high", "low", "close", "volume", "raw_close", "raw_volume", "split_factor", "source_symbol",
)
UNIVERSE_FIELDS = (
    "symbol", "anchor_rank", "anchor_average_dollar_volume", "legacy_watchlist", "benchmark", "first_bar",
    "last_bar", "bar_count", "missing_before_first", "missing_inside", "missing_after_last", "anchor_source_symbol",
)
_SYMBOL = re.compile(r"[A-Z][A-Z0-9./-]{0,12}")


def _sql_list(values):
    return ",".join(f"'{value}'" for value in values)


def _query(sql, cache_dir):
    key = hashlib.sha256(sql.encode()).hexdigest()[:24]
    path = cache_dir / f"{key}.json"
    if path.is_file():
        try:
            cached = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(cached, list):
                return cached
        except (OSError, ValueError):
            pass
    options = {"q": sql, "ref": "master", "limit": 1000, "timeout_ms": 60000}
    headers = {"User-Agent": "PublicDailyResearch/1.0"}
    for attempt in range(3):
        old_api = attempt == 2
        endpoint = LEGACY_ENDPOINT if old_api else ENDPOINT
        request = Request(f"{endpoint}?{urlencode({'q': sql} if old_api else options)}", headers=headers)
        try:
            with urlopen(request, timeout=68) as response:
                payload = json.load(response)
            if old_api:
                status = payload.get("query_execution_status", "")
                message = payload.get("query_execution_message")
                rows = payload.get("rows")
            else:
                result = payload.get("data", {})
                status = result.get("status", "")
                message = result.get("message")
                columns = [column["name"] for column in result.get("columns", [])]
                raw_rows = result.get("rows")
                rows = [dict(zip(columns, row, strict=True)) for row in raw_rows] if isinstance(raw_rows, list) else None
            if str(status).lower() != "success" or not isinstance(rows, list):
                raise ValueError(f"DoltHub rejected query: {message or status}")
            temporary = path.with_name(f"{path.stem}-{uuid.uuid4().hex}.tmp")
            temporary.write_text(json.dumps(rows, separators=(",", ":")), encoding="utf-8")
            temporary.replace(path)
            return rows
        except HTTPError as error:
            if attempt == 2:
                raise
        except (URLError, TimeoutError, ValueError):
            if attempt == 2:
                raise
        time.sleep(1 + 2 * attempt)


def _anchor_sql(days):
    return (
        f"SELECT act_symbol AS symbol, AVG(close * volume) AS adv, COUNT(*) AS n FROM ohlcv AS OF '{PIN}' "
        f"WHERE date IN ({_sql_list(days)}) AND close >= 5 AND volume > 0 GROUP BY act_symbol "
        f"HAVING COUNT(*) = {len(days)} ORDER BY adv DESC, act_symbol LIMIT {ANCHOR_COUNT}"
    )


def _daily_sql(days, symbols):
    return (
        f"SELECT act_symbol AS symbol, date, open, high, low, close, volume FROM ohlcv AS OF '{PIN}' "
        f"WHERE date IN ({_sql_list(days)}) AND act_symbol IN ({_sql_list(symbols)})"
    )


def _split_sql(start, end, symbols):
    return (
        f"SELECT act_symbol AS symbol, ex_date, to_factor, for_factor FROM split AS OF '{PIN}' "
        f"WHERE act_symbol IN ({_sql_list(symbols)}) AND ex_date >= '{start}' AND ex_date <= '{end}'"
    )


def _groups(sessions):
    months = defaultdict(list)
    for day in sessions:
        months[(day.year, day.month)].append(day)
    return months.values()


def _decimal(raw):
    value = Decimal(raw)
    if not value.is_finite() or value <= 0:
        raise ValueError(f"Expected a positive finite price or ratio, got {value}.")
    return value


def _integral_volume(raw):
    value = Decimal(raw)
    if not value.is_finite() or value < 0 or value != value.to_integral_value():
        raise ValueError(f"Expected a non-negative integral volume, got {value}.")
    return int(value)


def _canonical(symbol, day):
    if symbol == "FB":
        return "META" if day < META_RENAME else None
    if symbol == "META" and day < META_RENAME:
        return None
    return symbol


def review_splits(splits):
    """Retain all vendor records and identify effective trading-date events."""
    reviewed = []
    for row in splits:
        day = date.fromisoformat(row["ex_date"])
        symbol = _canonical(row["symbol"], day)
        if symbol is None:
            continue
        try:
            use, evidence = _SPLIT_VERIFICATION[symbol, row["ex_date"]]
        except KeyError as error:
            raise ValueError(f"Unreviewed vendor split record: {symbol} {day}.") from error
        reviewed.append((symbol, day, row["to_factor"], row["for_factor"], use, evidence))
    return sorted(reviewed)


def normalize(bars, splits, sessions, symbols):
    actions = defaultdict(dict)
    for symbol, day, to_factor, for_factor, use, _ in review_splits(splits):
        if not use:
            continue
        if symbol not in symbols or day in actions[symbol]:
            raise ValueError(f"Unexpected or repeated split key: {symbol} {day}")
        actions[symbol][day] = _decimal(to_factor) / _decimal(for_factor)
    rows, seen = [], set()
    for row in bars:
        day = date.fromisoformat(row["date"])
        symbol = _canonical(row["symbol"], day)
        if symbol is None:
            continue
        key = (symbol, day)
        if symbol not in symbols or day not in sessions or key in seen:
            raise ValueError(f"Unexpected or repeated daily-bar key: {symbol} {day}")
        seen.add(key)
        raw_prices = [_decimal(row[k]) for k in ("open", "high", "low", "close")]
        open_, high, low, close = raw_prices
        if not low <= min(open_, close) <= max(open_, close) <= high:
            raise ValueError(f"OHLC bounds failed: {symbol} {day}")
        volume = _integral_volume(row["volume"])
        factor = Decimal(1)
        for ex_date, ratio in actions[symbol].items():
            if day < ex_date:
                factor *= ratio
        rows.append((symbol, day, *(format(price / factor, "f") for price in raw_prices),
                     int((volume * factor).quantize(Decimal(1), rounding=ROUND_HALF_UP)),
                     format(close, "f"), volume, format(factor, "f"), row["symbol"]))
    return sorted(rows)


def audit_moves(rows, sessions, reviewed_splits):
    session_indexes = {day: index for index, day in enumerate(sessions)}
    applied_splits = {(symbol, day) for symbol, day, _, _, use, _ in reviewed_splits if use}
    reviewed_dates = {(symbol, day) for symbol, day, *_ in reviewed_splits}
    material = []
    previous = {}
    for symbol, day, _, _, _, close, _, raw_close, *_ in rows:
        close, raw_close = Decimal(close), Decimal(raw_close)
        if symbol in previous:
            prev_day, prev_close, prev_raw = previous[symbol]
            if session_indexes[day] - session_indexes[prev_day] == 1:
                adjusted_return = (close / prev_close - 1) * 100
                raw_return = (raw_close / prev_raw - 1) * 100
                if (symbol, day) in reviewed_dates or abs(adjusted_return) >= 35:
                    material.append((symbol, prev_day, day, f"{raw_return:.6f}", f"{adjusted_return:.6f}",
                                     int((symbol, day) in applied_splits), int((symbol, day) in reviewed_dates)))
        previous[symbol] = day, close, raw_close
    return material


def _csv(path, fields, rows):
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(fields)
        writer.writerows(rows)


def _sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def export(output, start=START, end=END, workers=5):
    if start <= ANCHOR[-1]:
        raise ValueError("The evaluation input must start after the frozen cohort selection dates.")
    if end > END:
        raise ValueError(f"The pinned data export ends on {END}.")
    sessions = regular_sessions(start, end)
    output.mkdir(parents=True, exist_ok=True)
    cache_dir = output / "query-cache"
    cache_dir.mkdir(exist_ok=True)
    cohort_sql = _anchor_sql(ANCHOR)
    cohort = _query(cohort_sql, cache_dir)
    if len(cohort) != ANCHOR_COUNT or len({row["symbol"] for row in cohort}) != ANCHOR_COUNT:
        raise ValueError("Incomplete or repeated historical cohort data.")
    if any(not _SYMBOL.fullmatch(row["symbol"]) or int(row["n"]) != len(ANCHOR) for row in cohort):
        raise ValueError("Unexpected symbols or anchor counts.")
    ranks = {("META" if row["symbol"] == "FB" else row["symbol"]): (rank, row["adv"], row["symbol"])
             for rank, row in enumerate(cohort, 1)}
    symbols = sorted(set(ranks) | set(LEGACY) | {BENCHMARK})
    source_symbols = sorted(set(symbols) | ({"FB"} if "META" in symbols else set()))
    split_sql = _split_sql(start, end, source_symbols)
    raw_bars = []
    queries = [_daily_sql(days, source_symbols) for days in _groups(sessions)]
    errors = []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        split_task = pool.submit(_query, split_sql, cache_dir)
        tasks = {pool.submit(_query, sql, cache_dir): month for month, sql in enumerate(queries, 1)}
        for completed, task in enumerate(as_completed(tasks), 1):
            try:
                raw_bars.extend(task.result())
            except (OSError, ValueError) as error:
                errors.append(f"partition {tasks[task]}: {error}")
            if completed % 10 == 0 or completed == len(tasks):
                print(f"DoltHub monthly partitions retrieved: {completed}/{len(tasks)}", flush=True)
        splits = split_task.result()
    if errors:
        raise ValueError("Incomplete source retrieval. Successfully cached months can be reused. " + "; ".join(errors))
    rows = normalize(raw_bars, splits, sessions, symbols)
    reviewed_splits = review_splits(splits)
    coverage = {symbol: set() for symbol in symbols}
    for symbol, day, *_ in rows:
        coverage[symbol].add(day)
    missing_targets = defaultdict(list)
    for symbol, observed in coverage.items():
        for day in set(sessions) - observed:
            source_symbol = "FB" if symbol == "META" and day < META_RENAME else symbol
            missing_targets[day].append(source_symbol)
    if missing_targets:
        supplemental_queries = [_daily_sql([day], sorted(names)) for day, names in sorted(missing_targets.items())]
        print(f"Requerying {sum(map(len, missing_targets.values()))} absent keys across {len(supplemental_queries)} dates.", flush=True)
        with ThreadPoolExecutor(max_workers=workers) as pool:
            supplemental = [row for partition in pool.map(lambda sql: _query(sql, cache_dir), supplemental_queries)
                            for row in partition]
        if supplemental:
            rows = normalize(raw_bars + supplemental, splits, sessions, symbols)
            for symbol, day, *_ in rows:
                coverage[symbol].add(day)
    moves = audit_moves(rows, sessions, reviewed_splits)
    absent_rows = []
    universe_rows = []
    for symbol, observed in coverage.items():
        first, last = (min(observed), max(observed)) if observed else (None, None)
        counts = {"before_first": 0, "inside": 0, "after_last": 0, "no_history": 0}
        for day in set(sessions) - observed:
            if first is None:
                gap = "no_history"
            elif day < first:
                gap = "before_first"
            elif day > last:
                gap = "after_last"
            else:
                gap = "inside"
            counts[gap] += 1
            absent_rows.append((symbol, day, gap))
        rank, adv, anchor_symbol = ranks.get(symbol, (None, None, None))
        universe_rows.append((symbol, rank, adv, int(symbol in LEGACY), int(symbol == BENCHMARK),
                              first, last, len(observed), counts["before_first"] + counts["no_history"],
                              counts["inside"], counts["after_last"], anchor_symbol))
    _csv(output / "daily.csv", BAR_FIELDS, rows)
    _csv(output / "sessions.csv", ("date", "open_et", "close_et"), ((day, *hours) for day, hours in sessions.items()))
    _csv(output / "universe.csv", UNIVERSE_FIELDS, universe_rows)
    _csv(output / "missing_daily.csv", ("symbol", "date", "gap_category"), sorted(absent_rows))
    _csv(output / "splits.csv", ("symbol", "ex_date", "to_factor", "for_factor", "used_for_adjustment", "verification_url"),
         ((symbol, day, to_factor, for_factor, int(use), evidence)
          for symbol, day, to_factor, for_factor, use, evidence in reviewed_splits))
    _csv(output / "price_move_audit.csv", ("symbol", "previous_date", "date", "raw_return_pct", "adjusted_return_pct",
                                         "split_applied", "vendor_split_record"), moves)
    metadata = {
        "source": SOURCE, "endpoint": ENDPOINT, "compatibility_endpoint": LEGACY_ENDPOINT, "commit": PIN, "license": LICENSE,
        "license_name": "CC BY-SA 4.0", "exported_at_utc": datetime.now(timezone.utc).isoformat(),
        "start": start.isoformat(), "end": end.isoformat(), "sessions": len(sessions),
        "symbol_count": len(symbols), "bar_count": len(rows), "missing_bar_count": len(absent_rows),
        "cohort_anchor_dates": [day.isoformat() for day in ANCHOR], "historical_cohort_size": ANCHOR_COUNT,
        "legacy_watchlist": list(LEGACY), "benchmark": BENCHMARK,
        "benchmark_missing_sessions": [day.isoformat() for day in sorted(set(sessions) - coverage[BENCHMARK])],
        "confirmed_missing_key_requery_count": len(missing_targets),
        "cohort_definition": "Top 32 provider symbols by mean raw close × raw volume across five specific pre-window days, with raw close >= USD 5 and positive volume each day. Add explicitly flagged legacy symbols and SPY. The sample is fixed in time, contains mixed security types, and excludes later entrants.",
        "available_date_semantics": "First/last observed bars are not IPO or delisting dates. Gaps are retained and not imputed. USD values use source units. Identifier and corporate action coverage is vendor-dependent.",
        "transform": "Historical OHLC divided by the cumulative subsequent split ratio through the fixed export end, using source records verified against trading-effective dates. Rejected vendor dates remain in splits.csv. Adjusted volume multiplied by that ratio and rounded to nearest integer. raw_close and raw_volume preserve exact as-traded price and turnover inputs for eligibility. No dividend or delisting proceeds imputed.",
        "price_move_audit": "All reviewed split dates and all adjusted close-to-close moves of 35% or more between consecutive sessions; not used for data deletion.",
        "calendar_sources": CALENDAR_SOURCES, "cohort_sql": cohort_sql, "split_sql": split_sql,
        "identity_links": [{"source_before": "FB", "source_after": "META", "effective_date": META_RENAME.isoformat(),
                            "source": META_RENAME_SOURCE, "scope": "Meta Platforms Class A only"}],
        "daily_query_count": len(queries), "first_month_example_sql": queries[0],
        "checksums_sha256": {name: _sha256(output / name) for name in
                             ("daily.csv", "sessions.csv", "universe.csv", "missing_daily.csv", "splits.csv", "price_move_audit.csv")},
    }
    (output / "daily.provenance.json").write_text(json.dumps(metadata, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"{len(rows):,} bars across {len(symbols)} symbols and {len(sessions)} sessions. Missing rows retained: {len(absent_rows):,}.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("stock_research/.runtime/research_data"))
    parser.add_argument("--start", type=date.fromisoformat, default=START)
    parser.add_argument("--end", type=date.fromisoformat, default=END)
    parser.add_argument("--workers", type=int, default=5, choices=range(1, 9))
    args = parser.parse_args()
    export(args.output, args.start, args.end, args.workers)


if __name__ == "__main__":
    main()
