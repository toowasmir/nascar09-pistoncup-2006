<#
.SYNOPSIS
    One-click interactive installer for the NASCAR 09 (NOBK.Online) Piston Cup 2006 Mod.
    Reads the user's untouched Xbox 360 ISO and NR2003 PCRS2006 zip strictly read-only,
    builds the 4th series (43 cars, 9 3D bodies, 3D garage banner, Lightyear tires,
    all 37 tracks), and activates Modded mode safely with 1-click Vanilla restore.
#>
[CmdletBinding()]
param(
    [string]$GameRoot = '',
    [string]$PcrsZip = '',
    [ValidateSet('full', 'trio')]
    [string]$Preset = 'full',
    [switch]$NoSuperspeedwayWorkaround
)

$ErrorActionPreference = 'Stop'
$RepoRoot = Split-Path -Parent $PSScriptRoot

Write-Host '============================================================' -ForegroundColor Cyan
Write-Host '  NASCAR 09 (NOBK.Online) - Piston Cup 2006 Mod Installer   ' -ForegroundColor Cyan
Write-Host '============================================================' -ForegroundColor Cyan
Write-Host ''

# 1. Check Python + Pillow
$py = Get-Command python -ErrorAction SilentlyContinue
if (-not $py) {
    Write-Host '[ERROR] Python 3.10+ not found on PATH.' -ForegroundColor Red
    Write-Host '        Install Python from https://www.python.org/downloads/ (check "Add python.exe to PATH").'
    exit 1
}
Write-Host "[1/6] Checking Python & Pillow ..."
& python -c "import PIL" 2>$null
if ($LASTEXITCODE -ne 0) {
    Write-Host '      Installing Pillow (only dependency)...' -ForegroundColor Yellow
    & python -m pip install --upgrade pillow
    if ($LASTEXITCODE -ne 0) {
        Write-Host '[ERROR] Failed to install Pillow.' -ForegroundColor Red
        exit 1
    }
}
Write-Host '      Python + Pillow OK.' -ForegroundColor Green

# 2. Locate NASCAR09-NOBK-Online folder
if (-not $GameRoot) {
    $candidates = @(
        'D:\Games\NASCAR09-NOBK-Online',
        'C:\Games\NASCAR09-NOBK-Online',
        (Join-Path $env:USERPROFILE 'Desktop\NASCAR09-NOBK-Online'),
        (Join-Path $env:USERPROFILE 'Downloads\NASCAR09-NOBK-Online')
    )
    foreach ($c in $candidates) {
        if (Test-Path -LiteralPath (Join-Path $c 'nascar09.exe') -PathType Leaf) {
            $GameRoot = $c
            break
        }
    }
}
if (-not $GameRoot -or -not (Test-Path -LiteralPath $GameRoot -PathType Container)) {
    $GameRoot = Read-Host 'Enter your NASCAR09-NOBK-Online folder path (e.g. D:\Games\NASCAR09-NOBK-Online)'
    $GameRoot = $GameRoot.Trim('"').Trim()
}
if (-not (Test-Path -LiteralPath $GameRoot -PathType Container)) {
    Write-Host "[ERROR] Folder not found: $GameRoot" -ForegroundColor Red
    exit 1
}
Write-Host "[2/6] Game root: $GameRoot" -ForegroundColor Green

# Make sure game is not running
if (Get-Process -Name nascar09 -ErrorAction SilentlyContinue) {
    Write-Host '[ERROR] Please close NASCAR 09 (nascar09.exe) before installing.' -ForegroundColor Red
    exit 1
}

# 3. Locate PCRS2006.zip (or outer MediaFire no-patcher / patcher zip)
if (-not $PcrsZip) {
    $zipCandidates = @(
        (Join-Path $RepoRoot 'PCRS2006.zip'),
        (Join-Path $env:USERPROFILE 'Downloads\Piston Cup 2006 + no patcher by racerspeed22.zip'),
        (Join-Path $env:USERPROFILE 'Downloads\Compressed\Piston Cup 2006 + no patcher by racerspeed22.zip'),
        (Join-Path $env:USERPROFILE 'Downloads\PCRS2006.zip'),
        (Join-Path $env:USERPROFILE 'Desktop\Piston Cup 2006 + no patcher by racerspeed22\PCRS2006.zip'),
        (Join-Path $env:USERPROFILE 'Desktop\Piston Cup 2006 + patcher by racerspeed22\PCRS2006.zip')
    )
    foreach ($z in $zipCandidates) {
        if (Test-Path -LiteralPath $z -PathType Leaf) {
            $PcrsZip = $z
            break
        }
    }
}
if (-not $PcrsZip -or -not (Test-Path -LiteralPath $PcrsZip -PathType Leaf)) {
    Write-Host ''
    Write-Host 'Download "Piston Cup 2006 + no patcher by racerspeed22.zip" from:' -ForegroundColor Yellow
    Write-Host 'https://www.mediafire.com/file/psa298r0128n30q/Piston+Cup+2006+++no+patcher+by+racerspeed22.zip/file'
    Write-Host '(You can pass either the downloaded MediaFire .zip directly OR the inner PCRS2006.zip!)'
    Write-Host ''
    $PcrsZip = Read-Host 'Drag & drop the PCRS2006 zip here and press Enter'
    $PcrsZip = $PcrsZip.Trim('"').Trim()
}
if (-not (Test-Path -LiteralPath $PcrsZip -PathType Leaf)) {
    Write-Host "[ERROR] Zip not found: $PcrsZip" -ForegroundColor Red
    exit 1
}
Write-Host "[3/6] PCRS2006 zip: $PcrsZip" -ForegroundColor Green

