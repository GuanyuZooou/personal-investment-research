"""Screen a GBP plan against documented structural strategy constraints."""

from __future__ import annotations

import json
import re
from decimal import Decimal, DecimalException
from pathlib import Path

from .catalog import ASSET_CLASSES, REVIEW_INTERVALS_MONTHS, plan_screen_metadata


_REQUIRED_FIELDS = {
    "schema_version", "currency", "initial_gbp", "monthly_contribution_gbp", "horizon_months",
    "minimum_review_interval_months", "maximum_target_equity_pct", "allowed_asset_classes",
}
_OPTIONAL_FIELDS = {"maximum_drawdown_pct"}
_SHA256 = re.compile(r"[0-9a-f]{64}\Z")
_PENDING_CHECKS = {
    "market_data": "unverified",
    "execution_costs": "unverified",
    "account_eligibility": "unverified",
    "funding_feasibility": "unassessed",
    "horizon_fit": "unassessed",
    "drawdown_fit": "unassessed",
    "performance_for_plan": "not_evaluated",
}


def _decimal(value, label: str, *, upper: int | None = None) -> Decimal:
    if type(value) not in (int, float, Decimal, str):
        raise ValueError(f"{label} must be a decimal number.")
    try:
        number = Decimal(str(value))
    except DecimalException as error:
        raise ValueError(f"{label} must be a decimal number.") from error
    if not number.is_finite() or number < 0 or (upper is not None and number > upper):
        raise ValueError(f"{label} must be finite and nonnegative" + (f", with a maximum of {upper}." if upper else "."))
    return number


def _decimal_text(value: Decimal) -> str:
    if not value:
        return "0"
    if not -40 <= value.adjusted() <= 40:
        return str(value)
    rendered = format(value, "f")
    return rendered.rstrip("0").rstrip(".") if "." in rendered else rendered


def _asset_classes(value, label: str) -> list[str]:
    if not isinstance(value, list) or not value:
        raise ValueError(f"{label} must be a nonempty list of supported asset classes.")
    if any(not isinstance(item, str) or item not in ASSET_CLASSES for item in value):
        raise ValueError(f"{label} contains an unsupported asset class. GBP cash is implicit.")
    if len(value) != len(set(value)):
        raise ValueError(f"{label} contains a duplicate asset class.")
    return sorted(value)


def _review_interval(value, label: str) -> int:
    if type(value) is not int or value not in REVIEW_INTERVALS_MONTHS:
        raise ValueError(f"{label} must use a supported whole-month review interval.")
    return value


def _normalize_plan(plan: dict) -> dict:
    if not isinstance(plan, dict) or any(not isinstance(key, str) for key in plan):
        raise ValueError("The plan must be a JSON object with text keys.")
    unknown = plan.keys() - _REQUIRED_FIELDS - _OPTIONAL_FIELDS
    missing = _REQUIRED_FIELDS - plan.keys()
    if unknown:
        raise ValueError(f"Unknown plan fields ({', '.join(sorted(unknown))}).")
    if missing:
        raise ValueError(f"Missing plan fields ({', '.join(sorted(missing))}).")
    if type(plan["schema_version"]) is not int or plan["schema_version"] != 1:
        raise ValueError("Unsupported plan schema version.")
    if plan["currency"] != "GBP":
        raise ValueError("This plan schema supports GBP.")
    initial = _decimal(plan["initial_gbp"], "initial_gbp")
    monthly = _decimal(plan["monthly_contribution_gbp"], "monthly_contribution_gbp")
    if not initial and not monthly:
        raise ValueError("Initial capital or the monthly contribution must be positive.")
    horizon = plan["horizon_months"]
    if type(horizon) is not int or horizon <= 0:
        raise ValueError("horizon_months must be a positive integer.")
    drawdown = plan.get("maximum_drawdown_pct")
    if drawdown is not None:
        drawdown = _decimal_text(_decimal(drawdown, "maximum_drawdown_pct", upper=100))
    return {
        "schema_version": 1, "currency": "GBP",
        "initial_gbp": _decimal_text(initial), "monthly_contribution_gbp": _decimal_text(monthly),
        "horizon_months": horizon,
        "minimum_review_interval_months": _review_interval(plan["minimum_review_interval_months"],
                                                          "minimum_review_interval_months"),
        "maximum_target_equity_pct": _decimal_text(_decimal(plan["maximum_target_equity_pct"],
                                                            "maximum_target_equity_pct", upper=100)),
        "allowed_asset_classes": _asset_classes(plan["allowed_asset_classes"], "allowed_asset_classes"),
        "maximum_drawdown_pct": drawdown,
    }


