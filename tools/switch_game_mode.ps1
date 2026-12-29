<#
.SYNOPSIS
    Safely switch NASCAR 09 NOBK.Online between Vanilla ISO mode and Modded
    extracted-game-files mode.

.DESCRIPTION
    Vanilla mode : the untouched "NASCAR 09 (Europe).iso" sits in the Game
                   folder and NO modded game files are present.
    Modded mode  : the untouched ISO is MOVED (same-volume rename, never
                   copied-over or deleted) into Game_Vanilla_ISO, and
                   hardlinks (copy fallback) of the modded extracted files
                   from Game_Modded are placed in the Game folder.

    The ISO is NEVER deleted or overwritten.  A small manifest file in the
    Game folder (".pistoncup_mod_manifest.json") records exactly which files
    the switcher linked/copied so restoring Vanilla mode removes only those.

    If nascar09.toml contains a game path key (game_dir / nascar_game_path /
    game_path), it is honoured (read-only); otherwise the default
    <Root>\Game folder is used (NOBK auto-detects the ISO or extracted files
    there).

.PARAMETER Mode
    Modded, Vanilla or Status (default Status).

.PARAMETER Root
    Install root, default D:\Games\NASCAR09-NOBK-Online.

.PARAMETER GameDir
    Override the Game folder (default: from nascar09.toml or <Root>\Game).

.PARAMETER ModdedDir
    Folder containing the built modded extracted game files
    (default <Root>\Game_Modded).

.PARAMETER VanillaIsoDir
    Folder where the untouched ISO is parked while Modded mode is active
    (default <Root>\Game_Vanilla_ISO).

.PARAMETER IsoName
    ISO filename, default "NASCAR 09 (Europe).iso".

.EXAMPLE
    .\tools\switch_game_mode.ps1 -Mode Status
    .\tools\switch_game_mode.ps1 -Mode Modded
    .\tools\switch_game_mode.ps1 -Mode Vanilla
#>
[CmdletBinding()]
param(
    [ValidateSet('Modded', 'Vanilla', 'Status')]
    [string]$Mode = 'Status',
    [string]$Root = 'D:\Games\NASCAR09-NOBK-Online',
    [string]$GameDir = '',
    [string]$ModdedDir = '',
    [string]$VanillaIsoDir = '',
    [string]$IsoName = 'NASCAR 09 (Europe).iso',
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
    if ($RequiredFiles -contains $Name.ToLowerInvariant()) { return $true }
    return $false
}

function Get-Manifest {
    $path = Join-Path $GameDir $ManifestName
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) { return $null }
    try {
        return Get-Content -LiteralPath $path -Raw | ConvertFrom-Json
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
    $inGame = Join-Path $GameDir $IsoName
    $inPark = Join-Path $VanillaIsoDir $IsoName
    $g = $null; $p = $null
    if (Test-Path -LiteralPath $inGame -PathType Leaf) {
        $g = Get-Item -LiteralPath $inGame
    }
    if (Test-Path -LiteralPath $inPark -PathType Leaf) {
        $p = Get-Item -LiteralPath $inPark
    }
    $otherIsos = @()
    if (Test-Path -LiteralPath $GameDir -PathType Container) {
        $otherIsos = @(Get-ChildItem -LiteralPath $GameDir -Filter '*.iso' -File |
            Where-Object { $_.Name -ne $IsoName } | ForEach-Object { $_.Name })
    }
    return [pscustomobject]@{
        InGame = $g
        InPark = $p
        OtherIsosInGame = $otherIsos
    }
}

function Get-ModeDescription {
    $m = Get-Manifest
    $iso = Get-IsoState
    $moddedFilesInGame = @($RequiredFiles | Where-Object {
        Test-Path -LiteralPath (Join-Path $GameDir $_) -PathType Leaf
    })
    if ($m -and $moddedFilesInGame.Count -gt 0 -and $iso.InPark -and -not $iso.InGame) {
        return 'Modded'
    }
    if (-not $m -and $iso.InGame -and $moddedFilesInGame.Count -eq 0) {
        return 'Vanilla'
    }
    if (-not $m -and $iso.InPark -and -not $iso.InGame -and $moddedFilesInGame.Count -eq 0) {
        return 'Vanilla (ISO parked, no modded files)'
    }
    return 'Mixed/Needs attention'
}

