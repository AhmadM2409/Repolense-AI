import json
from pathlib import Path

import pytest

from rag.evaluator.manifest import RetrievalEvaluationManifest, load_manifest

FIXTURE = Path(__file__).parents[1] / "fixtures" / "retrieval_quality.json"
MANIFEST = Path(__file__).parents[1] / "fixtures" / "retrieval_quality.manifest.json"


def test_manifest_loads_and_verifies_fixture():
    manifest = load_manifest(MANIFEST, FIXTURE)
    assert manifest.retrieval_mode == "keyword"
    assert len(manifest.manifest_id) == 64


def test_equivalent_manifests_are_order_independent():
    raw = json.loads(MANIFEST.read_text())
    reordered = {key: raw[key] for key in reversed(list(raw))}
    assert RetrievalEvaluationManifest.from_mapping(raw).manifest_id == (
        RetrievalEvaluationManifest.from_mapping(reordered).manifest_id
    )


@pytest.mark.parametrize(
    "field, value",
    [
        ("fixture_sha256", "0" * 64),
        ("scorer_version", "2"),
        ("code_revision", "a" * 40),
    ],
)
def test_identity_changes_for_provenance_fields(field, value):
    raw = json.loads(MANIFEST.read_text())
    raw[field] = value
    raw.pop("manifest_id")
    changed = RetrievalEvaluationManifest.from_mapping(raw)
    original = load_manifest(MANIFEST)
    assert changed.manifest_id != original.manifest_id


def test_identity_changes_for_retrieval_configuration():
    raw = json.loads(MANIFEST.read_text())
    raw["retrieval_config"]["top_k"] = 5
    raw.pop("manifest_id")
    assert RetrievalEvaluationManifest.from_mapping(raw).manifest_id != (
        load_manifest(MANIFEST).manifest_id
    )


def test_fixture_digest_mismatch_is_rejected(tmp_path):
    altered = tmp_path / "fixture.json"
    altered.write_bytes(FIXTURE.read_bytes() + b"\n")
    with pytest.raises(ValueError, match="fixture_sha256"):
        load_manifest(MANIFEST, altered)


@pytest.mark.parametrize(
    "change, message",
    [
        (lambda x: x.update(extra=True), "unknown manifest fields"),
        (lambda x: x.pop("fixture_id"), "missing manifest fields"),
        (lambda x: x.update(schema_version=2), "unsupported manifest"),
        (lambda x: x.update(retrieval_mode="unknown"), "retrieval_mode"),
        (lambda x: x.update(fixture_sha256="bad"), "fixture_sha256"),
        (lambda x: x.update(manifest_id="0" * 64), "manifest_id"),
    ],
)
def test_invalid_manifest_is_rejected(change, message):
    raw = json.loads(MANIFEST.read_text())
    change(raw)
    with pytest.raises(ValueError, match=message):
        RetrievalEvaluationManifest.from_mapping(raw)


def test_secret_and_machine_path_configuration_are_rejected():
    raw = json.loads(MANIFEST.read_text())
    raw["retrieval_config"] = {"api_key": "secret"}
    with pytest.raises(ValueError, match="retrieval_config"):
        RetrievalEvaluationManifest.from_mapping(raw)

    raw = json.loads(MANIFEST.read_text())
    raw["retrieval_config"]["ranking_version"] = "C:\\Users\\private"
    with pytest.raises(ValueError, match="machine-local path"):
        RetrievalEvaluationManifest.from_mapping(raw)


def test_semantic_manifest_requires_index_fingerprint():
    raw = json.loads(MANIFEST.read_text())
    raw["retrieval_mode"] = "semantic"
    raw.pop("manifest_id")
    with pytest.raises(ValueError, match="index_config_fingerprint"):
        RetrievalEvaluationManifest.from_mapping(raw)
