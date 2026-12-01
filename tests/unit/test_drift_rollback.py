import copy
import hashlib
import json
from pathlib import Path

import pytest

from rag.evaluator.drift import analyze_drift, compare_history, verify_rollback
from rag.evaluator.manifest import RetrievalEvaluationManifest, _canonical
from rag.evaluator.offline_runner import run_evaluation
from rag.evaluator.promotion import PromotionPolicy

ROOT = Path(__file__).parents[1]
MANIFEST = ROOT / "fixtures/retrieval_quality.manifest.json"
FIXTURE = ROOT / "fixtures/retrieval_quality.json"
POLICY = PromotionPolicy.from_mapping(
    {
        "schema_version": 1,
        "policy_id": "test",
        "min_pass_rate": 1.0,
        "max_regressions": 0,
        "max_failed_cases": 0,
        "require_full_coverage": True,
        "require_evidence_integrity": True,
        "zero_tolerance_categories": ["evidence_integrity"],
    }
)


def report():
    return run_evaluation(MANIFEST, FIXTURE).report


def rejected_report():
    raw = json.loads(MANIFEST.read_text(encoding="utf-8"))
    raw["retrieval_config"]["top_k"] = 1
    raw.pop("manifest_id", None)
    return run_evaluation(
        MANIFEST, FIXTURE, manifest=RetrievalEvaluationManifest.from_mapping(raw)
    ).report


def refresh(value):
    body = dict(value)
    body.pop("report_id")
    value["report_id"] = hashlib.sha256(_canonical(body).encode()).hexdigest()


def test_stable_and_regression_classification():
    baseline = report()
    assert analyze_drift(baseline, copy.deepcopy(baseline), POLICY)["status"] == "STABLE"
    candidate = rejected_report()
    result = analyze_drift(baseline, candidate, POLICY)
    assert result["status"] == "REGRESSION"
    assert result["metrics"]["pass_rate_delta"] < 0


def test_history_and_insufficient_data():
    baseline = report()
    assert compare_history([baseline], POLICY)["status"] == "INSUFFICIENT_DATA"
    assert compare_history([baseline, copy.deepcopy(baseline)], POLICY)["status"] == "STABLE"


def test_rollback_requires_rejected_candidate_and_verifies_reference():
    baseline = report()
    rejected = rejected_report()
    result = verify_rollback(baseline, rejected, POLICY)
    assert result["status"] == "VERIFIED"
    assert result["production_action"] == "none"


def test_invalid_reference_is_rejected():
    baseline = report()
    rejected = copy.deepcopy(baseline)
    rejected["report_id"] = "0" * 64
    with pytest.raises(ValueError):
        verify_rollback(baseline, rejected, POLICY)
