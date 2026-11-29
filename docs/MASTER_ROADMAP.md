# RepoLens AI — Master Product Roadmap & Implementation Plan

**Project:** RepoLens AI
**Document:** `docs/MASTER_ROADMAP.md`
**Roadmap version:** 1.0
**Last updated:** October 31, 2026
**Status:** Phase 0 complete; Phase 1 complete within verified local MVP scope; Phases 2–7 pending.

---

# 1. Project Vision

RepoLens AI is an AI-powered repository intelligence platform that helps developers understand, analyze, evaluate, and improve real software repositories.

The project evolves from the existing PathReview codebase into a more capable system combining:

- Real GitHub repository ingestion.
- Source-code analysis and architecture understanding.
- Verifiable, evidence-backed findings and reports.
- Large language model reasoning over repository contents.
- Agentic AI workflows and tool orchestration.
- Model Context Protocol (MCP) integrations.
- Retrieval-Augmented Generation (RAG).
- Multi-tenant data isolation and role-based authorization.
- AI evaluation, hallucination detection, and performance benchmarking.
- Open-weight model fine-tuning using LoRA/QLoRA.
- Production deployment, observability, and reliability engineering.
- Real-user onboarding, feedback, and continuous improvement.

The objective is to build a genuine, technically defensible AI engineering product—not a demonstration based on hardcoded feedback, fabricated findings, or disconnected AI components.

## 1.1 Core product experience

A user should eventually be able to:

1. Register and authenticate.
2. Connect or select a GitHub repository.
3. Ingest the repository's actual source files and metadata.
4. Analyze its architecture, dependencies, implementation patterns, and potential problems.
5. Ask natural-language questions about the repository.
6. Receive grounded explanations with verifiable file paths, commit SHAs, line ranges, and source excerpts.
7. Run multi-step AI investigations using authorized tools.
8. Generate useful repository reports with traceable evidence.
9. Revisit previous analyses and compare repository revisions.
10. Manage access, monitor jobs, and review analysis history.
11. Evaluate AI output quality, reliability, latency, and cost.

Not every capability belongs in Phase 1. The product is developed incrementally according to the roadmap below.

---

# 2. Authoritative Product Roadmap

**There are eight major phases, numbered 0 through 7.**

These are product phases. Their definitions must not be changed merely because implementation work was subdivided or renumbered.

| Phase | Name | Primary objective | Current status |
|---|---|---|---|
| 0 | Audit | Inspect PathReview and identify technical, architectural, security, and reuse issues | Complete |
| 1 | Core MVP | Real GitHub ingestion, analysis, evidence-backed reporting, authentication, and functional frontend | Complete within verified local scope |
| 2 | Agentic AI + MCP | Multi-step LLM agents, MCP tools, justified orchestration, retries, and persistent state | Not started |
| 3 | Multi-Tenant RAG | Advanced retrieval, vector storage, workspace isolation, and role-based access | Partially implemented ahead of schedule; phase not complete |
| 4 | AI Evaluation | Benchmark datasets, hallucination detection, accuracy, latency, and cost evaluation | Partially implemented ahead of schedule; phase not complete |
| 5 | LLM Fine-Tuning | Fine-tune an open-weight model with LoRA/QLoRA and compare with baseline/API models | Not started |
| 6 | Production Deployment | Cloud hosting, CI/CD, monitoring, security, scalability, and reliability | Not started |
| 7 | Real Users | Onboarding, user feedback, usage metrics, and iterative improvement | Not started |

## 2.1 Roadmap invariants

The following rules apply throughout the project:

1. The original eight-phase roadmap remains authoritative.
2. Implementation milestones do not redefine product phases.
3. A phase is complete only when its documented acceptance criteria are verified.
4. Completing work intended for a later phase does not automatically complete that phase.
5. Existing verified functionality should be reused, not rebuilt without justification.
6. Every phase requires an implementation specification, testing checkpoints, and a completion report.
7. Reported results must distinguish actual verification from mocks, synthetic fixtures, assumptions, and future plans.
8. No implementation agent may silently expand scope, weaken security requirements, or declare unverified capabilities complete.
9. Production readiness, public redistribution rights, and functional correctness are separate decisions.
10. Changes to this master roadmap require explicit user approval.

---

# 3. Repository History, Provenance, and Working Environment

## 3.1 Project origin

RepoLens AI was established from the PathReview project while preserving its existing Git history and provenance.

Original PathReview working directory:

`C:\Visual Studio Folder\Codepath\AI 201\pathreview`

RepoLens AI working directory:

`C:\Visual Studio Folder\Codepath\AI 201\repolens-ai`

Known GitHub references:

- Original upstream: `https://github.com/ascherj/pathreview`
- Existing user fork: `https://github.com/AhmadM2409/pathreview`

RepoLens AI must remain an independent development target.

## 3.2 Preservation requirements

- Never modify the original PathReview working directory during RepoLens implementation.
- Never use the original PathReview application database as a RepoLens test database.
- Never delete or overwrite original PathReview Docker volumes or containers.
- Preserve original Git history, authorship, and existing attribution.
- Do not invent exclusive ownership or copyright claims.
- Do not assume public redistribution rights are fully resolved.
- Do not stage, commit, push, rewrite history, change remotes, or create remote repositories without explicit authorization.

## 3.3 Licensing checkpoint

The inherited project contains MIT-related declarations, but previous audits did not conclusively establish a standalone authoritative upstream license and all applicable copyright notices.

Before public redistribution:

1. Inspect the upstream repository's actual licensing terms.
2. Review inherited source-file notices and dependencies.
3. Determine applicable attribution and notice obligations.
4. Preserve required notices and provenance.
5. Document unresolved issues rather than guessing.

Local development completion does not constitute redistribution approval.

## 3.4 Current technology baseline

The implementation currently uses:

| Layer | Technology |
|---|---|
| Frontend | React, TypeScript, Tailwind CSS |
| Backend | Python, FastAPI |
| Data access | SQLAlchemy |
| Database | PostgreSQL |
| Migrations | Alembic |
| Vector storage | PostgreSQL with pgvector |
| Durable processing | PostgreSQL-backed jobs and independent workers |
| Source ingestion | GitHub repository tree/blob ingestion |
| Deterministic analysis | Python AST and source-backed rules |
| Keyword retrieval | BM25 |
| Semantic retrieval | Embedding-based cosine search |
| Hybrid retrieval | Reciprocal Rank Fusion |
| Local embeddings | Nomic Embed Text v1.5 through LM Studio |
| Future local LLM | Qwen 3.5 9B through LM Studio |
| Optional hosted embeddings | Mistral embedding adapter, not live verified |
| Testing | Pytest, frontend tests, TypeScript/build checks, Docker integration |

This is the verified architectural baseline, not a restriction against justified future changes.

---

# 4. Phase 0 — Technical Audit

## Goal

Inspect the inherited PathReview codebase and establish an evidence-based implementation plan.

## Required work

- Inventory backend, frontend, database, ingestion, retrieval, and AI modules.
- Identify placeholders, disconnected components, and broken workflows.
- Audit authentication and authorization.
- Inspect schema and migration consistency.
- Examine repository ingestion and analysis behavior.
- Review background processing and failure handling.
- Identify security and provenance risks.
- Establish a safe development baseline.

## Completion criteria

- Major architectural components documented.
- Existing functionality and limitations identified.
- Critical security and integration risks recorded.
- Phase 1 implementation dependencies understood.
- Original PathReview preserved.

## Status

**COMPLETE.**

Phase 0 audit documents are preserved under the project's documentation directory.

---

# 5. Phase 1 — Foundation & Core MVP

## Goal

Turn PathReview's partially implemented system into the first genuinely functional version of RepoLens AI.

By the end of Phase 1, a user must be able to log in, select a real GitHub repository, analyze its actual code, and receive an evidence-backed report.

The MVP must not rely on fabricated findings or hardcoded analysis responses.

## 5.1 Original implementation plan

The following is the original Phase 1 specification. Its numbering is preserved for historical and planning accuracy.

| Original step | Task | Expected result |
|---|---|---|
| 1.1 | Repository setup | Establish RepoLens AI, preserve PathReview provenance, resolve reuse permissions |
| 1.2 | Fix authentication and authorization | Users can access and analyze only their authorized resources |
| 1.3 | Repair database and API contracts | Models, migrations, uploads, and API schemas work together |
| 1.4 | Implement GitHub repository ingestion | Retrieve actual repository files, README, dependencies, and commit SHA |
| 1.5 | Standardize ingestion and RAG interfaces | Compatible source, chunk, embedding, and retrieval contracts |
| 1.6 | Connect the analysis pipeline | Replace placeholder feedback with actual repository analysis |
| 1.7 | Implement evidence-backed reporting | Findings cite real file paths, line numbers, and repository revision |
| 1.8 | Repair background processing | Safe database sessions, persistent failures, and accurate job statuses |
| 1.9 | Connect the frontend | Repository selection, analysis progress, results, and evidence navigation |
| 1.10 | Implement integration and security tests | Verify the complete workflow and prevent cross-user access |

