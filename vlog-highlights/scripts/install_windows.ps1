param(
    [switch]$Speech,
    [switch]$Enrich,
    [string]$CudaIndex = ""
)
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Python = $null
if (Get-Command py -ErrorAction SilentlyContinue) {
    $Candidate = & py -3.11 -c "import sys; print(sys.executable)" 2>$null
    if ($LASTEXITCODE -eq 0) { $Python = $Candidate.Trim() }
}
if (-not $Python -and (Get-Command python -ErrorAction SilentlyContinue)) {
    $Candidate = & python -c "import sys; assert sys.version_info >= (3,10); print(sys.executable)" 2>$null
    if ($LASTEXITCODE -eq 0) { $Python = $Candidate.Trim() }
}
if (-not $Python) {
    if (-not (Get-Command winget -ErrorAction SilentlyContinue)) {
        throw "Install Python 3.11 from https://www.python.org/downloads/windows/ and run this script again."
    }
    & winget install --id Python.Python.3.11 --exact --source winget --accept-source-agreements --accept-package-agreements
    if ($LASTEXITCODE -ne 0) { throw "Python installation failed." }
    $Candidate = Join-Path $env:LOCALAPPDATA "Programs\Python\Python311\python.exe"
    if (Test-Path $Candidate) { $Python = $Candidate }
    else { throw "Python installed. Reopen PowerShell and run this script again." }
}
$InstallArgs = @((Join-Path $Root "scripts\install.py"), "--clip")
if ($Speech) { $InstallArgs += "--speech" }
if ($Enrich) { $InstallArgs += "--enrich" }
if ($CudaIndex) { $InstallArgs += @("--cuda-index", $CudaIndex) }
& $Python @InstallArgs
if ($LASTEXITCODE -ne 0) { throw "Dependency or model installation failed." }
Write-Host "Ready. Follow references/setup.md to analyze and open the local selection page."
