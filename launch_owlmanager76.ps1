$ErrorActionPreference = 'Stop'
$proj = if ($PSScriptRoot) { $PSScriptRoot } else { Split-Path -Parent $MyInvocation.MyCommand.Path }
$exePath = Join-Path $proj 'OwlManager76.exe'
if (Test-Path $exePath) {
    Start-Process -FilePath $exePath -WorkingDirectory $proj
    exit 0
}
$mainPy = Join-Path $proj 'main.py'
$logDir = Join-Path $env:LOCALAPPDATA 'OwlManager76'
$logFile = Join-Path $logDir 'launch.log'

# Pull NEXUS_API_KEY from persistent User env scope if not already inherited
if (-not $env:NEXUS_API_KEY) {
    $userKey = [Environment]::GetEnvironmentVariable('NEXUS_API_KEY', 'User')
    if ($userKey) { $env:NEXUS_API_KEY = $userKey }
}

$venvPyw = Join-Path $proj '.venv\Scripts\pythonw.exe'
$venvPy  = Join-Path $proj '.venv\Scripts\python.exe'
if (Test-Path $venvPyw) {
    $pyw = $venvPyw
} elseif (Test-Path $venvPy) {
    $pyw = $venvPy
} else {
    # Bootstrap via portable .bat so first-run installs dependencies visibly
    Start-Process -FilePath 'cmd.exe' -ArgumentList "/c `"`"$(Join-Path $proj 'launch_owlmanager76.bat')`"`"" -WorkingDirectory $proj
    exit 0
}

try {
    Start-Process -FilePath $pyw -ArgumentList "`"$mainPy`"" -WorkingDirectory $proj
} catch {
    New-Item -ItemType Directory -Path $logDir -Force | Out-Null
    "[$(Get-Date -Format o)] ERROR: $($_.Exception.Message)" | Add-Content $logFile
    Add-Type -AssemblyName System.Windows.Forms
    [System.Windows.Forms.MessageBox]::Show(
        "Failed to launch OwlManager76:`n$($_.Exception.Message)`nSee $logFile",
        "OwlManager76 Launcher",
        [System.Windows.Forms.MessageBoxButtons]::OK,
        [System.Windows.Forms.MessageBoxIcon]::Error
    ) | Out-Null
    exit 1
}
