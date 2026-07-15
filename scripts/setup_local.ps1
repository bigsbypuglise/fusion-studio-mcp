param(
    [string]$Python = "python",
    [string]$PythonArgs = "",
    [string]$VenvDir = ""
)

$ErrorActionPreference = "Stop"

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$RootDir = Resolve-Path (Join-Path $ScriptDir "..")
if (-not $VenvDir) {
    $VenvDir = Join-Path $RootDir ".venv"
}

Set-Location $RootDir

if ($PythonArgs) {
    & $Python $PythonArgs -m venv $VenvDir
} else {
    & $Python -m venv $VenvDir
}

$VenvPython = Join-Path $VenvDir "Scripts\python.exe"
& $VenvPython -m pip install --upgrade pip
& $VenvPython -m pip install -e ".[dev]"

Write-Host "FusionMCP local setup complete."
Write-Host ""
Write-Host "Virtual environment:"
Write-Host "  $VenvDir"
Write-Host ""
Write-Host "For live Fusion commands, set PYTHONPATH similarly to:"
Write-Host '  $env:PYTHONPATH = "C:\Program Files\Blackmagic Design\Fusion 21;C:\path\to\fusion-studio-mcp\src"'
Write-Host ""
Write-Host "Quick smoke checks:"
Write-Host "  $VenvPython -m pytest -q"
Write-Host "  $VenvPython -m ruff check src tests scripts"
