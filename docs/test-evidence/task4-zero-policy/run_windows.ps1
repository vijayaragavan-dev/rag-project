# Task 4 evidence wrapper - Windows host with Docker Desktop.
# Creates a disposable pgvector/pgvector:pg17 container, applies stubs + the
# eight local migrations, checks the zero-policy storage architecture, RLS,
# retrieval isolation and rollback, then removes the container.
# No published port, no Supabase connection, no credential.
param([switch]$Keep)

$ErrorActionPreference = 'Stop'
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$root = (Resolve-Path (Join-Path $here '..\..\..')).Path
$out = Join-Path $here 'logs'
New-Item -ItemType Directory -Force -Path $out | Out-Null
$name = 'rag-task4-verify'

$existing = docker ps -a --filter "name=^/$name$" --format '{{.Names}}'
if ($existing) {
  $image = docker inspect --format '{{.Config.Image}}' $name
  if ($image -notlike 'pgvector/pgvector*') { throw "Container $name is not a disposable pgvector container" }
  docker rm -f -v $name | Out-Null
}

$created = $false
$rc = 1
try {
  docker run -d --name $name -e POSTGRES_PASSWORD=testpw `
    -v "${root}:/repo:ro" -v "${out}:/out" pgvector/pgvector:pg17 | Out-Null
  $created = $true
  $ready = $false
  for ($i = 0; $i -lt 60; $i++) {
    docker exec $name pg_isready -U postgres *> $null
    if ($LASTEXITCODE -eq 0) { $ready = $true; break }
    Start-Sleep -Milliseconds 1000
  }
  if (-not $ready) { throw 'PostgreSQL did not become ready' }
  docker exec $name bash -lc "cp /repo/docs/test-evidence/task4-zero-policy/run.sh /tmp/run.sh && sed -i 's/\r$//' /tmp/run.sh && bash /tmp/run.sh"
  $rc = $LASTEXITCODE
}
finally {
  if ($created -and -not $Keep) { docker rm -f -v $name | Out-Null }
  elseif ($created) { Write-Host "Container kept: $name" }
}
Get-Content (Join-Path $out 'task4.log') -ErrorAction SilentlyContinue
exit $rc
