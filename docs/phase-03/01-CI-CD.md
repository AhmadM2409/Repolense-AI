# Phase 3.1 — CI/CD

Status: **PARTIAL**. CI configuration is implemented and locally reviewed; GitHub-hosted execution and GHCR publication are not verified because this checkout has a local PathReview remote and no push was authorized.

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

## Verification and limitations

Local image builds, Kustomize rendering, Kubernetes migration, health checks, and browser smoke tests were verified in Phase 3.0/3.0.1. GitHub Actions has not run from this checkout, and remote registry publication, deployment automation, schema validation beyond `kubectl kustomize`, and rollout/rollback in CI remain unverified. Phase 3.2 MLOps and later phases are not started.