## 5.2 Original completion criteria

Phase 1 is complete only when:

- A real GitHub repository can be ingested and analyzed.
- The resulting report is based on actual repository contents.
- Findings reference valid source evidence.
- Different users cannot access each other's repositories or reports.
- Failed analyses are recorded as failures, not successful reports.
- Backend, frontend, and end-to-end integration tests pass for the required workflow.

The deliverable is a working RepoLens AI MVP, not merely a collection of implemented modules.

## 5.3 Actual implementation history

During development, the implementation sequence was expanded and renumbered. These milestones must not be confused with the original Phase 1 steps.

| Actual implementation milestone | Delivered capability |
|---|---|
| 1.1 | Independent repository setup and provenance preservation |
| 1.2 | Authentication and authorization hardening |
| 1.3 | Canonical data contracts and database migrations |
| 1.4 | Verified GitHub ingestion with immutable revision identity |
| 1.5 | Deterministic analysis, source-backed findings, evidence, and reports |
| 1.6 | Durable PostgreSQL background processing |
| 1.6.1 | Stabilization, regression repair, and integration verification |
| 1.7A | Secure revision-scoped BM25 keyword retrieval |
| 1.7B | Durable embedding generation and pgvector indexing |
| 1.7C1 | Secure semantic retrieval |
| 1.7C2 | Secure hybrid retrieval |
| 1.7C3 | Final integration, retrieval-quality evaluation, and local verification |

The original requirements were implemented across these milestones rather than in their original numerical order.

## 5.4 Verified Phase 1 capabilities

### Repository ingestion

- Authenticated GitHub repository ingestion.
- Immutable commit SHA resolution.
- Source path, content hash, and line-range preservation.
- Canonical source and chunk persistence.
- Bounded fetching and source validation.
- No execution of ingested repository code.

### Analysis and reporting

- Deterministic source-code analysis.
- Source-backed observations and potential findings.
- Verifiable evidence and repository revision identity.
- Persistent reports and analysis results.
- Atomic result publication.
- Explicit failure states rather than fabricated success.

### Authentication and security

- Active-user authentication.
- Service-layer authorization.
- User/profile/repository/revision ownership checks.
- Cross-user resource isolation.
- Source and evidence integrity validation.
- Sanitized errors and sensitive-log handling.

### Background processing

- Durable PostgreSQL job queue.
- Independent workers.
- Atomic job claims.
- Heartbeats and leases.
- Execution fencing.
- Bounded retries.
- Cancellation.
- Worker recovery.
- Accurate persisted job states.

### Frontend

- Authenticated application workflow.
- Repository ingestion and analysis interfaces.
- Job progress and failure presentation.
- Findings and report navigation.
- Frontend test and production-build verification.

### Additional retrieval infrastructure

The following was implemented ahead of the original MVP's minimum requirements:

- Request-local BM25 keyword search.
- Versioned embedding index generations.
- PostgreSQL pgvector storage.
- Local Nomic embeddings.
- A separately controlled Mistral embedding adapter.
- Exact cosine semantic retrieval.
- Hybrid retrieval using Reciprocal Rank Fusion.
- Authenticated, revision-scoped search APIs.
- Canonical source citations.
- A small retrieval-quality evaluation harness.

These capabilities form part of the starting baseline for Phases 3 and 4.

## 5.5 Current technical verification

Phase 1.7C3 reported:

| Verification | Result |
|---|---|
| Backend regression | 1,019 passed; 0 failed; 0 skipped |
| Frontend tests | 45 passed |
| TypeScript | Passed |
| Frontend production build | Passed |
| npm audit | 0 reported vulnerabilities |
| Scoped Python lint/format | Passed |
| Database migration | 007 |
| Database schema parity | Verified |
| Real GitHub ingestion | Verified locally |
| Local Nomic indexing | Verified |
| Keyword retrieval | Verified |
| Semantic retrieval | Verified |
| Hybrid retrieval | Verified |
| API restart recovery | Verified |
| Worker recovery | Verified |
| Bounded database interruption test | 12/12 jobs completed |
| Cancellation test | 4 cancellations; no partial reports |
| Live Mistral | Not performed |

The backend run reported 8,478 warnings, predominantly inherited deprecations. Passing tests do not imply all technical debt is resolved.

## 5.6 Important limitations

Phase 1 currently performs **deterministic repository analysis**, not LLM-generated repository reasoning.

Nomic embeddings power retrieval but do not generate analysis reports.

Qwen-based analysis, natural-language answers, autonomous investigation, and MCP orchestration are not implemented.

A public GitHub ingestion example may legitimately produce zero findings. Synthetic tests establish that nonempty source-backed findings can be persisted, but must not be represented as findings from that public example.

The completed Phase 1 is therefore a functional repository-analysis MVP with advanced retrieval infrastructure, not the final AI-powered product.

## 5.7 Phase 1 retrieval evaluation

The C3 benchmark used:

- 16 synthetic source documents.
- 20 fixed queries.
- 18 answerable queries.
- 2 unanswerable queries.
- Real local Nomic embeddings.
- Authenticated PostgreSQL retrieval handlers.

| Mode | Recall@5 | Recall@10 | MRR@10 | nDCG@10 |
|---|---:|---:|---:|---:|
| Keyword | 1.0000 | 1.0000 | 0.9074 | 0.9347 |
| Semantic | 1.0000 | 1.0000 | 0.9722 | 0.9795 |
| Hybrid | 1.0000 | 1.0000 | 0.9722 | 0.9795 |

Semantic and hybrid retrieval returned candidates for both unanswerable queries.

These results establish reproducible local diagnostic coverage, **not production retrieval quality or reliable answerability detection**.

## 5.8 Phase 1 status

**COMPLETE WITHIN VERIFIED LOCAL MVP SCOPE.**

This status does not certify:

- LLM-based reasoning.
- Agentic workflows.
- Production deployment.
- Public redistribution.
- Live hosted Mistral operation.
- Production-scale retrieval quality.
- Enterprise multi-tenancy.

The original roadmap remains active.

---

# 6. Phase 2 — Agentic AI + MCP

## Goal

Transform RepoLens AI from a deterministic repository-analysis application into a grounded, LLM-powered repository intelligence system capable of performing controlled multi-step investigations.

Phase 2 must build on the verified ingestion, analysis, retrieval, authorization, and worker infrastructure from Phase 1.

## 6.1 Required capabilities

### 2.1 — LLM provider integration

Implement a controlled model interface for reasoning and generation.

Initial development target:

- Local LM Studio.
- Qwen 3.5 9B.
- OpenAI-compatible API interface where appropriate.
- Explicit model identity and configuration.
- Bounded inference timeouts.
- Input/output limits.
- Structured error handling.
- No silent provider fallback.

Hosted models may be added later through explicit configuration and authorization.

**Mistral usage policy:** No live or paid Mistral API calls until explicitly approved after Phase 1. Completion of Phase 1 does not itself authorize transmission of source code or queries to Mistral.

### 2.2 — Grounded repository question answering

Enable questions such as:

- What does this repository do?
- How is authentication implemented?
- Where are database sessions managed?
- How does the background worker recover from failures?
- Which files implement a particular feature?
- What evidence supports a suspected security problem?

Answers must:

- Use authorized repository content.
- Identify the exact repository revision.
- Cite canonical source paths and line ranges.
- Distinguish observed code behavior from interpretation.
- Avoid inventing files, functions, vulnerabilities, or test results.
- Abstain or express uncertainty when evidence is insufficient.

Retrieval results are supporting context, not automatically verified answers.

### 2.3 — Multi-step AI investigation

Introduce an agentic workflow capable of:

1. Understanding the user's investigation objective.
2. Selecting authorized retrieval or analysis tools.
3. Gathering relevant evidence.
4. Inspecting additional files when justified.
5. Comparing observations across sources.
6. Producing a grounded explanation or report.
7. Stopping when the evidence is insufficient or a limit is reached.

The system must not execute arbitrary repository code merely because the model requests it.

### 2.4 — MCP integration

Implement Model Context Protocol support where it provides meaningful tool interoperability.

Candidate tool capabilities:

- List authorized repositories and revisions.
- Search repository source.
- Retrieve verified source excerpts.
- Retrieve deterministic analysis results.
- Inspect evidence-backed findings.
- Read permitted job and report status.

Every tool must enforce authentication, authorization, input validation, and resource limits independently of model instructions.

The model must never choose an arbitrary owner, bypass repository scope, or supply unrestricted network destinations.

### 2.5 — Orchestration framework decision

Evaluate LangGraph against simpler explicit orchestration.

Use LangGraph if its state-machine, persistence, interrupt, and tool orchestration capabilities materially improve the implementation.

Do not introduce a framework solely for resume keywords.

Document the choice and its tradeoffs.

### 2.6 — Persistent agent state

Implement durable investigation state, including:

