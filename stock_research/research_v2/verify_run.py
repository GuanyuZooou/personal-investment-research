"""Reconcile exported walk-forward records independently of the simulator."""

import argparse
import csv
import json
from collections import defaultdict
from math import isclose
from pathlib import Path


def _read(output, name):
    with (output / f"{name}.csv").open(encoding="utf-8", newline="") as source:
        return list(csv.DictReader(source))


def _check(condition, message):
    if not condition:
        raise ValueError(message)


def _equal(left, right, message):
    _check(isclose(left, right, rel_tol=1e-8, abs_tol=1e-8), message)


def verify(output):
    manifest = json.loads((output / "run_manifest.json").read_text(encoding="utf-8"))
    tables = {name: _read(output, name) for name in manifest["rows"]}
    for name, count in manifest["rows"].items():
        _check(len(tables[name]) == count, f"Manifest row count differs for {name}.")

    config = manifest["protocol"]["config"]
    cash = config["initial_cash"]
    folds = sorted(tables["folds"], key=lambda row: row["test_start"])
    _check(all(left["test_end"] < right["test_start"] for left, right in zip(folds, folds[1:])),
           "Test fold dates overlap.")
    _check(all(row["train_end"] < row["test_start"] for row in folds), "Training reaches a test fold.")
    for row in tables["universe"]:
        if row["lookback_last_session"]:
            _check(row["lookback_last_session"] < row["as_of_exclusive"],
                   f"Screen {row['symbol']} contains information from its cutoff or later.")

    equity, trades = defaultdict(list), defaultdict(list)
    for row in tables["equity"]:
        equity[row["fold_id"], row["policy"]].append(row)
    for row in tables["trades"]:
        trades[row["fold_id"], row["policy"]].append(row)
    check_count = 0
    for row in tables["oos"]:
        if not row["net_return_pct"]:
            continue
        key = row["fold_id"], row["policy"]
        ledger = sorted(equity[key], key=lambda point: point["date"])
        transactions = trades[key]
        n = len(ledger)
        _check(n == int(row["test_sessions"]) and n > 0, f"Incomplete equity timeline for {key}.")
        peak = cash
        maximum_drawdown = 0.0
        for point in ledger:
            end_value = float(point["equity"])
            peak = max(peak, end_value)
            maximum_drawdown = max(maximum_drawdown, (peak - end_value) / peak)
            _check(float(point["cash"]) >= -1e-8, f"Negative simulated cash for {key}.")
        end_cash = float(ledger[-1]["cash"])
        _equal(float(ledger[-1]["equity"]), end_cash, f"Terminal net equity differs from cash for {key}.")
        _equal(float(row["initial_equity"]), cash, f"Initial cash differs for {key}.")
        _equal(float(row["net_pnl"]), end_cash - cash, f"Terminal P&L differs for {key}.")
        _equal(float(row["net_return_pct"]), 100 * (end_cash / cash - 1), f"Return denominator differs for {key}.")
        _equal(float(row["max_drawdown_pct"]), 100 * maximum_drawdown, f"Drawdown differs for {key}.")
        _equal(float(row["average_capital_utilization_pct"]),
               100 * sum(float(point["capital_deployed"]) for point in ledger) / n / cash,
               f"Utilization differs for {key}.")
        pnl = sum(float(trade["exit_proceeds"]) - float(trade["entry_outlay"]) for trade in transactions)
        _equal(pnl, end_cash - cash, f"Closed trades do not reconcile for {key}.")
        _check(len(transactions) == int(row["trades_closed"]), f"Closed trade count differs for {key}.")
        _equal(float(row["trades_per_252_sessions"]), len(transactions) / n * 252, f"Trade frequency differs for {key}.")
        for name, equity_key in (("budget", "budget_matched"), ("full", "full_investment"),
                                 ("train_exposure", "train_exposure_matched")):
            value = row.get(f"{name}_benchmark_return_pct")
            if value:
                expected = 100 * (float(ledger[-1][f"benchmark_{equity_key}"]) / cash - 1)
                _equal(float(value), expected, f"{name} benchmark denominator differs for {key}.")
        check_count += 1
    for row in tables["diagnostics"]:
        if row["net_return_pct"]:
            _equal(float(row["initial_equity"]), cash, "Symbol-only run has a different cash denominator.")
            _equal(float(row["net_return_pct"]), 100 * float(row["net_pnl"]) / cash,
                   "Symbol-only return does not reconcile.")
    return {"evaluable_portfolio_rows_reconciled": check_count,
            "diagnostic_rows_checked": len(tables["diagnostics"]), "manifest_tables_checked": len(tables),
            "walk_forward_fold_rows_checked": len(folds)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_directory", type=Path)
    try:
        print(json.dumps(verify(parser.parse_args().run_directory), indent=2))
    except (OSError, ValueError, KeyError) as error:
        parser.error(str(error))
