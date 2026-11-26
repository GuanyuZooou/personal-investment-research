"""Compare execution resolution on the same small, fully observed intraday sample."""

from __future__ import annotations

import argparse
import json
from collections import defaultdict
from pathlib import Path

from .artifacts import sha256_file, write_csv
from .input import load_calendar, load_prices
from .simulator import Costs, PriceBar, simulate


def _aggregate(bars: tuple[PriceBar, ...], *, daily: bool) -> PriceBar:
    return PriceBar(
        session=bars[0].session, open=bars[0].open, high=max(bar.high for bar in bars),
        low=min(bar.low for bar in bars), close=bars[-1].close, volume=sum(bar.volume for bar in bars),
        timestamp=None if daily else bars[0].timestamp,
    )


def compare(prices, calendar, params, *, initial_cash=300, trade_budget=30) -> tuple[list, list, list]:
    days = tuple(day for day in calendar.sessions if prices.first_session <= day <= prices.last_session)
    if len(days) < 3:
        raise ValueError("The paired diagnostic needs at least three scheduled sessions, including warm-up.")
    clock = calendar.expected_bar_times(prices.interval_minutes)
    eligible = {}
    coverage = []
    for symbol, bars in prices.bars_by_symbol.items():
        groups = defaultdict(list)
        for bar in bars:
            groups[bar.session].append(bar)
        missing = sum(len(set(clock[day]) - {bar.timestamp for bar in groups[day]}) for day in days)
        extra = sum(len({bar.timestamp for bar in groups[day]} - set(clock[day])) for day in days)
        outside = sum(len(sequence) for day, sequence in groups.items() if day not in days)
        if not (missing or extra or outside):
            eligible[symbol] = groups
        coverage.append({"symbol": symbol, "missing_slots": missing, "extra_slots": extra,
                         "out_of_window_bars": outside, "paired": symbol in eligible})
    if not eligible:
        return [], coverage, []

    daily_tape = {symbol: tuple(_aggregate(tuple(groups[day]), daily=True) for day in days)
                  for symbol, groups in eligible.items()}
    observed = {symbol: tuple(bar for day in days for bar in groups[day]) for symbol, groups in eligible.items()}
    tapes = [("daily_aggregated", daily_tape, None, 0), (f"{prices.interval_minutes}min", observed, clock, 0)]
    if prices.interval_minutes == 5:
        fifteen = {
            symbol: tuple(_aggregate(tuple(groups[day][j:j + 3]), daily=False)
                          for day in days for j in range(0, len(groups[day]), 3))
            for symbol, groups in eligible.items()
        }
        tapes.append(("15min", fifteen, calendar.expected_bar_times(15), 0))
    tapes.append((f"{prices.interval_minutes}min_one_bar_delay", observed, clock, 1))
    results, trades = [], []
    for name, tape, expected, delay in tapes:
        run = simulate(tape, params, sessions=days[1:], previous_session=days[0],
                       initial_cash=initial_cash, trade_budget=trade_budget,
                       costs=Costs(), expected_bar_times=expected, entry_delay_bars=delay)
        bench = run["benchmarks"]
        row = {key: value for key, value in run.items() if key not in {"benchmarks", "equity", "trades"}}
        results.append({"resolution": name, "symbols": sorted(eligible), "warm_up_session": days[0].isoformat(),
                        "budget_benchmark_return_pct": bench["budget_matched"]["net_return_pct"],
                        "full_benchmark_return_pct": bench["full_investment"]["net_return_pct"], **row})
        trades.extend({"resolution": name, **trade} for trade in run.get("trades", []))
    return results, coverage, trades


def main() -> int:
    from .validation import PRIMARY

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bars", required=True, type=Path)
    parser.add_argument("--interval", type=int, required=True, choices=(5, 15))
    parser.add_argument("--calendar", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--synthetic", action="store_true")
    args = parser.parse_args()
    if args.out.exists() and (not args.out.is_dir() or any(args.out.iterdir())):
        parser.error("Use an empty output directory for an independent check.")
    try:
        prices = load_prices(args.bars, interval_minutes=args.interval)
        calendar = load_calendar(args.calendar)
        results, coverage, trades = compare(prices, calendar, PRIMARY)
        args.out.mkdir(parents=True, exist_ok=True)
        write_csv(args.out / "resolution_comparison.csv", results, empty_fields=("resolution",))
        write_csv(args.out / "paired_coverage.csv", coverage, empty_fields=("symbol",))
        write_csv(args.out / "paired_trades.csv", trades, empty_fields=("resolution",))
        metadata = {"synthetic": args.synthetic, "interval_minutes": args.interval,
                    "first_observation": prices.first_session.isoformat(), "last_observation": prices.last_session.isoformat(),
                    "bars_sha256": sha256_file(args.bars), "calendar_sha256": sha256_file(args.calendar),
                    "purpose": "Paired bar-resolution execution diagnostic. Completeness is checked ex post. This is not walk-forward evidence."}
        (args.out / "resolution_manifest.json").write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
    except (ValueError, OSError) as error:
        parser.error(str(error))
    print(f"Saved {len(results)} resolution variants with {sum(row['paired'] for row in coverage)} fully observed symbols.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
