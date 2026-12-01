"""End-to-end offline integration coverage for the Phase 3.2 artifacts."""

import copy
import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from rag.evaluator.drift import analyze_drift, verify_rollback
from rag.evaluator.manifest import RetrievalEvaluationManifest, _canonical, load_manifest
from rag.evaluator.monitoring import summarize
from rag.evaluator.offline_runner import run_evaluation
from rag.evaluator.promotion import PromotionPolicy, compare_reports

ROOT = Path(__file__).parents[1]
MANIFEST_PATH = ROOT / "fixtures/retrieval_quality.manifest.json"
FIXTURE_PATH = ROOT / "fixtures/retrieval_quality.json"
BASELINE_PATH = ROOT / "fixtures/baselines/retrieval_keyword_v1.json"
POLICY_PATH = ROOT / "fixtures/retrieval_promotion.policy.json"

pytestmark = pytest.mark.integration


def _policy():
    return PromotionPolicy.from_mapping(json.loads(POLICY_PATH.read_text(encoding="utf-8")))


def _refresh(report):
    body = dict(report)
    body.pop("report_id")
    report["report_id"] = hashlib.sha256(_canonical(body).encode()).hexdigest()


def _narrow_candidate():
    raw = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    raw["retrieval_config"]["top_k"] = 1
    raw.pop("manifest_id", None)
    manifest = RetrievalEvaluationManifest.from_mapping(raw)
    return run_evaluation(MANIFEST_PATH, FIXTURE_PATH, manifest=manifest).report


def test_complete_offline_evaluation_to_rollback_workflow():
    manifest = load_manifest(MANIFEST_PATH, FIXTURE_PATH)
    candidate = run_evaluation(MANIFEST_PATH, FIXTURE_PATH).report
    baseline = json.loads(BASELINE_PATH.read_text(encoding="utf-8"))
    policy = _policy()
    assert candidate["manifest_id"] == manifest.manifest_id
    assert candidate["fixture_sha256"] == manifest.fixture_sha256
    assert compare_reports(baseline, candidate, policy)["decision"] == "PASS"
    pass_decision = compare_reports(baseline, candidate, policy)
    monitoring = summarize([baseline, candidate], [pass_decision])
    assert monitoring["runs"][0]["coverage"] == 1.0
    assert monitoring["promotion_decisions"][0]["decision"] == "PASS"
    assert analyze_drift(baseline, candidate, policy)["status"] == "STABLE"

    rejected = _narrow_candidate()
    rejected_decision = compare_reports(baseline, rejected, policy)
    assert rejected_decision["decision"] == "FAIL"
    rejected_monitoring = summarize([baseline, rejected], [rejected_decision])
    assert rejected_monitoring["promotion_decisions"][0]["decision"] == "FAIL"
    assert analyze_drift(baseline, rejected, policy)["status"] == "REGRESSION"
    rollback = verify_rollback(baseline, rejected, policy)
    assert rollback["status"] == "VERIFIED"
    assert rollback["restored_report_id"] == baseline["report_id"]


def test_incompatible_provenance_blocks_entire_workflow():
    baseline = json.loads(BASELINE_PATH.read_text(encoding="utf-8"))
    candidate = copy.deepcopy(baseline)
    candidate["fixture_sha256"] = "0" * 64
    _refresh(candidate)
    policy = _policy()
    assert compare_reports(baseline, candidate, policy)["decision"] == "BLOCKED"
    assert analyze_drift(baseline, candidate, policy)["status"] == "BLOCKED"
    with pytest.raises(ValueError, match="fixture identity|rollback drill requires"):
        verify_rollback(baseline, candidate, policy)


def test_fabricated_evidence_and_decisions_fail_closed():
    baseline = json.loads(BASELINE_PATH.read_text(encoding="utf-8"))
    policy = _policy()
    fabricated = copy.deepcopy(baseline)
    fabricated["aggregate_metrics"] = {"unknown": "marker"}
    fabricated["failure_categories"] = ["invented"]
    fabricated["telemetry"] = {"duration_seconds": {"x": "marker"}}
    _refresh(fabricated)
    assert compare_reports(baseline, fabricated, policy)["decision"] == "BLOCKED"
    with pytest.raises(ValueError):
        summarize([fabricated])

    rejected = _narrow_candidate()
    decision = compare_reports(baseline, rejected, policy)
    forged = copy.deepcopy(decision)
    forged["decision"] = "PASS"
    body = dict(forged)
    body.pop("decision_id")
    forged["decision_id"] = hashlib.sha256(_canonical(body).encode()).hexdigest()
    with pytest.raises(ValueError, match="approved policy"):
        summarize([baseline, rejected], [forged])

    malformed = {"summary": None}
    result = analyze_drift(baseline, malformed, policy)
    assert result["status"] == "BLOCKED"
    assert result["metrics"]["pass_rate_delta"] is None


def test_ci_workflow_contains_offline_gate_without_publish_or_provider():
    workflow = yaml.safe_load(
        (ROOT.parent / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    )
    job = workflow["jobs"]["retrieval-quality"]
    commands = "\n".join(step.get("run", "") for step in job["steps"])
    assert "scripts/run_retrieval_evaluation.py" in commands
    assert "scripts/evaluate_promotion.py" in commands
    assert "tests/fixtures/retrieval_quality.manifest.json" in commands
    assert "tests/fixtures/retrieval_promotion.policy.json" in commands
    assert job.get("permissions", workflow.get("permissions")) == {"contents": "read"}
    assert job.get("continue-on-error", False) is False
    assert all(step.get("continue-on-error", False) is False for step in job["steps"])
    assert {step["uses"] for step in job["steps"] if "uses" in step} == {
        "actions/checkout@v4",
        "actions/setup-python@v5",
    }
    assert "push: true" not in commands
    assert "|| true" not in commands
    assert "GEMINI_API_KEY" not in commands


def test_rollback_cli_writes_structured_blocked_result(tmp_path):
    output = tmp_path / "blocked.json"
    completed = subprocess.run(
        [
            sys.executable,
            str(ROOT.parent / "scripts/verify_evaluation_rollback.py"),
            str(BASELINE_PATH),
            str(BASELINE_PATH),
            "--policy",
            str(POLICY_PATH),
            "--output",
            str(output),
        ],
        cwd=ROOT.parent,
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 2
    assert completed.stderr == ""
    result = json.loads(output.read_text(encoding="utf-8"))
    assert result["status"] == "BLOCKED"
    assert result["reason_codes"] == ["verification_blocked"]
    assert result["production_action"] == "none"
