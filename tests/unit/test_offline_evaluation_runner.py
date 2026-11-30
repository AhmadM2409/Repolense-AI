import json
from pathlib import Path

import pytest

from rag.evaluator.offline_runner import run_evaluation

ROOT = Path(__file__).parents[1]
MANIFEST = ROOT / "fixtures/retrieval_quality.manifest.json"
FIXTURE = ROOT / "fixtures/retrieval_quality.json"


def test_keyword_runner_captures_all_cases_and_counts():
    result = run_evaluation(MANIFEST, FIXTURE).report
    assert result["status"] == "completed"
    assert result["summary"] == {
        "total_cases": 20,
        "executed_cases": 20,
        "passed_cases": 20,
        "failed_cases": 0,
        "skipped_cases": 0,
        "infrastructure_failures": 0,
    }
    assert result["report_id"]
    assert all("text" not in case for case in result["cases"])


def test_report_is_deterministic():
    left = run_evaluation(MANIFEST, FIXTURE).to_json()
    right = run_evaluation(MANIFEST, FIXTURE).to_json()
    assert left == right


def test_fixture_digest_mismatch_fails(tmp_path):
    copy = tmp_path / "fixture.json"
    copy.write_bytes(FIXTURE.read_bytes() + b"\n")
    with pytest.raises(ValueError, match="fixture_sha256"):
        run_evaluation(MANIFEST, copy)


def test_quality_failure_is_reported_without_fabricating_success(tmp_path):
    fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
    fixture["queries"][0]["relevant"] = ["cache/response.py"]
    path = tmp_path / "fixture.json"
    path.write_text(json.dumps(fixture), encoding="utf-8")
    raw = json.loads(MANIFEST.read_text(encoding="utf-8"))
    import hashlib

    raw["fixture_sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
    raw["manifest_id"] = None
    from rag.evaluator.manifest import RetrievalEvaluationManifest

    manifest = RetrievalEvaluationManifest.from_mapping(raw)
    result = run_evaluation(MANIFEST, path, manifest=manifest).report
    case = next(item for item in result["cases"] if item["case_id"] == "q01")
    assert not case["passed"]
    assert case["failure_category"] == "missing_expected_evidence"


def test_semantic_mode_is_explicitly_unsupported():
    raw = json.loads(MANIFEST.read_text(encoding="utf-8"))
    raw["retrieval_mode"] = "semantic"
    raw["index_config_fingerprint"] = "0" * 64
    raw["manifest_id"] = None
    from rag.evaluator.manifest import RetrievalEvaluationManifest

    manifest = RetrievalEvaluationManifest.from_mapping(raw)
    result = run_evaluation(MANIFEST, FIXTURE, manifest=manifest).report
    assert result["status"] == "unsupported"
    assert result["summary"]["skipped_cases"] == 20
    assert result["failure_categories"] == ["unsupported_evaluation"]
