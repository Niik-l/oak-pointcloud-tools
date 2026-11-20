# Start the OAK -> TouchDesigner demo:
#   1. finds the camera (or uses the IP / MX ID you pass),
#   2. starts the sender in its own window,
#   3. opens TouchDesigner (the saved oak_pointcloud.toe if it's in this folder; otherwise a new
#      project, with the one-line builder command copied to the clipboard).
# Run it with start_demo.bat (double-click), or: powershell -ExecutionPolicy Bypass -File start_demo.ps1 [camera IP or MX ID]

param([string]$Camera)

$ErrorActionPreference = 'Stop'
$here = $PSScriptRoot
$vpy = Join-Path $here '.venv\Scripts\python.exe'

if (-not (Test-Path $vpy)) {
    Write-Host 'First run: setting up Python ...'
    & (Join-Path $here 'setup.ps1')
    if (-not (Test-Path $vpy)) { exit 1 }
}

if (Get-Process -Name 'OAK Viewer' -ErrorAction SilentlyContinue) {
    Write-Host 'OAK Viewer is open. Close it first (only one program can use the camera).' -ForegroundColor Yellow
    Read-Host 'Press Enter once it is closed'
}

# 1. Find the camera
if (-not $Camera) {
    Write-Host 'Looking for OAK cameras on the network (up to 30 s) ...'
    $find = @'
import time, depthai as dai
end = time.time() + 30; found = []
while time.time() < end and not found:
    found = dai.Device.getAllAvailableDevices()
    if not found: time.sleep(1)
for d in found: print(d.getDeviceId(), d.name)
'@
    $lines = @(& $vpy -c $find | Where-Object { $_.Trim() })
    if ($lines.Count -eq 0) {
        Write-Host ''
        Write-Host 'No camera found.' -ForegroundColor Red
        Write-Host '- Is the camera on a PoE switch or injector, and is its light on? Give it a minute after power-on.'
        Write-Host '- Is this PC on the same network as the camera?'
        Write-Host '- You can also pass the camera IP directly:  start_demo.bat 192.168.1.50'
        exit 1
    }
    if ($lines.Count -eq 1) {
        $Camera = ($lines[0] -split ' ')[0]
    } else {
        Write-Host 'Several cameras found:'
        for ($i = 0; $i -lt $lines.Count; $i++) { Write-Host "  [$($i + 1)] $($lines[$i])" }
        $pick = [int](Read-Host 'Which one? (number)') - 1
        $Camera = ($lines[$pick] -split ' ')[0]
    }
}
Write-Host "Camera: $Camera"

# 2. Start the sender in its own window (stays open so any error is visible)
$sender = Join-Path $here 'oak_to_td.py'
Start-Process powershell -ArgumentList @('-NoExit', '-Command', "& '$vpy' '$sender' '$Camera'")
Write-Host 'Sender started in a new window. Leave it open; press Ctrl+C there to stop.'

# 3. Open TouchDesigner
$td = Get-ChildItem 'C:\Program Files\Derivative\*\bin\TouchDesigner.exe' -ErrorAction SilentlyContinue |
      Sort-Object LastWriteTime -Descending | Select-Object -First 1
$toe = Join-Path $here 'oak_pointcloud.toe'

if (Test-Path $toe) {
    Write-Host 'Opening oak_pointcloud.toe ...'
    if ($td) { Start-Process $td.FullName -ArgumentList "`"$toe`"" } else { Start-Process $toe }
    Write-Host 'It connects to the sender by itself within a few seconds.' -ForegroundColor Green
    exit 0
}

$dir = $here -replace '\\', '/'
$cmd = "OAK_TD_DIR = r'$dir'; exec(open(OAK_TD_DIR + '/build_oak_pointcloud.py').read()); op('/project1/oak_pointcloud/view').openViewer()"
Set-Clipboard -Value $cmd

if ($td) { Start-Process $td.FullName } else {
    Write-Host 'TouchDesigner was not found in C:\Program Files\Derivative. Open it yourself.' -ForegroundColor Yellow
}
Write-Host ''
Write-Host 'When TouchDesigner has opened:' -ForegroundColor Green
Write-Host '  1. Press Alt+T to open the Textport.'
Write-Host '  2. Press Ctrl+V, then Enter. (The command is already on your clipboard.)'
Write-Host '  3. The point cloud view opens. Save with Ctrl+S as oak_pointcloud.toe in this folder,'
Write-Host '     and next time this script opens it directly.'
Write-Host ''
Write-Host "Command (if the clipboard didn't work):"
Write-Host "  $cmd"
