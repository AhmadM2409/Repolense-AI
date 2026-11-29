# RepoLens AI

**Evidence-grounded GitHub intelligence and job-fit analysis.**

RepoLens AI compares actual source code from selected public GitHub repositories with the requirements of a job description. It classifies what the inspected portfolio demonstrates, what is partially supported or only documented, and what is **not evidenced**. It then creates a prioritized improvement roadmap with traceable supporting evidence.

RepoLens AI also includes independent **Repository Intelligence** functionality: source-backed analysis, revision-scoped retrieval, grounded Q&A, bounded investigations, and read-only MCP tools.

> **Current status (November 29, 2026):** Local MVP. The latest live evaluation completed ingestion, requirement matching, and a four-recommendation roadmap; browser acceptance passed. Phase 2.9 remains **PARTIAL** because broader quality limitations remain. Local Kubernetes deployment and application smoke testing passed. CI/CD is implemented locally but GitHub-hosted execution and GHCR publishing remain pending. This is not a production-ready service.

## Why

Resumes and READMEs can claim skills without proving that code implements them. Keyword matching and unverified LLM summaries can overstate evidence.

RepoLens AI distinguishes **verified source evidence** from **model interpretation**, with explicit uncertainty when retrieval coverage is limited.

**“Not evidenced” means “not established by the inspected material,” not “the developer lacks this skill.”**

## Features

### Career Intelligence — Job Fit Analyzer

1. Discover public repositories from a GitHub profile and explicitly select up to five.
2. Ingest selected repositories at immutable Git commit SHAs through durable workers.
3. Extract traceable technical requirements from pasted job descriptions.
4. Search pinned source using BM25, local Nomic embeddings, and hybrid RRF retrieval.
5. Classify requirements as **demonstrated**, **partially demonstrated**, **documented/claimed**, or **not evidenced**.
6. Generate prioritized, actionable improvements with observable completion criteria.
7. Reopen saved assessments and versioned roadmaps without new inference.

Canonical citations identify the repository, revision, file, and line range. Server validation checks source membership and quotations; generated claims are not automatically accepted as facts. No arbitrary fit percentage is presented as objective truth.

### Repository Intelligence

- Authenticated GitHub ingestion and deterministic, source-backed reports.
- Immutable revisions and canonical source/chunk persistence.
- Keyword, semantic, and hybrid search.
- Grounded repository Q&A with citation validation and abstention.
- Bounded durable investigations with persistent history.
- Local read-only MCP server.
- React workspace for repository selection, progress, results, and citations.

**Limitations:** Q&A and investigations have unresolved grounding/completeness cases; some investigation routes remain disabled by default.

## Architecture

```mermaid
flowchart TD
    A[GitHub profile] --> B[Discover and select repositories]
    B --> C[Pinned GitHub ingestion]
    C --> D[(PostgreSQL source and pgvector)]
    D --> E[BM25 + Nomic + hybrid RRF]
    F[Pasted job description] --> G[Requirement extraction]
    G --> H[Evidence matching]
    E --> H
    H --> I[Server citation and support validation]
    I --> J[Explainable assessment]
    J --> K[Personalized roadmap]
    K --> L[Saved career results]
    D --> M[Repository analysis, Q&A, investigations, MCP]
```

The same authorized, immutable source store supports both product areas. Generated interpretations remain distinct from deterministic findings.

## Latest live evaluation — November 28, 2026

**Phase 2.9: PARTIAL. J3 v4 and browser acceptance completed; broader quality gates remain.**

| Stage | Verified result |
|---|---|
| J1: GitHub discovery | 27 public repositories found; two selected and pinned |
| Ingestion and indexing | PawPal: 10 files / 42 chunks; mmWave radar processing: 13 files / 27 chunks; **69 actual Nomic 768-D vectors** |
| J2: job extraction and matching | Four exact requirements from a labeled four-bullet Forward Deployed AI Engineer I excerpt; real Gemini matching completed |
| J2: evidence | Three **not evidenced**; one secure-AI requirement **documented/claimed**, supported by documentation citations |
| J3: roadmap | Version **4 complete**, **four recommendations persisted**, with one Gemini generation and one independent checker call |
| Persistence | v4 reopened through API with zero inference; failed v1–v3 preserved |
| Frontend | Production build passed; **latest v4 real-browser verification pending** |
| Overall | **PARTIAL**, not a complete end-to-end PASS |

The four tested requirements covered RAG, Python/backend APIs, secure AI workflows, and production deployment/ownership. The job input was a **four-bullet excerpt**, not an independently verified complete posting.

**Evidence caveats:** All four requirement assessments were context-limited; excerpts were truncated and retrieval candidates omitted. “Not evidenced” may therefore include false negatives. The secure-AI result was documentation-based, not proof of runtime privacy or security. This case does not establish general matching accuracy.

The completed roadmap is `fdcd6789-bc9a-4ae8-bc5d-9e16bed8daa8`. It is stored in a **local evaluation database**, not bundled with the source. Historical roadmap failures remain recorded.

**Latest historical budget snapshot:** owner **37/40** attempts used; aggregate **63/100** used. The successful v4 run added exactly **two Gemini POSTs**. These numbers are not fresh-installation quotas.

See [live acceptance](docs/LIVE_END_TO_END_ACCEPTANCE.md) and [implementation status](docs/IMPLEMENTATION_STATUS.md).

## Earlier saved-case demo

A separate controlled local demo evaluated a Go JSON-retrieval function and Kubernetes manifests:

