# One-time setup for the OAK -> TouchDesigner demo.
# Creates a Python environment in this folder (.venv) and installs the camera library.
# Run it with setup.bat (double-click), or: powershell -ExecutionPolicy Bypass -File setup.ps1

$ErrorActionPreference = 'Stop'
$here = $PSScriptRoot
$venv = Join-Path $here '.venv'

function Find-Python {
    # Prefer the py launcher with a supported version, then plain "python".
    foreach ($v in '3.12', '3.13', '3.11', '3.10') {
        try { $exe = & py "-$v" -c "import sys; print(sys.executable)" 2>$null; if ($LASTEXITCODE -eq 0 -and $exe) { return $exe.Trim() } } catch {}
    }
    try {
        $out = & python -c "import sys; print(sys.version_info[0], sys.version_info[1], sys.executable)" 2>$null
        if ($LASTEXITCODE -eq 0 -and $out) {
            $major, $minor, $exe = $out.Trim() -split ' ', 3
            if ([int]$major -eq 3 -and [int]$minor -ge 10 -and [int]$minor -le 13) { return $exe }
            Write-Host "Found Python $major.$minor, but this needs Python 3.10 to 3.13." -ForegroundColor Yellow
        }
    } catch {}
    return $null
}

$python = Find-Python
if (-not $python) {
    Write-Host ''
    Write-Host 'Python 3.12 was not found.' -ForegroundColor Red
    Write-Host 'Install it from https://www.python.org/downloads/ and tick "Add python.exe to PATH"'
    Write-Host 'on the first installer screen. Then run this setup again.'
    exit 1
}
Write-Host "Using Python: $python"

if (-not (Test-Path (Join-Path $venv 'Scripts\python.exe'))) {
    Write-Host 'Creating the Python environment (.venv) ...'
    & $python -m venv $venv
    if ($LASTEXITCODE -ne 0) { throw 'Could not create the Python environment.' }
}
$vpy = Join-Path $venv 'Scripts\python.exe'

Write-Host 'Installing the camera library (this can take a few minutes the first time) ...'
& $vpy -m pip install --upgrade pip --quiet
& $vpy -m pip install -r (Join-Path $here 'requirements.txt')
if ($LASTEXITCODE -ne 0) { throw 'Installing the packages failed. Check your internet connection and try again.' }

& $vpy -c "import depthai, numpy; print('depthai', depthai.__version__, '- ready')"
Write-Host ''
Write-Host 'Setup finished. Now run start_demo.bat with the camera plugged in.' -ForegroundColor Green
