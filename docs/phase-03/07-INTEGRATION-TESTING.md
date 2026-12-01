# Phase 3.2.6 — Offline Integration Testing and Documentation

Status: **PASS for the combined offline Phase 3.2 workflow**.

The integration test exercises the complete supported sequence using committed
synthetic artifacts: manifest and fixture validation → keyword evaluation →
approved-baseline promotion comparison → monitoring summary → stable drift
classification → genuine evaluator rejected-candidate regression → rollback
verification with fresh approved-configuration execution and exact report identity matching. A second test verifies incompatible provenance is BLOCKED and
cannot be rolled back. The CI contract test confirms the existing workflow
invokes the offline gate, uses the committed baseline, and does not enable
provider calls or image publishing.

Phase 3.2.5 and 3.2.6 are intended for one combined pull request. The approved
baseline and all canonical identities remain unchanged. Semantic/hybrid modes,
PostgreSQL/pgvector integration, production telemetry, automatic remediation,
and production rollback remain outside this combined offline scope.