- Investigation identity and ownership.
- Target repository and immutable revision.
- Workflow status and current step.
- Tool invocation history and sanitized results.
- Evidence references.
- Retry/timeout/cancellation state.
- Final answer or failure outcome.

Reuse existing durable worker infrastructure where practical.

Do not create a second independent job system without an explicit architectural justification.

### 2.7 — Guardrails and failure handling

Required controls:

- Maximum tool calls and reasoning steps.
- Maximum context and output sizes.
- Bounded timeouts and retries.
- Explicit cancellation.
- Prompt-injection resistance for repository content.
- No arbitrary code execution.
- No unapproved external data transmission.
- No unauthorized filesystem or network access.
- No fabricated tool results.
- No secret leakage.
- No silent conversion of failed workflows into successful reports.

### 2.8 — Agentic frontend experience

Expose the new functionality through the existing React application.

The user should be able to:

- Select an authorized repository/revision.
- Ask a repository question.
- Start a bounded investigation.
- View actual workflow progress.
- Inspect evidence citations.
- Review completed answers and failures.
- Reopen persisted investigations.

Avoid a wholesale frontend rewrite.

### 2.9 — Testing and evaluation

Test:

- Local Qwen inference integration.
- Structured tool contracts.
- Authorization for every tool.
- Cross-user and cross-revision isolation.
- Prompt injection.
- Hallucinated citations.
- Missing evidence and abstention.
- Tool timeouts and failures.
- Worker/API restarts.
- Cancellation and retry behavior.
- Persistent workflow state.
- End-to-end frontend/backend behavior.

Mocked model tests and real local-model tests must be distinguished.

### 2.10 — Phase 2 integration and completion

Deliver a working, locally verified AI investigation experience.

## Phase 2 completion criteria

Phase 2 is complete only when:

- A real local LLM can answer questions about an ingested repository.
- Answers are grounded in authorized canonical source evidence.
- Multi-step workflows can invoke approved tools.
- MCP integration is operational and access-controlled.
- Investigation state persists across relevant process restarts.
- Failure, cancellation, timeout, and retry behavior are truthful.
- Prompt-injection and cross-user security tests pass.
- Backend, frontend, and real local end-to-end tests pass.
- Generated findings are not silently treated as deterministic verified findings.

**Phase 2 status: NOT STARTED.**

---

# 7. Phase 3 — Multi-Tenant RAG

## Goal

Develop RepoLens AI's retrieval subsystem into a scalable, secure, workspace-aware knowledge and reasoning platform.

Existing Phase 1 retrieval functionality is the starting point.

## 7.1 Required capabilities

### 3.1 — Retrieval architecture audit

Evaluate the existing:

- BM25 retrieval.
- Nomic semantic embeddings.
- pgvector storage.
- Reciprocal Rank Fusion.
- Canonical citation system.
- Revision-scoped index generations.
- Corpus and response limits.

Identify which components can be retained unchanged and which require measurable improvements.

### 3.2 — Workspace and organization model

Introduce explicit workspaces or organizations where justified.

Define:

- Workspace ownership.
- Membership.
- Invitations.
- Resource association.
- User roles.
- Membership lifecycle.
- Revocation behavior.

Do not assume the existing User → Profile hierarchy already implements organizations.

### 3.3 — Role-based access control

Implement explicit role permissions such as:

- Owner.
- Administrator.
- Maintainer or editor.
- Viewer.

Exact roles and permissions must be specified before implementation.

Apply authorization consistently to APIs, background jobs, retrieval, indexes, reports, and MCP tools.

### 3.4 — Multi-tenant retrieval isolation

Guarantee that:

- Retrieval candidates are scoped before ranking.
- Embedding generations belong to authorized resources.
- Cache entries cannot leak across workspaces.
- Membership revocation invalidates access.
- Cross-tenant citations cannot be returned.
- Background workers cannot bypass tenant scope.

Test concurrent and adversarial access.

### 3.5 — Advanced retrieval

Evaluate improvements such as:

- Better code-aware chunking.
- Structural or symbol-aware retrieval.
- Query rewriting.
- Metadata filters.
- Reranking.
- Context expansion.
- Multi-file relationship retrieval.
- Revision comparison.
- Repository-scale indexing.

Introduce each technique only when benchmarks justify its complexity.

### 3.6 — Vector database evaluation

Continue using pgvector unless evidence supports another system.

Evaluate alternatives against:

- Retrieval accuracy.
- Isolation.
- Latency.
- Operational complexity.
- Cost.
- Index lifecycle.
- Backup and recovery.
- Consistency with canonical PostgreSQL records.

Do not add a second vector database merely to satisfy a technology checklist.

### 3.7 — Index lifecycle and synchronization

Implement or strengthen:

- Revision-aware indexing.
- Index invalidation.
- Reindexing.
- Configuration/version migration.
- Cleanup of obsolete generations.
- Bounded storage growth.
- Failure recovery.
- Index health reporting.

### 3.8 — Frontend and workspace experience

Expose workspace permissions, repository selection, indexing state, and advanced search capabilities.

### 3.9 — Security and integration testing

Cover workspace roles, membership changes, revocation, index isolation, retrieval accuracy, and recovery.

### 3.10 — Phase 3 completion

## Phase 3 completion criteria

- Workspaces and role-based access are functional.
- Retrieval is correctly isolated across tenants.
- Existing keyword, semantic, and hybrid behavior remains compatible or is explicitly versioned.
- Advanced retrieval improvements are measured against a baseline.
- Index lifecycle and recovery are reliable.
- Multi-user and multi-workspace integration tests pass.
- Relevant frontend workflows are operational.

**Phase 3 status: NOT COMPLETE.**

Existing retrieval infrastructure is complete within its earlier verified scope, but workspace-level multi-tenancy and the full Phase 3 requirements are not implemented.

---

# 8. Phase 4 — AI Evaluation

## Goal

Establish reproducible evidence for RepoLens AI's retrieval quality, answer accuracy, groundedness, hallucination behavior, latency, reliability, and cost.

The evaluation system must assess the full AI workflow, not only search ranking.

## 8.1 Required capabilities

### 4.1 — Evaluation architecture

Build a versioned evaluation framework with:

- Stable datasets.
- Reproducible execution.
- Explicit model and configuration versions.
- Baseline comparisons.
- Archived results.
- Failure categorization.
- Human-review procedures.

### 4.2 — Benchmark datasets

Develop multiple datasets covering:

- Small and medium repositories.
- Multiple programming languages.
- Security-related questions.
- Architecture questions.
- Multi-file reasoning.
- Dependency analysis.
- Exact-symbol lookup.
- Ambiguous queries.
- Unanswerable questions.
- Prompt-injection attempts.
- Repository revision changes.

Use appropriately licensed public repositories, synthetic fixtures, or approved private datasets.

Never fabricate benchmark provenance.

### 4.3 — Retrieval evaluation

Continue measuring:

- Recall@k.
- MRR.
- nDCG.
- Citation accuracy.
- Relevant-context coverage.
- Query latency.

Retain the Phase 1 synthetic benchmark as a regression fixture, not as the sole quality benchmark.

### 4.4 — Answer quality

Evaluate:

- Factual correctness.
- Evidence support.
- Citation validity.
- Completeness.
- Relevance.
- Uncertainty handling.
- Abstention on insufficient evidence.

Distinguish retrieved candidates from answerable questions.

### 4.5 — Hallucination and groundedness

Measure unsupported claims, invented source locations, incorrect line ranges, fabricated findings, and overconfident conclusions.

A generated answer must not be considered correct merely because it contains citations.

### 4.6 — Agent evaluation

Measure:

- Task completion.
- Tool-selection correctness.
- Tool-call count.
- Unnecessary actions.
- Recovery from failures.
- State persistence.
- Authorization compliance.
- Prompt-injection resistance.

### 4.7 — Performance and reliability

Measure:

- End-to-end latency.
- Model inference latency.
- Retrieval latency.
- Queue wait time.
- Worker execution time.
- Timeouts and retries.
- Throughput under defined load.
- Resource utilization.
- Recovery behavior.

Separate local development benchmarks from production-scale claims.

### 4.8 — Cost evaluation

Track:

- Input/output tokens.
- Hosted API costs when applicable.
- Embedding costs.
- Infrastructure costs.
- Local GPU/compute resource usage.
- Cost per successful task.

Local inference is not automatically free in an operational cost model.

### 4.9 — Model comparisons

Compare local Qwen, approved hosted models, and later fine-tuned variants on identical tasks where feasible.

Clearly record differences in model size, hardware, prompts, retrieval configuration, and evaluation conditions.

### 4.10 — Phase 4 completion

## Phase 4 completion criteria

- Reproducible end-to-end evaluation suite.
- Multiple representative datasets.
- Retrieval and generated-answer metrics.
- Explicit hallucination and abstention measurements.
- Agent correctness and security evaluation.
- Latency, reliability, and cost measurements.
- Archived baseline and comparison reports.
- Documented limitations and failure cases.

