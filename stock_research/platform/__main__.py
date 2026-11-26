"""Inspect research strategies, screen a local plan, and run synthetic controls."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .catalog import load_catalog
from .compare_plan import DEFAULT_COST_BPS


def _show_catalog(args):
    catalog, digest = load_catalog()
    rows = catalog["strategies"]
    if args.id:
        selected = next((row for row in rows if row["id"] == args.id), None)
        if selected is None:
            raise ValueError(f"Unknown strategy identifier: {args.id}")
        keys = selected["evidence"]["sources"] + selected["code"]["reference_sources"] + selected["trading_212"]["sources"]
        return {"catalog_sha256": digest, "strategy": selected,
                "sources": {key: catalog["sources"][key] for key in dict.fromkeys(keys)}}
    if args.json:
        return {"catalog_sha256": digest, **catalog}
    print(f"Research catalog {catalog['catalog_version']} | reviewed {catalog['reviewed_on']}")
    print(f"{'Priority':9} {'Evidence':9} {'Research state':28} Strategy ID")
    for row in rows:
        priority = str(row["priority"]) if row["priority"] is not None else "-"
        print(f"{priority:9} {row['evidence']['grade']:9} {row['state']:28} {row['id']}")
    return None


def _validate_catalog(_args):
    catalog, digest = load_catalog()
    return {"schema_version": catalog["schema_version"], "catalog_version": catalog["catalog_version"],
            "catalog_sha256": digest, "strategies": len(catalog["strategies"]),
            "sources": len(catalog["sources"]),
            "shortlisted": sum(row["state"] == "protocol_draft" for row in catalog["strategies"])}


def _run_example(_args):
    from .baselines import synthetic_example

    return synthetic_example()


def _screen_plan(args):
    from .plan_screen import load_plan, screen_plan

    catalog, digest = load_catalog()
    return screen_plan(load_plan(args.plan), catalog, digest)


def _compare_plan(args):
    from .compare_plan import compare_plan, print_comparison
    from .plan_screen import load_plan

    catalog, digest = load_catalog()
    report = compare_plan(load_plan(args.plan), catalog, digest,
                          entry_cost_bps=args.entry_cost_bps, exit_cost_bps=args.exit_cost_bps)
    if args.json:
        return report
    print_comparison(report)
    return None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    catalog = commands.add_parser("catalog", help="Inspect draft and archived strategy records.")
    catalog.add_argument("--id", help="Print one strategy with its source records.")
    catalog.add_argument("--json", action="store_true", help="Print the full catalog as JSON.")
    catalog.set_defaults(run=_show_catalog)
    commands.add_parser("validate-catalog", help="Validate the catalog structure and source links.").set_defaults(run=_validate_catalog)
    commands.add_parser("demo-baselines", help="Compare the three baselines on fictitious prices.").set_defaults(run=_run_example)
    screen = commands.add_parser("screen-plan", help="Screen a local GBP plan against strategy structures.")
    screen.add_argument("plan", type=Path, help="Path to a plan JSON file.")
    screen.set_defaults(run=_screen_plan)
    comparison = commands.add_parser("compare-plan", help="Compare 60/40 and three controls on synthetic GBP prices.")
    comparison.add_argument("plan", type=Path, help="Path to a plan JSON file.")
    comparison.add_argument("--entry-cost-bps", default=DEFAULT_COST_BPS, help="Simulated purchase cost in basis points (default 10).")
    comparison.add_argument("--exit-cost-bps", default=DEFAULT_COST_BPS, help="Simulated sale and exit mark cost (default 10).")
    comparison.add_argument("--json", action="store_true", help="Print complete ledgers as JSON.")
    comparison.set_defaults(run=_compare_plan)
    args = parser.parse_args()

    try:
        output = args.run(args)
    except (OSError, ValueError) as error:
        print(f"Research command failed: {error}", file=sys.stderr)
        return 1
    if output is not None:
        print(json.dumps(output, indent=2, ensure_ascii=True, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
