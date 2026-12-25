param(
    [switch]$Autostart,
    [switch]$NoLaunch
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$AppDir = Join-Path $Root "app"

Write-Host "==> Installing DeskMates dependencies..." -ForegroundColor Cyan
python -m pip install -r (Join-Path $Root "requirements.txt")

if ($Autostart) {
    $StartupDir = [Environment]::GetFolderPath("Startup")
    $ShortcutPath = Join-Path $StartupDir "DeskMates.lnk"
    $Shell = New-Object -ComObject WScript.Shell
    $Shortcut = $Shell.CreateShortcut($ShortcutPath)
    $Shortcut.TargetPath = "wscript.exe"
    $Shortcut.Arguments = "`"$AppDir\start_mascots.vbs`""
    $Shortcut.WorkingDirectory = $AppDir
    $Shortcut.Description = "DeskMates AI Taskbar Mascots"
    $Shortcut.Save()
    Write-Host "==> Added to Windows Startup: $ShortcutPath" -ForegroundColor Green
}

if (-not $NoLaunch) {
    Write-Host "==> Launching DeskMates..." -ForegroundColor Cyan
    Start-Process "wscript.exe" -ArgumentList "`"$AppDir\start_mascots.vbs`"" -WorkingDirectory $AppDir
    Write-Host "==> DeskMates is running on your taskbar!" -ForegroundColor Green
}
