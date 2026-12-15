# One-click Windows (i7-14600KF + RTX 4060) setup script for Maker2
# Usage (PowerShell in repo root):  .\scripts\windows_setup_maker2.ps1

$ErrorActionPreference = "Stop"

Write-Host "=== [1/4] Creating Python 3.12 virtual environment ===" -ForegroundColor Cyan
if (-not (Test-Path ".\.venv")) {
    py -3.12 -m venv .venv
}

Write-Host "=== [2/4] Installing Maker2 + upgraded libs (NVENC / qtrle / workers) ===" -ForegroundColor Cyan
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\pip.exe install -e ".[dev]"

Write-Host "=== [3/4] Installing Playwright Chromium ===" -ForegroundColor Cyan
.\.venv\Scripts\playwright.exe install chromium

Write-Host "=== [4/4] Running Maker2 Hardware Doctor (checking RTX 4060 h264_nvenc) ===" -ForegroundColor Cyan
.\.venv\Scripts\maker2.exe doctor

Write-Host ""
Write-Host "Setup complete! Next steps:" -ForegroundColor Green
Write-Host "  Mode A (GPU Render Server):  .\.venv\Scripts\maker2.exe serve --host 0.0.0.0 --port 8090" -ForegroundColor Yellow
Write-Host "  Mode B (Local Handoff Pack): .\.venv\Scripts\maker2.exe render-local <bundle_dir_or_zip> --out .\output" -ForegroundColor Yellow
