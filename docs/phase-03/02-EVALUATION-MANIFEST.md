# Phase 3.2.1 — Retrieval Evaluation Manifest

Status: **Complete within the offline manifest and contract-test scope**. The offline evaluation runner, CI quality comparison, model promotion, and production telemetry are Phase 3.2.2 or later work.

## Format

`tests/fixtures/retrieval_quality.manifest.json` records the provenance needed to compare an offline retrieval run:

- `schema_version` identifies the manifest contract.
- `fixture_id` and `fixture_sha256` identify the exact fixture bytes.
- `source_revision` is either `null` for synthetic data or an object containing a repository identifier and 40-character commit SHA.
- `retrieval_mode` is `keyword`, `semantic`, or `hybrid`.
- `retrieval_config` is an allowlisted map of bounded ranking, chunking, embedding, and index-generation settings.
- `index_config_fingerprint` is a SHA-256 fingerprint for semantic or hybrid indexes and `null` for keyword-only evaluation.
- `scorer_id` and `scorer_version` identify the scoring contract.
- `code_revision` identifies the reviewed code revision.
- `manifest_id` is the SHA-256 identity of the canonical manifest without `manifest_id` itself.

Canonical serialization uses JSON with sorted keys, compact separators, and UTF-8 encoding. Dictionary insertion order, timestamps, machine paths, environment variables, credentials, prompts, source contents, and tenant data do not affect the identity. Fixture bytes are hashed exactly as stored, so line-ending or whitespace changes are visible.

## Validation and use

```python
from rag.evaluator.manifest import load_manifest

manifest = load_manifest(
    "tests/fixtures/retrieval_quality.manifest.json",
    "tests/fixtures/retrieval_quality.json",
)
print(manifest.manifest_id)
```

`from_mapping` rejects unknown or missing fields, unsupported schema versions and modes, malformed hashes, mismatched identities, invalid source revisions, unsupported configuration keys, secret-bearing values, and machine-local paths. `load_manifest` additionally verifies the fixture digest. Semantic and hybrid manifests must identify an index configuration. This module performs no database access, provider calls, network requests, or inference.

## Limits

The manifest identifies evaluation inputs. It does not run retrieval, score a model, promote a provider, persist user evaluation records, calculate billed cost, or establish semantic quality. The existing fixture, cases, thresholds, retrieval services, and production provider controls remain unchanged.