- **Go — demonstrated:** pinned canonical source at `jsonq.go:277–304`.
- **Kubernetes — not evidenced:** no qualifying implementation evidence found; no claim about the developer's personal skills.
- **Roadmap:** suggested manifests with dry-run validation as observable proof.

That saved case was reopened in the real React UI with **zero new inference**. It is distinct from the November 28 evaluation and is not included as sample database data.

See [interviewer walkthrough](docs/DEMO_WALKTHROUGH.md) and [local demo runbook](docs/LOCAL_DEMO_RUNBOOK.md).

## Technology stack

| Layer | Technology |
|---|---|
| Frontend | React 18, TypeScript, Vite, Tailwind CSS |
| API | Python, FastAPI, Pydantic |
| Persistence | PostgreSQL 16, SQLAlchemy, Alembic |
| Vector storage | pgvector 0.8.2 |
| Retrieval | BM25, Nomic Embed Text v1.5 (768-D), hybrid Reciprocal Rank Fusion |
| Inference | Local LM Studio/Qwen integration; consented, bounded Gemini generation |
| Jobs | Durable PostgreSQL queue and independent workers |
| Tools | Read-only MCP stdio server |
| Verification | Pytest, frontend tests, TypeScript/build checks, PostgreSQL integration |
| Development | Docker Compose, GitHub Actions CI |

Nomic embeddings power semantic retrieval, not generative analysis. Local provider integration is not proof that every model-quality gate passed.

## Getting started

Follow **[docs/SETUP.md](docs/SETUP.md)** for prerequisites, configuration, PostgreSQL/pgvector, migrations, and startup.

Additional guides:

- [Fresh end-to-end demo](docs/FRESH_END_TO_END_DEMO_RUNBOOK.md)
- [Controlled saved-case demo](docs/LOCAL_DEMO_RUNBOOK.md)
- [Technical overview](docs/TECHNICAL_OVERVIEW.md)
- [Contributing](CONTRIBUTING.md)

Model services and hosted-inference credentials may need separate configuration. Saved evaluation databases, assessment records, and model weights are **not included**.

### Inference controls

Gemini is disabled by default and requires explicit consent and authorization. The normal assessment allowance is **12 attempts** (10 extraction/matching, 2 roadmap), subject to **40 per owner**, **100 aggregate**, and **10 per minute**. A separately authorized **single-use, two-attempt roadmap retry grant** supports qualifying recovery; it does not reset normal accounting or override owner/aggregate limits.

Unknown external outcomes are not automatically resent. Historical receipts and failures remain durable.

Demo-oriented input limits: **1,500 UTF-8 bytes** of job text, **four extracted requirements**, and **five ready selected repositories**.

## Implementation status

| Area | Status |
|---|---|
| Phase 0 audit; Phase 1 repository MVP | Complete within verified local scope |
| Ingestion, deterministic analysis, durable workers, retrieval | Verified locally |
| Career J1 input/discovery; J4 frontend | Complete within documented scopes |
| Career J2 matching | Live exercised; broader quality **partial** |
| Career J3 roadmap | Live v4 complete with four persisted recommendations |
| Phase 2.9 combined acceptance | **PARTIAL — browser pass; broader quality gates remain** |
| Phase 2.10 saved-case integration | Controlled demo passed; overall **partial** |
| Phase 2.2 grounded Q&A | **Partial**, known unsupported-claim acceptance |
| Phase 2.3 investigations | **Partial**, known completeness limitation |
| Phase 2.7 | Deferred, not complete |
| Full multi-tenant RAG, comprehensive evaluation, fine-tuning | Incomplete or planned |
| Local Kubernetes | **PASS — Docker Desktop deployment and application smoke test** |
| CI/CD | **PASS — hosted CI validation passed; GHCR publication remains unverified** |
| MLOps, observability, cloud deployment | **Planned, not implemented as production capabilities** |
| Production readiness and redistribution clearance | **Not established** |

The latest evaluation database reached **Alembic revision `014`**; a fresh or published checkout may differ. Test passes, controlled demos, and live-model quality are separate claims.

## Repository layout

| Path | Purpose |
|---|---|
| `api/`, `core/` | API, models, authorization, services |
| `ingestion/`, `analysis/`, `workers/` | GitHub ingestion, analysis, durable jobs |
| `rag/` | Retrieval, model adapters, grounding validation |
| `repolens_mcp/` | Local read-only MCP server |
| `alembic/` | Database migrations |
| `frontend/` | React/TypeScript application |
| `tests/` | Unit, security, and integration tests |
| `scripts/` | Local demo/evaluation tools |
| `docs/` | Roadmap, technical documentation, acceptance reports |
| `experiments/` | Historical evaluation prototypes |

## Roadmap

The original **Phase 0–7** roadmap remains authoritative alongside the approved **Career Intelligence J1–J4** extension. Outstanding priorities are quality limitations and GitHub-hosted CI verification. Local Kubernetes and CI/CD are operational milestones, **not a renumbering of the original product phases**.

- [Master roadmap](docs/MASTER_ROADMAP.md)
- [Implementation status](docs/IMPLEMENTATION_STATUS.md)
- [Live acceptance](docs/LIVE_END_TO_END_ACCEPTANCE.md)

## Provenance and licensing

RepoLens AI derives from [PathReview](https://github.com/ascherj/pathreview), an AI 201 course project, and preserves inherited Git history and attribution.

**Licensing and public redistribution remain unresolved.** Upstream MIT references alone do not establish every permission or notice obligation. See [NOTICE.md](NOTICE.md) and [project provenance](docs/PROJECT_PROVENANCE.md). No new license for RepoLens-specific work is implied.
