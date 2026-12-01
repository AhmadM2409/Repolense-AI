"""Deterministic, offline retrieval evaluation runner.

The runner deliberately supports the in-memory keyword contract only. Semantic
and hybrid modes require a verified PostgreSQL index and are reported as
unsupported rather than silently substituted with keyword retrieval.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from rag.retriever.revision_keyword import VERSION, rank

from .eval_suite import EvalSuite
from .manifest import RetrievalEvaluationManifest, _canonical, load_manifest


@dataclass(frozen=True)
class EvaluationReport:
    """Sanitized report with deterministic canonical identity."""

    report: dict[str, Any]

    @property
    def report_id(self) -> str:
        return self.report["report_id"]

    def to_json(self) -> str:
        return json.dumps(self.report, sort_keys=True, indent=2, ensure_ascii=True) + "\n"


def _fixture(path: str | Path | bytes) -> dict[str, Any]:
    value = json.loads(path if isinstance(path, bytes) else Path(path).read_bytes())
    if not isinstance(value, dict) or not isinstance(value.get("documents"), dict):
        raise ValueError("fixture must contain documents")
    if not isinstance(value.get("queries"), list):
        raise ValueError("fixture must contain queries")
    documents = value["documents"]
    if any(not isinstance(k, str) or not isinstance(v, str) for k, v in documents.items()):
        raise ValueError("fixture documents must be text keyed by path")
    return value


def _canonical_report(payload: dict[str, Any]) -> str:
    return _canonical(payload)


def _base(manifest: RetrievalEvaluationManifest) -> dict[str, Any]:
    return {
        "manifest_id": manifest.manifest_id,
        "schema_version": manifest.schema_version,
        "fixture_sha256": manifest.fixture_sha256,
        "code_revision": manifest.code_revision,
        "retrieval_mode": manifest.retrieval_mode,
        "scorer_id": manifest.scorer_id,
        "scorer_version": manifest.scorer_version,
        "retrieval_config": manifest.retrieval_config,
    }


def run_evaluation(
    manifest_path: str | Path,
    fixture_path: str | Path,
    *,
    manifest: RetrievalEvaluationManifest | None = None,
) -> EvaluationReport:
    """Run a manifest against a fixture without database, network, or providers."""

    manifest = manifest or load_manifest(manifest_path, fixture_path)
    fixture_bytes = Path(fixture_path).read_bytes()
    manifest.validate_fixture(fixture_bytes)
    fixture = _fixture(fixture_bytes)
    queries = fixture["queries"]
    documents = fixture["documents"]
    for case in queries:
        if (
            not isinstance(case, dict)
            or not isinstance(case.get("id"), str)
            or not isinstance(case.get("query"), str)
        ):
            raise ValueError("query case must have string id and query")
    config = manifest.retrieval_config
    top_k = int(config.get("top_k", 10))
    max_candidates = int(config.get("max_candidates", top_k))
    if top_k <= 0 or max_candidates <= 0:
        raise ValueError("retrieval limits must be positive")

    report = _base(manifest)
    report["runner_version"] = "1"
    report["scoring"] = {"keyword_version": VERSION, "suite": "rag-eval-suite"}
    report["cases"] = []
    if manifest.retrieval_mode != "keyword":
        report["status"] = "unsupported"
        report["failure_categories"] = ["unsupported_evaluation"]
        report["cases"] = [
            {
                "case_id": case.get("id"),
                "category": case.get("category"),
                "mode": manifest.retrieval_mode,
                "expected_evidence_ids": case.get("relevant", []),
                "actual_evidence_ids": [],
                "missing_evidence_ids": [],
                "unexpected_evidence_ids": [],
                "metrics": None,
                "passed": False,
                "failure_category": "unsupported_evaluation",
            }
            for case in queries
        ]
        report["summary"] = {
            "total_cases": len(queries),
            "executed_cases": 0,
            "passed_cases": 0,
            "failed_cases": 0,
            "skipped_cases": len(queries),
            "infrastructure_failures": 0,
        }
    else:
        suite = EvalSuite()
        failures: set[str] = set()
        for case in queries:
            if not isinstance(case, dict) or not isinstance(case.get("id"), str):
                raise ValueError("query case must have an id")
            expected = case.get("relevant")
            if not isinstance(expected, list) or any(not isinstance(p, str) for p in expected):
                raise ValueError(f"invalid expected evidence for {case['id']}")
            if any(path not in documents for path in expected):
                raise ValueError(f"invalid expected evidence for {case['id']}")
            corpus = [(path, text) for path, text in documents.items()]
            ordered, _ = rank(corpus, case["query"], max_candidates * 1000)
            actual = [path for path, _score in ordered[:max_candidates]][:top_k]
            chunks = [{"id": path, "path": path, "text": documents[path]} for path in actual]
            scores = suite.run(case["query"], chunks, "")
            missing = sorted(set(expected) - set(actual))
            unexpected = sorted(set(actual) - set(expected)) if not expected else []
            if expected:
                passed = not missing
                category = None if passed else "missing_expected_evidence"
            else:
                passed = not actual
                category = None if passed else "unexpected_evidence"
            if category:
                failures.add(category)
            report["cases"].append(
                {
                    "case_id": case["id"],
                    "category": case.get("category"),
                    "mode": manifest.retrieval_mode,
                    "expected_evidence_ids": expected,
                    "actual_evidence_ids": actual,
                    "missing_evidence_ids": missing,
                    "unexpected_evidence_ids": unexpected,
                    "metrics": {
                        "relevance_score": scores.relevance_score,
                        "faithfulness_score": scores.faithfulness_score,
                        "overall_score": scores.overall_score,
                    },
                    "passed": passed,
                    "failure_category": category,
                }
            )
        passed_count = sum(case["passed"] for case in report["cases"])
        report["status"] = "completed"
        report["failure_categories"] = sorted(failures)
        report["summary"] = {
            "total_cases": len(queries),
            "executed_cases": len(queries),
            "passed_cases": passed_count,
            "failed_cases": len(queries) - passed_count,
            "skipped_cases": 0,
            "infrastructure_failures": 0,
        }
        positive_metrics = [
            case["metrics"] for case in report["cases"] if case["expected_evidence_ids"]
        ]
        report["aggregate_metrics"] = {
            key: sum(item[key] for item in positive_metrics) / len(positive_metrics)
            for key in positive_metrics[0]
        }
    identity_payload = dict(report)
    identity_payload.pop("report_id", None)
    report["report_id"] = hashlib.sha256(_canonical_report(identity_payload).encode()).hexdigest()
    return EvaluationReport(report)
