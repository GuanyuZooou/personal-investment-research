import unittest
from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path
from uuid import uuid4

from stock_research.research_v2.input import load_prices
from stock_research.research_v2.simulator import PriceBar
from stock_research.research_v2.validation import DIAGNOSTIC_GRID, POLICIES, ValidationConfig, _measure, run_validation


def fixture():
    start = date(2022, 1, 3)
    stop = date(2024, 3, 29)
    days = tuple(start + timedelta(days=index) for index in range((stop - start).days + 1)
                 if (start + timedelta(days=index)).weekday() < 5)
    history = {}
    for rank, symbol in enumerate(("AAA", "BBB", "CURRENT", "MARK", "DELIST"), 1):
        bars = []
        for index, day in enumerate(days):
            if (symbol == "DELIST" and day > date(2023, 4, 3)) or day > date(2024, 2, 14):
                continue
            close = 100 + 0.01 * index + ((index % 3) - 1) * 1.5
            bars.append(PriceBar(day, close, close * 1.038, close * 0.965, close, 7_000_000 * rank))
        history[symbol] = tuple(bars)
    return days, history


class WalkForwardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.days, cls.history = fixture()
        cls.config = ValidationConfig(market_symbol="MARK")
        cls.cohort = ("AAA", "BBB", "DELIST")
        cls.baseline = run_validation(cls.history, cls.days, primary_candidates=cls.cohort, config=cls.config)

    def test_mutating_the_first_test_window_cannot_change_its_screen_or_fit(self):
        modified = dict(self.history)
        modified["AAA"] = tuple(
            replace(bar, low=bar.open, high=bar.open) if date(2023, 4, 1) <= bar.session < date(2023, 7, 1) else bar
            for bar in modified["AAA"]
        )
        other = run_validation(modified, self.days, primary_candidates=self.cohort, config=self.config)
        for table in ("training", "training_subperiods", "universe"):
            self.assertEqual([row for row in getattr(self.baseline, table) if row["fold_id"] == "f01"],
                             [row for row in getattr(other, table) if row["fold_id"] == "f01"])
        first = lambda outcome: next(row for row in outcome.oos
                                     if row["fold_id"] == "f01" and row["policy"] == "fixed_primary")
        self.assertEqual(first(self.baseline)["train_exposure_benchmark_fraction"],
                         first(other)["train_exposure_benchmark_fraction"])
        self.assertNotEqual(first(self.baseline)["orders_filled"], first(other)["orders_filled"])

    def test_test_windows_are_disjoint_and_partial_windows_stay_missing(self):
        windows = self.baseline.folds
        self.assertEqual([row["test_start"] for row in windows], ["2023-04-01", "2023-07-01", "2023-10-01", "2024-01-01"])
        self.assertTrue(all(left["test_end"] < right["test_start"] for left, right in zip(windows, windows[1:])))
        self.assertEqual(windows[-1]["status"], "partial_test_excluded")
        self.assertEqual(len(self.baseline.oos), len(POLICIES) * len(windows))
        self.assertEqual(len(self.baseline.diagnostics), len(self.history) * len(DIAGNOSTIC_GRID) * len(windows))
        self.assertTrue(all(row["net_return_pct"] is None for row in self.baseline.oos if row["fold_id"] == "f04"))
        self.assertTrue(all(row["initial_equity"] == self.config.initial_cash
                            for row in self.baseline.oos if row["fold_id"] != "f04"))
        eligible_diagnostics = [row for row in self.baseline.diagnostics if row["status"] == "evaluated"]
        self.assertTrue(eligible_diagnostics)
        self.assertTrue(all(row["initial_equity"] == self.config.initial_cash for row in eligible_diagnostics))

    def test_legacy_only_and_later_disappearing_symbols_remain_visible(self):
        rows = {(row["fold_id"], row["symbol"]): row for row in self.baseline.universe if row["phase"] == "test"}
        self.assertEqual(rows[("f01", "CURRENT")]["status"], "outside_ex_ante_cohort")
        self.assertTrue(rows[("f01", "DELIST")]["selected"])
        self.assertIn("no_recent_completed_bar", rows[("f02", "DELIST")]["status"])
        self.assertFalse(rows[("f02", "DELIST")]["selected"])

    def test_unresolved_terminal_values_are_censored_separately_from_cash_returns(self):
        result = _measure({"net_return_pct": 10.0, "net_pnl": 30.0, "unliquidated_positions": 1,
                           "initial_equity": 300.0, "final_cash": 240.0,
                           "benchmarks": {"budget_matched": {"net_return_pct": 5.0, "unliquidated_positions": 1}}})
        self.assertEqual(result["marked_net_return_pct"], 10.0)
        self.assertIsNone(result["net_return_pct"])
        self.assertIsNone(result["budget_benchmark_return_pct"])
        self.assertAlmostEqual(result["zero_recovery_net_return_pct"], -20.0)

    def test_explicit_in_sample_price_and_volume_feed_turnover(self):
        runtime = Path(__file__).resolve().parents[1] / ".runtime"
        runtime.mkdir(exist_ok=True)
        path = runtime / f"test-v2-{uuid4().hex}.csv"
        self.addCleanup(path.unlink, missing_ok=True)
        path.write_text("symbol,date,open,high,low,close,volume,raw_close,raw_volume\n"
                        "AAA,2023-03-01,110,115,109,112,10,245,6\n", encoding="utf-8")
        loaded = load_prices(path)
        self.assertEqual(loaded.raw_turnover["AAA"][date(2023, 3, 1)], 1470)


if __name__ == "__main__":
    unittest.main()
