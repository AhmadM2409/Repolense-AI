import copy
import hashlib
import json
from pathlib import Path

import pytest

from rag.evaluator.manifest import _canonical
from rag.evaluator.monitoring import summarize
from rag.evaluator.offline_runner import run_evaluation

ROOT = Path(__file__).parents[1]
MANIFEST = ROOT / "fixtures/retrieval_quality.manifest.json"
FIXTURE = ROOT / "fixtures/retrieval_quality.json"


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
    with pytest.raises(ValueError, match="incompatible provenance"):
        summarize([report, candidate])


def test_promotion_decisions_are_summarized(report):
    decision = {
        "decision_id": "d1",
        "decision": "BLOCKED",
        "reason_codes": ["invalid_report"],
        "regressions": ["q1"],
    }
    result = summarize([report], [decision])
    assert result["promotion_decisions"] == [
        {
            "decision_id": "d1",
            "decision": "BLOCKED",
            "reason_codes": ["invalid_report"],
            "regression_count": 1,
        }
    ]


def test_invalid_decision_is_rejected(report):
    with pytest.raises(ValueError):
        summarize([report], [{"decision": "UNKNOWN"}])
