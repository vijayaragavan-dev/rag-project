# R2 evidence wrapper — Windows host with Docker Desktop.
#
# Creates a disposable PostgreSQL 17 + pgvector container, mounts this
# repository read-only at /repo and the evidence log directory writable at
# /out, runs run_evidence.sh, then removes the container (and its anonymous
# volume) unless -Keep is set.
#
# Usage:
#   powershell -ExecutionPolicy Bypass -File .\run_windows.ps1
#
# No Supabase connection, no project credential, no published port.

param(
  [string]$Name = 'rag-m1-r2',
  [switch]$Keep
)

$ErrorActionPreference = 'Stop'
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$root = (Resolve-Path (Join-Path $here '..\..\..\..')).Path
$out = Join-Path $root 'docs\test-evidence\m1-migration-apply\logs'
New-Item -ItemType Directory -Force -Path $out | Out-Null

$created = $false
$rc = 1
try {
  $existing = docker ps -a --filter "name=^/$Name$" --format '{{.Names}}'
  if ($existing) {
    $image = docker inspect --format '{{.Config.Image}}' $Name
    if ($image -notlike 'pgvector/pgvector*') {
      throw "Container '$Name' exists and is not a pgvector test container (image: $image). Refusing to remove it."
    }
    docker rm -f -v $Name | Out-Null
  }

  docker run -d --name $Name `
    -e POSTGRES_PASSWORD=testpw `
    -v "${root}:/repo:ro" `
    -v "${out}:/out" `
    pgvector/pgvector:pg17 | Out-Null
  $created = $true

  $ready = $false
  for ($i = 0; $i -lt 60; $i++) {
    docker exec $Name pg_isready -U postgres *> $null
    if ($LASTEXITCODE -eq 0) { $ready = $true; break }
    Start-Sleep -Milliseconds 1000
  }
  if (-not $ready) { throw "PostgreSQL did not become ready in $Name" }

  docker exec $Name bash -lc "cp /repo/docs/test-evidence/m1-migration-apply/scripts/run_evidence.sh /tmp/run_evidence.sh && sed -i 's/\r$//' /tmp/run_evidence.sh && bash /tmp/run_evidence.sh"
  $rc = $LASTEXITCODE
}
finally {
  if ($created -and -not $Keep) {
    docker rm -f -v $Name | Out-Null
  }
  elseif ($created) {
    Write-Host "Container $Name kept (remove with: docker rm -f -v $Name)"
  }
}
exit $rc
