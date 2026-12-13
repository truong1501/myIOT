# Build and flash one module's firmware with PlatformIO.
#
#   scripts\flash.cmd aquarium                    # build + upload; finds the board via scripts\boards.json
#   scripts\flash.cmd jarvis-device -Port COM5    # force a port (refused if it is the other board)
#   scripts\flash.cmd aquarium -Monitor           # upload, then open the serial monitor
#   scripts\flash.cmd aquarium -BuildOnly         # compile only
#   scripts\flash.cmd aquarium -WhatIf            # print the pio commands, run nothing
#
# Same as pressing Build / Upload / Monitor in VS Code with that firmware folder open.
param(
    [Parameter(Position = 0)]
    [string]$Module,
    [string]$Port,
    [switch]$Monitor,
    [switch]$BuildOnly,
    [switch]$WhatIf
)
$ErrorActionPreference = "Stop"

if ($Module -notin @("aquarium", "jarvis-device")) {
    Write-Output "Usage: scripts\flash.cmd <aquarium|jarvis-device> [-Port COMx] [-Monitor] [-BuildOnly] [-WhatIf]"
    Write-Output "Example: scripts\flash.cmd aquarium -Monitor   (the port is found from scripts\boards.json)"
    exit 1
}

$Root = Split-Path -Parent $PSScriptRoot
$Projects = @{
    "aquarium"      = @{ Dir = "modules\aquarium\firmware"; Env = "yolo_uno" }
    "jarvis-device" = @{ Dir = "modules\jarvis-device\firmware"; Env = "jarvis" }
}
$Project = $Projects[$Module]
$Dir = Join-Path $Root $Project.Dir

# Run PlatformIO through its own python.exe, not pio.exe: Windows Smart App Control blocks the unsigned pio.exe
# launcher ("An Application Control policy has blocked this file"), while the signed python.exe is allowed.
$Py = Join-Path $HOME ".platformio\penv\Scripts\python.exe"
if (-not (Test-Path $Py)) { throw "PlatformIO not found. Install the PlatformIO IDE extension in VS Code." }

if (-not (Test-Path (Join-Path $Dir "include\secrets.h"))) {
    throw "Missing $($Project.Dir)\include\secrets.h - copy secrets.example.h to secrets.h and fill it in."
}

# Match ports to physical boards by USB serial (scripts\boards.json) so a firmware never lands on the wrong board.
$BoardsFile = Join-Path $PSScriptRoot "boards.json"
if (Test-Path $BoardsFile) {
    $Boards = Get-Content $BoardsFile -Raw | ConvertFrom-Json
    $Ports = @{}
    foreach ($d in (& $Py -m platformio device list --json-output | ConvertFrom-Json)) {
        if ($d.hwid -match "SER=([0-9A-F:]+)") { $Ports[$d.port] = $Matches[1] }
    }
    $Mine = $Boards.$Module
    if ($Port) {
        $Ser = $Ports[$Port]
        foreach ($Other in @("aquarium", "jarvis-device")) {
            if ($Other -ne $Module -and $Ser -and $Ser -eq $Boards.$Other) {
                throw "$Port is the $Other board (SER=$Ser), not $Module. Run without -Port to pick the right one."
            }
        }
    } elseif ($Mine) {
        $Found = $Ports.Keys | Where-Object { $Ports[$_] -eq $Mine } | Select-Object -First 1
        if ($Found) { $Port = $Found; Write-Output "Found the $Module board on $Port" }
        else { throw "The $Module board (SER=$Mine) is not plugged in. Ports: $(($Ports.Keys | Sort-Object) -join ', ')" }
    }
}

$Steps = @()
if ($BuildOnly) {
    $Steps += , @("run", "-d", $Dir, "-e", $Project.Env)
} else {
    $Upload = @("run", "-d", $Dir, "-e", $Project.Env, "-t", "upload")
    if ($Port) { $Upload += @("--upload-port", $Port) }
    $Steps += , $Upload
    if ($Monitor) {
        $Mon = @("device", "monitor", "-d", $Dir, "-e", $Project.Env)
        if ($Port) { $Mon += @("--port", $Port) }
        $Steps += , $Mon
    }
}

foreach ($Step in $Steps) {
    Write-Output ("pio " + ($Step -join " "))
    if ($WhatIf) { continue }
    & $Py -m platformio @Step
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}
