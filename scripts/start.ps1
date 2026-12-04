$ErrorActionPreference = "Stop"
$projectRoot = Split-Path -Parent $PSScriptRoot
Set-Location $projectRoot
if (!(Test-Path ".venv")) {
  # Use the first supported Python that is installed (PyTorch wheels exist for 3.10-3.13).
  $made = $false
  $ErrorActionPreference = "Continue"
  foreach ($version in @("3.12", "3.11", "3.13", "3.10")) {
    py "-$version" -c "import sys" 2>$null
    if ($LASTEXITCODE -eq 0) { py "-$version" -m venv .venv; $made = $true; break }
  }
  $ErrorActionPreference = "Stop"
  if (-not $made) { throw "Install Python 3.10-3.13 (3.12 recommended) from python.org, then run this script again." }
}
& .\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
if ($LASTEXITCODE -ne 0) { throw "Backend installation failed." }
Push-Location frontend
npm ci
if ($LASTEXITCODE -ne 0) { throw "Frontend installation failed." }
Pop-Location
Start-Process powershell -WorkingDirectory "$projectRoot\backend" -ArgumentList '-NoExit', '-Command', "& '$projectRoot\.venv\Scripts\python.exe' -m uvicorn main:app --host 127.0.0.1 --port 8000"
Start-Process powershell -WorkingDirectory "$projectRoot\frontend" -ArgumentList '-NoExit', '-Command', 'npm run dev -- --host 127.0.0.1'
Write-Host 'Open http://127.0.0.1:5173 after both servers start.'
