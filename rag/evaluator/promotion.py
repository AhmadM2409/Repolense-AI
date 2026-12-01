"""Deterministic baseline/candidate comparison and promotion decisions."""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from rag.retriever.revision_keyword import VERSION as KEYWORD_VERSION
from rag.retriever.revision_keyword import rank

from .eval_suite import EvalSuite
from .manifest import (
    RetrievalEvaluationManifest,
    _canonical,
    _check_safe_text,
    sha256_bytes,
)

GATE_SCHEMA_VERSION = 1
POLICY_FIELDS = {
    "schema_version",
    "policy_id",
    "min_pass_rate",
    "max_regressions",
    "max_failed_cases",
    "require_full_coverage",
    "require_evidence_integrity",
    "zero_tolerance_categories",
}


@dataclass(frozen=True)
class PromotionPolicy:
    schema_version: int
    policy_id: str
    min_pass_rate: float
    max_regressions: int
    max_failed_cases: int
    require_full_coverage: bool
    require_evidence_integrity: bool
    zero_tolerance_categories: tuple[str, ...]

    @classmethod
    def from_mapping(cls, raw: dict[str, Any]) -> PromotionPolicy:
        if not isinstance(raw, dict) or set(raw) != POLICY_FIELDS:
            raise ValueError("policy fields are invalid")
        if raw["schema_version"] != 1:
            raise ValueError("unsupported policy schema version")
        _check_safe_text("policy_id", raw["policy_id"])
        rate = raw["min_pass_rate"]
        if isinstance(rate, bool) or not isinstance(rate, (int, float)) or not 0 <= rate <= 1:
            raise ValueError("min_pass_rate must be between 0 and 1")
        for key in ("max_regressions", "max_failed_cases"):
            if isinstance(raw[key], bool) or not isinstance(raw[key], int) or raw[key] < 0:
                raise ValueError(f"{key} must be a non-negative integer")
        for key in ("require_full_coverage", "require_evidence_integrity"):
            if not isinstance(raw[key], bool):
                raise ValueError(f"{key} must be boolean")
        cats = raw["zero_tolerance_categories"]
        if not isinstance(cats, list) or any(not isinstance(item, str) for item in cats):
            raise ValueError("zero_tolerance_categories must be a list of strings")
        for item in cats:
            _check_safe_text("zero_tolerance_category", item)
        return cls(
            raw["schema_version"],
            raw["policy_id"],
            float(rate),
            raw["max_regressions"],
            raw["max_failed_cases"],
            raw["require_full_coverage"],
            raw["require_evidence_integrity"],
            tuple(sorted(set(cats))),
        )

    @property
    def identity(self) -> str:
        payload = {
            "schema_version": self.schema_version,
            "policy_id": self.policy_id,
            "min_pass_rate": self.min_pass_rate,
            "max_regressions": self.max_regressions,
            "max_failed_cases": self.max_failed_cases,
            "require_full_coverage": self.require_full_coverage,
            "require_evidence_integrity": self.require_evidence_integrity,
            "zero_tolerance_categories": list(self.zero_tolerance_categories),
        }
        return sha256_bytes(_canonical(payload).encode())


def load_policy(path: str | Path) -> PromotionPolicy:
    return PromotionPolicy.from_mapping(json.loads(Path(path).read_text(encoding="utf-8")))


