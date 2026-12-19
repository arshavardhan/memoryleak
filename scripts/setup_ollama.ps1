<#
.SYNOPSIS
  Set up MEMORY LEAK on Windows with a local Ollama (pinned versions), then validate it end to end.

.DESCRIPTION
  Ollama 0.40.21 -> models -> endpoint checks -> .env -> .venv + locked install ->
  memoryleak init -> doctor -> two demo runs -> memoryleak eval (exit 1 if any threshold is missed).

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts\setup_ollama.ps1
  powershell -ExecutionPolicy Bypass -File scripts\setup_ollama.ps1 -ChatModel qwen2.5:3b   # 8 GB RAM / no GPU
#>
param(
    [string]$ChatModel = "qwen2.5:7b",
    [string]$EmbeddingModel = "nomic-embed-text:v1.5",
    [int]$EmbeddingDimensions = 768,
    [switch]$InstallPinnedOllama
)

# Windows PowerShell 5.1 turns any stderr line from a native program (ollama's progress bar, pip
# warnings) into a fatal error under "Stop". So: native commands are checked by exit code, and web
# calls use -ErrorAction Stop explicitly.
$ErrorActionPreference = "Continue"
$OllamaVersion = "0.40.21"
$OllamaUrl = "http://localhost:11434"
Set-Location (Split-Path -Parent $PSScriptRoot)

function Say([string]$Message) { Write-Host "`n== $Message" -ForegroundColor Cyan }
function Fail([string]$Message) { Write-Host "error: $Message" -ForegroundColor Red; exit 1 }
function Check-Exit([string]$What) { if ($LASTEXITCODE -ne 0) { Fail "$What failed (exit $LASTEXITCODE)" } }

# ------------------------------------------------------------------------------ 1. Ollama
Say "1. Ollama (pinned $OllamaVersion)"
$have = ""
if (Get-Command ollama -ErrorAction SilentlyContinue) {
    $raw = (& ollama -v 2>&1 | ForEach-Object { "$_" }) -join " "
    if ($raw -match '(\d+\.\d+\.\d+)') { $have = $Matches[1] }
}
if ($have -eq $OllamaVersion) {
    Write-Host "Ollama $have is installed"
} elseif ($have -and -not $InstallPinnedOllama) {
    Write-Host "Ollama $have is installed (pinned: $OllamaVersion). Keeping yours; re-run with -InstallPinnedOllama to install $OllamaVersion." -ForegroundColor Yellow
} else {
    $installer = Join-Path $env:TEMP "OllamaSetup-$OllamaVersion.exe"
    Write-Host "Downloading Ollama $OllamaVersion"
    Invoke-WebRequest -Uri "https://github.com/ollama/ollama/releases/download/v$OllamaVersion/OllamaSetup.exe" -OutFile $installer -UseBasicParsing -ErrorAction Stop
    Write-Host "Running the installer (finish it, then this script continues)"
    Start-Process -FilePath $installer -Wait
    $env:Path = [Environment]::GetEnvironmentVariable("Path", "User") + ";" + [Environment]::GetEnvironmentVariable("Path", "Machine")
    if (-not (Get-Command ollama -ErrorAction SilentlyContinue)) { Fail "ollama is not on PATH; open a new terminal and re-run" }
}

function Test-Ollama { try { Invoke-RestMethod "$OllamaUrl/api/version" -TimeoutSec 3 -ErrorAction Stop | Out-Null; $true } catch { $false } }
if (-not (Test-Ollama)) {
    Write-Host "Starting the Ollama server"
    Start-Process -FilePath "ollama" -ArgumentList "serve" -WindowStyle Hidden
    for ($i = 0; $i -lt 30 -and -not (Test-Ollama); $i++) { Start-Sleep -Seconds 1 }
}
if (-not (Test-Ollama)) { Fail "Ollama is not answering on $OllamaUrl (start the Ollama app and re-run)" }
Write-Host ("server version: " + (Invoke-RestMethod "$OllamaUrl/api/version" -ErrorAction Stop).version)

# ------------------------------------------------------------------------------ 2. models
Say "2. Models: $ChatModel (chat), $EmbeddingModel (embeddings)"
& ollama pull $ChatModel; Check-Exit "ollama pull $ChatModel"
& ollama pull $EmbeddingModel; Check-Exit "ollama pull $EmbeddingModel"

