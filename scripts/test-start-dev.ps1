# Runs start-dev.ps1 in a throwaway copy with docker, uv and npm replaced by recorders.
# Nothing real is started, connected to, migrated or seeded.
Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$root = Join-Path ([IO.Path]::GetTempPath()) ("atlas-launcher-" + [guid]::NewGuid().ToString("N"))
foreach ($dir in "scripts", "apps\api", "apps\web-rebuild") { New-Item -ItemType Directory -Force -Path (Join-Path $root $dir) | Out-Null }
Copy-Item (Join-Path $PSScriptRoot "start-dev.ps1"), (Join-Path $PSScriptRoot "native-command.ps1") (Join-Path $root "scripts")
Set-Content (Join-Path $root ".env") @(
  "ATLAS_SECRET_KEY=launcher-test-value-only-32-characters",
  "ATLAS_DATABASE_URL=postgresql+psycopg://x:x@127.0.0.1:5434/launcher_test",
  "POSTGRES_PORT=5434", "POSTGRES_USER=x", "POSTGRES_DB=launcher_test", "API_PORT=18001")

$global:calls = [System.Collections.Generic.List[string]]::new()
$global:schemaExit = 0
function global:docker { $global:calls.Add("docker $args"); $global:LASTEXITCODE = 0 }
function global:npm { $global:calls.Add("npm $args"); $global:LASTEXITCODE = 0 }
function global:uv { $global:calls.Add("uv $args"); $global:LASTEXITCODE = if ("$args" -match "app\.scripts\.schema") { $global:schemaExit } else { 0 } }

$failures = 0
function Check([string]$Name, [int]$SchemaExit, [hashtable]$Options, [bool]$ShouldFail, [bool]$Seeds, [string]$Expect = "") {
  $global:calls.Clear(); $global:schemaExit = $SchemaExit
  $failed = $false; $out = ""
  try { $out = (& (Join-Path $root "scripts\start-dev.ps1") -NoNewWindows -WebPort 18000 @Options 6>&1 | Out-String) }
  catch { $failed = $true; $out = "$_" }
  $seeded = [bool]($global:calls -match "app\.scripts\.seed")
  $ok = ($failed -eq $ShouldFail) -and ($seeded -eq $Seeds) -and ($out -match [regex]::Escape($Expect)) -and -not ($global:calls -match "alembic upgrade")
  if (-not $ok) { $script:failures++ }
  Write-Output ("{0}  {1}" -f $(if ($ok) { "PASS" } else { "FAIL" }), $Name)
  if (-not $ok) { Write-Output "  failed=$failed seeded=$seeded output=$out" }
}

try {
  Check "current database: no migration, no seeding" 0 @{} $false $false
  Check "older database: stops before touching data" 3 @{} $true $false "-Migrate"
  Check "unknown database: stops" 4 @{} $true $false "schema check failed"
  Check "unreachable database: stops" 1 @{} $true $false "schema check failed"
  Check "empty database: initialised and seeded" 10 @{} $false $true
  Check "empty database with -SkipSeed" 10 @{ SkipSeed = $true } $false $false
  Check "explicit -Seed" 0 @{ Seed = $true } $false $true
  Check "API port from API_PORT" 0 @{} $false $false "127.0.0.1:18001"
  Check "API port from -ApiPort" 0 @{ ApiPort = 18002 } $false $false "127.0.0.1:18002"
  Check "-Migrate is passed to the schema step" 0 @{ Migrate = $true } $false $false
  if (-not ($global:calls -match "app\.scripts\.schema ensure --migrate")) { $failures++; Write-Output "FAIL  --migrate was not passed" }

  $listener = [Net.Sockets.TcpListener]::new([Net.IPAddress]::Loopback, 18003); $listener.Start()
  try {
    Check "occupied API port: refused, nothing run" 0 @{ ApiPort = 18003 } $true $false "occupied"
    if (@($global:calls | Where-Object { $_ -match "compose up" }).Count) { $failures++; Write-Output "FAIL  infrastructure was started" }
    if (-not $listener.Server.IsBound) { $failures++; Write-Output "FAIL  the other listener was disturbed" }
  } finally { $listener.Stop() }
} finally {
  Remove-Item function:global:docker, function:global:npm, function:global:uv
  Remove-Item -Recurse -Force $root
}
Write-Output "failures=$failures"
exit $failures
