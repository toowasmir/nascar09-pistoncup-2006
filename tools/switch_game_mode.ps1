<#
.SYNOPSIS
    Safely switch NASCAR 09 NOBK.Online between Vanilla mode and Piston Cup 2006
    Modded mode without touching NOBK Online files, settings, or saves.

.DESCRIPTION
    Supports BOTH vanilla layouts used by NOBK Online:
      1) ISO layout        : any *.iso file sits in Game\ (parked untouched in
                             Game_Vanilla_ISO\ while Modded mode is active).
      2) Extracted layout  : default.xex + 6 qkl/storages .ast files sit directly
                             in Game\ with no .iso (backed up untouched in
                             Game_Extracted_Vanilla\ while Modded mode is active).

    Safety guarantees:
      - NEVER touches nascar09.exe, nascar09.toml, userdata/, logs, or saves.
      - NEVER deletes or overwrites any .iso file (same-volume atomic Move-Item).
      - Refuses to switch while nascar09.exe is running.
      - Verifies default.xex SHA-256 (NASCAR 09 Europe PAL) before switching.
      - Tracks every modded file in Game\.pistoncup_mod_manifest.json so
        restoring Vanilla mode removes ONLY mod-managed files.

.PARAMETER Mode
    Modded, Vanilla or Status (default Status).

.PARAMETER Root
    NASCAR 09 NOBK Online install folder (auto-detected if omitted).

.PARAMETER GameDir
    Override the Game folder (default: from nascar09.toml or <Root>\Game).

.PARAMETER ModdedDir
    Folder containing the built modded extracted game files
    (default <Root>\Game_Modded).

.PARAMETER VanillaIsoDir
    Folder where the untouched ISO is parked while Modded mode is active
    (default <Root>\Game_Vanilla_ISO).

.PARAMETER VanillaExtractedDir
    Folder holding the untouched extracted vanilla files
    (default <Root>\Game_Extracted_Vanilla).

.PARAMETER IsoName
    Optional explicit ISO filename. If omitted, any single *.iso file in Game\
    or Game_Vanilla_ISO\ is detected automatically.
#>
[CmdletBinding()]
param(
    [ValidateSet('Modded', 'Vanilla', 'Status')]
    [string]$Mode = 'Status',
    [string]$Root = '',
    [string]$GameDir = '',
    [string]$ModdedDir = '',
    [string]$VanillaIsoDir = '',
    [string]$VanillaExtractedDir = '',
    [string]$IsoName = '',
    [switch]$Force
)

$ErrorActionPreference = 'Stop'
$ManifestName = '.pistoncup_mod_manifest.json'
$ExpectedXexSha256 = '0FBB43E48872BA4E3406363C35DE973CFA8BE451B5212647520C55AE607846C5'
$RequiredFiles = @(
    'default.xex',
    'storages.ast',
    'qkl_boot.ast',
    'qkl_fe2ig.ast',
    'qkl_interface.ast',
    'qkl_misc.ast',
    'qkl_stream.ast'
)

function Write-Info([string]$msg) { Write-Host "[switch] $msg" }
function Write-Ok([string]$msg)   { Write-Host "[ ok ]   $msg" -ForegroundColor Green }
function Write-Warn([string]$msg) { Write-Host "[warn]   $msg" -ForegroundColor Yellow }
function Fail([string]$msg) {
    Write-Host "[ERROR]  $msg" -ForegroundColor Red
    exit 1
}