**Phase 4 status: NOT COMPLETE.**

Phase 1 supplied a preliminary retrieval-quality harness, not a full AI evaluation system.

---

# 9. Phase 5 — LLM Fine-Tuning

## Goal

Fine-tune an appropriate open-weight model for repository understanding or evidence-grounded analysis, then determine whether it improves results relative to strong untuned baselines.

Fine-tuning is an experiment, not a guaranteed product improvement.

## 9.1 Required capabilities

### 5.1 — Task selection

Identify a narrow task where fine-tuning may be valuable, such as:

- Structured repository summaries.
- Evidence-grounded explanations.
- Classification of code patterns.
- Tool-call planning.
- Structured analysis output.

Choose based on Phase 4 evaluation results.

### 5.2 — Model selection

Select an open-weight model based on:

- License and permitted use.
- Hardware requirements.
- Context length.
- Code understanding.
- Tool-use capability.
- Baseline evaluation performance.

Do not assume the existing Qwen deployment is automatically the best training candidate.

### 5.3 — Training data

Prepare licensed, deduplicated, validated examples with explicit train/validation/test separation.

Prevent repository, task, and benchmark leakage.

Remove secrets and unauthorized private data.

### 5.4 — LoRA/QLoRA implementation

Implement parameter-efficient fine-tuning with reproducible:

- Base model identity.
- Quantization settings.
- Adapter configuration.
- Training hyperparameters.
- Random seeds.
- Dataset versions.
- Checkpoints.
- Hardware configuration.

### 5.5 — Training infrastructure

Use suitable local or approved cloud hardware.

Document memory limits, compute costs, checkpoints, and recovery.

### 5.6 — Evaluation against baselines

Compare:

- Untuned local model.
- Fine-tuned model.
- Strong prompting baseline.
- RAG-assisted baseline.
- Approved hosted API models.

Use held-out datasets and identical evaluation criteria.

### 5.7 — Safety and regression analysis

Check whether fine-tuning introduces:

- Hallucinations.
- Worse citation behavior.
- Tool-use regressions.
- Reduced abstention.
- Security failures.
- Overfitting.

### 5.8 — Model packaging and versioning

Record adapter artifacts, configuration, provenance, license, and reproducible inference instructions.

### 5.9 — Integration decision

Deploy the fine-tuned model only if measured benefits justify the operational and maintenance costs.

Otherwise retain the better baseline and document the negative result.

### 5.10 — Phase 5 completion

## Phase 5 completion criteria

- At least one reproducible LoRA/QLoRA training experiment.
- Documented training data provenance.
- Held-out evaluation.
- Baseline/API comparisons.
- Resource and cost reporting.
- Security and groundedness regression checks.
- Evidence-based adoption or rejection decision.

**Phase 5 status: NOT STARTED.**

---

# 10. Phase 6 — Production Deployment

## Goal

Deploy RepoLens AI as a secure, observable, maintainable, scalable service.

Passing local tests is not sufficient for production certification.

## 10.1 Required capabilities

### 6.1 — Deployment architecture

Select a hosting architecture for:

- Frontend.
- FastAPI backend.
- PostgreSQL/pgvector.
- Durable workers.
- Model inference.
- Object storage if needed.
- Monitoring and logs.

Document tradeoffs and expected costs.

### 6.2 — CI/CD

Implement automated:

- Backend tests.
- Frontend tests.
- Type checks.
- Lint/format checks.
- Dependency and secret scanning.
- Container builds.
- Migration validation.
- Deployment checks.
- Rollback procedures.

### 6.3 — Secrets and environment security

Use production secret management, least privilege, controlled configuration, and secure rotation.

Never commit credentials or expose them in frontend bundles.

### 6.4 — Database operations

Implement:

- Backups.
- Restore drills.
- Migration procedures.
- Access restrictions.
- Connection limits.
- Storage monitoring.
- Disaster recovery planning.

### 6.5 — Application security

Review:

- Authentication/session security.
- Workspace authorization.
- API abuse prevention.
- Input validation.
- SSRF protection.
- Prompt injection.
- Model/tool permissions.
- Sensitive-data retention.
- Dependency vulnerabilities.

### 6.6 — Observability

Implement centralized:

- Structured logs.
- Metrics.
- Tracing where justified.
- Job monitoring.
- Error reporting.
- Alerts.
- Model latency and usage metrics.

Avoid recording sensitive source content or credentials.

### 6.7 — Scalability and performance

Load-test the API, workers, indexing, retrieval, and model-serving components.

Define realistic capacity targets based on available infrastructure and user requirements.

### 6.8 — Reliability engineering

Verify:

- Graceful shutdown.
- Worker recovery.
- Database interruption handling.
- Deployment rollback.
- Index consistency.
- Data restoration.
- Service restart behavior.
- Failure isolation.

### 6.9 — Release readiness

Complete licensing/provenance review, security assessment, operational documentation, and deployment approval.

### 6.10 — Phase 6 completion

## Phase 6 completion criteria

- Accessible production deployment.
- Automated CI/CD.
- Secure secrets and permissions.
- Verified database backup/restore.
- Monitoring and alerting.
- Load and reliability testing.
- Documented operational procedures.
- Approved licensing and redistribution posture.
- No unresolved critical release blockers.

**Phase 6 status: NOT STARTED.**

---

# 11. Phase 7 — Real Users

## Goal

Validate RepoLens AI with actual users, collect feedback, measure product usefulness, and improve the system based on evidence.

## 11.1 Required capabilities

### 7.1 — User onboarding

Provide understandable registration, repository connection, first-analysis, and help experiences.

### 7.2 — Initial user cohort

Recruit an appropriately scoped set of users willing to test the product.

### 7.3 — Feedback collection

Collect structured feedback on:

- Ease of use.
- Report usefulness.
- Answer accuracy.
- Citation quality.
- Reliability.
- Performance.
- Missing features.

### 7.4 — Product analytics

Track privacy-conscious metrics such as:

- Successful onboarding.
- Repository ingestion completion.
- Analysis completion.
- Search and investigation usage.
- Task success.
- Error rates.
- Retention.
- Feature adoption.

### 7.5 — Quality monitoring

Monitor real-world failure patterns, hallucination reports, unsupported citations, and tool errors.

### 7.6 — Iterative improvements

Prioritize improvements using user impact, security, reliability, and implementation cost.

### 7.7 — Documentation and support

Provide clear product documentation, troubleshooting guidance, and support processes.

### 7.8 — User privacy and data management

Define repository-data retention, access controls, deletion procedures, and user consent.

### 7.9 — Product validation

Evaluate whether RepoLens AI solves meaningful developer problems and which capabilities are worth maintaining.

### 7.10 — Phase 7 completion

## Phase 7 completion criteria

- Real users have successfully onboarded.
- Users have completed actual repository-analysis workflows.
- Feedback and usage metrics are collected appropriately.
- Critical reliability and correctness issues are tracked.
- Product improvements are prioritized from real evidence.
- A documented assessment of product value and future direction exists.

**Phase 7 status: NOT STARTED.**

---

# 12. Implementation Workflow for Codex

Every future phase must follow a controlled process.

## 12.1 Specification before implementation

Before changing code:

1. Read this master roadmap.
2. Read `docs/IMPLEMENTATION_STATUS.md`.
3. Read the previous phase's completion report.
4. Inspect actual relevant source files and tests.
5. Identify existing reusable components.
6. Define phase scope, dependencies, and acceptance criteria.
7. Produce a phase-specific implementation specification.
8. Identify security and migration implications.
9. Obtain approval for architectural changes with material consequences.

No implementation should begin based solely on a phase title.

## 12.2 Phase-specific specifications

Create separate Markdown implementation specifications for each remaining phase.

Suggested paths:

- `docs/phase-02/PHASE-2-IMPLEMENTATION-SPEC.md`
- `docs/phase-03/PHASE-3-IMPLEMENTATION-SPEC.md`
- `docs/phase-04/PHASE-4-IMPLEMENTATION-SPEC.md`
- `docs/phase-05/PHASE-5-IMPLEMENTATION-SPEC.md`
- `docs/phase-06/PHASE-6-IMPLEMENTATION-SPEC.md`
- `docs/phase-07/PHASE-7-IMPLEMENTATION-SPEC.md`

Each specification must include:

- Objective.
- Existing verified baseline.
- In-scope work.
- Out-of-scope work.
- Architectural decisions.
- Dependencies.
- Data models and migrations.
- API and tool contracts.
- Security requirements.
- Resource and cost limits.
- Testing checkpoints.
- End-to-end verification.
- Acceptance criteria.
- Rollback and recovery considerations.
- Documentation deliverables.
- Stop boundary.

## 12.3 Sequential execution

Codex must implement one approved milestone at a time.

At each checkpoint:

1. Inspect the current implementation.
2. Make the smallest justified change.
3. Add or update tests.
4. Run targeted verification.
5. Check for regressions.
6. Document actual results.
7. Stop if a required dependency or architectural decision is unresolved.

