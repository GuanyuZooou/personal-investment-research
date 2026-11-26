import copy
import json
import unittest

from stock_research.platform.catalog import load_catalog, parse_catalog


class StrategyCatalogTests(unittest.TestCase):
    def setUp(self):
        self.catalog, _ = load_catalog()

    def check_catalog(self, record):
        return parse_catalog(json.dumps(record).encode("utf-8"))

    def test_current_catalog_has_ordered_candidates_and_preserved_negative_case(self):
        catalog, digest = load_catalog()
        candidates = [row for row in catalog["strategies"] if row["state"] == "protocol_draft"]
        self.assertEqual([row["priority"] for row in candidates], [1, 2, 3, 4])
        self.assertEqual(len(digest), 64)
        negative = next(row for row in catalog["strategies"] if row["id"] == "legacy_discount_entry")
        self.assertEqual(negative["state"], "legacy_exploratory_negative")

    def test_duplicate_strategy_ids_and_priorities_rejected(self):
        duplicate = copy.deepcopy(self.catalog["strategies"][0])
        self.catalog["strategies"].append(duplicate)
        with self.assertRaisesRegex(ValueError, "Duplicate strategy identifier"):
            self.check_catalog(self.catalog)
        duplicate["id"] = "another_strategy"
        with self.assertRaisesRegex(ValueError, "Duplicate strategy priority"):
            self.check_catalog(self.catalog)

    def test_missing_evidence_link_and_unsupported_approval_rejected(self):
        first = self.catalog["strategies"][0]
        first["evidence"]["sources"] = ["unknown_source"]
        with self.assertRaisesRegex(ValueError, "unknown source"):
            self.check_catalog(self.catalog)
        first["state"] = "approved_for_trading"
        with self.assertRaisesRegex(ValueError, "unsupported value"):
            self.check_catalog(self.catalog)

    def test_discovery_cannot_be_only_e1_and_urls_cannot_contain_credentials(self):
        first = self.catalog["strategies"][0]
        first["evidence"] = {"grade": "E1", "scope": "Screening", "sources": ["quantpedia_rotation"]}
        with self.assertRaisesRegex(ValueError, "peer-reviewed"):
            self.check_catalog(self.catalog)
        self.catalog["sources"]["quantpedia_rotation"]["url"] = "https://user:secret@example.com/path"
        with self.assertRaisesRegex(ValueError, "embedded credentials"):
            self.check_catalog(self.catalog)

    def test_duplicate_json_keys_rejected(self):
        with self.assertRaisesRegex(ValueError, "Duplicate JSON key"):
            parse_catalog(b'{"schema_version": 1, "schema_version": 2}')

    def test_missing_plan_metadata_in_old_catalog_still_loads(self):
        first = self.catalog["strategies"][0]
        self.assertIn("plan_screen", first)
        del first["plan_screen"]
        self.assertNotIn("plan_screen", self.check_catalog(self.catalog)["strategies"][0])

    def test_bad_plan_metadata_never_enters_the_screen(self):
        metadata = self.catalog["strategies"][0]["plan_screen"]
        for field, invalid in (("review_interval_months", True), ("max_target_equity_pct", 101),
                               ("required_asset_classes", ["nonexistent_asset"])):
            valid = metadata[field]
            metadata[field] = invalid
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "plan_screen"):
                self.check_catalog(self.catalog)
            metadata[field] = valid