def _unique_mapping(pairs):
    fields = {}
    for key, value in pairs:
        if key in fields:
            raise ValueError(f"Duplicate plan JSON key {key}.")
        fields[key] = value
    return fields


def _invalid_constant(value):
    raise ValueError(f"Unsupported JSON number {value}.")


def load_plan(path: Path) -> dict:
    """Load and normalize a version 1 plan from a local UTF-8 JSON file."""
    plan = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=_unique_mapping,
                      parse_float=Decimal, parse_constant=_invalid_constant)
    return _normalize_plan(plan)


def _criteria(normalized_plan, metadata):
    minimum_interval = normalized_plan["minimum_review_interval_months"]
    maximum_equity = normalized_plan["maximum_target_equity_pct"]
    allowed = normalized_plan["allowed_asset_classes"]
    required = metadata["required_asset_classes"]
    missing_assets = sorted(set(required) - set(allowed))
    checks = (
        (metadata["review_interval_months"] >= minimum_interval,
         "review_interval_meets_plan", "review_required_too_often",
         {"minimum_plan_interval_months": minimum_interval, "strategy_interval_months": metadata["review_interval_months"]}),
        (metadata["max_target_equity_pct"] <= Decimal(maximum_equity),
         "target_equity_within_plan_cap", "target_equity_above_plan_cap",
         {"maximum_plan_target_equity_pct": maximum_equity,
          "strategy_max_target_equity_pct": metadata["max_target_equity_pct"]}),
        (not missing_assets, "required_asset_classes_allowed", "asset_classes_outside_plan",
         {"plan_allowed_asset_classes": list(allowed), "strategy_required_asset_classes": list(required),
          "required_but_unavailable": missing_assets}),
    )
    passed, failed = [], []
    for meets_constraint, pass_code, fail_code, limits in checks:
        if meets_constraint:
            passed.append({"code": pass_code} | limits)
        else:
            failed.append({"code": fail_code} | limits)
    return passed, failed


def screen_plan(plan: dict, catalog: dict, catalog_sha256: str) -> dict:
    """Apply structural screens in catalog order using a validated catalog."""
    normalized = _normalize_plan(plan)
    if not isinstance(catalog, dict) or not isinstance(catalog.get("strategies"), list):
        raise ValueError("A validated catalog with a strategy list is required for plan screening.")
    version = catalog.get("catalog_version")
    if not isinstance(version, str) or not version.strip():
        raise ValueError("A versioned catalog is required for plan screening.")
    if not isinstance(catalog_sha256, str) or not _SHA256.fullmatch(catalog_sha256):
        raise ValueError("A catalog SHA-256 digest is required for plan screening.")

    matched, excluded = [], []
    for strategy in catalog["strategies"]:
        state = strategy["state"]
        row = {
            "id": strategy["id"], "name": strategy["name"], "rule_version": strategy["rule_version"],
            "catalog_state": state, "evidence_grade": strategy["evidence"]["grade"],
            "evidence_scope": strategy["evidence"]["scope"],
        }
        if state != "protocol_draft":
            excluded.append(row | {"status": "excluded", "reasons": [{"code": "catalog_state_excluded"}]})
            continue
        metadata = plan_screen_metadata(strategy, strategy["id"], state)
        if metadata is None:
            excluded.append(row | {"status": "unscreenable", "reasons": [{"code": "screen_metadata_missing"}]})
            continue
        matched_reasons, exclusion_reasons = _criteria(normalized, metadata)
        row["plan_screen"] = metadata
        if exclusion_reasons:
            excluded.append(row | {"status": "excluded", "reasons": exclusion_reasons})
        else:
            matched.append(row | {"status": "research_candidate", "match_reasons": matched_reasons,
                                  "pending_checks": _PENDING_CHECKS.copy()})

    return {
        "schema_version": 1, "decision_type": "structural_fit_only",
        "catalog_version": version, "catalog_sha256": catalog_sha256, "plan": normalized,
        "recommendation_status": "unavailable", "pending_checks": _PENDING_CHECKS.copy(),
        "matched": matched, "excluded": excluded,
    }