Do not silently implement future phases.

## 12.4 Testing requirements

Testing must include, as applicable:

- Unit tests.
- API contract tests.
- PostgreSQL integration tests.
- Authorization and tenant-isolation tests.
- Worker and recovery tests.
- Model/provider contract tests.
- Prompt-injection tests.
- Frontend tests.
- TypeScript checks.
- Production build checks.
- Dependency/security checks.
- Real local model verification.
- End-to-end workflow verification.

Mocked tests are useful but must never be reported as live-model or production evidence.

## 12.5 Database and Docker safety

- Use dedicated RepoLens databases.
- Use disposable `repolens_verify_*` databases for verification.
- Preserve the original PathReview database and Docker resources.
- Do not perform destructive operations against shared or original resources.
- Use Alembic migrations rather than runtime schema creation.
- Preserve existing migration history unless a carefully reviewed correction is explicitly authorized.
- Test upgrades and schema parity.
- Test downgrades where supported and safe.
- Clean up only resources created for the current verification run.

## 12.6 Model and provider safety

- Prefer approved local models for development.
- Do not automatically switch to hosted models.
- Do not send repository content to external AI providers without explicit authorization.
- Do not read or expose credentials unnecessarily.
- Record model/version/configuration identity.
- Bound inference, embedding, retry, and tool-call budgets.
- Report actual model behavior separately from mocked behavior.
- Preserve canonical evidence independently of generated text.

## 12.7 Git safety

Unless explicitly authorized:

- Do not stage files.
- Do not commit.
- Do not push.
- Do not rewrite history.
- Do not change remotes.
- Do not create GitHub repositories.
- Do not delete branches.
- Do not modify original PathReview.

Git status, diff, and history inspection are permitted for verification.

## 12.8 Reporting requirements

Every milestone completion report must state:

1. What was implemented.
2. Which files were created or modified.
3. Which tests actually ran.
4. Exact pass/fail/skip counts.
5. Relevant warnings and limitations.
6. Live versus mocked verification.
7. Security and isolation results.
8. Migration/database status.
9. Preserved compatibility.
10. Known unresolved issues.
11. Whether acceptance criteria were met.
12. Whether the next milestone was started.

Use the statuses:

- **PASS:** All required acceptance criteria verified.
- **PARTIAL:** Some criteria met, but required work remains.
- **BLOCKED:** Required dependency or verification unavailable.
- **FAIL:** Required behavior is broken or verification fails.

Do not label a phase complete merely because its code was written.

---

# 13. Current Project State and Immediate Next Actions

## 13.1 Current baseline

As of October 31, 2026:

- Phase 0: Complete.
- Phase 1: Complete within verified local MVP scope.
- Phase 2: Not started.
- Phase 3: Partially implemented ahead of schedule; not complete.
- Phase 4: Partially implemented ahead of schedule; not complete.
- Phase 5: Not started.
- Phase 6: Not started.
- Phase 7: Not started.

The current backend database migration head is `007`.

The Phase 1 implementation remains uncommitted unless a later authorized action changes that state.

## 13.2 Immediate next actions

**Action 1 — Preserve this roadmap**

Save this document as:

`docs/MASTER_ROADMAP.md`

Treat it as the authoritative product roadmap.

**Action 2 — Reconcile implementation status**

Ensure `docs/IMPLEMENTATION_STATUS.md` references this roadmap and distinguishes original product phases from historical implementation milestones.

Do not rewrite historical phase reports.

**Action 3 — Review the Phase 1 baseline**

Before introducing Phase 2 changes, inspect:

- Git working-tree state.
- Existing migrations.
- Relevant security boundaries.
- Existing retrieval and worker contracts.
- Licensing/provenance uncertainty.

Do not commit or publish without approval.

**Action 4 — Create the Phase 2 specification**

Prepare:

`docs/phase-02/PHASE-2-IMPLEMENTATION-SPEC.md`

Break Phase 2 into independently testable implementation milestones.

The specification must reuse existing retrieval, canonical evidence, and durable worker infrastructure.

**Action 5 — Begin Phase 2 only after specification review**

Initial priority:

1. Local Qwen inference contract.
2. Grounded repository question answering.
3. Canonical citation validation and abstention.
4. Authorized tool interfaces.
5. MCP integration.
6. Controlled multi-step orchestration.
7. Persistent investigation state.
8. Frontend integration.
9. Security and reliability verification.
10. Complete local end-to-end evaluation.

This is a planning sequence, not authorization to implement all items at once.

---

# 14. Final Project Principles

RepoLens AI must remain:

**Evidence-driven.** Claims about source code must be traceable to actual repository content.

**Secure by design.** Authentication, ownership, authorization, and tenant isolation must apply at every layer.

**Reproducible.** Tests, evaluations, migrations, and model configurations must be documented and repeatable.

**Honest about AI capabilities.** Deterministic rules, embeddings, retrieval, LLM reasoning, and agentic workflows are distinct technologies and must be described accurately.

**Resilient.** Failures, retries, cancellations, worker restarts, and interrupted operations must produce truthful durable state.

**Incremental.** Build on verified components rather than replacing working infrastructure unnecessarily.

**Cost-conscious.** Local and hosted model usage must have explicit resource, privacy, and spending boundaries.

**Maintainable.** Introduce frameworks, services, and dependencies only when justified.

**Transparent about limitations.** Synthetic benchmark results, mocked provider tests, and local integration checks must never be presented as production certification.

**Faithful to the original roadmap.** Phase 0–7 remains the product plan. Implementation numbering may evolve, but the meaning of each product phase must not be silently changed.

---

# 15. Authoritative Completion Definition

The project is not complete when Phase 1 passes.

Phase 1 establishes the functional MVP.

Phase 2 introduces genuine LLM-powered and agentic repository intelligence.

Phase 3 establishes advanced workspace-aware RAG.

Phase 4 establishes comprehensive AI quality evaluation.

Phase 5 establishes reproducible fine-tuning and model comparisons.

Phase 6 establishes production operational readiness.

Phase 7 establishes real-world product validation.

**RepoLens AI's long-term goal is an evidence-grounded, secure, evaluated, production-ready AI engineering platform used by real developers.**

This master roadmap governs the remaining development process until explicitly revised by the project owner.




---

# 16. Roadmap Corrections, Clarifications & Execution Rules — Version 1.1

**Date:** October 31, 2026
**Purpose:** Preserve the original product vision while correcting implementation sequencing, scope boundaries, evaluation requirements, and phase-completion rules.

**IMPORTANT:** This section supplements and clarifies the master roadmap. It does not replace, rename, reorder, or eliminate any of the original eight product phases (0–7).

## 16.1 Why these corrections were necessary

During Phase 1 development, implementation milestones were expanded and renumbered. Work originally intended for later phases, particularly semantic retrieval and retrieval evaluation, was completed ahead of schedule.

This created confusion between:

1. The original product roadmap.
2. The implementation milestones used by Codex.
3. The capabilities actually implemented and verified.
4. The capabilities still required to complete the product.

The original roadmap remains authoritative.

**The purpose of these corrections is to prevent future scope drift, duplicated implementation, premature completion claims, and unnecessary architectural complexity.**

## 16.2 Correction 1 — Clarify Phase 1 completion

Phase 1 is considered complete **within its verified local MVP scope**, not as a complete AI engineering platform.

The existing application provides:

- Real GitHub repository ingestion.
- Deterministic source-code analysis.
- Evidence-backed findings and reports.
- Authentication and ownership isolation.
- Durable background processing.
- A functional frontend.
- Keyword, semantic, and hybrid retrieval infrastructure.

However, Phase 1 does **not** include LLM-generated repository reasoning, autonomous investigation, MCP orchestration, or fine-tuned models.

**Rule:** Never describe the deterministic analysis engine as an LLM-powered analysis engine.

Phase 1's completed status must not be used to claim that all originally envisioned AI capabilities already exist.

## 16.3 Correction 2 — Implement Phase 2 in a strict dependency order

Phase 2 remains **Agentic AI + MCP**, but its implementation must follow this progression:

### Stage A — LLM foundation

- Integrate the approved local Qwen model.
- Establish strict inference contracts.
- Implement bounded requests, timeouts, and error handling.
- Validate actual model responses.
- Verify real local inference before proceeding.

### Stage B — Grounded repository intelligence

- Connect LLM reasoning to existing authorized retrieval.
- Generate answers from verified repository evidence.
- Validate canonical citations.
- Distinguish facts, interpretations, and uncertainty.
- Implement explicit abstention when evidence is insufficient.
- Test hallucinations and prompt injection.

### Stage C — Authorized tools and MCP

- Define narrowly scoped repository tools.
- Enforce authentication and authorization for every tool.
- Implement MCP interfaces where interoperability is justified.
- Prevent arbitrary filesystem, network, or code-execution access.
- Test cross-user isolation and malicious tool inputs.

### Stage D — Multi-step agent orchestration

