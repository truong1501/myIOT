# Build and flash one module's firmware with PlatformIO.
#
#   scripts\flash.ps1 aquarium                    # build + upload (PIO picks the port)
#   scripts\flash.ps1 jarvis-device -Port COM6    # pick the port
#   scripts\flash.ps1 aquarium -Monitor           # upload, then open the serial monitor
#   scripts\flash.ps1 aquarium -BuildOnly         # compile only
#   scripts\flash.ps1 aquarium -WhatIf            # print the pio commands, run nothing
#
# Same as pressing Build / Upload / Monitor in VS Code with that firmware folder open.
param(
    [Parameter(Mandatory = $true, Position = 0)]
    [ValidateSet("aquarium", "jarvis-device")]
    [string]$Module,
    [string]$Port,
    [switch]$Monitor,
    [switch]$BuildOnly,
    [switch]$WhatIf
)
$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $PSScriptRoot
$Projects = @{
    "aquarium"      = @{ Dir = "modules\aquarium\firmware"; Env = "yolo_uno" }
    "jarvis-device" = @{ Dir = "modules\jarvis-device\firmware"; Env = "jarvis" }
}
$Project = $Projects[$Module]
$Dir = Join-Path $Root $Project.Dir

$Pio = (Get-Command pio -ErrorAction SilentlyContinue).Source
if (-not $Pio) { $Pio = Join-Path $HOME ".platformio\penv\Scripts\pio.exe" }
if (-not (Test-Path $Pio)) { throw "PlatformIO not found. Install the PlatformIO IDE extension in VS Code." }

if (-not (Test-Path (Join-Path $Dir "include\secrets.h"))) {
    throw "Missing $($Project.Dir)\include\secrets.h - copy secrets.example.h to secrets.h and fill it in."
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
    & $Pio @Step
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}
