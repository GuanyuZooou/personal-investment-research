import unittest
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4

from stock_research.engine import Bar, Costs, Params
from stock_research.market_data import Quote
from stock_research.paper import PaperLedger
from stock_research.settings import RUNTIME, market_close, previous_market_day, sessions_held


class PaperLedgerTests(unittest.TestCase):
    def setUp(self):
        self.path = RUNTIME / f"test-paper-{uuid4().hex}.json"
        self.addCleanup(self.path.unlink, missing_ok=True)
        self.ledger = PaperLedger(self.path, 300)
        self.day = date(2026, 11, 24)
        self.anchors = {"NVDA": Bar(self.day - timedelta(days=1), 100, 101, 99, 100)}
        self.params = {"NVDA": Params(1, 3, 2, 2)}
        self.settings = SimpleNamespace(max_quote_age_seconds=180, trade_budget=30, costs=Costs())
        self.now = datetime.now(timezone.utc) - timedelta(seconds=1)

    def tick(self, price, *, day=None, timestamp=None, blocked=None):
        quote = Quote("NVDA", timestamp or self.now, price - 0.01, price + 0.01, "fixture")
        return self.ledger.tick(day or self.day, {"NVDA": quote}, self.anchors, self.params,
                                self.settings, held_sessions=sessions_held, blocked=blocked)

    def test_entry_persists_and_duplicate_quote_does_not_repeat(self):
        _, alerts = self.tick(98.8)
        self.assertEqual(len(alerts), 1)
        self.ledger = PaperLedger(self.path, 500)
        _, alerts = self.tick(98.8)
        self.assertEqual(alerts, [])
        self.assertEqual(self.ledger.snapshot()["cash"], 270)
        self.assertEqual(len(self.ledger.snapshot()["trades"]), 1)
        self.assertEqual(len(self.ledger.data["quote_history"]["NVDA"]), 1)

        self.tick(103, day=date(2026, 11, 25), timestamp=self.now + timedelta(microseconds=1))
        snapshot = self.ledger.snapshot()
        self.assertEqual(snapshot["positions"], [])
        self.assertEqual(len(snapshot["trades"]), 2)
        self.assertAlmostEqual(snapshot["realized_pnl"], 30 * (1.03 * 0.9985 / 1.0015 - 1))

    def test_stale_blocked_and_below_stop_cannot_open_position(self):
        self.tick(98.8, timestamp=self.now - timedelta(minutes=4))
        self.tick(98.8, blocked={"NVDA": "split"})
        self.tick(96)
        self.assertEqual(self.ledger.snapshot()["positions"], [])
        self.assertEqual(self.ledger.snapshot()["cash"], 300)

    def test_thanksgiving_and_early_close(self):
        self.assertIsNone(market_close(date(2026, 11, 26)))
        self.assertEqual(market_close(date(2026, 11, 27)).hour, 13)
        self.assertEqual(previous_market_day(date(2026, 11, 27)), date(2026, 11, 25))


if __name__ == "__main__":
    unittest.main()