- Implement bounded multi-step investigations.
- Add tool-selection and execution policies.
- Evaluate LangGraph against simpler orchestration.
- Use LangGraph only when its capabilities justify the dependency.
- Enforce maximum steps, tool calls, context, time, and resources.

### Stage E — Durable state and recovery

- Persist investigation state.
- Reuse existing PostgreSQL worker infrastructure where practical.
- Support retries, cancellation, restart recovery, and accurate failure states.
- Prevent stale or unauthorized workflows from publishing results.

### Stage F — Frontend and end-to-end verification

- Integrate investigation and question-answering workflows into the existing frontend.
- Display citations, progress, failures, and persisted results.
- Verify the complete workflow with the real local model.
- Run security, integration, and regression tests.

**Rule:** Do not begin autonomous tool execution before grounded answers, citation validation, authorization, and prompt-injection defenses have passed their required tests.

## 16.4 Correction 3 — MCP is not an agent framework

Model Context Protocol (MCP) provides standardized interfaces for exposing and consuming tools and contextual resources.

It does not automatically provide:

- Agent reasoning.
- Planning.
- Durable workflow state.
- Authorization.
- Retries.
- Hallucination prevention.
- Reliable tool orchestration.

LangGraph is an optional orchestration framework, not a mandatory dependency.

**Rule:** Define the required capabilities first, then select the smallest justified architecture.

Do not introduce MCP, LangGraph, or multiple agent frameworks merely to increase the number of technologies used.

## 16.5 Correction 4 — Preserve and extend existing Phase 3 infrastructure

Phase 3 remains **Multi-Tenant RAG**.

Phase 1 already implemented substantial retrieval infrastructure:

- BM25.
- pgvector.
- Nomic embeddings.
- Versioned index generations.
- Exact semantic search.
- Reciprocal Rank Fusion.
- Canonical source citations.
- Revision-scoped authorization.

Phase 3 must build on these components rather than recreate them.

Its remaining major requirements include:

- Explicit workspaces or organizations.
- Membership management.
- Role-based access control.
- Workspace-level retrieval isolation.
- Revocation behavior.
- Advanced retrieval improvements supported by benchmarks.
- Index lifecycle and operational scalability.

**Rule:** Do not replace pgvector, introduce a second vector database, or rebuild retrieval without a documented technical reason supported by tests or measurements.

## 16.6 Correction 5 — Establish evaluation baselines before optimization

Phase 4 remains **AI Evaluation**.

The existing 16-document, 20-query retrieval benchmark is useful but insufficient to establish production retrieval quality or LLM correctness.

Before optimizing retrieval, prompts, agent behavior, or fine-tuned models:

1. Define representative evaluation datasets.
2. Establish held-out test cases.
3. Record baseline model and retrieval performance.
4. Define appropriate acceptance thresholds.
5. Include answerable and unanswerable questions.
6. Evaluate citation accuracy and unsupported claims.
7. Measure latency, reliability, and cost.
8. Preserve raw results and failure examples.

Evaluation datasets and thresholds must be established before tuning against them.

Do not repeatedly modify a benchmark to make a preferred approach appear superior.

**Rule:** A higher retrieval score does not automatically mean an LLM answer is correct, grounded, or safe.

Phase 2 must include minimum evaluation gates for its own safety and correctness. Phase 4 will expand these into a comprehensive evaluation system.

## 16.7 Correction 6 — Fine-tuning must be justified experimentally

Phase 5 remains **LLM Fine-Tuning**.

LoRA/QLoRA experimentation is a required research deliverable, but deploying the resulting model is not mandatory.

Before fine-tuning:

- Identify a specific weakness in the baseline model.
- Establish a measurable task objective.
- Prepare licensed and appropriately separated training/evaluation data.
- Compare against prompting and RAG improvements.
- Record training costs and resource requirements.
- Evaluate hallucinations, citation behavior, and regressions.

A fine-tuned model should be adopted only if it demonstrates sufficient measurable benefits.

**Rule:** A well-documented negative result is a valid experimental outcome. Do not deploy an inferior fine-tuned model merely to claim success.

## 16.8 Correction 7 — Do not postpone essential engineering practices until Phase 6

Phase 6 remains **Production Deployment**.

However, essential engineering practices must be maintained throughout Phases 2–5.

These include:

- Automated regression testing.
- Dependency and secret scanning.
- Authentication and authorization checks.
- Migration verification.
- Reproducible development environments.
- Safe configuration management.
- Structured error handling.
- Security-focused integration testing.
- Clear rollback and recovery procedures.

Basic CI should be introduced or maintained before production deployment when practical.

Phase 6 will formalize cloud deployment, production-grade CI/CD, monitoring, backups, scaling, disaster recovery, and operational readiness.

**Rule:** Production infrastructure can wait until Phase 6; fundamental correctness and security cannot.

## 16.9 Correction 8 — Objective completion criteria and no premature phase closure

Each implementation milestone and product phase must have explicit, testable acceptance criteria.

Use the following distinctions:

**Implemented:** The necessary code or configuration exists.

**Tested:** The implementation has passed specified automated or manual verification.

**Locally verified:** The required workflow has been demonstrated using the real local services and models.

**Production-ready:** Operational, security, reliability, deployment, and support requirements have been satisfied.

These statuses are not interchangeable.

A phase is complete only when its required capabilities and acceptance criteria have been verified.

Partial implementation of a later phase does not qualify that phase as complete.

If a required capability is missing, the phase must remain PARTIAL or BLOCKED, with the limitation explicitly documented.

## 16.10 Correction 9 — Protect the roadmap against conversation-context loss

The project previously experienced roadmap confusion because a long-running AI conversation retained recent implementation reports but lost access to the original product plan.

To prevent recurrence:

1. Treat `docs/MASTER_ROADMAP.md` as the authoritative product roadmap.
2. Read it before preparing a new phase specification.
3. Read `docs/IMPLEMENTATION_STATUS.md` for actual implementation state.
4. Consult the relevant phase completion reports for verification evidence.
5. Never reconstruct the original roadmap from milestone numbers alone.
6. Never assume a completion report supersedes the master roadmap.
7. If the roadmap is unavailable, request it instead of inventing missing phases.
8. Preserve original milestone mappings in documentation.
9. When starting a fresh ChatGPT or Codex session, supply or explicitly reference these documents.
10. Do not silently change the roadmap based on assumptions from conversation history.

**Rule:** The roadmap defines what must be built. Implementation reports describe what was built. Test evidence establishes what actually works.

## 16.11 Correction 10 — Explicit change-control policy

The original eight phases and their objectives are fixed unless the project owner explicitly approves a change.

Implementation details may evolve based on technical findings, but substantial changes require documented justification.

Examples requiring approval include:

- Changing the objective of a product phase.
- Removing a required capability.
- Adding a major framework or infrastructure service.
- Replacing the existing database or vector storage architecture.
- Introducing paid external model calls.
- Sending repository content to hosted providers.
- Performing destructive migrations.
- Modifying the original PathReview project.
- Changing Git remotes, committing, or publishing the project.
- Declaring a phase complete despite unmet acceptance criteria.

The AI assistant and Codex must distinguish recommendations from approved decisions.

## 16.12 Final execution instruction for future AI sessions

When continuing RepoLens AI development:

**FIRST:** Read the complete master roadmap, including this correction section.

**SECOND:** Inspect the actual implementation status and relevant phase reports.

**THIRD:** Identify which capabilities already exist and which remain unfinished.

**FOURTH:** Prepare the next phase's detailed Markdown implementation specification with explicit dependencies, checkpoints, security controls, and acceptance criteria.

**FIFTH:** Present the proposed implementation sequence for review.

**SIXTH:** Begin implementation only after approval, following the approved scope and verifying each milestone.

Do not skip steps, invent missing requirements, duplicate existing systems, or prematurely declare completion.

### Final authoritative status

- **Phase 0:** Complete.
- **Phase 1:** Complete within verified local MVP scope.
- **Phase 2:** Next — LLM foundation, grounded reasoning, MCP, and agentic workflows.
- **Phase 3:** Multi-Tenant RAG — partially implemented ahead of schedule, not complete.
- **Phase 4:** AI Evaluation — preliminary retrieval benchmarking exists, not complete.
- **Phase 5:** Fine-Tuning — pending.
- **Phase 6:** Production Deployment — pending.
- **Phase 7:** Real Users — pending.

**The next authorized activity is Phase 2 specification and planning, not automatic implementation.**

The objective remains unchanged: build RepoLens AI into a secure, evidence-grounded, evaluated, production-ready AI engineering platform, following the original Phase 0–7 roadmap.

---

# 17. Career Intelligence Extension — Job Fit Analyzer (J1–J4)

**Owner-approved roadmap extension — November 3, 2026.** This section adds Career Intelligence as complementary extension milestones. It does not replace, renumber or rewrite Sections 1–16, the original eight product phases (0–7), any completed milestone, or historical acceptance results. J1–J4 are implemented within their documented scopes; broader acceptance remains bounded by the status reports.

