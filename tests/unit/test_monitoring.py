import copy
import hashlib
import json
from pathlib import Path

import pytest

from rag.evaluator.manifest import _canonical
from rag.evaluator.monitoring import summarize
from rag.evaluator.offline_runner import run_evaluation
from rag.evaluator.promotion import PromotionPolicy, compare_reports

ROOT = Path(__file__).parents[1]
MANIFEST = ROOT / "fixtures/retrieval_quality.manifest.json"
FIXTURE = ROOT / "fixtures/retrieval_quality.json"
POLICY_RAW = json.loads((ROOT / "fixtures/retrieval_promotion.policy.json").read_text())


@pytest.fixture
def report():
    return run_evaluation(MANIFEST, FIXTURE).report


def test_summary_is_sanitized_and_deterministic(report):
    left = summarize([report])
    right = summarize([copy.deepcopy(report)])
    assert left == right
    assert left["runs"][0]["coverage"] == 1.0
    assert left["runs"][0]["pass_rate"] == 1.0
    assert "auth/passwords.py" not in json.dumps(left)


def test_incompatible_provenance_is_rejected(report):
    candidate = copy.deepcopy(report)
    candidate["retrieval_mode"] = "semantic"
    body = dict(candidate)
    body.pop("report_id")
    candidate["report_id"] = hashlib.sha256(_canonical(body).encode()).hexdigest()
    with pytest.raises(ValueError, match="unsupported evaluation report schema or mode"):
        summarize([report, candidate])


def test_promotion_decisions_are_summarized(report):
    policy = PromotionPolicy.from_mapping(POLICY_RAW)
    decision = compare_reports(report, report, policy)
    result = summarize([report], [decision])
    assert result["promotion_decisions"][0]["decision"] == "PASS"


def test_invalid_decision_is_rejected(report):
    with pytest.raises(ValueError):
        summarize([report], [{"decision": "UNKNOWN"}])


def test_rehashed_forged_fail_to_pass_decision_is_rejected(report):
    raw = json.loads(MANIFEST.read_text(encoding="utf-8"))
    raw["retrieval_config"]["top_k"] = 1
    raw.pop("manifest_id", None)
    from rag.evaluator.manifest import RetrievalEvaluationManifest

    candidate = run_evaluation(
        MANIFEST, FIXTURE, manifest=RetrievalEvaluationManifest.from_mapping(raw)
    ).report
    policy = PromotionPolicy.from_mapping(POLICY_RAW)
    decision = compare_reports(report, candidate, policy)
    assert decision["decision"] == "FAIL"
    forged = copy.deepcopy(decision)
    forged["decision"] = "PASS"
    body = dict(forged)
    body.pop("decision_id")
    forged["decision_id"] = hashlib.sha256(_canonical(body).encode()).hexdigest()
    with pytest.raises(ValueError, match="approved policy"):
        summarize([report, candidate], [forged])


def test_monitoring_rejects_arbitrary_metrics_and_duration(report):
    candidate = copy.deepcopy(report)
    candidate["aggregate_metrics"] = {"unknown": "marker"}
    candidate["telemetry"] = {"duration_seconds": {"x": "marker"}}
    body = dict(candidate)
    body.pop("report_id")
    candidate["report_id"] = hashlib.sha256(_canonical(body).encode()).hexdigest()
    with pytest.raises(ValueError):
        summarize([candidate])
