import unittest
from decimal import Decimal
from pathlib import Path

from stock_research.platform.catalog import load_catalog
from stock_research.platform.compare_plan import compare_plan
from stock_research.platform.plan_screen import load_plan


EXAMPLES = Path(__file__).resolve().parents[1] / "docs" / "platform" / "examples"


class ComparePlanTests(unittest.TestCase):
    def setUp(self):
        self.catalog, self.digest = load_catalog()
        self.plan = load_plan(EXAMPLES / "quarterly-balanced.json") | {
            "horizon_months": 4, "monthly_contribution_gbp": "25",
        }

    def evaluate(self, plan=None, **costs):
        return compare_plan(self.plan if plan is None else plan, self.catalog, self.digest, **costs)

    def test_four_accounts_use_identical_capital_flows_and_sessions(self):
        report = self.evaluate()
        self.assertEqual(report["evidence"]["kind"], "synthetic")
        self.assertFalse(report["evidence"]["market_observations"])
        self.assertEqual(report["recommendation_status"], "unavailable")
        expected_flows = {row["session"]: row["amount_gbp"] for row in report["experiment"]["common_cash_flows"]}
        self.assertEqual(len(expected_flows), 4)
        self.assertEqual(set(report["results"]), {"balanced_rebalance", "cash", "buy_and_hold", "staged_dca"})
        session_lists = []
        for key, account in report["results"].items():
            trace = account["daily_trace"]
            session_lists.append([row["session"] for row in trace])
            self.assertEqual({row["session"]: row["external_cash_flow_gbp"] for row in trace
                              if Decimal(row["external_cash_flow_gbp"])}, expected_flows)
            summary = report["summary"][key]
            self.assertEqual(Decimal(summary["total_external_capital_gbp"]), 400)
            self.assertEqual(summary["terminal_net_wealth_gbp"], trace[-1]["net_liquidation_equity_gbp"])
            self.assertEqual(summary["terminal_exit_cost_gbp"], trace[-1]["estimated_exit_cost_gbp"])
        self.assertEqual(session_lists, [session_lists[0]] * 4)

    def test_horizon_truncates_same_path_and_does_not_reschedule_dca(self):
        longer = self.evaluate()
        shorter = self.evaluate(self.plan | {"horizon_months": 3})
        self.assertLess(shorter["experiment"]["session_count"], longer["experiment"]["session_count"])
        for key, account in shorter["results"].items():
            trace = account["daily_trace"]
            self.assertEqual(trace, longer["results"][key]["daily_trace"][:len(trace)])
        self.assertEqual(Decimal(shorter["summary"]["cash"]["terminal_net_wealth_gbp"]), 375)
        self.assertEqual(shorter["experiment"]["dca_planned_installments"], 6)
        self.assertEqual(Decimal(shorter["results"]["staged_dca"]["terminal_cash_gbp"]), 150)

    def test_budget_inputs_change_decisions_without_changing_the_calendar(self):
        report = self.evaluate()
        for changed, expected_capital in (({"initial_gbp": "600"}, 700), ({"monthly_contribution_gbp": "75"}, 600)):
            with self.subTest(changed=changed):
                result = self.evaluate(self.plan | changed)
                self.assertEqual(result["experiment"]["session_count"], report["experiment"]["session_count"])
                self.assertEqual({Decimal(row["total_external_capital_gbp"])
                                  for row in result["summary"].values()}, {expected_capital})
                self.assertNotEqual(result["results"]["balanced_rebalance"]["trades"],
                                    report["results"]["balanced_rebalance"]["trades"])

    def test_rebalance_summary_includes_realized_sales_fees(self):
        report = self.evaluate(self.plan | {"horizon_months": 60, "monthly_contribution_gbp": "0"},
                               entry_cost_bps="14", exit_cost_bps="23")
        result = report["results"]["balanced_rebalance"]
        self.assertGreater(Decimal(result["total_exit_trade_cost_gbp"]), 0)
        self.assertEqual(report["summary"]["balanced_rebalance"]["transaction_cost_gbp"], result["total_trade_cost_gbp"])
        amounts = report["synthetic_drawdown_check"]
        self.assertEqual(amounts["limit_exceeded_on_fixture"],
                         Decimal(amounts["observed_candidate_pct"]) > Decimal(amounts["declared_limit_pct"]))

    def test_zero_opening_balance_and_one_month_are_comparable(self):
        report = self.evaluate(self.plan | {"initial_gbp": "0", "horizon_months": 1})
        self.assertEqual({Decimal(row["total_external_capital_gbp"])
                          for row in report["summary"].values()}, {25})
        self.assertEqual(report["results"]["buy_and_hold"], report["results"]["staged_dca"])

    def test_incompatible_plan_stays_blocked_with_original_screen_results(self):
        report = self.evaluate(load_plan(EXAMPLES / "annual-narrow.json"))
        self.assertEqual(report["status"], "blocked_by_plan")
        self.assertEqual(report["results"], {})
        self.assertIn("balanced_rebalance", [row["id"] for row in report["screening"]["excluded"]])
