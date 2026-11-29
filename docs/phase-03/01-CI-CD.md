# Phase 3.1 — CI/CD

Status: **PASS for CI implementation and hosted validation; GHCR publication remains unverified**.

## Pipeline

`.github/workflows/ci.yml` runs on pull requests, pushes to the recorded development/default branch (`feat/13-content-hash-skip-reembedding`) and `main`, plus manual dispatch. It performs Ruff correctness checks, backend tests against disposable pgvector PostgreSQL, frontend tests/typecheck/build, Docker BuildKit image builds, and Kustomize rendering/resource checks. Images are tagged with `${{ github.sha }}` and are not published.

The workflow uses CI-only database credentials and does not load Gemini, Qwen, Nomic, GitHub, or production secrets. PRs do not receive publishing credentials. Action references remain version-tagged and should be pinned to audited commit SHAs before production use.

## GHCR and release procedure

`.github/workflows/release-images.yml` defines trusted tag/manual publication with `packages: write`, GitHub's scoped `GITHUB_TOKEN`, and immutable commit-SHA image tags. It has not been executed; repository owner approval and GHCR package permissions remain required. No image was published during this phase.

## Local deployment

From the repository root, create the disposable `repolens-secrets` Secret as documented in `deploy/kubernetes/secret.example.yaml`, build the local images, then run:

```powershell
.\scripts\k8s_local_deploy.ps1 -Action apply
.\scripts\k8s_local_deploy.ps1 -Action status
.\scripts\k8s_local_deploy.ps1 -Action health
```

The script refuses non-`docker-desktop` contexts and never deletes namespaces, PVCs, or data. Rollback is non-destructive: inspect the prior image tag/manifests and use `kubectl rollout undo` for a Deployment; do not reset the database or PVC.

## Hosted verification — 2026-11-29

Run [46229109175](https://github.com/AhmadM2409/Repolense-AI/actions/runs/46229109175) completed successfully for corrective commit `ad40376`. Backend, frontend, lint, Kubernetes-manifest, and container-build jobs all passed. The public job summary does not expose individual pytest counts; no counts are inferred here. The corrective commit aligned ORM models with migrations 013/014 and repaired stale migration-head and attempt-boundary integration expectations.

## Verification and limitations

Local image builds, Kustomize rendering, Kubernetes migration, health checks, browser smoke tests, and hosted GitHub Actions validation are verified. GHCR publication, deployment automation, schema validation beyond Kustomize rendering, and rollout/rollback in CI remain unverified. Phase 3.2 MLOps and later phases are not started.

The release workflow is not invoked by ordinary branch pushes or pull requests: it requires a `v*.*.*` tag or manual dispatch and has `packages: write` permission. Action references remain version-tagged rather than commit-pinned, so immutable SHA pinning and a trusted release policy are still production-readiness work.
