# Windows equivalent of the Makefile.
# Usage: ./tasks.ps1 check
#        ./tasks.ps1 eval-full -Version v2_agentic
param(
    [Parameter(Mandatory = $true)][string]$Task,
    [string]$Version = "v1_baseline"
)
$ErrorActionPreference = "Stop"

function Run([string]$cmd) {
    Write-Host ">> $cmd" -ForegroundColor Cyan
    Invoke-Expression $cmd
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}

switch ($Task) {
    "install"    { Run "uv sync" }
    "check"      { Run "uv run ruff check ."; Run "uv run ruff format --check ."; Run "uv run pytest -m 'not live' -q" }
    "test-live"  { Run "uv run pytest -m live -q" }
    "download"   { Run "uv run python scripts/download_sec.py" }
    "ingest"     { Run "uv run python -m fin_agent.ingestion.cli" }
    "index"      { Run "uv run python -m fin_agent.retrieval.cli" }
    "eval-smoke" { Run "uv run python -m fin_agent.evaluation.runner --config configs/$Version.yaml --smoke" }
    "eval-full"  { Run "uv run python -m fin_agent.evaluation.runner --config configs/$Version.yaml" }
    "mcp-server" { Run "uv run python -m fin_agent.mcp_server.server" }
    "api"        { Run "uv run uvicorn fin_agent.api.app:app --reload" }
    "ui"         { Run "uv run streamlit run src/fin_agent/ui/streamlit_app.py" }
    default      { Write-Error "Unknown task: $Task"; exit 1 }
}