function Show-Status {
    Write-Host '================ NASCAR 09 game mode status ================'
    Write-Host "Root          : $Root"
    Write-Host "GameDir       : $GameDir"
    if ($script:GameDirSource) { Write-Host "                ($script:GameDirSource)" }
    Write-Host "ModdedDir     : $ModdedDir"
    Write-Host "VanillaIsoDir : $VanillaIsoDir"
    $iso = Get-IsoState
    if ($iso.InGame) {
        Write-Host ("ISO in Game   : {0} ({1:N0} bytes, modified {2})" -f $iso.InGame.FullName, $iso.InGame.Length, $iso.InGame.LastWriteTime)
    } else { Write-Host 'ISO in Game   : (none)' }
    if ($iso.InPark) {
        Write-Host ("ISO parked    : {0} ({1:N0} bytes, modified {2})" -f $iso.InPark.FullName, $iso.InPark.Length, $iso.InPark.LastWriteTime)
    } else { Write-Host 'ISO parked    : (none)' }
    if ($iso.OtherIsosInGame.Count -gt 0) {
        Write-Warn ("Other .iso files in Game folder: " + ($iso.OtherIsosInGame -join ', '))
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
        Write-Host "Manifest      : PRESENT ($manifestPath)"
        $m = Get-Manifest
        if ($m -and $m.files) {
            foreach ($f in $m.files) {
                $exists = Test-Path -LiteralPath (Join-Path $GameDir $f.name) -PathType Leaf
                Write-Host ("                {0} <- {1} ({2}) [{3}]" -f $f.name, $f.source, $f.method, $(if ($exists) { 'present' } else { 'MISSING' }))
            }
        }
    } else {
        Write-Host "Manifest      : (none)"
    }
    $modeNow = Get-ModeDescription
    Write-Host "Detected mode : $modeNow"
    Write-Host '============================================================'
}