# --------------------------------------------------------- 3. the /v1 endpoints MEMORY LEAK uses
Say "3. Checking the OpenAI-compatible endpoints"
try {
    $emb = Invoke-RestMethod -Method Post -Uri "$OllamaUrl/v1/embeddings" -ContentType "application/json" `
        -Body (@{ model = $EmbeddingModel; input = "Volta X1 range_km: 115" } | ConvertTo-Json) -ErrorAction Stop
} catch { Fail "embedding check failed: $_" }
$dims = $emb.data[0].embedding.Count
if ($dims -ne $EmbeddingDimensions) { Fail "$EmbeddingModel returned $dims dimensions; re-run with -EmbeddingDimensions $dims" }
Write-Host "embeddings: $dims dimensions"
$chatBody = @{
    model = $ChatModel; temperature = 0; response_format = @{ type = "json_object" }
    messages = @(@{ role = "user"; content = 'Reply with the JSON object {"ok": true}' })
} | ConvertTo-Json -Depth 5
try {
    $chat = Invoke-RestMethod -Method Post -Uri "$OllamaUrl/v1/chat/completions" -ContentType "application/json" `
        -Body $chatBody -TimeoutSec 600 -ErrorAction Stop
    $null = $chat.choices[0].message.content | ConvertFrom-Json -ErrorAction Stop
} catch { Fail "chat JSON-mode check failed: $_" }
Write-Host "chat JSON mode: ok"

# ------------------------------------------------------------------------------ 4. .env
Say "4. .env"
if (Test-Path ".env") {
    $backup = ".env.backup." + (Get-Date -Format "yyyyMMddHHmmss")
    Copy-Item ".env" $backup
    Write-Host "Existing .env backed up to $backup"
}
# Same values as .env.ollama.example, embedded so this script needs no other file.
$envLines = @(
    "# MEMORY LEAK on a local Ollama (written by scripts\setup_ollama.ps1)",
    "MEMORY_LEAK_HOME=~/.memoryleak-ollama",
    "LLM_BASE_URL=http://localhost:11434/v1",
    "LLM_API_KEY=ollama",
    "CHAT_MODEL=$ChatModel",
    "EMBEDDING_MODEL=$EmbeddingModel",
    "EMBEDDING_DIMENSIONS=$EmbeddingDimensions",
    "MEMORY_BACKEND=sqlite",
    "API_HOST=127.0.0.1",
    "API_PORT=8000",
    "DEFAULT_PROJECT_ID=demo",
    "MAX_PAYLOAD_CHARS=20000",
    "LLM_TIMEOUT_SECONDS=300",
    "RUN_DEADLINE_SECONDS=3600",
    "RUN_MAX_LLM_CALLS=12"
)
Set-Content -Encoding ascii -Path ".env" -Value $envLines
Get-Content ".env" | Select-String -Pattern '^(MEMORY_LEAK_HOME|LLM_BASE_URL|CHAT_MODEL|EMBEDDING_MODEL|EMBEDDING_DIMENSIONS|LLM_TIMEOUT_SECONDS|RUN_DEADLINE_SECONDS)='

# ------------------------------------------------------------ 5. Python env, locked install
Say "5. Python virtualenv and locked install"
$pyExe = $null; $pyArgs = @()
foreach ($candidate in @("py -3.13", "py -3.12", "py -3.11", "python")) {
    $parts = $candidate.Split(" ")
    if (-not (Get-Command $parts[0] -ErrorAction SilentlyContinue)) { continue }
    $extra = @($parts | Select-Object -Skip 1)
    & $parts[0] @extra -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)" 2>&1 | Out-Null
    if ($LASTEXITCODE -eq 0) { $pyExe = $parts[0]; $pyArgs = $extra; break }
}
if (-not $pyExe) { Fail "Python 3.11+ is required (install from python.org and tick 'Add python.exe to PATH')" }
if (-not (Test-Path ".venv\Scripts\python.exe")) {
    $venvArgs = $pyArgs + @("-m", "venv", ".venv")
    & $pyExe @venvArgs; Check-Exit "creating .venv"
}
$py = Resolve-Path ".venv\Scripts\python.exe"
& $py -m pip install -q --upgrade pip; Check-Exit "pip upgrade"
& $py -m pip install -q -r requirements.lock; Check-Exit "installing requirements.lock"
& $py -m pip install -q --no-deps -e .; Check-Exit "installing memory-leak"
$ml = Resolve-Path ".venv\Scripts\memoryleak.exe"

# ------------------------------------------------------- 6. init, doctor, demo runs, eval
Say "6. memoryleak init + doctor"
& $ml init; Check-Exit "memoryleak init"
& $ml doctor
if ($LASTEXITCODE -ne 0) { Write-Host "(the dashboard check stays FIX until apps/web is built)" -ForegroundColor Yellow }

Say "7. Demo: a healthy run, then a memory_poison sandbox run"
& $ml run-demo; Check-Exit "healthy demo run"
& $ml run-demo --fault memory_poison:research; Check-Exit "memory_poison demo run"

Say "8. Validation: 3 healthy runs + every fault kind, scored"
$report = "eval-" + ($ChatModel -replace '[:/]', '-') + ".json"
& $ml eval --healthy 3 --fault-repeats 1 --json $report
$evalExit = $LASTEXITCODE

Say "Next"
Write-Host "Dashboard/API:     .venv\Scripts\memoryleak.exe serve"
Write-Host "Claude Code MCP:   claude mcp add memory-leak -- `"$ml`" mcp"
Write-Host "Eval report:       $report"
exit $evalExit
