# Phase 3.0 — Local Kubernetes

Status: **PASS** for the local-development deployment scope (no production claims).

## Architecture

Docker Desktop Kubernetes namespace `repolens` contains dedicated pgvector PostgreSQL with PVC, a one-shot Alembic migration Job, FastAPI API and worker Deployments, and an nginx-served React frontend. Configuration is supplied by a ConfigMap; generated credentials remain only in the local Kubernetes Secret `repolens-secrets`.

## Verification

- Context `docker-desktop`; node `docker-desktop` Ready on Kubernetes v1.36.1.
- API and frontend images built successfully: `repolens-ai-api:phase3-local`, `repolens-ai-frontend:phase3-local`.
- Client-side Kustomize validation passed.
- Migration Job completed through Alembic revision **014**.
- PostgreSQL PVC remained bound; after PostgreSQL pod recreation, revision **014** and the `vector` extension remained available.
- API `/health` returned HTTP 200 with PostgreSQL healthy.
- Frontend NodePort `http://127.0.0.1:30080/` and `/api/health` returned HTTP 200.
- API, worker, frontend, and PostgreSQL pods became Ready. API/worker had two startup restarts before stabilizing.
- No Gemini, Qwen, Nomic, GitHub ingestion, or evaluation-database operations were performed.

## Commands

```powershell
kubectl apply -k deploy/kubernetes
kubectl -n repolens get pods,svc,job,pvc
kubectl -n repolens logs job/repolens-migrate
kubectl -n repolens port-forward svc/repolens-api 18000:8000
kubectl -n repolens delete namespace repolens
```

The committed secret file is a placeholder template only; real values must be created locally and never committed. This fresh deployment intentionally contains no Phase 2.9 saved data.

## Phase 3.0.1 smoke-test checkpoint — 2026-11-29

Docker Desktop Kubernetes remained on `docker-desktop` with a Ready node, but the previously verified `repolens` namespace was absent when smoke testing resumed. The API, frontend, worker, PostgreSQL PVC, migration Job, and NodePort therefore could not be rechecked. No database or deployment was recreated under this verification-only task. Before removal, the deployment had passed health, migration, frontend proxy, and PVC-restart checks above. Browser authentication and disposable registration were **BLOCKED** pending redeployment. No inference, ingestion, evaluation-data access, or credential reuse occurred.

## Phase 3.0.1 smoke-test completion — 2026-11-29

The namespace was restored from the existing manifests with a fresh disposable Secret. No Kubernetes PV remained after deletion, so there was no local Kubernetes data to recover; Compose volumes and the Phase 2.9 database were confirmed separate and untouched. Migration 014 completed and all workloads became ready. A real Edge/Playwright browser registered one disposable Kubernetes-only account, reached `/dashboard`, `/workspace`, `/career`, and `/reviews`, refreshed successfully, logged out, and logged back in. No 5xx responses or console errors occurred; a protected API route returned 401 without credentials. No inference, ingestion, assessment, or roadmap operation occurred. The deployment remains running in namespace `repolens`.
