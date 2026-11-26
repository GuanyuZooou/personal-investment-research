import json
import unittest
from datetime import date
from decimal import Decimal

from stock_research.platform.balanced import simulate_balanced
from stock_research.platform.baselines import CashFlow, GBPBar


DAYS = (date(2024, 3, 28), date(2024, 4, 2), date(2024, 4, 3))


def _bar(index, opening, closing):
    return GBPBar(DAYS[index], opening, closing)


class BalancedReplayTests(unittest.TestCase):
    def test_funded_open_is_60_40_and_flat_prices_have_zero_return(self):
        stock = [_bar(0, 100, 100), _bar(1, 100, 100)]
        bonds = [_bar(0, 50, 50), _bar(1, 50, 50)]
        result = simulate_balanced(stock, bonds, initial_gbp=0, contributions=(CashFlow(DAYS[0], 300),),
                                   quarter_end_sessions=(DAYS[0],))
        self.assertEqual(result, json.loads(json.dumps(result, allow_nan=False)))
        self.assertEqual(result["evidence"], {"kind": "synthetic", "market_observations": False})
        self.assertEqual(result["terminal_net_wealth_gbp"], "300")
        self.assertEqual(result["terminal_shares"], {"equity": "1.8", "bond": "2.4"})
        self.assertEqual(result["total_external_capital_gbp"], "300")
        self.assertEqual(result["twr_pct"], "0")
        self.assertEqual(result["max_drawdown_pct"], "0")
        self.assertEqual(result["trade_count"], 2)
        self.assertEqual(result["decisions"][0]["status"], "within_band")

    def test_inclusive_threshold_executes_only_at_next_open(self):
        stock = [_bar(0, 60, 65), _bar(1, 70, 63), _bar(2, 63, 63)]
        bonds = [_bar(0, 40, 35), _bar(1, 40, 40), _bar(2, 40, 40)]
        result = simulate_balanced(stock, bonds, initial_gbp=100, quarter_end_sessions=(DAYS[0],))
        decision, = result["decisions"]
        self.assertEqual(decision["equity_drift_pct_points"], "5")
        self.assertEqual(decision["execution_session"], DAYS[1].isoformat())
        self.assertEqual(decision["status"], "executed")
        self.assertEqual(decision["trades_at_next_open"], 2)
        sale, buy = result["trades"][2:]
        self.assertEqual((sale["asset"], sale["side"], sale["price_gbp"]), ("equity", "sell", "70"))
        self.assertEqual((buy["asset"], buy["side"], buy["price_gbp"]), ("bond", "buy", "40"))
        self.assertAlmostEqual(float(sale["notional_gbp"]), 4)
        self.assertAlmostEqual(float(buy["cash_debit_gbp"]), 4)
        self.assertEqual(result["daily_trace"][0]["pending_signal_session"], DAYS[0].isoformat())
        self.assertAlmostEqual(float(result["terminal_net_wealth_gbp"]), 103.4)

    def test_final_signal_remains_pending_without_fabricated_trade_or_sale(self):
        stock = [_bar(0, 10, 14)]
        bonds = [_bar(0, 10, 10)]
        result = simulate_balanced(stock, bonds, initial_gbp=100, quarter_end_sessions=(DAYS[0],),
                                   exit_cost_bps=200)
        self.assertEqual(result["pending_rebalance"]["status"], "pending_next_open")
        self.assertIsNone(result["pending_rebalance"]["execution_session"])
        self.assertEqual(result["trade_count"], 2)
        self.assertEqual(result["total_exit_trade_cost_gbp"], "0")
        self.assertEqual(result["terminal_exit_cost_gbp"], "2.48")
        self.assertEqual(result["terminal_net_wealth_gbp"], "121.52")
        self.assertEqual(result["terminal_shares"], {"equity": "6", "bond": "4"})

    def test_contribution_repairs_underweight_and_avoids_an_unnecessary_sale(self):
        stock = [_bar(0, 10, 14), _bar(1, 14, 14)]
        bonds = [_bar(0, 10, 10), _bar(1, 10, 10)]
        flow = (CashFlow(DAYS[1], 20),)
        selected = simulate_balanced(stock, bonds, initial_gbp=100, contributions=flow, quarter_end_sessions=(DAYS[0],))
        uncontrolled = simulate_balanced(stock, bonds, initial_gbp=100, contributions=flow, quarter_end_sessions=())
        for outcome in (selected, uncontrolled):
            equity_buy, bond_buy = outcome["trades"][-2:]
            self.assertEqual([equity_buy["side"], bond_buy["side"]], ["buy", "buy"])
            self.assertAlmostEqual(float(equity_buy["cash_debit_gbp"]), 2.4)
            self.assertAlmostEqual(float(bond_buy["cash_debit_gbp"]), 17.6)
            self.assertAlmostEqual(float(outcome["daily_trace"][-1]["equity_weight_pct"]), 60)
            self.assertEqual(outcome["terminal_cash_gbp"], "0")
        self.assertEqual(selected["decisions"][0]["status"], "executed")
        self.assertEqual(uncontrolled["trades"][-1]["reason"], "contribution_allocation")

    def test_rebalance_solves_target_after_both_trade_costs(self):
        stock = [_bar(0, 10, 14), _bar(1, 14, 14)]
        bonds = [_bar(0, 10, 10), _bar(1, 10, 10)]
        result = simulate_balanced(stock, bonds, initial_gbp=101, quarter_end_sessions=(DAYS[0],),
                                   entry_cost_bps=100, exit_cost_bps=200)
        sales = [trade for trade in result["trades"] if trade["side"] == "sell"]
        sale, = sales
        net_risk_value_after_costs = 122.72 / 0.992 * 0.98
        self.assertEqual(result["terminal_cash_gbp"], "0")
        self.assertAlmostEqual(float(result["terminal_net_wealth_gbp"]), net_risk_value_after_costs)
        self.assertAlmostEqual(float(result["daily_trace"][-1]["equity_weight_pct"]), 60)
        self.assertAlmostEqual(float(sale["exit_cost_gbp"]), float(result["total_exit_trade_cost_gbp"]))
        self.assertGreater(Decimal(result["terminal_exit_cost_gbp"]), Decimal(result["total_exit_trade_cost_gbp"]))
        total_debits = sum(Decimal(trade["cash_debit_gbp"]) for trade in result["trades"])
        total_credits = sum(Decimal(trade["cash_credit_gbp"]) for trade in result["trades"])
        self.assertAlmostEqual(float(101 + total_credits - total_debits), 0)

    def test_flow_adjustment_prices_overnight_return_before_deposit(self):
        stock = [_bar(0, 10, 10), _bar(1, 20, 10)]
        bonds = [_bar(0, 10, 10), _bar(1, 10, 10)]
        result = simulate_balanced(stock, bonds, initial_gbp=100, contributions=(CashFlow(DAYS[1], 100),),
                                   quarter_end_sessions=())
        self.assertEqual(result["daily_trace"][-1]["opening_net_equity_pre_flow_gbp"], "160")
        self.assertEqual(result["terminal_net_wealth_gbp"], "182")
        self.assertEqual(result["twr_pct"], "12")
        self.assertEqual(result["net_pnl_gbp"], "-18")

    def test_next_open_already_at_target_closes_signal_with_no_trade(self):
        stock = [_bar(0, 60, 65), _bar(1, 60, 60)]
        bonds = [_bar(0, 40, 35), _bar(1, 40, 40)]
        result = simulate_balanced(stock, bonds, initial_gbp=100, quarter_end_sessions=(DAYS[0],))
        self.assertEqual(result["decisions"][0]["status"], "at_target_on_next_open")
        self.assertEqual(result["trade_count"], 2)
        self.assertIsNone(result["pending_rebalance"])

    def test_later_close_does_not_change_earlier_signals_or_opening_trades(self):
        stock = [_bar(0, 60, 65), _bar(1, 70, 60)]
        revised = [stock[0], _bar(1, 70, 140)]
        bonds = [_bar(0, 40, 35), _bar(1, 40, 40)]
        arguments = {"initial_gbp": 100, "quarter_end_sessions": (DAYS[0],)}
        prior = simulate_balanced(stock, bonds, **arguments)
        changed = simulate_balanced(revised, bonds, **arguments)
        self.assertEqual(prior["decisions"], changed["decisions"])
        self.assertEqual(prior["trades"], changed["trades"])
        self.assertEqual(prior["daily_trace"][0], changed["daily_trace"][0])

    def test_invalid_calendars_and_funding_are_rejected(self):
        equity = [_bar(0, 10, 10), _bar(1, 10, 10)]
        with self.assertRaisesRegex(ValueError, "same ordered sessions"):
            simulate_balanced(equity, [_bar(1, 10, 10)], initial_gbp=100, quarter_end_sessions=())
        with self.assertRaisesRegex(ValueError, "Quarter-end sessions"):
            simulate_balanced(equity, equity, initial_gbp=100, quarter_end_sessions=(DAYS[0], DAYS[0]))
        with self.assertRaisesRegex(ValueError, "Each quarter-end"):
            simulate_balanced(equity, equity, initial_gbp=100, quarter_end_sessions=(DAYS[2],))
        with self.assertRaisesRegex(ValueError, "first-session contribution"):
            simulate_balanced(equity, equity, initial_gbp=0, quarter_end_sessions=(),
                              contributions=(CashFlow(DAYS[1], 100),))
        with self.assertRaisesRegex(ValueError, "Every contribution"):
            simulate_balanced(equity, equity, initial_gbp=100, quarter_end_sessions=(),
                              contributions=(CashFlow(DAYS[2], 100),))


if __name__ == "__main__":
    unittest.main()