Primary technical reference: [Project Architecture and Product Master](PROJECT_ARCHITECTURE_AND_PRODUCT_MASTER.md), especially Sections 1–3 and 16–20. Current milestone evidence remains in the latest dated closures of [Implementation Status](IMPLEMENTATION_STATUS.md) and [Phase 2.8 report](phase-02/28-AGENTIC-FRONTEND.md). Source/configuration establish actual behavior; reports establish what was verified. Older status snapshots in Sections 1–16 remain historical and must not be mistaken for current progress or altered acceptance criteria.

## 17.1 Product identity and original goal

RepoLens AI is an AI-powered GitHub intelligence platform with two connected, independently valuable capabilities:

- **Repository Intelligence — existing:** selected-repository ingestion, immutable source, deterministic code analysis and source-backed reviews, retrieval, grounded repository Q&A, bounded multi-step investigations, local read-only MCP and durable workflows. It remains independently usable; its existing limitations and deferred acceptance gates remain documented.
- **Career Intelligence — proposed, NOT IMPLEMENTED:** a Job Fit Analyzer that compares a selected GitHub portfolio with specific job requirements and recommends evidence-based improvements. It extends Repository Intelligence; neither capability replaces the other.

The original user-facing goal is:

**GitHub profile URL + Job Description → Job Requirement Extraction → Portfolio Investigation → Evidence-Based Skill Matching → Explainable Fit Assessment → Prioritized Improvement Roadmap.**

The developer should understand how well inspected GitHub projects demonstrate this job's requirements; which requirements have actual implementation evidence; which are partial or documented claims; which lack sufficient available evidence; and what concrete improvements would strengthen the portfolio for that job.

**An unevidenced skill must never be described as a skill the developer definitively lacks.** GitHub coverage is incomplete evidence of a person. The primary output is an actionable improvement roadmap, not an arbitrary compatibility percentage. Do not claim the Job Fit Analyzer, cross-repository job matching or the overall demo MVP already exists.

## 17.2 Shared architecture and provenance boundaries

Reuse existing infrastructure wherever appropriate:

| Existing foundation | Intended extension use |
|---|---|
| Authentication and ownership | Active authenticated user and individually authorized portfolio resources |
| GitHub ingestion and immutable revisions | Verified selected public repository snapshots, exact commit SHAs |
| Canonical source/chunk storage and deterministic analysis | Inspectable implementation observations and exact quoted evidence |
| BM25 keyword retrieval | Requirement terms, identifiers and explicit source lookup |
| Local Nomic embeddings, PostgreSQL/pgvector | Semantic source retrieval over compatible ready generations |
| Hybrid retrieval/RRF | Bounded canonical evidence selection, not a skill score |
| Gemini reasoning | Explicitly authorized structured extraction, interpretation and recommendations |
| Grounded citation/support/completeness validation | Reject fabricated source references and unsupported/incomplete publication |
| Bounded investigation patterns | Purpose-specific controlled evidence gathering, not unrestricted autonomous actions |
| MCP read-only tools | Optional justified interoperability, not a mandatory new internal transport |
| PostgreSQL queue/workers and durable state | Existing claims, leases, fencing, cancellation, replay and inference-reservation principles |
| React/TypeScript/UI components | Authenticated navigation, bounded polling, truthful states and citation inspection |

Current Q&A/investigations and their durable records are primarily **single-repository/revision scoped**. Future portfolio orchestration must authorize each selected repository and immutable revision separately, retain a reproducible manifest, and preserve each citation's repository/revision/SHA/path/line identity. Do not relax existing filters, permit model-selected ownership or pretend an aggregation API already exists.

Career-generated matches/recommendations require explicit versioned result contracts. Do not silently write them as deterministic verified findings. Existing job queue, provider and evidence services should be extended only through a scoped implementation specification; this roadmap update creates no routes, tables, migrations or new job types.

## 17.3 J1 — Job & Portfolio Input

**Status: IMPLEMENTED within documented scope; live quality remains bounded.**

**Goal:** accept a GitHub profile URL and pasted job description, discover a bounded portfolio and prepare reproducible inputs for later analysis.

### Scope

- Validate GitHub profile URLs separately from existing repository URLs/owner-repo input. A profile/account identifier is not a repository ingestion address or verified GitHub account ownership.
- Discover associated public repositories with bounded pagination and explicit user selection. Define exclusions and coverage, including forks, archived, unavailable/private or otherwise excluded projects, without pretending private repositories can be exhaustively enumerated through public access.
- Use a configurable small repository limit; **proposed demo default: five**. Respect existing ingestion/file/byte/request/time limits and per-profile active-ingestion rules; schedule through existing workers rather than a second ingestion pipeline.
- Reuse verified single-repository ingestion and preserve exact immutable revisions/SHAs for all selected projects. Record failed/skipped/incomplete coverage honestly.
- Accept **mandatory pasted job-description text** for the demo, with length/encoding/meaningful-content validation and safe owner-scoped storage. Do not place sensitive job text in URLs or diagnostic logs.
- Specify a reproducible JD snapshot/hash and selected repository/revision manifest, with persistence/versioning/retention justified in the implementation specification.
- Preserve authentication, individual resource authorization, privacy and explicit hosted-processing consent. Public GitHub visibility does not grant blanket permission to transmit arbitrary personal or source data to Google.
- Job-posting URL extraction is optional future work and **must not block J1**. It requires a separate external-fetch/SSRF/content policy if later authorized.

### Acceptance criteria

1. Valid profile URL plus meaningful pasted JD can be accepted; invalid/unsupported URLs, malformed/oversized/empty text and unsafe inputs fail truthfully without arbitrary external fetching.
2. Discovery pagination, repository count/request limits and explicit selection are enforced and tested; coverage/exclusion reasons remain visible, including unavailable/private information limitations.
3. Selected ingested repositories resolve to actual verified immutable revision identities; manifest/JD snapshot are reproducible according to the approved persistence contract.
4. Partial ingestion/coverage is represented as partial/failed/skipped rather than a complete portfolio. Existing queue/ingestion authorization and deduplication guarantees remain intact.
5. Unauthenticated, inactive-user, cross-user and wrong-resource attempts are rejected at applicable API/service boundaries. Targeted backend/API tests cover positive and negative paths, persistence/rollback where introduced, and bounds.
6. Basic input/discovery verification requires no generative inference. Any live GitHub or other runtime verification needs an explicit bounded allowance in the later task.

**J1 does not perform fit scoring, AI requirement matching or recommendation generation.** Its specification must precede implementation and define exact API/schema/storage/coverage decisions and verification scope.

## 17.4 J2 — Evidence-Based Requirement Matching

**Status: IMPLEMENTED within documented scope; broader frozen quality remains partial.** Depends on reproducible J1 inputs and selected verified revisions.

**Goal:** extract individual job requirements and assess real evidence across the selected portfolio.

### Scope

- Produce versioned structured requirements with stable IDs and exact job-text provenance (quote/location), normalized skills/aliases, required versus preferred qualifications, technical expectations/experience depth and uncertainty.
- Deduplicate equivalent requirements without losing meaning; allow extraction review/correction before analysis where practical. Do not invent qualifications absent from the supplied job.
- Search real selected, authorized immutable repository revisions using existing keyword/semantic/hybrid infrastructure. Bound aggregate portfolio context, requests, time, tools and inference; per-repository limits alone are insufficient.
- Use Gemini for bounded extraction/interpretation only when explicitly enabled, consented and budgeted; keep Nomic semantic embeddings local and distinct from generation.
- Preserve canonical code citations and distinguish actual implementation from README claims, configuration declarations, dependency presence and authored tests. A declared dependency is not proof of deployed capability or professional experience.
- Classify each requirement as **demonstrated**, **partially demonstrated**, **documented/claimed** or **not evidenced**. Explain support, uncertainty and inspected coverage. Missing evidence is not missing personal ability.
- Produce an explainable requirement-by-requirement assessment, keeping generated interpretation distinct from deterministic facts/findings.
- Fit percentage is optional. If approved, scoring must be deterministic or explicitly documented, reproducible, transparently weighted and honest about unknown evidence/coverage. **The LLM must not invent percentages.**

### Acceptance criteria

1. Structured extraction validates against a strict versioned contract; each requirement traces to actual JD text, with required/preferred/alias/depth distinctions and meaningful deduplication.
2. Multi-repository evidence genuinely comes from more than one selected canonical repository where required by frozen cases; no fabricated cross-repository API/data or scripted evidence substituted for real service processing.
3. Every published citation validates source/chunk membership, repository, immutable revision/SHA, path, inclusive lines and quote. Code versus documentation/configuration evidence is distinguished correctly in positive/partial/negative examples.
4. Missing/partial evidence, unsupported claims, contradiction and uncertainty are handled truthfully; no blanket rejection can pass without positive controls. Structured assessment and any optional scoring are validated reproducibly.
5. Cross-user/revision/index/manifest isolation and in-flight revocation/transfer remain enforced. Foreign or stale evidence cannot be aggregated or published.
6. Freeze independent quality cases, expected classifications and thresholds before tuning/live inference. Distinguish deterministic provider doubles from actual authorized model results; preserve exposed historical failures.

