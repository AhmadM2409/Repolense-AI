"""Deterministic, sanitized provenance for offline retrieval evaluations."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 1
SHA256 = re.compile(r"^[0-9a-f]{64}$")
MODES = {"keyword", "semantic", "hybrid"}
CONFIG_KEYS = {
    "top_k",
    "max_candidates",
    "rrf_k",
    "embedding_provider",
    "embedding_model",
    "embedding_dimensions",
    "index_generation",
    "ranking_version",
    "chunking_version",
}
FIELDS = {
    "schema_version",
    "fixture_id",
    "fixture_sha256",
    "source_revision",
    "retrieval_mode",
    "retrieval_config",
    "index_config_fingerprint",
    "scorer_id",
    "scorer_version",
    "code_revision",
    "manifest_id",
}


def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _check_sha(name: str, value: Any) -> None:
    if not isinstance(value, str) or not SHA256.fullmatch(value):
        raise ValueError(f"{name} must be a lowercase SHA-256 digest")


def _check_safe_text(name: str, value: Any) -> None:
    if not isinstance(value, str) or not value or len(value) > 256:
        raise ValueError(f"{name} must be a non-empty bounded identifier")
    lowered = value.lower()
    if any(secret in lowered for secret in ("api_key", "password", "token", "secret")):
        raise ValueError(f"{name} cannot contain secret-bearing data")
    if "\\" in value or re.match(r"^(?:[a-z]:|/|\\\\)", value, re.I):
        raise ValueError(f"{name} cannot contain a machine-local path")


@dataclass(frozen=True)
class RetrievalEvaluationManifest:
    schema_version: int
    fixture_id: str
    fixture_sha256: str
    source_revision: dict[str, str] | None
    retrieval_mode: str
    retrieval_config: dict[str, Any]
    index_config_fingerprint: str | None
    scorer_id: str
    scorer_version: str
    code_revision: str
    manifest_id: str

    @classmethod
    def from_mapping(cls, raw: dict[str, Any]) -> RetrievalEvaluationManifest:
        if not isinstance(raw, dict):
            raise ValueError("manifest must be an object")
        unknown = set(raw) - FIELDS
        missing = FIELDS - {"manifest_id"} - set(raw)
        if unknown:
            raise ValueError(f"unknown manifest fields: {', '.join(sorted(unknown))}")
        if missing:
            raise ValueError(f"missing manifest fields: {', '.join(sorted(missing))}")
        mode = raw["retrieval_mode"]
        if mode not in MODES:
            raise ValueError("retrieval_mode must be keyword, semantic, or hybrid")
        if raw["schema_version"] != SCHEMA_VERSION:
            raise ValueError("unsupported manifest schema version")
        _check_sha("fixture_sha256", raw["fixture_sha256"])
        _check_safe_text("fixture_id", raw["fixture_id"])
        _check_safe_text("scorer_id", raw["scorer_id"])
        _check_safe_text("scorer_version", raw["scorer_version"])
        _check_safe_text("code_revision", raw["code_revision"])
        config = raw["retrieval_config"]
        if not isinstance(config, dict) or set(config) - CONFIG_KEYS:
            raise ValueError("retrieval_config contains an unsupported field")
        for key, value in config.items():
            numeric_keys = {"top_k", "max_candidates", "rrf_k", "embedding_dimensions"}
            if not isinstance(value, (str, int, float, bool)) or (
                isinstance(value, bool) and key in numeric_keys
            ):
                raise ValueError(f"retrieval_config.{key} has an invalid value")
            _check_safe_text(f"retrieval_config.{key}", value) if isinstance(value, str) else None
        fingerprint = raw["index_config_fingerprint"]
        if fingerprint is not None:
            _check_sha("index_config_fingerprint", fingerprint)
        if mode == "keyword" and fingerprint is not None:
            raise ValueError("keyword manifests must set index_config_fingerprint to null")
        if mode in {"semantic", "hybrid"} and fingerprint is None:
            raise ValueError("semantic and hybrid manifests require index_config_fingerprint")
        revision = raw["source_revision"]
        if revision is not None:
            if not isinstance(revision, dict) or set(revision) != {"repository", "commit_sha"}:
                raise ValueError("source_revision must contain repository and commit_sha")
            _check_safe_text("source_revision.repository", revision["repository"])
            if not isinstance(revision["commit_sha"], str) or not re.fullmatch(
                r"[0-9a-f]{40}", revision["commit_sha"]
            ):
                raise ValueError("source_revision.commit_sha must be a 40-character SHA")
        expected = cls._identity_for(raw)
        supplied = raw.get("manifest_id")
        if supplied is not None and supplied != expected:
            raise ValueError("manifest_id does not match canonical manifest contents")
        values = {key: raw[key] for key in FIELDS if key != "manifest_id"}
        return cls(manifest_id=expected, **values)

    @staticmethod
    def _identity_for(raw: dict[str, Any]) -> str:
        payload = {key: raw[key] for key in FIELDS if key != "manifest_id"}
        return sha256_bytes(_canonical(payload).encode())

    def to_mapping(self, *, include_identity: bool = True) -> dict[str, Any]:
        value = {key: getattr(self, key) for key in FIELDS if key != "manifest_id"}
        if include_identity:
            value["manifest_id"] = self.manifest_id
        return value

    def validate_fixture(self, fixture: bytes | str | Path) -> None:
        data = fixture if isinstance(fixture, bytes) else Path(fixture).read_bytes()
        if sha256_bytes(data) != self.fixture_sha256:
            raise ValueError("fixture_sha256 does not match fixture bytes")


def load_manifest(
    path: str | Path, fixture: bytes | str | Path | None = None
) -> RetrievalEvaluationManifest:
    manifest = RetrievalEvaluationManifest.from_mapping(
        json.loads(Path(path).read_text(encoding="utf-8"))
    )
    if fixture is not None:
        manifest.validate_fixture(fixture)
    return manifest
