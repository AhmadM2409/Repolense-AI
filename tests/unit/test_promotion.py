import copy
import hashlib
import json
from pathlib import Path

import pytest

from rag.evaluator.manifest import RetrievalEvaluationManifest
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
    assert result["decision"] == "BLOCKED"
    assert "invalid_report" in result["reason_codes"]


def test_incompatible_mode_blocks(report, policy):
    candidate = copy.deepcopy(report)
    candidate["retrieval_mode"] = "semantic"
    _refresh(candidate)
    result = compare_reports(report, candidate, policy)
    assert result["decision"] == "BLOCKED"
    assert result["reason_codes"] == ["invalid_report"]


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


@pytest.mark.parametrize(
    "mutate",
    [
        lambda value: value.__setitem__("aggregate_metrics", {"unknown": "marker"}),
        lambda value: value.__setitem__("failure_categories", ["invented"]),
        lambda value: value["cases"][0].__setitem__("metrics", None),
        lambda value: value.__setitem__("telemetry", {"duration_seconds": {"x": "marker"}}),
    ],
)
def test_rehashed_fabricated_report_is_blocked(report, policy, mutate):
    candidate = copy.deepcopy(report)
    mutate(candidate)
    _refresh(candidate)
    result = compare_reports(report, candidate, policy)
    assert result["decision"] == "BLOCKED"
    assert result["reason_codes"] == ["invalid_report"]


def test_unsupported_manifest_provenance_is_blocked(report, policy):
    candidate = copy.deepcopy(report)
    manifest_raw = json.loads(MANIFEST.read_text(encoding="utf-8"))
    manifest_raw["code_revision"] = "unsupported-revision"
    manifest_raw.pop("manifest_id", None)
    candidate["manifest_id"] = RetrievalEvaluationManifest.from_mapping(
        manifest_raw
    ).manifest_id
    candidate["code_revision"] = "unsupported-revision"
    _refresh(candidate)
    assert compare_reports(report, candidate, policy)["decision"] == "BLOCKED"


def test_rehashed_incorrect_summary_is_blocked(report, policy):
    candidate = copy.deepcopy(report)
    candidate["summary"]["passed_cases"] -= 1
    candidate["summary"]["failed_cases"] += 1
    _refresh(candidate)
    assert compare_reports(report, candidate, policy)["decision"] == "BLOCKED"