def _validate_report(report: dict[str, Any], fixture_path: str | Path | None = None) -> None:
    required = {
        "manifest_id",
        "schema_version",
        "report_id",
        "runner_version",
        "fixture_sha256",
        "retrieval_mode",
        "scorer_id",
        "scorer_version",
        "cases",
        "summary",
        "status",
        "failure_categories",
        "aggregate_metrics",
        "scoring",
        "retrieval_config",
        "code_revision",
    }
    if not isinstance(report, dict) or set(report) != required:
        raise ValueError("evaluation report is missing required provenance")
    if not isinstance(report["report_id"], str):
        raise ValueError("evaluation report identity is invalid")
    body = dict(report)
    supplied = body.pop("report_id")
    if hashlib.sha256(_canonical(body).encode()).hexdigest() != supplied:
        raise ValueError("evaluation report identity does not match contents")
    if report["schema_version"] != 1 or report["retrieval_mode"] != "keyword":
        raise ValueError("unsupported evaluation report schema or mode")
    if not isinstance(report["cases"], list) or not isinstance(report["summary"], dict):
        raise ValueError("evaluation report cases are invalid")
    if any(not isinstance(case, dict) for case in report["cases"]):
        raise ValueError("evaluation report case schema is invalid")
    case_ids = [case.get("case_id") for case in report["cases"]]
    if any(not isinstance(case_id, str) for case_id in case_ids) or len(case_ids) != len(
        set(case_ids)
    ):
        raise ValueError("evaluation report case identifiers are invalid")
    for case in report["cases"]:
        if not isinstance(case.get("passed"), bool) or not isinstance(
            case.get("failure_category"), (str, type(None))
        ):
            raise ValueError("evaluation report case outcome is invalid")
    if report.get("runner_version") != "1" or report.get("status") != "completed":
        raise ValueError("unsupported evaluation runner version")
    scoring = report.get("scoring")
    if (
        not isinstance(scoring, dict)
        or set(scoring) != {"suite", "keyword_version"}
        or scoring.get("suite") != "rag-eval-suite"
    ):
        raise ValueError("unsupported evaluation scoring provenance")
    if report["retrieval_mode"] != "keyword" or scoring.get("keyword_version") != KEYWORD_VERSION:
        raise ValueError("unsupported evaluation configuration")
    config = report.get("retrieval_config")
    if (
        not isinstance(config, dict)
        or set(config) != {"top_k", "max_candidates", "ranking_version", "chunking_version"}
        or isinstance(config.get("top_k"), bool)
        or not isinstance(config.get("top_k"), int)
        or config["top_k"] <= 0
        or isinstance(config.get("max_candidates"), bool)
        or not isinstance(config.get("max_candidates"), int)
        or config["max_candidates"] <= 0
        or config.get("ranking_version") != "bm25-v1"
        or config.get("chunking_version") != "fixture-document-v1"
    ):
        raise ValueError("unsupported ranking configuration")
    root = Path(__file__).parents[2]
    fixture_path = fixture_path or root / "tests" / "fixtures" / "retrieval_quality.json"
    manifest_path = root / "tests" / "fixtures" / "retrieval_quality.manifest.json"
    try:
        fixture_bytes = Path(fixture_path).read_bytes()
        fixture = json.loads(fixture_bytes)
        approved_manifest = json.loads(manifest_path.read_bytes())
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("verified evaluation fixture is unavailable") from exc
    if sha256_bytes(fixture_bytes) != report["fixture_sha256"]:
        raise ValueError("evaluation report fixture identity is not verified")
    manifest_raw = dict(approved_manifest)
    manifest_raw["retrieval_config"] = report["retrieval_config"]
    manifest_raw["manifest_id"] = report["manifest_id"]
    manifest = RetrievalEvaluationManifest.from_mapping(manifest_raw)
    if (
        manifest.schema_version != report["schema_version"]
        or manifest.fixture_sha256 != report["fixture_sha256"]
        or manifest.retrieval_mode != report["retrieval_mode"]
        or manifest.scorer_id != report["scorer_id"]
        or manifest.scorer_version != report["scorer_version"]
        or manifest.code_revision != report["code_revision"]
    ):
        raise ValueError("evaluation report manifest provenance is inconsistent")
    queries = {item["id"]: item for item in fixture.get("queries", [])}
    documents = fixture.get("documents", {})
    if {case["case_id"] for case in report["cases"]} != set(queries):
        raise ValueError("evaluation report case set does not match verified fixture")
    passed = failed = 0
    expected_failures: set[str] = set()
    positive_metrics: list[dict[str, float]] = []
    suite = EvalSuite()
    for case in report["cases"]:
        expected_case_keys = {
            "case_id", "category", "mode", "expected_evidence_ids",
            "actual_evidence_ids", "missing_evidence_ids",
            "unexpected_evidence_ids", "metrics", "passed", "failure_category",
        }
        if not isinstance(case, dict) or set(case) != expected_case_keys:
            raise ValueError("evaluation report case schema is invalid")
        fixture_case = queries[case["case_id"]]
        expected = fixture_case.get("relevant", [])
        if case["category"] != fixture_case.get("category") or case["mode"] != "keyword":
            raise ValueError("evaluation report case labels contradict fixture")
        if case.get("expected_evidence_ids") != expected:
            raise ValueError("evaluation report expected evidence contradicts fixture")
        actual = case.get("actual_evidence_ids")
        if not isinstance(actual, list) or any(item not in documents for item in actual):
            raise ValueError("evaluation report contains unknown evidence")
        top_k = int(config.get("top_k", 10))
        max_candidates = int(config.get("max_candidates", top_k))
        ordered, _ = rank(
            list(documents.items()),
            queries[case["case_id"]]["query"],
            max_candidates * 1000,
        )
        recomputed_actual = [path for path, _score in ordered[:max_candidates]][:top_k]
        if actual != recomputed_actual:
            raise ValueError(
                "evaluation report retrieval evidence does not match deterministic runner"
            )
        missing = sorted(set(expected) - set(actual))
        # The evaluator treats extra candidates as permitted for positive cases.
        # It records unexpected evidence only for negative/no-answer cases.
        unexpected = sorted(set(actual) - set(expected)) if not expected else []
        if set(case.get("missing_evidence_ids", [])) != set(missing) or set(
            case.get("unexpected_evidence_ids", [])
        ) != set(unexpected):
            raise ValueError("evaluation report evidence accounting is inconsistent")
        expected_passed = not missing if expected else not actual
        expected_category = None
        if not expected_passed:
            expected_category = "missing_expected_evidence" if expected else "unexpected_evidence"
        if case.get("passed") != expected_passed:
            raise ValueError("evaluation report outcome contradicts evidence")
        if case.get("failure_category") != expected_category:
            raise ValueError("evaluation report failure category contradicts evidence")
        if expected_passed:
            passed += 1
        else:
            failed += 1
            expected_failures.add(expected_category)
        metrics = case.get("metrics")
        metric_keys = {"relevance_score", "faithfulness_score", "overall_score"}
        if (
            not isinstance(metrics, dict)
            or set(metrics) != metric_keys
            or any(
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(value)
                for value in metrics.values()
            )
        ):
            raise ValueError("evaluation report metrics are invalid")
        chunks = [{"id": path, "path": path, "text": documents[path]} for path in actual]
        measured = suite.run(fixture_case["query"], chunks, "")
        expected_metrics = {
            "relevance_score": measured.relevance_score,
            "faithfulness_score": measured.faithfulness_score,
            "overall_score": measured.overall_score,
        }
        if any(abs(float(metrics[key]) - value) > 1e-12 for key, value in expected_metrics.items()):
            raise ValueError("evaluation report metrics do not match deterministic scorer")
        if expected:
            positive_metrics.append(expected_metrics)
    summary = report["summary"]
    required_summary = {
        "total_cases",
        "executed_cases",
        "passed_cases",
        "failed_cases",
        "skipped_cases",
        "infrastructure_failures",
    }
    if (
        set(summary) != required_summary
        or any(
            isinstance(summary[key], bool)
            or not isinstance(summary[key], int)
            or summary[key] < 0
            for key in required_summary
        )
        or summary["total_cases"] != len(queries)
    ):
        raise ValueError("evaluation report summary is invalid")
    if summary["executed_cases"] + summary["skipped_cases"] != summary["total_cases"]:
        raise ValueError("evaluation report execution totals are inconsistent")
    if summary["passed_cases"] != passed or summary["failed_cases"] != failed:
        raise ValueError("evaluation report summary contradicts case outcomes")
    if summary["infrastructure_failures"] != 0 or summary["skipped_cases"] != 0:
        raise ValueError("evaluation report coverage is invalid")
    if not isinstance(report["failure_categories"], list) or report[
        "failure_categories"
    ] != sorted(expected_failures):
        raise ValueError("evaluation report failure categories are invalid")
    aggregate = report["aggregate_metrics"]
    metric_keys = {"relevance_score", "faithfulness_score", "overall_score"}
    if not isinstance(aggregate, dict) or set(aggregate) != metric_keys or not positive_metrics:
        raise ValueError("evaluation report aggregate metrics are invalid")
    expected_aggregate = {
        key: sum(item[key] for item in positive_metrics) / len(positive_metrics)
        for key in metric_keys
    }
    if any(
        isinstance(aggregate[key], bool)
        or not isinstance(aggregate[key], (int, float))
        or not math.isfinite(aggregate[key])
        or abs(float(aggregate[key]) - expected_aggregate[key]) > 1e-12
        for key in metric_keys
    ):
        raise ValueError("evaluation report aggregate metrics contradict cases")


