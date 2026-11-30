import copy
import hashlib
import json
from pathlib import Path

import pytest

from rag.evaluator.offline_runner import run_evaluation
from rag.evaluator.promotion import PromotionPolicy, _canonical, compare_reports

ROOT = Path(__file__).parents[1]
MANIFEST = ROOT / "fixtures/retrieval_quality.manifest.json"
FIXTURE = ROOT / "fixtures/retrieval_quality.json"
POLICY_RAW = json.loads((ROOT / "fixtures/retrieval_promotion.policy.json").read_text())


@pytest.fixture
def policy():
    return PromotionPolicy.from_mapping(POLICY_RAW)


@pytest.fixture
def report():
    return run_evaluation(MANIFEST, FIXTURE).report


def _refresh(report):
    body = dict(report)
    body.pop("report_id")
    report["report_id"] = hashlib.sha256(_canonical(body).encode()).hexdigest()


def test_identical_reports_pass_deterministically(report, policy):
    first = compare_reports(report, copy.deepcopy(report), policy)
    second = compare_reports(report, copy.deepcopy(report), policy)
    assert first["decision"] == "PASS"
    assert first == second


def test_passing_case_regression_fails(report, policy):
    candidate = copy.deepcopy(report)
    candidate["cases"][0]["passed"] = False
    candidate["cases"][0]["failure_category"] = "missing_expected_evidence"
    candidate["summary"]["passed_cases"] -= 1
    candidate["summary"]["failed_cases"] += 1
    _refresh(candidate)
    result = compare_reports(report, candidate, policy)
    assert result["decision"] == "FAIL"
    assert "quality_regression" in result["reason_codes"]


def test_incompatible_mode_blocks(report, policy):
    candidate = copy.deepcopy(report)
    candidate["retrieval_mode"] = "semantic"
    _refresh(candidate)
    result = compare_reports(report, candidate, policy)
    assert result["decision"] == "BLOCKED"
    assert result["reason_codes"] == ["incompatible_provenance"]


def test_invalid_identity_blocks(report, policy):
    candidate = copy.deepcopy(report)
    candidate["report_id"] = "0" * 64
    result = compare_reports(report, candidate, policy)
    assert result["decision"] == "BLOCKED"


def test_policy_rejects_unknown_or_bad_fields():
    with pytest.raises(ValueError):
        PromotionPolicy.from_mapping({**POLICY_RAW, "extra": True})
    with pytest.raises(ValueError):
        PromotionPolicy.from_mapping({**POLICY_RAW, "min_pass_rate": 2})


def test_private_content_is_not_in_decision(report, policy):
    result = compare_reports(report, report, policy)
    assert "auth/passwords.py" not in json.dumps(result)