## 17.5 J3 — Personalized Improvement Roadmap

**Status: IMPLEMENTED within documented scope; v4 is complete and browser acceptance remains outstanding.** Depends on J2 evidence assessment.

**Goal:** turn observed evidence gaps into concrete, individualized, prioritized improvements.

Each recommendation must include:

- Related job requirement and exact requirement identity/text.
- Existing supporting portfolio evidence and its limitations.
- What remains unevidenced or partially demonstrated, without claiming the person lacks the skill.
- Why the improvement matters for this job.
- A concrete action and its type: learning, coding, testing, documenting or deployment.
- An existing project to extend where appropriate, grounded in its actual architecture.
- Estimated effort/range and assumptions/uncertainty when supportable; otherwise explicitly unknown.
- Observable proof/evidence that would demonstrate completion.
- Priority and a documented rationale.

Useful actions may add a missing implementation, relevant tests, documentation for already implemented behavior or a reproducible deployment of a functioning project. Recommendations must be specific to actual job/portfolio evidence, not generic advice or unsupported hiring predictions. Proposed files/features must be labeled future work, never represented as current canonical evidence.

### Acceptance criteria

1. Every recommendation maps to a genuine extracted requirement and actual observation/coverage limitation; project-specific advice uses verified current project facts.
2. No fabricated existing capability/citation, unrelated generic action, arbitrary percentage or claim that unevidenced ability is absent can be published as fact.
3. Priorities, action types, effort uncertainty and completion proof are understandable and inspectable; learning versus documentation/evidence gaps remain distinct.
4. Versioned structured output preserves requirement/evidence/revision provenance. Failure, incomplete processing and cancellation cannot become a successful complete roadmap.
5. Frozen positive, partial, missing-evidence and invalid-output tests evaluate individualization and grounding, with explicit bounded inference authorization where needed.

## 17.6 J4 — Career Intelligence Frontend

**Status: IMPLEMENTED within documented scope; saved-roadmap browser acceptance remains outstanding.** Depends on approved J1–J3 backend contracts.

**Goal:** deliver a user-facing Job Fit Analyzer while retaining independent Repository Intelligence.

### Scope

- Dedicated Job Fit Analyzer screen with GitHub profile URL and mandatory pasted JD input.
- Repository discovery/selection, explicit coverage and reviewable extracted requirements.
- Start-analysis action with explicit hosted-data consent for the job text and selected portfolio; existing question-only consent is not blanket career consent.
- Actual progress/truthful processing state, requirement/evidence matrix, explainable assessment, canonical citation inspection and prioritized improvement roadmap.
- Saved/revisitable assessments if implemented under the approved persistence scope; no false claim of saved history for transient results.
- Clear incomplete/failed/cancelled/provider-disabled states and explicit actions, without automatic inference submission retries.
- Reuse React/TypeScript routing/navigation/authenticated API client/Tailwind components, bounded polling and citation display patterns. Adapt contracts for each citation's actual repository/revision rather than weakening current scope guards.
- **Do not remove, replace or degrade `/workspace` or existing repository review features.**

### Acceptance criteria

1. Real implemented API contracts are connected through existing auth; input, selection, extraction review, submission, progress, assessment, roadmap and citation flows work within approved scope.
2. Frontend tests cover positive/partial/empty/error, consent reset/duplicate prevention, expired/foreign scope, stale responses, cancellation and revisiting where supported.
3. TypeScript and production build pass; existing Repository Intelligence routes/features remain compatible. Run configured lint only where present, never invent a lint pass.
4. A **clearly labeled synthetic UI smoke test** verifies visible wiring without representing mocked responses as real analysis/model quality. Live combined-product acceptance belongs to later Phase 2.9.

## 17.7 Resource, security and implementation constraints

- Prioritize a genuine local portfolio demo; local tests do not certify public production readiness or redistribute inherited code without licensing review.
- Prefer existing infrastructure and small justified extensions, not new frameworks/services, another vector store or a **second independent job queue**.
- No automatic hosted-provider/model fallback. Gemini extraction/reasoning requires explicit bounded authorization, per-stage and **aggregate assessment** call/inference limits defined before AI-heavy implementation.
- Existing historical inference ledgers/budgets are preserved, never reset. Durable per-execution six-call accounting is not an account-wide/free-tier spending allowance; concurrency and portfolio-level cost policy must be explicit.
- Nomic remains local embedding infrastructure, not generative reasoning. Qwen compatibility stays deprioritized and unresolved checkpoints remain accurately recorded; do not silently migrate its configured identity/protocol.
- Keep authentication, current ownership, per-repository/revision authorization, canonical citations, source integrity and existing support/completeness validation intact.
- Source is read-only during investigation. **Never execute untrusted GitHub code**, permit model-selected permissions or arbitrary filesystem/network destinations, or fabricate tools/results/evidence.
- Preserve existing worker lease/fencing/retry/cancellation/replay boundaries. Unknown external outcomes must not silently refill allowance or cause automatic resend.
- Preserve original PathReview source/database/containers/volumes. Do not stage, commit, push or alter remotes without separate authorization.
- Each milestone needs a scoped implementation specification, acceptance/test matrix, privacy/consent decisions, API/schema/migration plan where necessary, resource budget and stop boundary. Roadmap inclusion itself authorizes no code/runtime action.

## 17.8 Execution sequence and status reconciliation

| Order | Milestone | Current status / boundary |
|---|---|---|
| 1 | Existing Phase 2.8 | **COMPLETE within repository frontend scope**; no overall product/demo completion claim |
| 2 | Career Intelligence J1 | **IMPLEMENTED**; input/discovery/reproducible selected portfolio |
| 3 | Career Intelligence J2 | **IMPLEMENTED, broader quality partial**; requirement extraction/evidence matching |
| 4 | Career Intelligence J3 | **IMPLEMENTED**; v4 roadmap complete, browser acceptance pending |
| 5 | Career Intelligence J4 | **IMPLEMENTED within UI scope**; saved-roadmap browser acceptance pending |
| 6 | Phase 2.9 | **PARTIAL**; v4 live workflow complete, final browser acceptance outstanding |
| 7 | Phase 2.10 | **NOT STARTED**; final integration and controlled demo rehearsal |

Phases **3–7 remain on the original roadmap** but are not prerequisites for the planned one-time local demo unless separately authorized. Their original objectives/acceptance are not removed or marked complete. J1–J4 are extension milestones, not replacement product phases or renumbered completed work.

**Phase 2.7 remains SKIPPED/DEFERRED for the demo-only MVP, NOT COMPLETE.** Existing safeguards remain mandatory. This owner-approved sequencing deviation does not automatically satisfy original overall Phase 2 acceptance.

Preserved current milestones: Phase 0 complete within audit scope; Phase 1 complete verified local MVP; Phase 2.1 complete; Phase 2.2 **PARTIAL—DEFERRED**, Batch 1 **PARTIAL—NOT ACCEPTED**; Phase 2.3 **PARTIAL—provisionally accepted for personal/portfolio development**, with final comparison-operator completeness limitation and failed historical acceptance retained; Phase 2.4 complete local scope; Phase 2.5 evaluation passed with previously retained **IN PROGRESS** status; Phase 2.6 complete through documented combined evidence. No historical failed result is changed by this extension.

The Job Fit Analyzer is implemented through J4 and has a live v4 roadmap, but the overall demo MVP remains **unfinished** until final browser acceptance and outstanding quality gates close. Dynamic repository scanning and evidence-grounded personalized resume generation are future features, not implemented capabilities.

### 17.9 Planned production-readiness work

Future, separately scoped work includes Kubernetes deployment, CI/CD promotion and rollback, MLOps
model/version governance, observability metrics/traces/alerts, backups and disaster recovery,
secret rotation, and production-readiness review. These plans do not mark Phases 3–7 complete or
authorize implementation.

### 17.10 Phase 3.0 local Kubernetes checkpoint

Local Docker Desktop Kubernetes deployment has been implemented and verified for development only:
isolated pgvector PostgreSQL/PVC, migration Job through Alembic 014, API, worker, and React frontend
services. This is a **PARTIAL Phase 3.0 checkpoint**, not production deployment, CI/CD, MLOps,
observability, or completion of the broader Phase 3 Multi-Tenant RAG milestone.

### 17.11 Phase 3.1 CI/CD checkpoint

GitHub Actions CI now defines backend, frontend, Docker-build, and Kubernetes-manifest validation
jobs for pull requests, trusted development-branch pushes, and manual dispatch. Hosted validation
passed in run [46229109175](https://github.com/AhmadM2409/Repolense-AI/actions/runs/46229109175) at
commit `ad40376`. GHCR publishing and unattended local-cluster deployment remain intentionally
deferred; Phase 3.2 MLOps is not started.