def compare_reports(
    baseline: dict[str, Any], candidate: dict[str, Any], policy: PromotionPolicy
) -> dict[str, Any]:
    """Return PASS, FAIL, or BLOCKED without mutating either report."""
    try:
        _validate_report(baseline)
        _validate_report(candidate)
    except ValueError as exc:
        return _decision("BLOCKED", ["invalid_report"], policy, baseline, candidate, str(exc))
    compatibility = {
        "fixture_sha256": baseline.get("fixture_sha256") == candidate.get("fixture_sha256"),
        "scorer": (baseline.get("scorer_id"), baseline.get("scorer_version"))
        == (candidate.get("scorer_id"), candidate.get("scorer_version")),
        "retrieval_mode": baseline.get("retrieval_mode") == candidate.get("retrieval_mode"),
        "case_set": {c["case_id"] for c in baseline["cases"]}
        == {c["case_id"] for c in candidate["cases"]},
        "schema_version": baseline["schema_version"] == candidate["schema_version"],
        "runner_version": baseline["runner_version"] == candidate["runner_version"],
        "code_revision": baseline["code_revision"] == candidate["code_revision"],
        "ranking_provenance": (
            baseline["retrieval_config"].get("ranking_version"),
            baseline["retrieval_config"].get("chunking_version"),
            baseline["scoring"],
        ) == (
            candidate["retrieval_config"].get("ranking_version"),
            candidate["retrieval_config"].get("chunking_version"),
            candidate["scoring"],
        ),
    }
    if not all(compatibility.values()):
        return _decision(
            "BLOCKED", ["incompatible_provenance"], policy, baseline, candidate, compatibility
        )
    before = {case["case_id"]: case for case in baseline["cases"]}
    after = {case["case_id"]: case for case in candidate["cases"]}
    regressions = sorted(
        case_id for case_id in before if before[case_id]["passed"] and not after[case_id]["passed"]
    )
    categories = sorted(
        {case["failure_category"] for case in candidate["cases"] if case["failure_category"]}
    )
    summary = candidate["summary"]
    total = summary.get("total_cases", 0)
    passed = summary.get("passed_cases", 0)
    reasons = []
    if (
        policy.require_full_coverage
        and summary.get("skipped_cases", 0)
        or summary.get("infrastructure_failures", 0)
    ):
        reasons.append("missing_coverage")
    if regressions:
        reasons.append("quality_regression")
    if (
        len(regressions) > policy.max_regressions
        or summary.get("failed_cases", 0) > policy.max_failed_cases
    ):
        reasons.append("quality_threshold")
    if policy.require_evidence_integrity and any(
        category == "evidence_integrity" for category in categories
    ):
        reasons.append("evidence_integrity_failure")
    if set(categories) & set(policy.zero_tolerance_categories):
        reasons.append("zero_tolerance_failure")
    if total <= 0 or passed / total < policy.min_pass_rate:
        reasons.append("pass_rate_below_minimum")
    decision = "FAIL" if reasons else "PASS"
    return _decision(
        decision, sorted(set(reasons)), policy, baseline, candidate, compatibility, regressions
    )


def _decision(status, reasons, policy, baseline, candidate, detail, regressions=None):
    payload = {
        "gate_schema_version": GATE_SCHEMA_VERSION,
        "policy_id": policy.identity,
        "baseline_report_id": baseline.get("report_id") if isinstance(baseline, dict) else None,
        "candidate_report_id": candidate.get("report_id") if isinstance(candidate, dict) else None,
        "comparability": detail if isinstance(detail, dict) else {"valid": False},
        "regressions": regressions or [],
        "failed_requirements": sorted(set(reasons)),
        "decision": status,
        "reason_codes": sorted(set(reasons)),
    }
    payload["decision_id"] = hashlib.sha256(_canonical(payload).encode()).hexdigest()
    return payload
