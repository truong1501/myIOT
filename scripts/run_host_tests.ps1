# Build and run the firmware pure-logic tests on the PC (no board needed): AquaNode + Jarvis alarm.
# Uses g++ if it is on PATH, otherwise MSVC (Visual Studio "Desktop development with C++").
# ArduinoJson comes from the PlatformIO libdeps; run "scripts\flash.cmd aquarium -BuildOnly" once first.
#
#   scripts\run_host_tests.cmd
$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $PSScriptRoot
$Fw = Join-Path $Root "modules\aquarium\firmware"
$Out = Join-Path $env:LOCALAPPDATA "myIOT\host-tests"
New-Item -ItemType Directory -Force $Out | Out-Null

$Json = Join-Path $env:LOCALAPPDATA "myIOT\pio\aquarium\libdeps\yolo_uno\ArduinoJson\src"
if (-not (Test-Path $Json)) {
    $Pio = Join-Path $HOME ".platformio\penv\Scripts\pio.exe"
    Write-Output "ArduinoJson not found; installing the aquarium libdeps..."
    & $Pio pkg install -d $Fw -e yolo_uno | Out-Null
}
if (-not (Test-Path $Json)) { throw "ArduinoJson still missing at $Json" }

$JarvisFw = Join-Path $Root "modules\jarvis-device\firmware"
$Tests = @(
    @{ Dir = $Fw; Name = "test_control" }, @{ Dir = $Fw; Name = "test_level_hold" }, @{ Dir = $Fw; Name = "test_distance" }, @{ Dir = $Fw; Name = "test_mqtt" }, @{ Dir = $Fw; Name = "test_fan_pi" }, @{ Dir = $Fw; Name = "test_ota" },
    @{ Dir = $JarvisFw; Name = "test_alarm" }
)
$Gpp = (Get-Command g++ -ErrorAction SilentlyContinue).Source

if (-not $Gpp) {
    $VsWhere = "${env:ProgramFiles(x86)}\Microsoft Visual Studio\Installer\vswhere.exe"
    $Vs = & $VsWhere -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath
    if (-not $Vs) { throw "No g++ on PATH and no MSVC found." }
    $VcVars = Join-Path $Vs "VC\Auxiliary\Build\vcvars64.bat"
}

$Failed = 0
foreach ($Test in $Tests) {
    $T = $Test.Name
    $Include = Join-Path $Test.Dir "include"
    $Src = Join-Path $Test.Dir "test\$T.cpp"
    $Exe = Join-Path $Out "$T.exe"
    if ($Gpp) {
        & $Gpp -std=c++17 -O1 -I $Include -I $Json -o $Exe $Src
    } else {
        cmd /c "`"$VcVars`" >nul 2>nul && cl /nologo /std:c++17 /EHsc /utf-8 /I`"$Include`" /I`"$Json`" /Fe:`"$Exe`" /Fo:`"$Out\\`" `"$Src`" >nul"
    }
    if ($LASTEXITCODE -ne 0) { Write-Output "BUILD FAIL: $T"; $Failed++; continue }
    & $Exe
    if ($LASTEXITCODE -ne 0) { Write-Output "FAIL: $T"; $Failed++ }
}
if ($Failed) { Write-Output "$Failed test(s) failed"; exit 1 }
Write-Output "All host tests passed."
