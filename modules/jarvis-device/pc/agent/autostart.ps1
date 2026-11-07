# Starts the music agent at every Windows login, hidden.
# Also replaces any copy running now, so close nothing by hand.
# Usage: powershell -ExecutionPolicy Bypass -File modules\jarvis-device\pc\agent\autostart.ps1 [-Remove]
param([switch]$Remove)

$Python = Join-Path $HOME ".venvs\jarvis\Scripts\pythonw.exe"
$Launcher = Join-Path $PSScriptRoot "start_assistant.pyw"
$Shortcut = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs\Startup\Jarvis agent.lnk"

# The launcher goes first, or it would restart the others.
foreach ($pattern in "start_assistant", "pc_client\.py", "music_agent\.py") {
    Get-CimInstance Win32_Process -Filter "Name like 'python%'" |
        Where-Object { $_.CommandLine -match $pattern } |
        ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
}

if ($Remove) {
    Remove-Item $Shortcut -ErrorAction SilentlyContinue
    Write-Output "Da go: khong con tu chay va da dung tro ly."
    exit
}

$link = (New-Object -ComObject WScript.Shell).CreateShortcut($Shortcut)
$link.TargetPath = $Python
$link.Arguments = "`"$Launcher`""
$link.WorkingDirectory = $PSScriptRoot
$link.Description = "AI assistant music agent"
$link.Save()

Start-Sleep -Seconds 2
Start-Process -FilePath $Python -ArgumentList "`"$Launcher`"" -WorkingDirectory $PSScriptRoot
Write-Output "Da cai va da chay. Log nam trong $env:LOCALAPPDATA\myIOT\jarvis-agent"
