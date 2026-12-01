"""Deterministic offline drift analysis and rollback verification."""

from __future__ import annotations

import hashlib
from typing import Any

from .manifest import _canonical
from .monitoring import summarize
from .promotion import PromotionPolicy, _validate_report, compare_reports


def analyze_drift(
    baseline: dict[str, Any], candidate: dict[str, Any], policy: PromotionPolicy
) -> dict[str, Any]:
    """Classify comparable candidate quality relative to the approved baseline."""
    decision = compare_reports(baseline, candidate, policy)
    if decision["decision"] == "BLOCKED":
        status = "BLOCKED"
    elif decision["decision"] == "FAIL":
        status = "REGRESSION"
    else:
        status = "STABLE"
    base_summary = baseline.get("summary", {})
    candidate_summary = candidate.get("summary", {})
    result = {
        "drift_schema_version": 1,
        "status": status,
        "baseline_report_id": baseline.get("report_id"),
        "candidate_report_id": candidate.get("report_id"),
        "promotion_decision": decision["decision"],
        "reason_codes": decision.get("reason_codes", []),
        "regressions": decision.get("regressions", []),
        "metrics": {
            "baseline_pass_rate": _rate(base_summary),
            "candidate_pass_rate": _rate(candidate_summary),
            "pass_rate_delta": _rate(candidate_summary) - _rate(base_summary),
            "baseline_coverage": _coverage(base_summary),
            "candidate_coverage": _coverage(candidate_summary),
            "failed_case_delta": candidate_summary.get("failed_cases", 0)
            - base_summary.get("failed_cases", 0),
        },
    }
    result["drift_id"] = hashlib.sha256(_canonical(result).encode()).hexdigest()
    return result


def compare_history(reports: list[dict[str, Any]], policy: PromotionPolicy) -> dict[str, Any]:
    """Summarize an explicitly ordered, provenance-compatible history."""
    if len(reports) < 2:
        return {"status": "INSUFFICIENT_DATA", "observations": len(reports)}
    for report in reports:
        _validate_report(report)
    monitoring = summarize(reports)
    observations = []
    for previous, current in zip(reports, reports[1:], strict=False):
        observations.append(analyze_drift(previous, current, policy))
    result = {
        "drift_schema_version": 1,
        "status": "BLOCKED"
        if any(item["status"] == "BLOCKED" for item in observations)
        else "STABLE",
        "ordering": "provided_order",
        "observations": observations,
        "monitoring_summary_id": monitoring["summary_id"],
    }
    if any(item["status"] == "REGRESSION" for item in observations):
        result["status"] = "REGRESSION"
    result["drift_id"] = hashlib.sha256(_canonical(result).encode()).hexdigest()
    return result


def verify_rollback(
    approved: dict[str, Any], rejected: dict[str, Any], policy: PromotionPolicy
) -> dict[str, Any]:
    """Verify rejected-candidate to approved-reference transition offline."""
    _validate_report(approved)
    _validate_report(rejected)
    rejection = compare_reports(approved, rejected, policy)
    if rejection["decision"] != "FAIL":
        raise ValueError("rollback drill requires a candidate rejected by policy")
    restored = compare_reports(approved, approved, policy)
    if restored["decision"] != "PASS":
        raise ValueError("approved rollback reference did not pass its own policy")
    result = {
        "rollback_schema_version": 1,
        "status": "VERIFIED",
        "rejected_report_id": rejected["report_id"],
        "approved_reference_id": approved["report_id"],
        "rejection_decision": rejection["decision"],
        "rollback_decision": restored["decision"],
        "production_action": "none",
    }
    result["rollback_id"] = hashlib.sha256(_canonical(result).encode()).hexdigest()
    return result


def _rate(summary: dict[str, Any]) -> float | None:
    executed = summary.get("executed_cases", 0)
    return summary.get("passed_cases", 0) / executed if executed else None


def _coverage(summary: dict[str, Any]) -> float | None:
    total = summary.get("total_cases", 0)
    return summary.get("executed_cases", 0) / total if total else None
