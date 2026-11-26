"""Compare the implemented research draft with three controls on one fictitious path."""

from __future__ import annotations

from decimal import Decimal

from .balanced import simulate_balanced
from .baselines import _basis_points, compare_baselines
from .plan_fixture import build_plan_fixture
from .plan_screen import screen_plan


STRATEGY_ID = "balanced_rebalance"
RULE_VERSION = "0.1.0"
DEFAULT_COST_BPS = "10"
_LEDGER_METRICS = (
    "total_external_capital_gbp", "terminal_net_wealth_gbp", "net_pnl_gbp",
    "twr_pct", "max_drawdown_pct", "trade_count", "terminal_exit_cost_gbp", "average_capital_utilization_pct",
)


def _summary(result):
    return {key: result[key] for key in _LEDGER_METRICS} | {
        "transaction_cost_gbp": result.get("total_trade_cost_gbp", result["total_entry_cost_gbp"]),
    }


def compare_plan(plan, catalog, catalog_sha256, *, entry_cost_bps=DEFAULT_COST_BPS, exit_cost_bps=DEFAULT_COST_BPS):
    """Run a comparable, synthetic 60/40 experiment for a structurally matching GBP plan."""
    entry_cost_bps = _basis_points(entry_cost_bps, "entry_cost_bps")
    exit_cost_bps = _basis_points(exit_cost_bps, "exit_cost_bps")
    eligibility = screen_plan(plan, catalog, catalog_sha256)
    candidate = next((row for row in eligibility["matched"] if row["id"] == STRATEGY_ID), None)
    report = {
        "schema_version": 1,
        "evidence": {"kind": "synthetic", "market_observations": False},
        "recommendation_status": "unavailable",
        "candidate_rule": {"id": STRATEGY_ID, "version": RULE_VERSION},
        "screening": eligibility,
    }
    if candidate is None:
        return report | {"status": "blocked_by_plan", "summary": {}, "results": {}}
    expected_structure = {
        "review_interval_months": 3, "max_target_equity_pct": 60,
        "required_asset_classes": ["gbp_hedged_bond", "global_equity"],
    }
    if candidate["rule_version"] != RULE_VERSION or candidate["plan_screen"] != expected_structure:
        raise ValueError("The catalog rule and the implemented 60/40 model have different specifications.")

    normalized = eligibility["plan"]
    fixture = build_plan_fixture(normalized["horizon_months"], normalized["monthly_contribution_gbp"])
    shared = {"initial_gbp": normalized["initial_gbp"], "contributions": fixture.contributions,
              "entry_cost_bps": entry_cost_bps}
    controls = compare_baselines(
        fixture.equity_bars, dca_sessions=fixture.dca_sessions, dca_initial_installments=fixture.dca_planned_slots,
        terminal_cost_bps=exit_cost_bps, evidence_label=fixture.evidence_label, **shared,
    )
    balanced = simulate_balanced(
        fixture.equity_bars, fixture.bond_bars, quarter_end_sessions=fixture.quarter_end_sessions,
        exit_cost_bps=exit_cost_bps, **shared,
    )
    results = {STRATEGY_ID: balanced, **controls["results"]}
    report["evidence"]["label"] = fixture.evidence_label
    limit = normalized["maximum_drawdown_pct"]
    drawdown = balanced["max_drawdown_pct"]
    return report | {
        "status": "synthetic_comparison_complete", "currency": "GBP",
        "experiment": {
            "first_session": fixture.equity_bars[0].session.isoformat(),
            "last_session": fixture.equity_bars[-1].session.isoformat(),
            "horizon_months": normalized["horizon_months"], "session_count": len(fixture.equity_bars),
            "common_cash_flows": controls["inputs"]["contributions"],
            "initial_gbp": controls["inputs"]["initial_gbp"],
            "entry_cost_bps": controls["assumptions"]["entry_cost_bps"],
            "exit_cost_bps": controls["assumptions"]["terminal_cost_bps"],
            "cash_interest_pct": controls["assumptions"]["cash_interest_pct"],
            "dca_planned_installments": fixture.dca_planned_slots,
            "dca_observed_slots": controls["inputs"]["dca_sessions"],
        },
        "synthetic_drawdown_check": {
            "declared_limit_pct": limit, "observed_candidate_pct": drawdown,
            "limit_exceeded_on_fixture": None if limit is None else Decimal(drawdown) > Decimal(limit),
        },
        "summary": {name: _summary(result) for name, result in results.items()},
        "results": results,
    }


def _format_number(value):
    amount = Decimal(value)
    return format(amount, ".2E") if amount.adjusted() > 9 else format(amount, ".2f")


def print_comparison(report):
    """Display the scenario metrics and their units at a terminal."""
    if report["status"] == "blocked_by_plan":
        print("60/40 is outside this plan's structural constraints. See screen-plan for reasons.")
        return
    experiment = report["experiment"]
    print("Synthetic GBP research comparison | simulated values")
    print(f"{experiment['first_session']} to {experiment['last_session']} | "
          f"{experiment['horizon_months']} months | {len(experiment['common_cash_flows'])} deposits")
    headers = ("Policy", "Funded GBP", "End net GBP", "Net P&L GBP", "TWR %", "Drawdown %", "Trade cost", "Exit est.")
    template = "{:<22} {:>12} {:>12} {:>12} {:>10} {:>11} {:>12} {:>12}"
    print(template.format(*headers))
    for strategy, metrics in report["summary"].items():
        numbers = [_format_number(metrics[key]) for key in (
            "total_external_capital_gbp", "terminal_net_wealth_gbp", "net_pnl_gbp", "twr_pct",
            "max_drawdown_pct", "transaction_cost_gbp", "terminal_exit_cost_gbp",
        )]
        print(template.format(strategy, *numbers))
    risk = report["synthetic_drawdown_check"]
    if risk["declared_limit_pct"] is not None:
        status = "exceeded" if risk["limit_exceeded_on_fixture"] else "within"
        print(f"60/40 drawdown {status} the declared {_format_number(risk['declared_limit_pct'])}% limit on this fixture.")
