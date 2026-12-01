# Phase 3.2.4 — Monitoring and Telemetry

Status: **PASS within offline evaluation-monitoring scope**. This milestone
does not claim production observability.

## Architecture

`rag/evaluator/monitoring.py` consumes the existing sanitized evaluation reports
and promotion decisions. It validates complete deterministic report evidence,
requires compatible provenance, binds decisions to the committed approved
policy, and recomputes each decision before producing a deterministic summary.
The CLI is:

```powershell
python scripts/summarize_evaluation_monitoring.py report.json --decision decision.json --output summary.json
```

The summary exposes report/manifest identities, fixture digest, scorer and mode,
case counts, coverage, pass rate, failure categories, aggregate metrics,
promotion status, reason codes and regression counts. The supported runner does
not produce trusted duration or generation-faithfulness measurements, so both
are represented explicitly as unavailable (`null`); arbitrary telemetry is
rejected rather than exported.

## Safety and limitations

Only allowlisted identifiers and metrics are emitted. Source text, prompts,
tenant data, credentials, tokens and absolute paths are excluded. Incompatible
reports and malformed decisions fail closed. Existing structured logs, provider
receipts and durable-job records remain the application telemetry sources; this
milestone does not add a runtime registry, database migration, dashboard,
Prometheus/Grafana stack or hosted monitoring service.

The keyword offline runner is supported. Semantic/hybrid evaluation remains
unsupported without verified indexes, and PostgreSQL/pgvector integration,
production latency, cost and live operational monitoring remain unverified.
Self-rehashed forged decisions and arbitrary metric/category objects are
rejected. Telemetry failures cannot turn a promotion FAIL/BLOCKED result into
PASS.
