import unittest
from datetime import date, datetime, time, timedelta, timezone

from .simulator import BarTape, Costs, Params, PriceBar, simulate


ZERO = Costs(fx_bps=0, spread_bps=0, slippage_bps=0, limit_buffer_bps=0)
RULE = Params(1, 3, 2, 5)
START = date(2024, 1, 2)
DAYS = [START + timedelta(days=offset) for offset in range(4)]


def daily(index, opening, high, low, close, volume=1_000_000):
    return PriceBar(DAYS[index], opening, high, low, close, volume)


def minute(index, minute_offset, opening, high, low, close):
    stamp = datetime.combine(DAYS[index], time(14, 30), tzinfo=timezone.utc)
    return PriceBar(DAYS[index], opening, high, low, close, 10_000, stamp + timedelta(minutes=minute_offset))


class SimulatorTests(unittest.TestCase):
    def test_prior_close_and_ambiguous_stop(self):
        data = {"A": [daily(0, 100, 100, 100, 100), daily(1, 100, 115, 98, 110),
                      daily(2, 100, 108, 96, 100)]}
        outcome = simulate(data, RULE, sessions=DAYS[1:3], costs=ZERO, benchmarks=False)
        self.assertEqual(outcome["same_bar_target_suppressed"], 1)
        self.assertEqual(outcome["ambiguous_stop_target_bars"], 1)
        trade, = outcome["trades"]
        self.assertEqual(trade["entry_price"], 99)
        self.assertEqual(trade["exit_date"], DAYS[2].isoformat())
        self.assertEqual(trade["reason"], "stop")
        self.assertAlmostEqual(trade["net_pnl"], -0.60)

    def test_exact_touch_and_zero_volume_are_unfilled(self):
        data = {"A": [daily(0, 100, 100, 100, 100), daily(1, 100, 103, 99, 100),
                      daily(2, 100, 103, 96, 100, volume=0), daily(3, 100, 103, 97, 100)]}
        outcome = simulate(data, RULE, sessions=DAYS[1:], costs=ZERO)
        self.assertEqual(outcome["orders"], 2)
        self.assertEqual(outcome["orders_filled"], 0)
        self.assertEqual(outcome["orders_unfilled"], 2)
        self.assertEqual(outcome["no_tradable_order_observations"], 1)
        self.assertEqual(outcome["zero_volume_bars"], 1)

    def test_same_bar_proven_open_target_and_fee_reserve(self):
        data = {"A": [daily(0, 100, 100, 100, 100), daily(1, 98, 106, 97.5, 101),
                      daily(2, 101, 102, 101, 102)]}
        costs = Costs(fx_bps=15, spread_bps=4, slippage_bps=5, limit_buffer_bps=0, commission_usd=0.10)
        output = simulate(data, RULE, sessions=DAYS[1:3], initial_cash=30, trade_budget=30, costs=costs)
        trade, = output["trades"]
        self.assertEqual(trade["reason"], "target")
        self.assertTrue(trade["entry_at_open"])
        self.assertAlmostEqual(trade["quantity"], (30 - 0.20) / (99 * 1.0015))
        self.assertAlmostEqual(trade["entry_outlay"], 29.90)
        expected = trade["quantity"] * (99 * 1.03) * 0.9985 - 0.10 - 29.90
        self.assertAlmostEqual(output["net_pnl"], expected)
        self.assertAlmostEqual(output["realized_pnl"], expected)
        self.assertAlmostEqual(output["net_return_pct"], expected / 30 * 100)
        self.assertAlmostEqual(output["max_capital_utilization_pct"], 100)
        self.assertAlmostEqual(output["average_capital_utilization_pct"], 0)

    def test_gap_stop_uses_observed_open_and_market_slippage(self):
        data = {"A": [daily(0, 100, 100, 100, 100), daily(1, 100, 101, 98, 100),
                      daily(2, 80, 121, 80, 120)]}
        costs = Costs(fx_bps=15, spread_bps=4, slippage_bps=5, limit_buffer_bps=5, commission_usd=0.10)
        outcome = simulate(data, RULE, sessions=DAYS[1:3], costs=costs)
        trade, = outcome["trades"]
        self.assertEqual(trade["reason"], "stop_gap")
        self.assertAlmostEqual(trade["exit_price"], 80 * (1 - (2 + 5) / 10_000))
        self.assertAlmostEqual(outcome["net_return_pct"], 100 * trade["net_pnl"] / 300)
        self.assertAlmostEqual(outcome["max_drawdown_pct"], -outcome["net_return_pct"])

    def test_cash_released_on_same_interval_does_not_fund_new_order(self):
        data = {
            "A": [daily(0, 100, 100, 100, 100), daily(1, 100, 101, 98, 100),
                  daily(2, 105, 106, 104, 105), daily(3, 105, 106, 105, 106)],
            "B": [daily(0, 100, 100, 100, 100), daily(1, 100, 101, 100, 100),
                  daily(2, 100, 101, 98, 100), daily(3, 100, 100, 100, 100)],
        }
        outcome = simulate(data, RULE, sessions=DAYS[1:], initial_cash=30, trade_budget=30, costs=ZERO)
        self.assertEqual(outcome["orders_filled"], 1)
        self.assertEqual(outcome["orders_cash_blocked"], 1)
        self.assertEqual([trade["symbol"] for trade in outcome["trades"]], ["A"])
        self.assertEqual(outcome["equity"][0]["cash"], 0)
        self.assertEqual(outcome["average_capital_utilization_pct"], 100 / 3)

    def test_benchmark_budget_and_full_investment(self):
        data = {symbol: [daily(0, 100, 100, 100, 100), daily(1, 100, 100, 100, 100),
                         daily(2, 109, 111, 109, 110)] for symbol in ("A", "B")}
        outcome = simulate(data, RULE, sessions=DAYS[1:3], costs=ZERO)
        self.assertAlmostEqual(outcome["net_return_pct"], 0)
        matched = outcome["benchmarks"]["budget_matched"]
        full = outcome["benchmarks"]["full_investment"]
        self.assertEqual(matched["initial_equity"], full["initial_equity"])
        self.assertEqual(matched["budget_per_symbol"], 30)
        self.assertEqual(full["budget_per_symbol"], 150)
        self.assertAlmostEqual(matched["net_pnl"], 6)
        self.assertAlmostEqual(full["net_pnl"], 30)
        self.assertAlmostEqual(matched["average_capital_utilization_pct"], 20)
        self.assertAlmostEqual(full["average_capital_utilization_pct"], 100)
        self.assertNotIn("train_exposure_matched", outcome["benchmarks"])
        self.assertNotIn("benchmark_train_exposure_matched", outcome["equity"][-1])

    def test_train_exposure_benchmark_uses_fixed_preperiod_fraction(self):
        data = {symbol: [daily(0, 100, 100, 100, 100), daily(1, 100, 100, 100, 100),
                         daily(2, 109, 111, 109, 110)] for symbol in ("A", "B")}
        outcome = simulate(data, RULE, sessions=DAYS[1:3], costs=ZERO, benchmark_exposure_fraction=0.25)
        match = outcome["benchmarks"]["train_exposure_matched"]
        self.assertAlmostEqual(match["budget_per_symbol"], 37.50)
        self.assertAlmostEqual(match["average_capital_utilization_pct"], 25)
        self.assertAlmostEqual(match["net_pnl"], 7.50)
        self.assertAlmostEqual(outcome["equity"][-1]["benchmark_train_exposure_matched"], 307.50)
        cash = simulate(data, RULE, sessions=DAYS[1:3], costs=ZERO, benchmark_exposure_fraction=0)
        self.assertEqual(cash["benchmarks"]["train_exposure_matched"]["entered_symbols"], 0)
        self.assertEqual(cash["equity"][-1]["benchmark_train_exposure_matched"], 300)
        with self.assertRaisesRegex(ValueError, "Benchmark exposure"):
            simulate(data, RULE, sessions=DAYS[1:3], costs=ZERO, benchmark_exposure_fraction=1.01)

    def test_missing_terminal_price_is_flagged_and_never_forced_out(self):
        data = {"A": [daily(0, 100, 100, 100, 100), daily(1, 100, 101, 98, 98.8)]}
        outcome = simulate(data, RULE, sessions=DAYS[1:3], costs=ZERO)
        self.assertEqual(outcome["trades_closed"], 0)
        self.assertEqual(outcome["unliquidated_positions"], 1)
        self.assertEqual(outcome["stale_mark_position_sessions"], 1)
        self.assertEqual(outcome["missing_symbol_sessions"], 1)
        self.assertEqual(outcome["trades"], [])
        self.assertAlmostEqual(outcome["unrealized_pnl"], 30 * (98.8 / 99 - 1))
        self.assertEqual(outcome["open_positions"][0]["last_mark_session"], DAYS[1].isoformat())
        self.assertEqual(outcome["benchmarks"]["full_investment"]["unliquidated_positions"], 1)

    def test_intraday_later_target_and_delayed_entry(self):
        bars = [minute(0, 0, 100, 100, 100, 100), minute(1, 0, 100, 105, 98, 99.5),
                minute(1, 5, 100, 104, 99, 102), minute(2, 0, 100, 100, 100, 100)]
        outcome = simulate({"A": bars}, RULE, sessions=DAYS[1:3], costs=ZERO)
        trade, = outcome["trades"]
        self.assertEqual(outcome["same_bar_target_suppressed"], 1)
        self.assertEqual(trade["exit_timestamp"], bars[2].timestamp.isoformat())
        delayed = simulate({"A": bars}, RULE, sessions=DAYS[1:3], costs=ZERO, entry_delay_bars=1)
        self.assertEqual(delayed["orders_filled"], 0)

    def test_open_only_stress_rejects_intrabar_crossing(self):
        data = {"A": [daily(0, 100, 100, 100, 100), daily(1, 100, 105, 98, 99.5),
                      daily(2, 100, 100, 100, 100)]}
        base = simulate(data, RULE, sessions=DAYS[1:3], costs=ZERO)
        stressed = simulate(data, RULE, sessions=DAYS[1:3], costs=ZERO, require_open_entry=True)
        self.assertEqual(base["orders_filled"], 1)
        self.assertEqual(stressed["orders_filled"], 0)

    def test_expected_intraday_clock_guards_missing_prior_close(self):
        bars = [minute(0, 0, 100, 100, 100, 100), minute(1, 0, 100, 105, 98, 99.5),
                minute(1, 5, 100, 104, 99, 102), minute(2, 0, 100, 100, 100, 100)]
        clock = {
            DAYS[0]: [bars[0].timestamp, bars[0].timestamp + timedelta(minutes=5)],
            DAYS[1]: [bars[1].timestamp, bars[2].timestamp],
            DAYS[2]: [bars[3].timestamp],
        }
        outcome = simulate({"A": bars}, RULE, sessions=DAYS[1:3], costs=ZERO, expected_bar_times=clock)
        self.assertEqual(outcome["orders"], 0)
        self.assertEqual(outcome["missing_prior_close_order_opportunities"], 1)

    def test_future_tape_does_not_change_result_and_duplicate_fails(self):
        bars = [daily(0, 100, 100, 100, 100), daily(1, 100, 104, 98, 100),
                daily(2, 101, 106, 101, 106)]
        baseline = simulate({"A": bars}, RULE, sessions=DAYS[1:3], costs=ZERO)
        future = BarTape({"A": bars + [daily(3, 200, 213, 200, 210)]})
        self.assertEqual(baseline, simulate(future, RULE, sessions=DAYS[1:3], costs=ZERO))
        with self.assertRaisesRegex(ValueError, "Duplicate or unordered"):
            BarTape({"A": bars + [bars[-1]]})

    def test_all_cost_assumptions_and_cash_are_bounded(self):
        with self.assertRaises(ValueError):
            Costs(spread_bps=9000, slippage_bps=6000)
        with self.assertRaises(ValueError):
            Costs(commission_usd=-1)
        with self.assertRaises(ValueError):
            simulate({}, RULE, sessions=DAYS[:2], initial_cash=float("nan"))


if __name__ == "__main__":
    unittest.main()
