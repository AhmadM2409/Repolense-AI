# RepoLens AI — technical overview

For readers who want more than the [README](../README.md) but less than the phase reports.
Status labels follow [IMPLEMENTATION_STATUS.md](IMPLEMENTATION_STATUS.md).

## 1. Problem and design stance

Given a job description (JD) and a GitHub profile, RepoLens answers: *which of this job's
technical requirements are demonstrated by code in the selected repositories, where exactly,
and what would close the gaps?*

Three rules shape the system:

1. **The model proposes; the server decides.** Every model output is parsed into strict
   schemas and checked against stored data before it can be persisted or shown.
2. **Evidence is immutable and pinned.** Analysis refers to a specific commit SHA, never to
   "the repository".
3. **Absence is not inability.** Missing evidence is reported as *not evidenced within the
   inspected scope*, never as a judgment of the person. No numeric fit score is produced.

## 2. Career Intelligence workflow (J1–J4)

| Step | What happens | Key modules |
|---|---|---|
| **J1** Input & selection | Strict GitHub profile URL parsing; bounded public-repository discovery; an immutable, owner-scoped JD/discovery snapshot; explicit selection of up to 5 repositories; ingestion through existing durable jobs; a manifest of pinned revision SHAs | `core/services/career_input.py`, `ingestion/github_profile.py`, `api/routes/career.py` |
| **J2** Requirements | Gemini extracts requirements whose quotes must be **exact, unique substrings** of the JD, with clause coverage checked. A verifier pass follows, then owner review. Requirement IDs derive from the JD hash and span | `core/services/career_evidence.py`, `core/services/career_assessment.py` |
| **J2** Matching | Per requirement, evidence is retrieved from each authorized revision and Gemini drafts a classification. The server accepts it only if every reference is a retrieved evidence ID, quotes occur exactly once in the canonical excerpt, and "demonstrated/partial" rests on implementation code (tests and declarations are not proof). Fit percentages and personal-ability statements are rejected | `core/services/career_retrieval.py`, `career_structural.py`, `career_context.py`, `career_evidence.py` |
| **J3** Roadmap | A version-1 proposal per gap: action type, priority (required vs. preferred), observable completion evidence, and effort explicitly marked unknown. A project is suggested only when existing citations support it | `core/services/career_roadmap.py`, `career_roadmap_policy.py` |
| **J4** UI | Protected `/career` page: input, discovery, selection, preparation, requirement review, consent, matching, citations, roadmap, history | `frontend/src/pages/JobFitAnalyzerPage.tsx`, `frontend/src/components/Career*.tsx` |

Classifications are **demonstrated**, **partially demonstrated**, **documented/claimed** and
**not evidenced**.

## 3. Repository Intelligence (the evidence layer)

- **Pinned ingestion.** The Git tree and blobs are fetched at a verified SHA, then persisted
  atomically with content-hash deduplication into canonical repositories, revisions, sources
  and chunks (`ingestion/github.py`, `core/services/github_ingestion.py`).
- **Durable jobs.** A PostgreSQL queue whose independent workers claim work with
  `FOR UPDATE SKIP LOCKED`. It adds attempt fencing, heartbeated leases, bounded retries,
  crash recovery and cooperative cancellation (`core/services/job_queue.py`,
  `workers/run.py`).
- **Retrieval.**
  - **Keyword:** request-local BM25 over a revision snapshot
    (`core/services/keyword_retrieval.py`).
  - **Semantic:** Nomic `text-embedding-nomic-embed-text-v1.5`, 768-D, served locally through
    LM Studio, stored in immutable index generations in pgvector and ranked by exact scoped
    cosine (`retrieval_indexing.py`, `semantic_retrieval.py`).
  - **Hybrid:** equal-weight reciprocal-rank fusion with k = 60 (`hybrid_retrieval.py`,
    `rag/retriever/revision_rrf.py`).
  - **Scoping:** every mode is scoped to owner, repository and revision, and returns
    canonical citations.
- **Grounded Q&A.** Bounded context selection feeds a local Qwen model or Gemini. Support,
  completeness, literal and citation gates then decide; insufficient evidence produces an
  abstention, not a guess (`core/services/repository_qa.py`,
  `rag/generator/{grounding,completeness,literal_support,grounded_policy}.py`).
- **Investigations.** A fixed Gemini planner may run a second search within a six-call limit,
  and journals are persisted for crash-safe replay. The route is disabled by default
  (`core/services/investigation.py`, `durable_investigation.py`,
  `rag/generator/investigation_planner.py`).
- **MCP.** A read-only stdio server exposes `list_repositories`, `list_revisions`,
  `search_source` and `read_source_excerpt`, enforcing the same JWT and ownership checks
  (`repolens_mcp/`).

## 4. Model integration and controls

| Provider | Use | Default |
|---|---|---|
| Gemini (`gemini-3.5-flash-lite`) | J2 extraction/matching, J3 roadmap; optional Q&A and planner | **Disabled.** Requires provider flags, an API key in the process environment or the ignored `.env.gemini.local`, and per-request user consent |
| Qwen (local, LM Studio) | Repository Q&A | Local only; no cloud fallback |
| Nomic (local, LM Studio) | Embeddings | Local only; hosted source embedding disabled |
| Mistral embeddings | Optional adapter | Verified only against mocked HTTP contracts |

Budgets are reserved **atomically in PostgreSQL before** any provider request. Normal assessments
allow 12 attempts, 40 per original owner, 100 in aggregate and 10 per rolling minute. A one-time,
explicitly authorized roadmap retry adds at most two `roadmap-retry/*` attempts and cannot be
reused after dispatch. Spent attempts are never refunded; there are no automatic retries or
fallbacks. J2 input is capped at 4,096 UTF-8 bytes; J3 generation/checking uses 16,384 bytes and
512 output tokens.

## 5. Backend and data

- **Stack:** FastAPI with async SQLAlchemy; PostgreSQL 16 + pgvector 0.8.2; Alembic is
  authoritative (development head 014) and runtime table creation is disabled.
- **Access control:** JWT authentication, active-user checks, and owner/original-owner
  authorization on every repository, revision, assessment and roadmap read.
- **Error handling:** errors are sanitized, and sensitive responses are `no-store`.

J3 v4 completed live with four persisted recommendations; final browser acceptance remains
browser acceptance has passed, while broader Phase 2.9 quality gates remain partial. Local Docker Desktop Kubernetes deployment and smoke testing are verified; GitHub-hosted CI/CD execution remains pending.

## 6. Frontend

React 18, TypeScript, Vite, Tailwind and Vitest. Routes include `/career` (Job Fit Analyzer)
and `/workspace` (repository Q&A, investigations, citation inspection). The UI never
fabricates progress or results, and reload or history reopen performs only GET requests.

## 7. Evaluation honesty

The phase reports record exact commands, counts, failures and stopped runs. Key open items:

- the 2.2 semantic assessment accepted 2 of 27 unsupported claims;
- 2.3 has a comparison-completeness limitation;
- a live J2 extraction batch failed completeness;
- frozen live case h1 failed and h2–h6 were not run.

Unit and integration tests use deterministic model doubles. They prove contracts and
isolation, not model accuracy. Raw records are under
[`docs/phase-02/evaluation/`](phase-02/evaluation/).

## 8. Running it

[Local setup](SETUP.md) covers a fresh clone. The [saved-case demo](LOCAL_DEMO_RUNBOOK.md) and
[walkthrough](DEMO_WALKTHROUGH.md) cover the recorded demonstration.