# 4. Extract vanilla ISO read-only if Game_Extracted_Vanilla is not ready yet
$ExtractedDir = Join-Path $GameRoot 'Game_Extracted_Vanilla'
$ModdedDir = Join-Path $GameRoot 'Game_Modded'
$WorkDir = Join-Path $RepoRoot 'work\install_build'

if (-not (Test-Path -LiteralPath (Join-Path $ExtractedDir 'qkl_fe2ig.ast') -PathType Leaf)) {
    # Find untouched ISO in Game or Game_Vanilla_ISO
    $isoFile = Get-ChildItem -LiteralPath (Join-Path $GameRoot 'Game') -Filter '*.iso' -File -ErrorAction SilentlyContinue | Select-Object -First 1
    if (-not $isoFile) {
        $isoFile = Get-ChildItem -LiteralPath (Join-Path $GameRoot 'Game_Vanilla_ISO') -Filter '*.iso' -File -ErrorAction SilentlyContinue | Select-Object -First 1
    }
    if (-not $isoFile) {
        Write-Host "[ERROR] No NASCAR 09 .iso found in $GameRoot\Game or $GameRoot\Game_Vanilla_ISO." -ForegroundColor Red
        exit 1
    }
    Write-Host "[4/6] Extracting vanilla ISO read-only ($($isoFile.Name)) -> $ExtractedDir ..."
    & python (Join-Path $RepoRoot 'tools\convert\iso_extract.py') --iso $isoFile.FullName --out-dir $ExtractedDir
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
} else {
    Write-Host "[4/6] Vanilla extracted files already ready at $ExtractedDir." -ForegroundColor Green
}

# 5. Build Piston Cup 2006 4th series
Write-Host "[5/6] Building Piston Cup 2006 ($Preset preset — takes ~3-4 minutes on full) ..."
$buildArgs = @(
    (Join-Path $RepoRoot 'tools\convert\build_pistoncup_series.py'),
    '--extracted-dir', $ExtractedDir,
    '--zip', $PcrsZip,
    '--out-dir', $ModdedDir,
    '--work-dir', $WorkDir,
    '--preset', $Preset
)
if ($NoSuperspeedwayWorkaround) {
    $buildArgs += '--no-superspeedway-workaround'
}
& python @buildArgs
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

# 6. Activate Modded mode safely (parks untouched ISO in Game_Vanilla_ISO)
Write-Host '[6/6] Activating Modded mode (untouched ISO safely parked in Game_Vanilla_ISO) ...'
$switcher = Join-Path $RepoRoot 'tools\switch_game_mode.ps1'
& powershell -NoProfile -ExecutionPolicy Bypass -File $switcher -Mode Vanilla -Root $GameRoot 2>$null | Out-Null
& powershell -NoProfile -ExecutionPolicy Bypass -File $switcher -Mode Modded -Root $GameRoot
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

# Create convenience toggle .bat helpers inside GameRoot
$enableBat = Join-Path $GameRoot 'Switch_To_PistonCup_Mod.bat'
$vanillaBat = Join-Path $GameRoot 'Switch_To_Vanilla_ISO.bat'
"@echo off`r`npowershell -NoProfile -ExecutionPolicy Bypass -File `"$switcher`" -Mode Modded -Root `"$GameRoot`"`r`npause`r`n" | Set-Content -LiteralPath $enableBat -Encoding ASCII
"@echo off`r`npowershell -NoProfile -ExecutionPolicy Bypass -File `"$switcher`" -Mode Vanilla -Root `"$GameRoot`"`r`npause`r`n" | Set-Content -LiteralPath $vanillaBat -Encoding ASCII

Write-Host ''
Write-Host '============================================================' -ForegroundColor Green
Write-Host '  INSTALL COMPLETE! Launch nascar09.exe -> SELECT SERIES    ' -ForegroundColor Green
Write-Host '  -> Piston Cup 2006!                                       ' -ForegroundColor Green
Write-Host '  Toggle shortcuts created in:' -ForegroundColor Green
Write-Host "    $enableBat" -ForegroundColor Green
Write-Host "    $vanillaBat" -ForegroundColor Green
Write-Host '============================================================' -ForegroundColor Green
