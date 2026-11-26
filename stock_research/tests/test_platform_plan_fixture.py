import unittest
from datetime import date
from decimal import Decimal, localcontext

from stock_research.platform.plan_fixture import DCA_PLANNED_SLOTS, build_plan_fixture


class PlanFixtureTests(unittest.TestCase):
    def test_horizons_use_identical_price_prefix_and_fixed_dca_slots(self):
        month = build_plan_fixture(1, 25)
        short = build_plan_fixture(3, 25)
        long = build_plan_fixture(13, 25)
        self.assertEqual(month.dca_sessions, (date(2020, 1, 1),))
        self.assertEqual(month.dca_planned_slots, DCA_PLANNED_SLOTS)
        self.assertEqual(short.dca_sessions, long.dca_sessions[:3])
        self.assertEqual(len(long.dca_sessions), 6)
        for field in ("equity_bars", "bond_bars", "quarter_end_sessions", "contributions", "dca_sessions"):
            shorter = getattr(short, field)
            self.assertEqual(shorter, getattr(long, field)[:len(shorter)])
        unfunded = build_plan_fixture(3, 0)
        self.assertEqual(unfunded.equity_bars, short.equity_bars)
        self.assertEqual(unfunded.bond_bars, short.bond_bars)
        self.assertEqual(short.quarter_end_sessions[-1], short.equity_bars[-1].session)

    def test_contributions_and_quarter_close_dates_use_shared_weekday_calendar(self):
        fixture = build_plan_fixture(7, "29.50")
        days = tuple(bar.session for bar in fixture.equity_bars)
        self.assertEqual(days, tuple(bar.session for bar in fixture.bond_bars))
        self.assertTrue(all(day.weekday() < 5 for day in days))
        contribution_dates = (date(2020, 1, 1), date(2020, 2, 3), date(2020, 3, 2),
                              date(2020, 4, 1), date(2020, 5, 1), date(2020, 6, 1), date(2020, 7, 1))
        self.assertEqual(tuple(flow.session for flow in fixture.contributions), contribution_dates)
        self.assertTrue(all(flow.amount_gbp == Decimal("29.50") for flow in fixture.contributions))
        self.assertEqual(fixture.dca_sessions, contribution_dates[:6])
        self.assertEqual(fixture.quarter_end_sessions, (date(2020, 3, 31), date(2020, 6, 30)))
        after = tuple(days[days.index(close) + 1] for close in fixture.quarter_end_sessions)
        self.assertEqual(after, (date(2020, 4, 1), date(2020, 7, 1)))

    def test_fictional_path_exercises_drift_and_price_gaps(self):
        fixture = build_plan_fixture(9, 0)
        self.assertEqual(fixture.contributions, ())
        self.assertTrue(any(bar.open_gbp != bar.close_gbp for bar in fixture.equity_bars))
        self.assertTrue(any(left.close_gbp != right.open_gbp
                            for left, right in zip(fixture.bond_bars, fixture.bond_bars[1:])))
        equity = {bar.session: bar.close_gbp for bar in fixture.equity_bars}
        bond = {bar.session: bar.close_gbp for bar in fixture.bond_bars}
        march, june, september = fixture.quarter_end_sessions
        uncompensated_equity_weight = 3 * equity[march] / (3 * equity[march] + 2 * bond[march])
        self.assertGreater(uncompensated_equity_weight, Decimal("0.65"))
        self.assertLess(equity[june], equity[march])
        self.assertGreater(bond[june], bond[march])
        self.assertLess(equity[september], equity[june])
        self.assertLess(bond[september], bond[june])

    def test_supported_range_and_determinism(self):
        for horizon in (0, 361, True, 3.0):
            with self.assertRaises(ValueError):
                build_plan_fixture(horizon, 0)
        for contribution in ("-1", "NaN", True):
            with self.assertRaises(ValueError):
                build_plan_fixture(1, contribution)
        with localcontext() as context:
            context.prec = 8
            limited = build_plan_fixture(1, 0)
        self.assertEqual(limited, build_plan_fixture(1, 0))
        largest = build_plan_fixture(360, 1)
        self.assertEqual(len(largest.contributions), 360)
        self.assertEqual(len(largest.quarter_end_sessions), 120)
        self.assertGreater(len(largest.equity_bars), 7_000)
        self.assertEqual(largest.equity_bars[-1].session, date(2049, 12, 31))


if __name__ == "__main__":
    unittest.main()
