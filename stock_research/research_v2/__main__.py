"""Run offline walk-forward validation and save the full result tables."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .artifacts import export
from .input import load_calendar, load_prices, load_primary_candidates
from .validation import ValidationConfig, run_validation


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bars", required=True, type=Path, help="Normalized daily or intraday OHLCV CSV.")
    parser.add_argument("--calendar", required=True, type=Path, help="Authoritative session calendar CSV.")
    parser.add_argument("--universe", type=Path, help="Optional historical ranking with an anchor_rank column.")
    parser.add_argument("--provenance", type=Path, help="Optional source manifest to hash into this run.")
    parser.add_argument("--interval", type=int, choices=(5, 15), help="Specify for intraday CSV only.")
    parser.add_argument("--market-symbol", default="SPY", help="Market proxy for descriptive regime labels.")
    parser.add_argument("--synthetic", action="store_true", help="Label the run as fictitious input.")
    parser.add_argument("--out", required=True, type=Path, help="New directory or empty directory for outputs.")
    parser.add_argument("--no-charts", action="store_true", help="Write validation tables with standard-library Python.")
    args = parser.parse_args()

    try:
        if args.out.exists() and (not args.out.is_dir() or any(args.out.iterdir())):
            raise FileExistsError("Output directory must be empty so earlier outcomes are retained.")
        if args.provenance and not args.provenance.is_file():
            raise FileNotFoundError("The requested provenance manifest was not found.")
        prices = load_prices(args.bars, interval_minutes=args.interval)
        calendar = load_calendar(args.calendar)
        candidates = load_primary_candidates(args.universe) if args.universe else None
        expected = calendar.expected_bar_times(args.interval) if args.interval else None
        if not args.synthetic and candidates is None:
            print("No historical cohort supplied. File membership alone does not establish point-in-time coverage.",
                  file=sys.stderr)
        result = run_validation(
            prices.bars_by_symbol, calendar.sessions, primary_candidates=candidates,
            raw_turnover=prices.raw_turnover, expected_bar_times=expected,
            config=ValidationConfig(market_symbol=args.market_symbol.upper()),
        )
        inputs = {key: value for key, value in {
            "bars": args.bars, "calendar": args.calendar, "universe": args.universe,
            "provenance": args.provenance,
        }.items() if value is not None}
        manifest = export(result, args.out, inputs, charts=not args.no_charts, context={
            "synthetic": args.synthetic, "bar_interval": f"{args.interval}min" if args.interval else "daily",
            "first_observation": prices.first_session.isoformat(), "last_observation": prices.last_session.isoformat(),
            "symbols_in_file": len(prices.bars_by_symbol), "market_symbol": args.market_symbol.upper(),
            "turnover_basis": prices.turnover_basis,
        })
    except (OSError, ValueError) as error:
        print(f"Research run failed: {error}", file=sys.stderr)
        return 1
    print(f"Saved {manifest['rows']['oos']} portfolio rows and {manifest['rows']['diagnostics']} diagnostic rows.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
