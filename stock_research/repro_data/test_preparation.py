import unittest
from datetime import date, datetime, timezone

from .alpaca_intraday import _partition
from .dolthub_daily import normalize, review_splits
from .firstrate_sample import _aware
from .sessions import regular_sessions


def _source_bar(symbol, day, close):
    return {"symbol": symbol, "date": day, "open": close, "high": close, "low": close, "close": close, "volume": 100}


class DataPreparationTests(unittest.TestCase):
    def test_duplicate_provider_split_effective_only_once(self):
        days = regular_sessions(date(2022, 5, 25), date(2022, 6, 7))
        bars = [_source_bar("AMZN", "2022-05-25", "2400"), _source_bar("AMZN", "2022-05-26", "2400"),
                _source_bar("AMZN", "2022-06-06", "120")]
        splits = [{"symbol": "AMZN", "ex_date": day, "to_factor": "20", "for_factor": "1"}
                  for day in ("2022-05-26", "2022-06-06")]
        self.assertEqual([row[4] for row in review_splits(splits)], [False, True])
        rows = normalize(bars, splits, days, ["AMZN"])
        self.assertEqual([(row[5], row[6]) for row in rows], [("120", 2000), ("120", 2000), ("120", 100)])
        self.assertEqual(rows[0][7:9], ("2400", 100))

    def test_alias_is_date_scoped(self):
        days = regular_sessions(date(2022, 6, 8), date(2022, 6, 9))
        bars = [_source_bar("FB", "2022-06-08", "195"), _source_bar("META", "2022-06-08", "36"),
                _source_bar("META", "2022-06-09", "190")]
        rows = normalize(bars, [], days, ["META"])
        self.assertEqual([(row[0], row[5], row[-1]) for row in rows], [("META", "195", "FB"), ("META", "190", "META")])

    def test_us_cash_calendar_and_eastern_offset(self):
        self.assertFalse(regular_sessions(date(2025, 1, 9), date(2025, 1, 9)))
        self.assertEqual(regular_sessions(date(2025, 11, 28), date(2025, 11, 28))[date(2025, 11, 28)],
                         ("09:30", "13:00"))
        self.assertEqual(_aware(datetime(2026, 11, 9, 9, 30)), datetime(2026, 11, 9, 14, 30, tzinfo=timezone.utc))
        self.assertEqual(_aware(datetime(2026, 9, 21, 9, 30)), datetime(2026, 9, 21, 13, 30, tzinfo=timezone.utc))

    def test_historical_sip_pagination_and_rth(self):
        class SampleClient:
            expected = [None, "next"]

            def _get(self, endpoint, params):
                assert endpoint == "bars" and params["feed"] == "sip" and params["timeframe"] == "5Min"
                assert params.get("page_token") == self.expected.pop(0)
                stamp = "2025-11-28T14:30:00Z" if self.expected else "2025-11-28T18:00:00Z"
                return {"bars": {"AAPL": [{"t": stamp, "o": 100, "h": 101, "l": 99, "c": 100, "v": 1}]},
                        "next_page_token": "next" if self.expected else None}

        day = date(2025, 11, 28)
        sessions = regular_sessions(day, day)
        rows, pages = _partition(SampleClient(), [day], sessions, 5, {"AAPL"})
        self.assertEqual(pages, 2)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0][2], datetime(2025, 11, 28, 14, 30, tzinfo=timezone.utc))


if __name__ == "__main__":
    unittest.main()
