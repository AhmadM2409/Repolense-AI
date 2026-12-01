"""Sanitized monitoring summaries for offline evaluation artifacts."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from .manifest import _canonical
from .promotion import _validate_report, compare_reports, load_policy

_REASON_CODES = {
    "invalid_report",
    "incompatible_provenance",
    "missing_coverage",
    "quality_regression",
    "quality_threshold",
    "evidence_integrity_failure",
    "zero_tolerance_failure",
    "pass_rate_below_minimum",
}
_ROOT = Path(__file__).parents[2]
_APPROVED_POLICY = _ROOT / "tests" / "fixtures" / "retrieval_promotion.policy.json"
_AGGREGATE_METRICS = {"relevance_score", "faithfulness_score", "overall_score"}
_FAILURE_CATEGORIES = {"missing_expected_evidence", "unexpected_evidence"}


def load_json(path: str | Path) -> dict[str, Any]:
    value = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError("monitoring input must be an object")
    return value


def summarize(
    reports: list[dict[str, Any]],
    decisions: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Summarize compatible reports without exposing source content."""
    if not reports:
        raise ValueError("at least one report is required")
    for report in reports:
        _validate_report(report)
    provenance = {
        (
            report["fixture_sha256"],
            report["scorer_id"],
            report["scorer_version"],
            report["retrieval_mode"],
        )
        for report in reports
    }
    if len(provenance) != 1:
        raise ValueError("monitoring reports have incompatible provenance")
    reports_by_id = {report["report_id"]: report for report in reports}
    decisions = decisions or []
    approved_policy = load_policy(_APPROVED_POLICY)
    for decision in decisions:
        if decision.get("decision") not in {"PASS", "FAIL", "BLOCKED"}:
            raise ValueError("invalid promotion decision")
        body = dict(decision)
        supplied = body.pop("decision_id", None)
        if (
            not isinstance(supplied, str)
            or hashlib.sha256(_canonical(body).encode()).hexdigest() != supplied
        ):
            raise ValueError("promotion decision identity is invalid")
        if (
            decision.get("baseline_report_id") not in reports_by_id
            or decision.get("candidate_report_id") not in reports_by_id
        ):
            raise ValueError("promotion decision is unrelated to monitoring reports")
        if any(code not in _REASON_CODES for code in decision.get("reason_codes", [])):
            raise ValueError("promotion decision contains an unsupported reason code")
        expected = compare_reports(
            reports_by_id[decision["baseline_report_id"]],
            reports_by_id[decision["candidate_report_id"]],
            approved_policy,
        )
        if decision != expected:
            raise ValueError("promotion decision does not match approved policy evaluation")
    records = []
    for report in reports:
        summary = report["summary"]
        records.append(
            {
                "report_id": report["report_id"],
                "manifest_id": report.get("manifest_id"),
                "fixture_sha256": report["fixture_sha256"],
                "scorer_id": report["scorer_id"],
                "scorer_version": report["scorer_version"],
                "retrieval_mode": report["retrieval_mode"],
                "status": report.get("status"),
                "total_cases": summary.get("total_cases"),
                "executed_cases": summary.get("executed_cases"),
                "passed_cases": summary.get("passed_cases"),
                "failed_cases": summary.get("failed_cases"),
                "skipped_cases": summary.get("skipped_cases"),
                "coverage": (
                    summary.get("executed_cases", 0) / summary["total_cases"]
                    if summary.get("total_cases")
                    else None
                ),
                "pass_rate": (
                    summary.get("passed_cases", 0) / summary["executed_cases"]
                    if summary.get("executed_cases")
                    else None
                ),
                "failure_categories": [
                    value
                    for value in report["failure_categories"]
                    if value in _FAILURE_CATEGORIES
                ],
                "aggregate_metrics": {
                    key: report["aggregate_metrics"][key]
                    for key in sorted(_AGGREGATE_METRICS)
                },
                "execution_duration_seconds": None,
                "generation_faithfulness_score": None,
            }
        )
    output = {
        "monitoring_schema_version": 1,
        "provenance": {
            "fixture_sha256": next(iter(provenance))[0],
            "scorer_id": next(iter(provenance))[1],
            "scorer_version": next(iter(provenance))[2],
            "retrieval_mode": next(iter(provenance))[3],
        },
        "runs": records,
        "promotion_decisions": [
            {
                "decision_id": decision.get("decision_id"),
                "decision": decision["decision"],
                "reason_codes": decision.get("reason_codes", []),
                "regression_count": len(decision.get("regressions", [])),
            }
            for decision in decisions
        ],
    }
    output["summary_id"] = hashlib.sha256(_canonical(output).encode()).hexdigest()
    return output
