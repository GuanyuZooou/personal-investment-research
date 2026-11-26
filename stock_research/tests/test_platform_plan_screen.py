import json
import unittest
from pathlib import Path
from unittest.mock import Mock

from stock_research.platform.plan_screen import load_plan, screen_plan


DIGEST = "a" * 64


def _plan(**overrides):
    return {
        "schema_version": 1, "currency": "GBP", "initial_gbp": "300.000", "monthly_contribution_gbp": 0,
        "horizon_months": 24, "minimum_review_interval_months": 3, "maximum_target_equity_pct": "60.00",
        "allowed_asset_classes": ["global_equity", "gbp_hedged_bond"],
    } | overrides


def _strategy(identifier, metadata=None, *, state="protocol_draft"):
    row = {
        "id": identifier, "name": identifier.title(), "rule_version": "0.1.0",
        "state": state, "evidence": {"grade": "E2", "scope": "Test source scope"},
    }
    if metadata is not None:
        row["plan_screen"] = metadata
    return row


def _metadata(interval, equity, *assets):
    return {"review_interval_months": interval, "max_target_equity_pct": equity,
            "required_asset_classes": list(assets)}


def _catalog(*strategies):
    return {"catalog_version": "0.2.0", "strategies": list(strategies)}


class PlanScreenTests(unittest.TestCase):
    def test_boundary_match_preserves_pending_evidence_and_never_recommends(self):
        result = screen_plan(_plan(maximum_drawdown_pct=5), _catalog(
            _strategy("quarterly", _metadata(3, 60, "global_equity", "gbp_hedged_bond")),
            _strategy("monthly", _metadata(1, 60, "global_equity")),
            _strategy("archived", state="legacy_exploratory_negative"),
        ), DIGEST)
        self.assertEqual(result, json.loads(json.dumps(result, allow_nan=False)))
        self.assertEqual(result["recommendation_status"], "unavailable")
        self.assertEqual(result["decision_type"], "structural_fit_only")
        self.assertEqual(result["catalog_sha256"], DIGEST)
        self.assertEqual(result["plan"]["maximum_drawdown_pct"], "5")
        self.assertEqual(result["plan"]["initial_gbp"], "300")
        match, = result["matched"]
        self.assertEqual(match["id"], "quarterly")
        self.assertEqual(match["status"], "research_candidate")
        self.assertEqual(match["catalog_state"], "protocol_draft")
        self.assertEqual(match["evidence_grade"], "E2")
        self.assertEqual(match["evidence_scope"], "Test source scope")
        self.assertEqual([reason["code"] for reason in match["match_reasons"]],
                         ["review_interval_meets_plan", "target_equity_within_plan_cap",
                          "required_asset_classes_allowed"])
        self.assertEqual(match["match_reasons"][0]["minimum_plan_interval_months"], 3)
        self.assertEqual(match["match_reasons"][1]["maximum_plan_target_equity_pct"], "60")
        self.assertEqual(match["match_reasons"][2]["strategy_required_asset_classes"],
                         ["gbp_hedged_bond", "global_equity"])
        self.assertEqual(match["pending_checks"]["drawdown_fit"], "unassessed")
        self.assertEqual(match["pending_checks"]["horizon_fit"], "unassessed")
        self.assertEqual(match["pending_checks"]["market_data"], "unverified")
        self.assertEqual(match["pending_checks"]["performance_for_plan"], "not_evaluated")
        self.assertEqual([row["reasons"][0]["code"] for row in result["excluded"]],
                         ["review_required_too_often", "catalog_state_excluded"])

    def test_hard_constraints_collect_all_exclusions(self):
        result = screen_plan(_plan(maximum_target_equity_pct="59.999"), _catalog(
            _strategy("exclusion", _metadata(1, 60, "us_equity", "ex_us_equity"))
        ), DIGEST)
        self.assertEqual(result["matched"], [])
        self.assertEqual(result["recommendation_status"], "unavailable")
        blocked, = result["excluded"]
        self.assertEqual([reason["code"] for reason in blocked["reasons"]],
                         ["review_required_too_often", "target_equity_above_plan_cap", "asset_classes_outside_plan"])
        self.assertEqual(blocked["reasons"][2]["required_but_unavailable"], ["ex_us_equity", "us_equity"])

    def test_old_catalog_rows_with_missing_metadata_are_unscreenable(self):
        result = screen_plan(_plan(), _catalog(_strategy("draft_without_metadata"),
                                               _strategy("deferred", state="deferred")), DIGEST)
        self.assertEqual(result["matched"], [])
        self.assertIsNone(result["plan"]["maximum_drawdown_pct"])
        old, deferred = result["excluded"]
        self.assertEqual(old["status"], "unscreenable")
        self.assertEqual(old["reasons"], [{"code": "screen_metadata_missing"}])
        self.assertEqual(deferred["catalog_state"], "deferred")
        self.assertEqual(deferred["reasons"], [{"code": "catalog_state_excluded"}])

    def test_cash_is_implicit_and_horizon_does_not_rank_matches(self):
        medium = _strategy("medium", _metadata(3, 50, "global_equity"))
        slow = _strategy("slow", _metadata(12, 50, "global_equity"))
        output = screen_plan(_plan(initial_gbp=0, monthly_contribution_gbp="10.5", horizon_months=1),
                             _catalog(medium, slow), DIGEST)
        self.assertEqual([row["id"] for row in output["matched"]], ["medium", "slow"])
        self.assertEqual(output["plan"]["monthly_contribution_gbp"], "10.5")
        self.assertEqual(output["pending_checks"]["funding_feasibility"], "unassessed")

    def test_invalid_plan_inputs_are_rejected(self):
        invalid = (
            {"schema_version": True}, {"currency": "USD"}, {"initial_gbp": False},
            {"initial_gbp": 0}, {"initial_gbp": "NaN"}, {"monthly_contribution_gbp": "-0.01"},
            {"horizon_months": 0}, {"horizon_months": True}, {"minimum_review_interval_months": 2},
            {"minimum_review_interval_months": True}, {"maximum_target_equity_pct": "100.01"},
            {"maximum_drawdown_pct": "-1"}, {"maximum_drawdown_pct": "Infinity"},
            {"allowed_asset_classes": ["cash"]}, {"allowed_asset_classes": []},
            {"allowed_asset_classes": ["global_equity", "global_equity"]},
            {"unsupported": 1},
        )
        for overrides in invalid:
            with self.subTest(overrides=overrides), self.assertRaises(ValueError):
                screen_plan(_plan(**overrides), _catalog(), DIGEST)
        missing = _plan()
        del missing["horizon_months"]
        with self.assertRaisesRegex(ValueError, "Missing plan fields"):
            screen_plan(missing, _catalog(), DIGEST)

    def test_file_preserves_decimal_precision_and_rejects_duplicate_keys(self):
        path = Mock(spec=Path)
        raw = json.dumps(_plan(initial_gbp="0.1234567890123456789"))
        path.read_text.return_value = raw.replace('"0.1234567890123456789"', "0.1234567890123456789")
        self.assertEqual(load_plan(path)["initial_gbp"], "0.1234567890123456789")
        path.read_text.assert_called_once_with(encoding="utf-8-sig")
        path.read_text.return_value = '{"schema_version": 1, "schema_version": 1}'
        with self.assertRaisesRegex(ValueError, "Duplicate plan JSON key"):
            load_plan(path)
        path.read_text.return_value = raw.replace('"0.1234567890123456789"', "NaN")
        with self.assertRaisesRegex(ValueError, "Unsupported JSON number"):
            load_plan(path)

    def test_missing_provenance_and_malformed_metadata_fail(self):
        with self.assertRaisesRegex(ValueError, "versioned catalog"):
            screen_plan(_plan(), {"strategies": []}, DIGEST)
        with self.assertRaisesRegex(ValueError, "catalog SHA-256"):
            screen_plan(_plan(), _catalog(), "")
        with self.assertRaisesRegex(ValueError, "plan_screen"):
            screen_plan(_plan(), _catalog(_strategy("incomplete", {"review_interval_months": 3})), DIGEST)


if __name__ == "__main__":
    unittest.main()
