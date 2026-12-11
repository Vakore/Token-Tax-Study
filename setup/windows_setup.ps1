# Run in an *elevated* PowerShell on Windows 11. Installs WSL2 + Ubuntu 24.04, then tells
# you how to copy the project in and run the Linux installer. Re-running is harmless.
#
#   Set-ExecutionPolicy -Scope Process Bypass; .\setup\windows_setup.ps1

$ErrorActionPreference = "Stop"

$distros = (wsl.exe --list --quiet 2>$null) -replace "`0", ""
if (-not ($distros -match "Ubuntu-24.04")) {
    Write-Host "Installing WSL2 with Ubuntu 24.04 (a reboot may be required)..."
    wsl.exe --install -d Ubuntu-24.04
    Write-Host "After the reboot, open 'Ubuntu 24.04' from the Start menu once to create your Linux user,"
    Write-Host "then run this script again."
    exit 0
}

wsl.exe --set-default Ubuntu-24.04
wsl.exe --update

# Size WSL from this machine: 75% of RAM (leaves Windows ~4-8 GB), all logical cores.
# On a Zephyrus G14 with 16 GB this gives memory=12GB; with 32 GB, memory=24GB; processors=16.
$cfg = Join-Path $env:USERPROFILE ".wslconfig"
$ramGB = [math]::Floor((Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory / 1GB)
$memGB = [math]::Max(4, [math]::Floor($ramGB * 0.75))
$cores = (Get-CimInstance Win32_ComputerSystem).NumberOfLogicalProcessors
Write-Host "Detected $ramGB GB RAM, $cores logical processors."
if (-not (Test-Path $cfg)) {
    @"
[wsl2]
memory=${memGB}GB
processors=$cores
swap=8GB
"@ | Set-Content -Encoding ASCII $cfg
    Write-Host "Wrote $cfg (memory=${memGB}GB, processors=$cores). Applying with: wsl --shutdown"
    wsl.exe --shutdown
} else {
    Write-Host "$cfg already exists; leaving it alone. Suggested values: memory=${memGB}GB processors=$cores"
}

Write-Host ""
Write-Host "Next steps (inside Ubuntu):"
Write-Host "  Keep the project in the Linux filesystem (~/), not /mnt/c: file I/O there is ~10x faster."
Write-Host "  cp -r /mnt/c/path/to/token-tax ~/token-tax    # or git clone your repo"
Write-Host "  cd ~/token-tax && bash setup/install_wsl.sh"
Write-Host "  source .venv/bin/activate && python -m tokentax doctor"
