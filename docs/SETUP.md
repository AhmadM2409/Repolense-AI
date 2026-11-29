# Local setup

This guide starts the ordinary RepoLens application from a fresh clone: PostgreSQL/pgvector in
Docker, with FastAPI, a worker and the React dev server on your machine. It needs no API keys.

It is **not** the saved-case demo. The [saved-case runbook](LOCAL_DEMO_RUNBOOK.md) reopens one
assessment stored in the author's private local database. That data is not in the repository
and is not reproduced by these steps.

The previous inherited PathReview guide is preserved at
[legacy/PATHREVIEW_SETUP.md](legacy/PATHREVIEW_SETUP.md); do not follow it.

## Prerequisites

| Tool | Version used for verification |
|---|---|
| Python | 3.13.14 (`requires-python >= 3.11`) |
| Node.js / npm | 24.17.0 / 11.13.0 |
| Docker (with Compose v2) | 29.6.1 |
| Git | any recent version |

Commands are written for bash (Git Bash on Windows). PowerShell equivalents are noted where
they differ.

## 1. Install dependencies

```bash
git clone <repository-url> repolens-ai && cd repolens-ai
python -m venv .venv
source .venv/bin/activate          # PowerShell: .\.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev,mcp]"
npm --prefix frontend ci
```

## 2. Configure local secrets (ignored by Git)

```bash
cp .env.compose.example .env.compose   # set REPOLENS_DB_PASSWORD
cp .env.example .env                   # set the same password inside DATABASE_URL
```

- `.env` is read by the application. It accepts **only** settings defined in
  `core/config.py`; an unknown key (for example `REPOLENS_DB_PASSWORD`) stops startup. That is
  why the database password for Docker lives in the separate `.env.compose`.
- Set `SECRET_KEY` in `.env` to a random value of at least 32 bytes, for example
  `python -c "import secrets; print(secrets.token_urlsafe(48))"`.
- Leave every provider flag at its default (`false`) for a first run.

## 3. Start PostgreSQL + pgvector and apply migrations

```bash
docker compose --env-file .env.compose up -d db   # 127.0.0.1:5435, database repolens_dev
python -m alembic upgrade head                    # current development head: 014
```

Alembic is authoritative; the application does not create tables at startup.

## 4. Run the API, a worker and the frontend

Use three terminals, each with the virtual environment active:

```bash
python -m uvicorn api.main:app --host 127.0.0.1 --port 8000
python -m workers.run
npm --prefix frontend run dev
```

- API health: <http://127.0.0.1:8000/health>. OpenAPI docs: <http://127.0.0.1:8000/docs>
- Application: <http://localhost:5173>. Vite proxies `/api` to port 8000. Register an account,
  then sign in.
- Submitted jobs (ingestion, analysis, indexing) stay queued until a worker is running.

`make setup`, `make db-up`, `make migrate`, `make api`, `make worker` and `make frontend` wrap
the same commands.

## What works without extra services

| Capability | Requirement |
|---|---|
| Accounts, protected UI, saved history | Steps above |
| Public GitHub ingestion, deterministic analysis, keyword (BM25) search | Outbound access to the GitHub API. `GITHUB_TOKEN` in `.env` is optional and raises rate limits |
| Semantic and hybrid search | A local LM Studio-compatible server with `text-embedding-nomic-embed-text-v1.5` (768-D) at `EMBEDDING_LMSTUDIO_BASE_URL`, plus a retrieval index job |
| Local grounded Q&A | A local Qwen model at `GENERATION_BASE_URL` |
| Gemini Q&A, investigations, career extraction/matching/roadmaps | Explicit provider flags, `GEMINI_API_KEY` in the process environment or the ignored `.env.gemini.local`, per-request user consent and the built-in budgets. Source excerpts and job text are sent to Google. See the [J2](career-intelligence/J2-EVIDENCE-BASED-MATCHING.md) and [Gemini integration](phase-02/22-GEMINI-PRODUCTION-INTEGRATION-AND-ACCEPTANCE.md) reports before enabling |

For a fully containerized API/worker against a pgvector database, use `docker-compose.jobs.yml`;
see [durable jobs](phase-01/06-DURABLE-BACKGROUND-JOBS.md).

### Local Kubernetes

Phase 3.0 provides a separate Docker Desktop Kubernetes deployment. Enable the `docker-desktop`
context, create the local-only Secret from `deploy/kubernetes/secret.example.yaml`, build the API and
frontend images, then run `scripts/k8s_local_deploy.ps1 -Action apply`. Use `-Action status` and the
frontend NodePort `http://127.0.0.1:30080/` for checks. `kubectl apply -k deploy/kubernetes` is a
deployment/update command; it does not import demo data. Do not point it at the Phase 2.9 database.
The namespace and PVC are persistent local resources: deleting namespace `repolens` removes the
application resources and may remove its database storage. Cleanup is an explicit `kubectl delete
namespace repolens`, not part of normal verification.

## Tests and code quality

```bash
python scripts/prepare_tokenizer.py --cache-dir .test-tmp/tokenizer-cache   # one-time download
export TIKTOKEN_CACHE_DIR=.test-tmp/tokenizer-cache
python -m pytest -q tests/unit
npm --prefix frontend test -- --run
npm --prefix frontend exec -- tsc --noEmit -p frontend/tsconfig.json
npm --prefix frontend run build
```

- **Database tests:** PostgreSQL tests need a **disposable** database whose name starts with
  `repolens_verify_`. Set both `REPOLENS_TEST_DATABASE_URL` and `DATABASE_URL` to it (never to
  your development or demo database), then run `make test-db`. Seven cases in
  `tests/unit/test_ingestion_pipeline.py` also need it, because migration 007 requires pgvector.
- **Excluded live test:** `tests/integration/test_retrieval_quality.py::test_live_local_retrieval_quality`
  calls a running local Nomic model and is excluded in CI.
- **Lint:** CI enforces Ruff correctness rules (`make lint`). Full Ruff lint and format still
  report inherited and historical style debt (`make format-check`).

## Troubleshooting

- **`Extra inputs are not permitted` at startup:** remove non-application keys from `.env`.
- **`Migration 007 requires PostgreSQL with pgvector`:** `DATABASE_URL` points at SQLite or at a
  server without pgvector.
- **Port conflicts:** 5435 (dev DB), 8000 (API) and 5173 (Vite) are defaults. The jobs stack
  uses 5434, and the saved-case demo uses 8020/5190.