function Remove-ManifestFiles {
    param($Manifest)
    if (-not $Manifest) { return }
    foreach ($f in $Manifest.files) {
        $name = [string]$f.name
        if (-not $name) { continue }
        # Safety: only plain filenames, never anything ISO-like or path traversal.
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

function Switch-ToModded {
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
        Fail ("other .iso files in Game folder would confuse the game: " + ($iso.OtherIsosInGame -join ', '))
    }
    if (-not (Test-Path -LiteralPath $VanillaIsoDir -PathType Container)) {
        New-Item -ItemType Directory -Path $VanillaIsoDir -Force | Out-Null
    }
    $isoGame = Join-Path $GameDir $IsoName
    $isoPark = Join-Path $VanillaIsoDir $IsoName
    $manifest = Get-Manifest
    $movedIso = $false

    if ($iso.InGame -and $iso.InPark) {
        Fail "ISO exists in BOTH Game and Game_Vanilla_ISO; refusing to overwrite/delete either. Resolve manually."
    }
    if (-not $iso.InGame -and -not $iso.InPark) {
        Fail "untouched ISO not found in Game or Game_Vanilla_ISO; cannot safely switch to Modded mode (reversibility requires the vanilla ISO)."
    }
    if ($iso.InGame) {
        # Move (rename) ISO; never copy-overwrite or delete.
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

    # Remove previous manifest-listed links, or refuse if conflicting unknown files exist.
    if ($manifest) {
        Remove-ManifestFiles $manifest
        $manifestPath = Join-Path $GameDir $ManifestName
        if (Test-Path -LiteralPath $manifestPath -PathType Leaf) {
            Remove-Item -LiteralPath $manifestPath -Force
        }
    }
    foreach ($f in $RequiredFiles) {
        $dest = Join-Path $GameDir $f
        if (Test-Path -LiteralPath $dest) {
            if ($movedIso) {
                # roll back ISO move before failing
                try { Move-Item -LiteralPath $isoPark -Destination $isoGame -ErrorAction Stop } catch { }
            }
            Fail "refusing to overwrite existing unmanaged file: $dest (move it away first or use -Mode Status to inspect)"
        }
    }

    $files = @()
    try {
        foreach ($f in $RequiredFiles) {
            $src = Join-Path $ModdedDir $f
            $dest = Join-Path $GameDir $f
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
            $files += [pscustomobject]@{
                name   = $f
                source = $src
                method = $method
                size   = $dstItem.Length
            }
            Write-Info "$f <- $src ($method, $($dstItem.Length) bytes)"
        }
    } catch {
        # Best-effort rollback of any files created so far.
        foreach ($entry in $files) {
            $p = Join-Path $GameDir $entry.name
            if (Test-Path -LiteralPath $p -PathType Leaf) { Remove-Item -LiteralPath $p -Force -ErrorAction SilentlyContinue }
        }
        if ($movedIso) {
            try { Move-Item -LiteralPath $isoPark -Destination $isoGame -ErrorAction Stop } catch { }
        }
        Fail "failed to install modded files: $($_.Exception.Message)"
    }

    $manifestObj = [pscustomobject]@{
        version       = 1
        created       = (Get-Date).ToString('o')
        iso_name      = $IsoName
        iso_parked_at = $isoPark
        game_dir      = $GameDir
        modded_dir    = $ModdedDir
        files         = $files
    }
    $manifestPath = Join-Path $GameDir $ManifestName
    ($manifestObj | ConvertTo-Json -Depth 5) | Set-Content -LiteralPath $manifestPath -Encoding UTF8
    Write-Ok "MODDED mode active. ISO untouched at $isoPark"
    Show-Status
}

function Switch-ToVanilla {
    Write-Info "Switching to VANILLA mode ..."
    if (-not (Test-Path -LiteralPath $GameDir -PathType Container)) {
        Fail "GameDir does not exist: $GameDir"
    }
    $isoGame = Join-Path $GameDir $IsoName
    $isoPark = Join-Path $VanillaIsoDir $IsoName
    $manifest = Get-Manifest
    $iso = Get-IsoState

    if ($iso.InGame -and $iso.InPark) {
        Fail "ISO exists in BOTH Game and Game_Vanilla_ISO; refusing to overwrite/delete either. Resolve manually."
    }
    if (-not $iso.InGame -and -not $iso.InPark) {
        Fail "untouched ISO not found in Game or Game_Vanilla_ISO; refusing to remove modded files without a verified vanilla ISO."
    }
    if (-not $manifest -and -not $iso.InPark -and $iso.InGame) {
        $modeNow = Get-ModeDescription
        if ($modeNow -eq 'Vanilla') {
            Write-Ok "Already in VANILLA mode; ISO is in $GameDir"
            return
        }
    }

    # Restore ISO first (never overwrite anything named .iso).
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
        $manifestPath = Join-Path $GameDir $ManifestName
        if (Test-Path -LiteralPath $manifestPath -PathType Leaf) {
            Remove-Item -LiteralPath $manifestPath -Force
        }
    } else {
        # No manifest: only safe if no modded extracted files are present.
        $left = @($RequiredFiles | Where-Object {
            Test-Path -LiteralPath (Join-Path $GameDir $_) -PathType Leaf
        })
        if ($left.Count -gt 0) {
            Fail ("unmanaged game files exist in Game without a manifest: " + ($left -join ', ') +
                  ". Refusing to delete them automatically.")
        }
    }
    $remaining = @($RequiredFiles | Where-Object {
        Test-Path -LiteralPath (Join-Path $GameDir $_) -PathType Leaf
    })
    if ($remaining.Count -gt 0) {
        Fail ("modded files still present after restore: " + ($remaining -join ', '))
    }
    Write-Ok "VANILLA mode restored. Untouched ISO is at $isoGame"
    Show-Status
}

# ---------------------------------------------------------------------------
# Resolve paths
# ---------------------------------------------------------------------------
if (-not $GameDir) {
    $fromToml = Resolve-GameDirFromToml -RootPath $Root
    if ($fromToml) {
        $GameDir = $fromToml
        $script:GameDirSource = 'from nascar09.toml (read-only)'
    } else {
        $GameDir = Join-Path $Root 'Game'
        $script:GameDirSource = 'default <Root>\Game (no game path key in nascar09.toml; NOBK auto-detects files there)'
    }
}
if (-not $ModdedDir)  { $ModdedDir = Join-Path $Root 'Game_Modded' }
if (-not $VanillaIsoDir) { $VanillaIsoDir = Join-Path $Root 'Game_Vanilla_ISO' }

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
