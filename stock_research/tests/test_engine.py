import unittest
from datetime import date, timedelta

from stock_research.engine import Bar, Costs, Params, analyze_symbol, simulate


def bar(index, open_price=100, high=101, low=98, close=100, volume=100):
    return Bar(date(2025, 1, 1) + timedelta(days=index), open_price, high, low, close, volume)


class DailyBacktestTests(unittest.TestCase):
    def setUp(self):
        self.params = Params(1, 3, 5, 10)

    def test_intraday_entry_cannot_claim_same_day_high(self):
        result = simulate([bar(0), bar(1, high=108), bar(2)], self.params)
        trade, = result["trades"]
        self.assertFalse(trade["entry_at_open"])
        self.assertEqual(trade["entry_date"], "2025-01-02")
        self.assertEqual(trade["exit_date"], "2025-01-03")
        self.assertEqual(trade["exit_reason"], "period_end")

    def test_stop_precedes_ambiguous_target(self):
        result = simulate([bar(0), bar(1), bar(2, high=108, low=94)], self.params)
        trade, = result["trades"]
        self.assertEqual(trade["exit_reason"], "stop")
        self.assertAlmostEqual(trade["exit_reference_price"], 99 * 0.95)

    def test_costs_apply_to_both_fx_legs_and_gap_exit(self):
        costs = Costs(fx_bps=15, spread_bps=4, slippage_bps=5, limit_buffer_bps=5)
        result = simulate([bar(0), bar(1), bar(2, open_price=92, low=91)], self.params, costs)
        trade, = result["trades"]
        expected_quantity = 30 / (99 * 1.0015)
        expected_sell = 92 * 0.9993
        expected_pnl = expected_quantity * expected_sell * 0.9985 - 30
        self.assertEqual(trade["exit_reason"], "stop_gap")
        self.assertAlmostEqual(trade["exit_price"], expected_sell)
        self.assertAlmostEqual(trade["quantity"], expected_quantity)
        self.assertAlmostEqual(result["net_pnl"], expected_pnl)
        self.assertAlmostEqual(result["net_return_pct"], 100 * expected_pnl / 30)
        self.assertAlmostEqual(result["timeline"]["2025-01-03"]["equity"], 30 + expected_pnl)

    def test_touching_quoted_limit_can_remain_unfilled(self):
        result = simulate([bar(0), bar(1, low=99), bar(2)], self.params)
        self.assertEqual(result["orders"], 1)
        self.assertEqual(result["unfilled_orders"], 1)
        self.assertEqual(result["net_pnl"], 0)

    def test_historical_position_with_untradable_final_bar_is_marked(self):
        result = simulate([bar(0), bar(1), bar(2, volume=0)], self.params)
        self.assertEqual(result["trades_opened"], 1)
        self.assertEqual(result["trades_closed"], 0)
        self.assertIsNotNone(result["open_position"])
        self.assertAlmostEqual(result["net_pnl"], result["open_position"]["marked_net_pnl"])

    def test_holdout_changes_do_not_change_training_selection(self):
        train = [bar(index, high=105) for index in range(30)]
        first_holdout = [bar(index, high=106) for index in range(30, 50)]
        second_holdout = [bar(index, high=100, low=90) for index in range(30, 50)]
        first = analyze_symbol("TEST", train + first_holdout, train_fraction=0.6)
        second = analyze_symbol("TEST", train + second_holdout, train_fraction=0.6)
        self.assertEqual(first["status"], "ok")
        self.assertEqual(first["params"], second["params"])
        self.assertEqual(first["training"], second["training"])
        self.assertNotEqual(first["out_of_sample"]["net_pnl"], second["out_of_sample"]["net_pnl"])
        self.assertGreater(first["split"]["test_first"], first["split"]["train_last"])


if __name__ == "__main__":
    unittest.main()
