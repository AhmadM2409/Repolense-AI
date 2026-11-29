param(
  [ValidateSet('apply','status','health')][string]$Action = 'apply',
  [string]$Namespace = 'repolens'
)
$ErrorActionPreference = 'Stop'
if ((kubectl config current-context) -ne 'docker-desktop') { throw 'Refusing deployment: current kubectl context is not docker-desktop.' }
$manifest = Join-Path $PSScriptRoot '..\deploy\kubernetes'
if ($Action -eq 'apply') {
  kubectl apply -k $manifest
  kubectl -n $Namespace wait --for=condition=complete job/repolens-migrate --timeout=180s
  kubectl -n $Namespace wait --for=condition=ready pod -l app=repolens-postgres --timeout=120s
  kubectl -n $Namespace wait --for=condition=ready pod -l app=repolens-api --timeout=180s
  kubectl -n $Namespace wait --for=condition=ready pod -l app=repolens-frontend --timeout=180s
}
if ($Action -in @('status','apply')) { kubectl -n $Namespace get pods,svc,job,pvc }
if ($Action -eq 'health') {
  kubectl -n $Namespace port-forward svc/repolens-api 18000:8000
}
