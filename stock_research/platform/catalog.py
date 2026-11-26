"""Load and verify the versioned local strategy catalog."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import date
from pathlib import Path, PurePosixPath
from urllib.parse import urlsplit


CATALOG_PATH = Path(__file__).with_name("strategies.json")
ASSET_CLASSES = frozenset({
    "global_equity", "us_equity", "ex_us_equity", "developed_quality_equity", "gbp_hedged_bond",
})
REVIEW_INTERVALS_MONTHS = frozenset({1, 3, 12})
_IDENTIFIER = re.compile(r"[a-z][a-z0-9_]*\Z")
_VERSION = re.compile(r"(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\Z")
_SOURCE_ROLES = {
    "peer_reviewed", "author_research", "institutional_research", "index_methodology",
    "discovery", "implementation_reference", "code_license", "project_evidence", "broker_documentation",
}
_STATES = {"protocol_draft", "deferred", "legacy_exploratory_negative"}
_BROKER_STATES = {"public_listing_check_only", "unverified", "out_of_scope"}
_TEXT_FIELDS = ("name", "mechanism", "rule", "market", "frequency", "data_cost", "capital_required", "friction")


def _unique_mapping(items):
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError(f"Duplicate JSON key: {key}")
        result[key] = value
    return result


def _mapping(value, label):
    if not isinstance(value, dict):
        raise ValueError(f"{label} must be an object.")
    return value


def _text(record, key, label):
    value = record.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label}.{key} must be nonempty text.")
    return value


def _choice(record, key, allowed, label):
    value = _text(record, key, label)
    if value not in allowed:
        raise ValueError(f"{label}.{key} has unsupported value: {value}")
    return value


def _references(value, sources, label, *, required):
    if not isinstance(value, list) or (required and not value):
        raise ValueError(f"{label} must contain a list of source identifiers.")
    if any(not isinstance(key, str) or key not in sources for key in value):
        raise ValueError(f"{label} contains an unknown source identifier.")
    if len(set(value)) != len(value):
        raise ValueError(f"{label} contains a duplicate source identifier.")
    return {sources[key]["role"] for key in value}


def _validate_sources(sources):
    if not sources:
        raise ValueError("The catalog needs sources.")
    for key, specification in sources.items():
        if not _IDENTIFIER.fullmatch(key):
            raise ValueError(f"Invalid source identifier: {key}")
        source = _mapping(specification, key)
        role = _choice(source, "role", _SOURCE_ROLES, key)
        _text(source, "title", key)
        if role == "project_evidence":
            path = _text(source, "path", key)
            parts = PurePosixPath(path)
            if parts.is_absolute() or ".." in parts.parts or "\\" in path or ":" in path:
                raise ValueError(f"{key}.path must be relative to stock_research.")
        else:
            url = urlsplit(_text(source, "url", key))
            if url.scheme != "https" or not url.hostname or url.username or url.password:
                raise ValueError(f"{key}.url must be a public HTTPS reference without embedded credentials.")
        if role == "code_license":
            _text(source, "license", key)


def plan_screen_metadata(row, identifier, state) -> dict | None:
    """Validate and normalize optional strategy inputs to the plan screen."""
    if "plan_screen" not in row:
        return None
    if state != "protocol_draft":
        raise ValueError(f"{identifier} cannot be screened in state {state}.")
    label = f"{identifier}.plan_screen"
    metadata = _mapping(row["plan_screen"], label)
    expected = {"review_interval_months", "max_target_equity_pct", "required_asset_classes"}
    if metadata.keys() != expected:
        raise ValueError(f"{label} must contain {', '.join(sorted(expected))}.")
    interval = metadata["review_interval_months"]
    if type(interval) is not int or interval not in REVIEW_INTERVALS_MONTHS:
        raise ValueError(f"{label}.review_interval_months must be 1, 3, or 12.")
    equity = metadata["max_target_equity_pct"]
    if type(equity) is not int or not 0 <= equity <= 100:
        raise ValueError(f"{label}.max_target_equity_pct must be an integer from 0 to 100.")
    assets = metadata["required_asset_classes"]
    if not isinstance(assets, list) or not assets or any(type(asset) is not str or asset not in ASSET_CLASSES for asset in assets):
        raise ValueError(f"{label}.required_asset_classes must list supported asset classes.")
    if len(set(assets)) != len(assets):
        raise ValueError(f"{label}.required_asset_classes contains a duplicate.")
    return {"review_interval_months": interval, "max_target_equity_pct": equity,
            "required_asset_classes": sorted(assets)}


def _validate_strategy(item, sources):
    row = _mapping(item, "strategy")
    identifier = _text(row, "id", "strategy")
    if not _IDENTIFIER.fullmatch(identifier):
        raise ValueError(f"Invalid strategy identifier: {identifier}")
    if not _VERSION.fullmatch(_text(row, "rule_version", identifier)):
        raise ValueError(f"{identifier}.rule_version must be major.minor.patch.")
    state = _choice(row, "state", _STATES, identifier)
    priority = row.get("priority")
    if state == "protocol_draft":
        if type(priority) is not int or priority < 1:
            raise ValueError(f"{identifier} needs a positive shortlist priority.")
    elif priority is not None:
        raise ValueError(f"{identifier} cannot have a shortlist priority in state {state}.")
    plan_screen_metadata(row, identifier, state)
    for field in _TEXT_FIELDS:
        _text(row, field, identifier)
    risks = row.get("failure_risks")
    if not isinstance(risks, list) or not risks or any(not isinstance(risk, str) or not risk.strip() for risk in risks):
        raise ValueError(f"{identifier}.failure_risks needs at least one nonempty risk.")

    evidence = _mapping(row.get("evidence"), f"{identifier}.evidence")
    grade = _choice(evidence, "grade", {"E1", "E2", "E3"}, f"{identifier}.evidence")
    _text(evidence, "scope", f"{identifier}.evidence")
    roles = _references(evidence.get("sources"), sources, f"{identifier}.evidence.sources", required=True)
    if grade == "E1" and "peer_reviewed" not in roles:
        raise ValueError(f"{identifier} needs a peer-reviewed source for E1.")
    if grade == "E2" and not roles & {"peer_reviewed", "author_research", "institutional_research"}:
        raise ValueError(f"{identifier} needs an original research source for E2.")

    broker = _mapping(row.get("trading_212"), f"{identifier}.trading_212")
    broker_state = _choice(broker, "status", _BROKER_STATES, f"{identifier}.trading_212")
    _text(broker, "notes", f"{identifier}.trading_212")
    broker_roles = _references(broker.get("sources"), sources, f"{identifier}.trading_212.sources",
                               required=broker_state == "public_listing_check_only")
    if broker_roles - {"broker_documentation"}:
        raise ValueError(f"{identifier}.trading_212.sources must be broker documentation.")
    code = _mapping(row.get("code"), f"{identifier}.code")
    _text(code, "approach", f"{identifier}.code")
    _text(code, "project_license_status", f"{identifier}.code")
    _references(code.get("reference_sources"), sources, f"{identifier}.code.reference_sources", required=False)
    return identifier, priority


def parse_catalog(payload: bytes) -> dict:
    catalog = _mapping(json.loads(payload.decode("utf-8"), object_pairs_hook=_unique_mapping), "catalog")
    if type(catalog.get("schema_version")) is not int or catalog["schema_version"] != 1:
        raise ValueError("Unsupported catalog schema version.")
    if not _VERSION.fullmatch(_text(catalog, "catalog_version", "catalog")):
        raise ValueError("catalog.catalog_version must be major.minor.patch.")
    reviewed = _text(catalog, "reviewed_on", "catalog")
    if date.fromisoformat(reviewed).isoformat() != reviewed:
        raise ValueError("catalog.reviewed_on must be YYYY-MM-DD.")
    sources = _mapping(catalog.get("sources"), "catalog.sources")
    _validate_sources(sources)
    rows = catalog.get("strategies")
    if not isinstance(rows, list) or not rows:
        raise ValueError("The strategy catalog must have entries.")
    identities, priorities = set(), set()
    for row in rows:
        identifier, priority = _validate_strategy(row, sources)
        if identifier in identities:
            raise ValueError(f"Duplicate strategy identifier: {identifier}")
        if priority is not None and priority in priorities:
            raise ValueError(f"Duplicate strategy priority: {priority}")
        identities.add(identifier)
        if priority is not None:
            priorities.add(priority)
    return catalog


def load_catalog(path: Path = CATALOG_PATH) -> tuple[dict, str]:
    payload = path.read_bytes()
    return parse_catalog(payload), hashlib.sha256(payload).hexdigest()
