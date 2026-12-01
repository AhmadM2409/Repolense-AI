"""Deterministic offline drift analysis and rollback verification."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from .manifest import _canonical
from .monitoring import summarize
from .offline_runner import run_evaluation
from .promotion import PromotionPolicy, _validate_report, compare_reports, load_policy

_ROOT = Path(__file__).parents[2]
_APPROVED_MANIFEST = _ROOT / "tests" / "fixtures" / "retrieval_quality.manifest.json"
_APPROVED_FIXTURE = _ROOT / "tests" / "fixtures" / "retrieval_quality.json"
_APPROVED_REPORT = _ROOT / "tests" / "fixtures" / "baselines" / "retrieval_keyword_v1.json"
_APPROVED_POLICY = _ROOT / "tests" / "fixtures" / "retrieval_promotion.policy.json"


def analyze_drift(
    baseline: dict[str, Any], candidate: dict[str, Any], policy: PromotionPolicy
) -> dict[str, Any]:
    """Classify comparable candidate quality relative to the approved baseline."""
    decision = compare_reports(baseline, candidate, policy)
    if decision["decision"] == "BLOCKED":
        result = {
            "drift_schema_version": 1,
            "status": "BLOCKED",
            "baseline_report_id": baseline.get("report_id") if isinstance(baseline, dict) else None,
            "candidate_report_id": (
                candidate.get("report_id") if isinstance(candidate, dict) else None
            ),
            "promotion_decision": "BLOCKED",
            "reason_codes": decision.get("reason_codes", []),
            "regressions": [],
            "metrics": {
                "baseline_pass_rate": None,
                "candidate_pass_rate": None,
                "pass_rate_delta": None,
                "baseline_coverage": None,
                "candidate_coverage": None,
                "failed_case_delta": None,
            },
        }
        result["drift_id"] = hashlib.sha256(_canonical(result).encode()).hexdigest()
        return result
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
            "pass_rate_delta": _delta(_rate(candidate_summary), _rate(base_summary)),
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
    try:
        approved = json.loads(_APPROVED_REPORT.read_text(encoding="utf-8"))
        _validate_report(approved)
    except (OSError, ValueError, TypeError, json.JSONDecodeError) as exc:
        result = {
            "drift_schema_version": 1,
            "status": "BLOCKED",
            "reason_codes": ["invalid_history"],
            "detail": str(exc),
        }
        result["drift_id"] = hashlib.sha256(_canonical(result).encode()).hexdigest()
        return result
    observations = [analyze_drift(approved, current, policy) for current in reports]
    monitoring_id = None
    monitoring_blocked = False
    if not any(item["status"] == "BLOCKED" for item in observations):
        try:
            monitoring_id = summarize(reports)["summary_id"]
        except (OSError, ValueError, TypeError, json.JSONDecodeError):
            monitoring_blocked = True
    result = {
        "drift_schema_version": 1,
        "status": "BLOCKED"
        if monitoring_blocked or any(item["status"] == "BLOCKED" for item in observations)
        else "STABLE",
        "ordering": "provided_order",
        "observations": observations,
        "monitoring_summary_id": monitoring_id,
    }
    if result["status"] != "BLOCKED" and any(
        item["status"] == "REGRESSION" for item in observations
    ):
        result["status"] = "REGRESSION"
    result["drift_id"] = hashlib.sha256(_canonical(result).encode()).hexdigest()
    return result


def verify_rollback(
    approved: dict[str, Any], rejected: dict[str, Any], policy: PromotionPolicy
) -> dict[str, Any]:
    """Verify rejected-candidate to approved-reference transition offline."""
    _validate_report(approved)
    _validate_report(rejected)
    if policy.identity != load_policy(_APPROVED_POLICY).identity:
        raise ValueError("rollback policy is not the approved policy")
    trusted = json.loads(_APPROVED_REPORT.read_text(encoding="utf-8"))
    _validate_report(trusted)
    if approved.get("report_id") != trusted.get("report_id"):
        raise ValueError("rollback reference is not the approved baseline")
    rejection = compare_reports(approved, rejected, policy)
    if rejection["decision"] != "FAIL":
        raise ValueError("rollback drill requires a candidate rejected by policy")
    restored_report = run_evaluation(_APPROVED_MANIFEST, _APPROVED_FIXTURE).report
    restored = compare_reports(approved, restored_report, policy)
    if restored["decision"] != "PASS":
        raise ValueError("approved rollback reference did not pass its own policy")
    if restored_report["report_id"] != approved["report_id"]:
        raise ValueError("approved rollback re-execution identity mismatch")
    result = {
        "rollback_schema_version": 1,
        "status": "VERIFIED",
        "rejected_report_id": rejected["report_id"],
        "approved_reference_id": approved["report_id"],
        "rejection_decision": rejection["decision"],
        "rollback_decision": restored["decision"],
        "restored_report_id": restored_report["report_id"],
        "production_action": "none",
    }
    result["rollback_id"] = hashlib.sha256(_canonical(result).encode()).hexdigest()
    return result


def _rate(summary: dict[str, Any]) -> float | None:
    executed = summary.get("executed_cases", 0)
    return summary.get("passed_cases", 0) / executed if executed else None


def _delta(candidate: float | None, baseline: float | None) -> float | None:
    if candidate is None or baseline is None:
        return None
    return candidate - baseline


def _coverage(summary: dict[str, Any]) -> float | None:
    total = summary.get("total_cases", 0)
    return summary.get("executed_cases", 0) / total if total else None
