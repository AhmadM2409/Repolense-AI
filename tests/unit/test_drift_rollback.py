import copy
import hashlib
from pathlib import Path

import pytest

from rag.evaluator.drift import analyze_drift, compare_history, verify_rollback
from rag.evaluator.manifest import _canonical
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


def refresh(value):
    body = dict(value)
    body.pop("report_id")
    value["report_id"] = hashlib.sha256(_canonical(body).encode()).hexdigest()


def test_stable_and_regression_classification():
    baseline = report()
    assert analyze_drift(baseline, copy.deepcopy(baseline), POLICY)["status"] == "STABLE"
    candidate = copy.deepcopy(baseline)
    candidate["cases"][0]["passed"] = False
    candidate["cases"][0]["failure_category"] = "missing_expected_evidence"
    candidate["summary"]["passed_cases"] -= 1
    candidate["summary"]["failed_cases"] += 1
    refresh(candidate)
    result = analyze_drift(baseline, candidate, POLICY)
    assert result["status"] == "REGRESSION"
    assert result["metrics"]["pass_rate_delta"] < 0


def test_history_and_insufficient_data():
    baseline = report()
    assert compare_history([baseline], POLICY)["status"] == "INSUFFICIENT_DATA"
    assert compare_history([baseline, copy.deepcopy(baseline)], POLICY)["status"] == "STABLE"


def test_rollback_requires_rejected_candidate_and_verifies_reference():
    baseline = report()
    rejected = copy.deepcopy(baseline)
    rejected["cases"][0]["passed"] = False
    rejected["cases"][0]["failure_category"] = "missing_expected_evidence"
    rejected["summary"]["passed_cases"] -= 1
    rejected["summary"]["failed_cases"] += 1
    refresh(rejected)
    result = verify_rollback(baseline, rejected, POLICY)
    assert result["status"] == "VERIFIED"
    assert result["production_action"] == "none"


def test_invalid_reference_is_rejected():
    baseline = report()
    rejected = copy.deepcopy(baseline)
    rejected["report_id"] = "0" * 64
    with pytest.raises(ValueError):
        verify_rollback(baseline, rejected, POLICY)