function Find-DefaultRoot {
    # 1. Right next to this script (when deployed as <GameRoot>\PistonCup_Switcher.ps1)
    if ($PSScriptRoot -and (Test-Path -LiteralPath (Join-Path $PSScriptRoot 'nascar09.exe') -PathType Leaf)) {
        return $PSScriptRoot
    }
    # 2. Parent of script directory
    if ($PSScriptRoot) {
        $parent = Split-Path -Parent $PSScriptRoot
        if ($parent -and (Test-Path -LiteralPath (Join-Path $parent 'nascar09.exe') -PathType Leaf)) {
            return $parent
        }
    }
    # 3. Scan common folders across all fixed drives
    $drives = @()
    try {
        $drives = @([System.IO.DriveInfo]::GetDrives() |
            Where-Object { $_.DriveType -eq 'Fixed' -and $_.IsReady } |
            ForEach-Object { $_.RootDirectory.FullName })
    } catch {
        $drives = @('C:\', 'D:\')
    }
    $folderNames = @('NASCAR09-NOBK-Online', 'NASCAR09', 'NASCAR 09', 'NASCAR09-NOBK')
    foreach ($drv in $drives) {
        foreach ($sub in @('', 'Games')) {
            $base = if ($sub) { Join-Path $drv $sub } else { $drv }
            foreach ($fn in $folderNames) {
                $cand = Join-Path $base $fn
                if (Test-Path -LiteralPath (Join-Path $cand 'nascar09.exe') -PathType Leaf) {
                    return $cand
                }
            }
        }
    }
    return ''
}

function Resolve-GameDirFromToml {
    param([string]$RootPath)
    $tomlPath = Join-Path $RootPath 'nascar09.toml'
    if (-not (Test-Path -LiteralPath $tomlPath -PathType Leaf)) { return $null }
    $keys = @('game_dir', 'nascar_game_path', 'nascar_game_dir', 'game_path', 'nascar_game_files')
    $lines = Get-Content -LiteralPath $tomlPath -ErrorAction SilentlyContinue
    foreach ($line in $lines) {
        $m = [regex]::Match($line, '^\s*([A-Za-z0-9_\-]+)\s*=\s*"([^"]*)"')
        if (-not $m.Success) {
            $m = [regex]::Match($line, '^\s*([A-Za-z0-9_\-]+)\s*=\s*''([^'']*)''')
        }
        if (-not $m.Success) {
            $m = [regex]::Match($line, '^\s*([A-Za-z0-9_\-]+)\s*=\s*([^\s#]+)')
        }
        if ($m.Success) {
            $k = $m.Groups[1].Value.ToLowerInvariant()
            if ($keys -contains $k) {
                $v = $m.Groups[2].Value.Trim()
                if ($v) {
                    if (-not [System.IO.Path]::IsPathRooted($v)) {
                        $v = Join-Path $RootPath $v
                    }
                    return $v
                }
            }
        }
    }
    return $null
}

function Get-FileSha256([string]$Path) {
    return (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash.ToUpperInvariant()
}

function Test-RequiredName([string]$Name) {
    return ($RequiredFiles -contains $Name.ToLowerInvariant())
}

function Test-HasAllRequiredFiles([string]$DirPath) {
    if (-not (Test-Path -LiteralPath $DirPath -PathType Container)) { return $false }
    foreach ($f in $RequiredFiles) {
        $p = Join-Path $DirPath $f
        if (-not (Test-Path -LiteralPath $p -PathType Leaf)) { return $false }
        if ((Get-Item -LiteralPath $p).Length -le 0) { return $false }
    }
    return $true
}

function Test-DirHasValidXex([string]$DirPath) {
    $xex = Join-Path $DirPath 'default.xex'
    if (-not (Test-Path -LiteralPath $xex -PathType Leaf)) { return $false }
    return ((Get-FileSha256 $xex) -eq $ExpectedXexSha256)
}

function Get-Manifest {
    $path = Join-Path $GameDir $ManifestName
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) { return $null }
    try {
        return Get-Content -LiteralPath $path -Raw -Encoding UTF8 | ConvertFrom-Json
    } catch {
        Fail "manifest $path is corrupt: $($_.Exception.Message)"
    }
}

function Get-ModdedReadiness {
    $problems = @()
    if (-not (Test-Path -LiteralPath $ModdedDir -PathType Container)) {
        $problems += "ModdedDir does not exist: $ModdedDir"
        return $problems
    }
    foreach ($f in $RequiredFiles) {
        $p = Join-Path $ModdedDir $f
        if (-not (Test-Path -LiteralPath $p -PathType Leaf)) {
            $problems += "missing modded file: $p"
        } elseif ((Get-Item -LiteralPath $p).Length -le 0) {
            $problems += "empty modded file: $p"
        }
    }
    $xex = Join-Path $ModdedDir 'default.xex'
    if (Test-Path -LiteralPath $xex -PathType Leaf) {
        $h = Get-FileSha256 $xex
        if ($h -ne $ExpectedXexSha256) {
            $problems += "modded default.xex SHA-256 mismatch ($h)"
        }
    }
    return $problems
}

function Get-IsoState {
    $gameIsos = @()
    $parkIsos = @()
    if (Test-Path -LiteralPath $GameDir -PathType Container) {
        $gameIsos = @(Get-ChildItem -LiteralPath $GameDir -Filter '*.iso' -File -ErrorAction SilentlyContinue)
    }
    if (Test-Path -LiteralPath $VanillaIsoDir -PathType Container) {
        $parkIsos = @(Get-ChildItem -LiteralPath $VanillaIsoDir -Filter '*.iso' -File -ErrorAction SilentlyContinue)
    }

    $resolvedName = $IsoName
    if (-not $resolvedName) {
        $m = Get-Manifest
        if ($m -and $m.iso_name) {
            $resolvedName = [string]$m.iso_name
        } elseif ($gameIsos.Count -eq 1) {
            $resolvedName = $gameIsos[0].Name
        } elseif ($parkIsos.Count -eq 1) {
            $resolvedName = $parkIsos[0].Name
        } elseif ($gameIsos.Count -gt 1) {
            # Pick the largest .iso as candidate and report others as conflicts
            $sorted = @($gameIsos | Sort-Object Length -Descending)
            $resolvedName = $sorted[0].Name
        } elseif ($parkIsos.Count -gt 1) {
            $sorted = @($parkIsos | Sort-Object Length -Descending)
            $resolvedName = $sorted[0].Name
        }
    }

    $g = $null
    $p = $null
    if ($resolvedName) {
        $inGame = Join-Path $GameDir $resolvedName
        $inPark = Join-Path $VanillaIsoDir $resolvedName
        if (Test-Path -LiteralPath $inGame -PathType Leaf) { $g = Get-Item -LiteralPath $inGame }
        if (Test-Path -LiteralPath $inPark -PathType Leaf) { $p = Get-Item -LiteralPath $inPark }
    }
    $otherInGame = @($gameIsos | Where-Object { $_.Name -ne $resolvedName } | ForEach-Object { $_.Name })
    return [pscustomobject]@{
        ResolvedName    = $resolvedName
        InGame          = $g
        InPark          = $p
        OtherIsosInGame = $otherInGame
    }
}

function Get-VanillaMode {
    $m = Get-Manifest
    if ($m -and $m.PSObject.Properties['vanilla_mode'] -and $m.vanilla_mode) {
        return [string]$m.vanilla_mode
    }
    $iso = Get-IsoState
    if ($iso.InGame -or $iso.InPark) {
        return 'iso'
    }
    if (Test-HasAllRequiredFiles $VanillaExtractedDir) {
        return 'extracted'
    }
    if (-not $m -and (Test-HasAllRequiredFiles $GameDir)) {
        return 'extracted'
    }
    return 'none'
}

function Get-ModeDescription {
    $m = Get-Manifest
    $iso = Get-IsoState
    $vMode = Get-VanillaMode
    $filesInGame = @($RequiredFiles | Where-Object {
        Test-Path -LiteralPath (Join-Path $GameDir $_) -PathType Leaf
    })
    if ($m -and $filesInGame.Count -gt 0) {
        if ($vMode -eq 'iso' -and $iso.InPark -and -not $iso.InGame) { return 'Modded (ISO parked)' }
        if ($vMode -eq 'extracted' -and (Test-HasAllRequiredFiles $VanillaExtractedDir)) { return 'Modded (Vanilla extracted backed up)' }
    }
    if (-not $m -and $vMode -eq 'iso' -and $iso.InGame -and $filesInGame.Count -eq 0) {
        return 'Vanilla (ISO)'
    }
    if (-not $m -and $vMode -eq 'extracted' -and $filesInGame.Count -eq $RequiredFiles.Count) {
        return 'Vanilla (Extracted files)'
    }
    if (-not $m -and $iso.InPark -and -not $iso.InGame -and $filesInGame.Count -eq 0) {
        return 'Vanilla (ISO parked, no modded files)'
    }
    return 'Mixed/Needs attention'
}

function Show-Status {
    Write-Host '================ NASCAR 09 game mode status ================'
    Write-Host "Root                : $Root"
    Write-Host "GameDir             : $GameDir"
    if ($script:GameDirSource) { Write-Host "                      ($script:GameDirSource)" }
    Write-Host "ModdedDir           : $ModdedDir"
    Write-Host "VanillaIsoDir       : $VanillaIsoDir"
    Write-Host "VanillaExtractedDir : $VanillaExtractedDir"
    $vMode = Get-VanillaMode
    Write-Host "Vanilla layout      : $vMode"
    $iso = Get-IsoState
    if ($iso.InGame) {
        Write-Host ("ISO in Game         : {0} ({1:N0} bytes)" -f $iso.InGame.FullName, $iso.InGame.Length)
    } else { Write-Host 'ISO in Game         : (none)' }
    if ($iso.InPark) {
        Write-Host ("ISO parked          : {0} ({1:N0} bytes)" -f $iso.InPark.FullName, $iso.InPark.Length)
    } else { Write-Host 'ISO parked          : (none)' }
    if ($iso.OtherIsosInGame.Count -gt 0) {
        Write-Warn ("Other .iso files in Game folder: " + ($iso.OtherIsosInGame -join ', '))
    }
    if (Test-HasAllRequiredFiles $VanillaExtractedDir) {
        Write-Ok "Vanilla extracted backup ready ($VanillaExtractedDir)"
    }
    $problems = @(Get-ModdedReadiness)
    if ($problems.Count -eq 0) {
        Write-Ok "ModdedDir ready ($($RequiredFiles.Count) required files present, default.xex SHA-256 verified)"
    } else {
        Write-Warn "ModdedDir not ready:"
        foreach ($p in $problems) { Write-Host "          - $p" }
    }
    $manifestPath = Join-Path $GameDir $ManifestName
    if (Test-Path -LiteralPath $manifestPath -PathType Leaf) {
        Write-Host "Manifest            : PRESENT ($manifestPath)"
    } else {
        Write-Host "Manifest            : (none)"
    }
    Write-Host ("Detected mode       : {0}" -f (Get-ModeDescription))
    Write-Host '============================================================'
}

function Remove-ManifestFiles {
    param($Manifest)
    if (-not $Manifest) { return }
    foreach ($f in $Manifest.files) {
        $name = [string]$f.name
        if (-not $name) { continue }
        if ($name -match '[\\/]' -or $name -match '\.\.' -or $name.ToLowerInvariant().EndsWith('.iso')) {
            Fail "refusing to remove unsafe manifest entry: $name"
        }
        if (-not (Test-RequiredName $name)) {
            Fail "refusing to remove non-modded manifest entry: $name"
        }
        $path = Join-Path $GameDir $name
        if (Test-Path -LiteralPath $path -PathType Leaf) {
            Remove-Item -LiteralPath $path -Force
            Write-Info "removed modded file: $name"
        }
    }
}

function Link-OrCopySet {
    param([string]$SourceDir, [string]$DestDir)
    $placed = @()
    foreach ($f in $RequiredFiles) {
        $src = Join-Path $SourceDir $f
        $dest = Join-Path $DestDir $f
        $method = 'hardlink'
        try {
            New-Item -ItemType HardLink -Path $dest -Target $src -ErrorAction Stop | Out-Null
        } catch {
            $method = 'copy'
            Copy-Item -LiteralPath $src -Destination $dest -ErrorAction Stop
        }
        if (-not (Test-Path -LiteralPath $dest -PathType Leaf)) {
            throw "link/copy produced no file: $dest"
        }
        $srcItem = Get-Item -LiteralPath $src
        $dstItem = Get-Item -LiteralPath $dest
        if ($dstItem.Length -ne $srcItem.Length) {
            throw "size mismatch after $method for $f"
        }
        $placed += [pscustomobject]@{
            name   = $f
            source = $src
            method = $method
            size   = $dstItem.Length
        }
        Write-Info "$f <- $src ($method, $($dstItem.Length) bytes)"
    }
    return ,$placed
}

function Assert-GameClosed {
    if ($Force) { return }
    $procs = @(Get-Process -Name nascar09 -ErrorAction SilentlyContinue)
    if ($procs.Count -gt 0) {
        Fail "NASCAR 09 (nascar09.exe) is currently running. Close the game first before switching modes."
    }
}

function Switch-ToModded {
    Assert-GameClosed
    Write-Info "Switching to MODDED mode ..."
    if (-not (Test-Path -LiteralPath $GameDir -PathType Container)) {
        Fail "GameDir does not exist: $GameDir"
    }
    $problems = @(Get-ModdedReadiness)
    if ($problems.Count -gt 0) {
        Fail ("Modded build not ready:`n  - " + ($problems -join "`n  - "))
    }

    $iso = Get-IsoState
    if ($iso.OtherIsosInGame.Count -gt 0) {
        Fail ("multiple .iso files in Game folder would confuse the game: " + ($iso.OtherIsosInGame -join ', '))
    }

    $manifest = Get-Manifest
    $vMode = Get-VanillaMode
    $movedIso = $false
    $isoGame = ''
    $isoPark = ''

    if ($vMode -eq 'iso') {
        if (-not (Test-Path -LiteralPath $VanillaIsoDir -PathType Container)) {
            New-Item -ItemType Directory -Path $VanillaIsoDir -Force | Out-Null
        }
        $isoGame = Join-Path $GameDir $iso.ResolvedName
        $isoPark = Join-Path $VanillaIsoDir $iso.ResolvedName
        if ($iso.InGame -and $iso.InPark) {
            Fail "ISO exists in BOTH Game and Game_Vanilla_ISO; refusing to overwrite/delete either. Resolve manually."
        }
        if ($iso.InGame) {
            $beforeSize = $iso.InGame.Length
            Move-Item -LiteralPath $isoGame -Destination $isoPark -ErrorAction Stop
            if (-not (Test-Path -LiteralPath $isoPark -PathType Leaf)) {
                Fail "ISO move failed; destination not found: $isoPark"
            }
            $after = Get-Item -LiteralPath $isoPark
            if ($after.Length -ne $beforeSize) {
                Fail "ISO size changed after move ($beforeSize -> $($after.Length)); aborting."
            }
            if (Test-Path -LiteralPath $isoGame -PathType Leaf) {
                Fail "ISO still present in Game after move; aborting."
            }
            $movedIso = $true
            Write-Ok ("ISO parked untouched: {0} ({1:N0} bytes)" -f $isoPark, $after.Length)
        } else {
            Write-Info "ISO already parked at $isoPark"
        }

        if ($manifest) {
            Remove-ManifestFiles $manifest
            $mp = Join-Path $GameDir $ManifestName
            if (Test-Path -LiteralPath $mp -PathType Leaf) { Remove-Item -LiteralPath $mp -Force }
        }
        foreach ($f in $RequiredFiles) {
            $dest = Join-Path $GameDir $f
            if (Test-Path -LiteralPath $dest) {
                if ($movedIso) {
                    try { Move-Item -LiteralPath $isoPark -Destination $isoGame -ErrorAction Stop } catch { }
                }
                Fail "refusing to overwrite existing unmanaged file: $dest (inspect with -Mode Status)"
            }
        }
    } elseif ($vMode -eq 'extracted') {
        # Ensure untouched vanilla extracted backup exists BEFORE removing Game\ files.
        if (-not (Test-HasAllRequiredFiles $VanillaExtractedDir)) {
            if ($manifest) {
                Fail "Vanilla backup missing at $VanillaExtractedDir while a mod manifest is active. Cannot switch safely."
            }
            if (-not (Test-HasAllRequiredFiles $GameDir)) {
                Fail "Neither an .iso nor a complete vanilla extracted file set was found in $GameDir."
            }
            if (-not (Test-DirHasValidXex $GameDir)) {
                Fail "Game\default.xex does not match NASCAR 09 (Europe PAL) SHA-256; refusing to overwrite."
            }
            New-Item -ItemType Directory -Path $VanillaExtractedDir -Force | Out-Null
            foreach ($f in $RequiredFiles) {
                $src = Join-Path $GameDir $f
                $dst = Join-Path $VanillaExtractedDir $f
                Move-Item -LiteralPath $src -Destination $dst -ErrorAction Stop
            }
            Write-Ok "Untouched vanilla extracted files safely backed up to $VanillaExtractedDir"
        } else {
            if (-not (Test-DirHasValidXex $VanillaExtractedDir)) {
                Fail "VanillaExtractedDir default.xex SHA-256 mismatch: $VanillaExtractedDir"
            }
            if ($manifest) {
                Remove-ManifestFiles $manifest
                $mp = Join-Path $GameDir $ManifestName
                if (Test-Path -LiteralPath $mp -PathType Leaf) { Remove-Item -LiteralPath $mp -Force }
            } else {
                # Game\ currently has vanilla files (already backed up in VanillaExtractedDir).
                # Remove only the 7 required files from Game\ if all 7 are verified backed up.
                foreach ($f in $RequiredFiles) {
                    $p = Join-Path $GameDir $f
                    if (Test-Path -LiteralPath $p -PathType Leaf) {
                        Remove-Item -LiteralPath $p -Force
                    }
                }
            }
        }
    } else {
        Fail "No untouched NASCAR 09 .iso or extracted vanilla files found in $GameDir, $VanillaIsoDir, or $VanillaExtractedDir."
    }

    $files = @()
    try {
        $files = Link-OrCopySet -SourceDir $ModdedDir -DestDir $GameDir
    } catch {
        foreach ($entry in $files) {
            $p = Join-Path $GameDir $entry.name
            if (Test-Path -LiteralPath $p -PathType Leaf) { Remove-Item -LiteralPath $p -Force -ErrorAction SilentlyContinue }
        }
        if ($movedIso) {
            try { Move-Item -LiteralPath $isoPark -Destination $isoGame -ErrorAction Stop } catch { }
        } elseif ($vMode -eq 'extracted' -and (Test-HasAllRequiredFiles $VanillaExtractedDir)) {
            try { Link-OrCopySet -SourceDir $VanillaExtractedDir -DestDir $GameDir | Out-Null } catch { }
        }
        Fail "failed to install modded files: $($_.Exception.Message)"
    }

    $manifestObj = [pscustomobject]@{
        version               = 2
        created               = (Get-Date).ToString('o')
        vanilla_mode          = $vMode
        iso_name              = if ($vMode -eq 'iso') { $iso.ResolvedName } else { '' }
        iso_parked_at         = if ($vMode -eq 'iso') { $isoPark } else { '' }
        vanilla_extracted_dir = if ($vMode -eq 'extracted') { $VanillaExtractedDir } else { '' }
        game_dir              = $GameDir
        modded_dir            = $ModdedDir
        files                 = $files
    }
    $manifestPath = Join-Path $GameDir $ManifestName
    $jsonText = $manifestObj | ConvertTo-Json -Depth 5
    [System.IO.File]::WriteAllText($manifestPath, $jsonText, [System.Text.UTF8Encoding]::new($false))
    if ($vMode -eq 'iso') {
        Write-Ok "MODDED mode active. Untouched ISO safely parked at $isoPark"
    } else {
        Write-Ok "MODDED mode active. Untouched vanilla files safely backed up at $VanillaExtractedDir"
    }
    Show-Status
}

function Switch-ToVanilla {
    Assert-GameClosed
    Write-Info "Switching to VANILLA mode ..."
    if (-not (Test-Path -LiteralPath $GameDir -PathType Container)) {
        Fail "GameDir does not exist: $GameDir"
    }
    $manifest = Get-Manifest
    $iso = Get-IsoState
    $vMode = Get-VanillaMode

    if ($vMode -eq 'iso') {
        $isoGame = Join-Path $GameDir $iso.ResolvedName
        $isoPark = Join-Path $VanillaIsoDir $iso.ResolvedName
        if ($iso.InGame -and $iso.InPark) {
            Fail "ISO exists in BOTH Game and Game_Vanilla_ISO; refusing to overwrite/delete either. Resolve manually."
        }
        if (-not $iso.InGame -and -not $iso.InPark) {
            Fail "untouched ISO not found in Game or Game_Vanilla_ISO; refusing to remove modded files without a verified vanilla ISO."
        }
        if (-not $manifest -and -not $iso.InPark -and $iso.InGame) {
            $left = @($RequiredFiles | Where-Object { Test-Path -LiteralPath (Join-Path $GameDir $_) -PathType Leaf })
            if ($left.Count -eq 0) {
                Write-Ok "Already in VANILLA mode; ISO is in $GameDir"
                return
            }
        }
        if ($iso.InPark) {
            if (Test-Path -LiteralPath $isoGame) {
                Fail "target ISO already exists: $isoGame; refusing to overwrite. Resolve manually."
            }
            $beforeSize = $iso.InPark.Length
            Move-Item -LiteralPath $isoPark -Destination $isoGame -ErrorAction Stop
            if (-not (Test-Path -LiteralPath $isoGame -PathType Leaf)) {
                Fail "failed to move ISO back to Game: $isoGame"
            }
            if ((Get-Item -LiteralPath $isoGame).Length -ne $beforeSize) {
                Fail "ISO size changed while restoring to Game; aborting."
            }
            Write-Ok ("ISO restored untouched: {0} ({1:N0} bytes)" -f $isoGame, $beforeSize)
        } else {
            Write-Info "ISO is already in Game: $isoGame"
        }
        if ($manifest) {
            Remove-ManifestFiles $manifest
            $mp = Join-Path $GameDir $ManifestName
            if (Test-Path -LiteralPath $mp -PathType Leaf) { Remove-Item -LiteralPath $mp -Force }
        } else {
            $left = @($RequiredFiles | Where-Object { Test-Path -LiteralPath (Join-Path $GameDir $_) -PathType Leaf })
            if ($left.Count -gt 0) {
                Fail ("unmanaged game files exist in Game without a manifest: " + ($left -join ', ') + ". Refusing to delete them automatically.")
            }
        }
        $remaining = @($RequiredFiles | Where-Object { Test-Path -LiteralPath (Join-Path $GameDir $_) -PathType Leaf })
        if ($remaining.Count -gt 0) {
            Fail ("modded files still present after restore: " + ($remaining -join ', '))
        }
        Write-Ok "VANILLA mode restored. Untouched ISO is at $isoGame"
        Show-Status
    } elseif ($vMode -eq 'extracted') {
        if (-not $manifest) {
            if (Test-HasAllRequiredFiles $GameDir) {
                Write-Ok "Already in VANILLA mode (extracted files in $GameDir)."
                return
            }
        }
        if (-not (Test-HasAllRequiredFiles $VanillaExtractedDir)) {
            Fail "Vanilla extracted backup missing at $VanillaExtractedDir; refusing to remove modded files."
        }
        if (-not (Test-DirHasValidXex $VanillaExtractedDir)) {
            Fail "Vanilla extracted backup default.xex SHA-256 mismatch: $VanillaExtractedDir"
        }
        if ($manifest) {
            Remove-ManifestFiles $manifest
            $mp = Join-Path $GameDir $ManifestName
            if (Test-Path -LiteralPath $mp -PathType Leaf) { Remove-Item -LiteralPath $mp -Force }
        }
        Link-OrCopySet -SourceDir $VanillaExtractedDir -DestDir $GameDir | Out-Null
        Write-Ok "VANILLA mode restored from untouched backup ($VanillaExtractedDir)."
        Show-Status
    } else {
        Fail "No untouched NASCAR 09 vanilla ISO or extracted backup found; cannot restore safely."
    }
}

# ---------------------------------------------------------------------------
# Resolve paths
# ---------------------------------------------------------------------------
if (-not $Root) {
    $Root = Find-DefaultRoot
}
if (-not $Root -or -not (Test-Path -LiteralPath $Root -PathType Container)) {
    Fail "Could not find your NASCAR 09 NOBK Online folder. Pass -Root `"<path-to-NASCAR09-folder>`"."
}

if (-not $GameDir) {
    $fromToml = Resolve-GameDirFromToml -RootPath $Root
    if ($fromToml) {
        $GameDir = $fromToml
        $script:GameDirSource = 'from nascar09.toml (read-only)'
    } else {
        $GameDir = Join-Path $Root 'Game'
        $script:GameDirSource = 'default <Root>\Game'
    }
}
if (-not $ModdedDir)           { $ModdedDir = Join-Path $Root 'Game_Modded' }
if (-not $VanillaIsoDir)       { $VanillaIsoDir = Join-Path $Root 'Game_Vanilla_ISO' }
if (-not $VanillaExtractedDir) { $VanillaExtractedDir = Join-Path $Root 'Game_Extracted_Vanilla' }

if ([System.IO.Path]::GetFullPath($GameDir).TrimEnd('\') -ieq [System.IO.Path]::GetFullPath($ModdedDir).TrimEnd('\')) {
    Fail "GameDir and ModdedDir must be different folders"
}

try {
    switch ($Mode) {
        'Status'  { Show-Status }
        'Modded'  { Switch-ToModded }
        'Vanilla' { Switch-ToVanilla }
    }
    exit 0
} catch {
    Fail $_.Exception.Message
}
