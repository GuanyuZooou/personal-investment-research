import json
import unittest
from datetime import date, datetime, timedelta
from decimal import Decimal

from stock_research.platform.baselines import CashFlow, GBPBar, compare_baselines, synthetic_example


FIRST = date(2024, 1, 2)
SECOND = FIRST + timedelta(days=1)
THIRD = SECOND + timedelta(days=1)


class BaselineTests(unittest.TestCase):
    def test_builtin_fixture_has_known_cash_and_risky_end_values(self):
        example = synthetic_example()
        self.assertEqual(example, json.loads(json.dumps(example)))
        self.assertEqual(example["evidence"]["kind"], "synthetic")
        self.assertIs(example["evidence"]["market_observations"], False)
        cash, hold, staged = (example["results"][name] for name in ("cash", "buy_and_hold", "staged_dca"))
        self.assertEqual([cash["terminal_net_wealth_gbp"], hold["terminal_net_wealth_gbp"],
                          staged["terminal_net_wealth_gbp"]], ["360", "285.12", "304.92"])
        self.assertEqual([cash["trade_count"], hold["trade_count"], staged["trade_count"]], [0, 2, 3])
        self.assertEqual(cash["twr_pct"], "0")
        self.assertEqual(cash["max_drawdown_pct"], "0")
        self.assertEqual(cash["average_capital_utilization_pct"], "0")
        self.assertEqual(hold["average_capital_utilization_pct"], "100")
        self.assertGreater(Decimal(staged["average_capital_utilization_pct"]), 0)
        self.assertLess(Decimal(staged["average_capital_utilization_pct"]), 100)
        self.assertEqual(staged["net_pnl_gbp"], "-55.08")
        self.assertEqual(staged["terminal_exit_cost_gbp"], "3.08")
        self.assertEqual(staged["trades"][-1]["cash_debit_gbp"], "160")
        self.assertEqual(staged["trades"][-1]["external_cash_used_gbp"], "60")
        for account in (cash, hold, staged):
            self.assertEqual(account["total_external_capital_gbp"], "360")
            self.assertEqual([row["external_cash_flow_gbp"] for row in account["daily_trace"]],
                             ["0", "0", "60", "0"])

    def test_twr_prices_external_deposits_after_the_overnight_move(self):
        bars = [GBPBar(FIRST, 10, 10), GBPBar(SECOND, 20, 10)]
        out = compare_baselines(bars, initial_gbp=100, dca_sessions=(FIRST, SECOND),
                                contributions=(CashFlow(SECOND, 100),))
        hold = out["results"]["buy_and_hold"]
        self.assertEqual(hold["terminal_net_wealth_gbp"], "150")
        self.assertEqual(hold["twr_pct"], "0")
        self.assertEqual(hold["net_pnl_gbp"], "-50")
        self.assertEqual(hold["daily_trace"][1]["opening_net_equity_pre_flow_gbp"], "200")
        self.assertEqual(hold["trades"][1]["shares"], "5")
        self.assertEqual(hold["max_drawdown_pct"], "0")

    def test_first_open_contribution_can_fund_zero_starting_cash(self):
        bars = [GBPBar(FIRST, 10, 20), GBPBar(SECOND, 20, 10)]
        contributions = (CashFlow(FIRST, 100), CashFlow(SECOND, 100))
        out = compare_baselines(bars, initial_gbp=0, dca_sessions=(), contributions=contributions)
        cash, hold, staged = (out["results"][name] for name in ("cash", "buy_and_hold", "staged_dca"))
        self.assertEqual(hold, staged)
        self.assertEqual(cash["terminal_net_wealth_gbp"], "200")
        self.assertEqual(cash["twr_pct"], "0")
        self.assertEqual(hold["terminal_net_wealth_gbp"], "150")
        self.assertEqual(hold["net_pnl_gbp"], "-50")
        self.assertEqual(hold["twr_pct"], "0")
        self.assertEqual(hold["max_drawdown_pct"], "50")
        self.assertEqual(hold["daily_trace"][0]["opening_net_equity_pre_flow_gbp"], "0")
        self.assertEqual([row["twr_index"] for row in hold["daily_trace"]], ["2", "1"])

    def test_partial_dca_schedule_keeps_unspent_installments_in_cash(self):
        bars = [GBPBar(day, 1, 1) for day in (FIRST, SECOND, THIRD)]
        data = compare_baselines(
            bars, initial_gbp=300, dca_sessions=(FIRST, SECOND), dca_initial_installments=6,
            contributions=(CashFlow(SECOND, 12),),
        )
        dca = data["results"]["staged_dca"]
        self.assertEqual(data["inputs"]["dca_initial_installments"], 6)
        self.assertEqual(dca["terminal_net_wealth_gbp"], "312")
        self.assertEqual(dca["terminal_cash_gbp"], "200")
        self.assertEqual([trade["initial_cash_used_gbp"] for trade in dca["trades"]], ["50", "50"])
        self.assertEqual([trade["cash_debit_gbp"] for trade in dca["trades"]], ["50", "62"])

    def test_dca_can_hold_starting_cash_until_its_first_installment(self):
        bars = [GBPBar(day, 1, 1) for day in (FIRST, SECOND)]
        data = compare_baselines(bars, initial_gbp=300, dca_sessions=(), dca_initial_installments=6)
        dca = data["results"]["staged_dca"]
        self.assertEqual(dca["terminal_cash_gbp"], "300")
        self.assertEqual(dca["trade_count"], 0)

    def test_entry_cost_and_terminal_mark_have_independent_effects(self):
        bars = [GBPBar(FIRST, 10, 10), GBPBar(SECOND, 10, 10)]
        out = compare_baselines(bars, initial_gbp=101, dca_sessions=(FIRST, SECOND),
                                entry_cost_bps=100, terminal_cost_bps=200)
        hold = out["results"]["buy_and_hold"]
        self.assertEqual(hold["turnover_notional_gbp"], "100")
        self.assertEqual(hold["total_entry_cost_gbp"], "1")
        self.assertEqual(hold["terminal_exit_cost_gbp"], "2")
        self.assertEqual(hold["terminal_net_wealth_gbp"], "98")
        self.assertEqual(hold["net_pnl_gbp"], "-3")
        self.assertAlmostEqual(float(hold["twr_pct"]), -300 / 101)
        self.assertAlmostEqual(float(hold["max_drawdown_pct"]), 300 / 101)
        self.assertEqual(hold["trade_count"], 1)

    def test_later_prices_do_not_change_earlier_buys_or_equity(self):
        bars = [GBPBar(FIRST, 10, 10), GBPBar(SECOND, 8, 8), GBPBar(THIRD, 12, 12)]
        revised = [*bars[:-1], GBPBar(THIRD, 1, 1)]
        options = {"initial_gbp": 300, "dca_sessions": (FIRST, SECOND), "terminal_cost_bps": 50}
        initial = compare_baselines(bars, **options)
        updated = compare_baselines(revised, **options)
        for name in initial["results"]:
            old = initial["results"][name]
            new = updated["results"][name]
            self.assertEqual(old["trades"], new["trades"])
            self.assertEqual(old["daily_trace"][:2], new["daily_trace"][:2])

    def test_repeating_allocation_exhausts_only_initial_cash(self):
        bars = [GBPBar(day, 1, 1) for day in (FIRST, SECOND, THIRD)]
        data = compare_baselines(bars, initial_gbp=100, dca_sessions=(FIRST, SECOND, THIRD),
                                 contributions=(CashFlow(FIRST, 1), CashFlow(THIRD, 3)))
        dca = data["results"]["staged_dca"]
        self.assertEqual(dca["terminal_net_wealth_gbp"], "104")
        self.assertEqual(dca["terminal_cash_gbp"], "0")
        self.assertTrue(all(Decimal(point["cash_gbp"]) >= 0 for point in dca["daily_trace"]))
        self.assertEqual(dca["trade_count"], 3)
        self.assertEqual(dca["trades"][0]["external_cash_used_gbp"], "1")

    def test_invalid_input_is_rejected(self):
        for value in (0, "-1", "Infinity", "NaN", True):
            with self.subTest(value=value), self.assertRaises(ValueError):
                GBPBar(FIRST, value, 10)
        with self.assertRaises(ValueError):
            GBPBar(datetime(2024, 1, 2), 10, 10)
        with self.assertRaises(ValueError):
            CashFlow(FIRST, -10)
        bars = [GBPBar(FIRST, 10, 10), GBPBar(SECOND, 10, 10)]
        cases = (
            {"dca_sessions": (FIRST, FIRST)},
            {"dca_sessions": (FIRST, THIRD)},
            {"contributions": (CashFlow(THIRD, 10),)},
            {"contributions": (CashFlow(FIRST, 10), CashFlow(FIRST, 10))},
            {"entry_cost_bps": 10_000},
            {"terminal_cost_bps": -1},
            {"initial_gbp": 0},
            {"initial_gbp": 0, "contributions": (CashFlow(SECOND, 10),)},
            {"initial_gbp": -1},
            {"dca_sessions": ()},
            {"dca_initial_installments": 1},
            {"dca_initial_installments": True},
            {"evidence_label": " "},
        )
        for invalid in cases:
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                compare_baselines(bars, **({"initial_gbp": 100, "dca_sessions": (FIRST, SECOND)} | invalid))
        with self.assertRaisesRegex(ValueError, "strictly increasing"):
            compare_baselines(list(reversed(bars)), initial_gbp=100, dca_sessions=(FIRST, SECOND))
        with self.assertRaisesRegex(ValueError, "cover all observed slots"):
            compare_baselines([*bars, GBPBar(THIRD, 10, 10)], initial_gbp=100,
                              dca_sessions=(FIRST, SECOND, THIRD), dca_initial_installments=2)


if __name__ == "__main__":
    unittest.main()
