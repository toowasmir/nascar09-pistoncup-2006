<#
.SYNOPSIS
    One-click, NOBK-Online-safe installer for the NASCAR 09 Piston Cup 2006 Mod.

.DESCRIPTION
    - Works from ANY drive/folder (C:\, D:\, E:\, spaces, Turkish characters).
    - Supports BOTH vanilla layouts used by NOBK Online:
        1) Any *.iso filename in Game\ (or Game_Vanilla_ISO\)
        2) Already-extracted vanilla files (Game\default.xex + *.ast)
    - Automatically finds a real Python 3.10+ (skips fake Windows Store stubs)
      and verifies/upgrades Pillow>=10.0.0 with real DDS DXT5 encoding test.
    - Uses native Windows Folder/File picker dialogs if auto-detection misses.
    - Uses multi-core workers for fast (~1-2 min) 43-car build.
    - Never touches nascar09.exe, nascar09.toml, userdata/, or saves.
    - Installs self-contained Switch_To_PistonCup_Mod.bat & Switch_To_Vanilla_ISO.bat
      directly inside the game folder so 1-click Vanilla restore always works.
#>
[CmdletBinding()]
param(
    [string]$GameRoot = '',
    [string]$PcrsZip = '',
    [ValidateSet('full', 'trio')]
    [string]$Preset = 'full',
    [int]$Jobs = 0,
    [switch]$NoSuperspeedwayWorkaround,
    [switch]$KeepWorkDir,
    [switch]$NonInteractive
)

$ErrorActionPreference = 'Stop'
$RepoRoot = Split-Path -Parent $PSScriptRoot
$LogFile = Join-Path $RepoRoot 'install_log.txt'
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

$env:PYTHONUTF8 = '1'
$env:PYTHONIOENCODING = 'utf-8'
try { [Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false) } catch { }

$TranscriptStarted = $false
try {
    Start-Transcript -Path $LogFile -Force | Out-Null
    $TranscriptStarted = $true
} catch { }

$TotalTimer = [System.Diagnostics.Stopwatch]::StartNew()

function Stop-LogSafe {
    if ($TranscriptStarted) {
        try { Stop-Transcript | Out-Null } catch { }
        $script:TranscriptStarted = $false
    }
}

function Fail([string]$MsgTR, [string]$MsgEN = '') {
    Write-Host ''
    Write-Host "[HATA]  $MsgTR" -ForegroundColor Red
    if ($MsgEN) {
        Write-Host "[ERROR] $MsgEN" -ForegroundColor Red
    }
    Stop-LogSafe
    exit 1
}

function Invoke-Python {
    param([string[]]$PyArgs)
    if ($script:PythonPrefixArgs.Count -gt 0) {
        & $script:PythonExe @script:PythonPrefixArgs @PyArgs
    } else {
        & $script:PythonExe @PyArgs
    }
}

function Test-RealPython {
    param([string]$ExePath, [string[]]$PrefixArgs = @())
    if (-not $ExePath) { return $null }
    # Reject Microsoft Store fake stub
    if ($ExePath -like '*\Microsoft\WindowsApps\*') { return $null }
    try {
        $prevErr = $ErrorActionPreference
        $ErrorActionPreference = 'Continue'
        $out = if ($PrefixArgs.Count -gt 0) {
            & $ExePath @PrefixArgs -c "import sys; print(sys.executable); assert sys.version_info >= (3, 10)" 2>$null
        } else {
            & $ExePath -c "import sys; print(sys.executable); assert sys.version_info >= (3, 10)" 2>$null
        }
        $code = $LASTEXITCODE
        $ErrorActionPreference = $prevErr
        if ($code -eq 0 -and $out) {
            $realExe = ($out | Select-Object -First 1).ToString().Trim()
            if ($realExe -and (Test-Path -LiteralPath $realExe -PathType Leaf)) {
                return $realExe
            }
        }
    } catch { }
    return $null
}

function Find-Python310 {
    # 1. Windows Python Launcher (py -3) — preferred on Windows
    $pyLauncher = Get-Command py -ErrorAction SilentlyContinue
    if ($pyLauncher) {
        $r = Test-RealPython -ExePath $pyLauncher.Source -PrefixArgs @('-3')
        if ($r) { return $r }
    }
    # 2. PATH python / python3 (skipping WindowsApps stub)
    foreach ($cmd in @('python', 'python3')) {
        $found = @(Get-Command $cmd -All -ErrorAction SilentlyContinue | Where-Object { $_.CommandType -eq 'Application' })
        foreach ($c in $found) {
            $r = Test-RealPython -ExePath $c.Source
            if ($r) { return $r }
        }
    }
    # 3. Standard Windows Python install directories (newest first)
    $searchPatterns = @(
        (Join-Path $env:LOCALAPPDATA 'Programs\Python\Python3*\python.exe'),
        'C:\Program Files\Python3*\python.exe',
        'C:\Python3*\python.exe'
    )
    $cands = @()
    foreach ($pat in $searchPatterns) {
        $cands += @(Get-Item -Path $pat -ErrorAction SilentlyContinue)
    }
    foreach ($item in ($cands | Sort-Object FullName -Descending)) {
        $r = Test-RealPython -ExePath $item.FullName
        if ($r) { return $r }
    }
    return $null
}

function Test-PillowDdsSupport {
    $prevErr = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    $code = "import io, PIL; from PIL import Image; b=io.BytesIO(); Image.new('RGBA',(4,4),(255,0,0,255)).save(b,format='DDS',pixel_format='DXT5'); assert b.tell()>128; print(PIL.__version__)"
    $out = & $script:PythonExe -c $code 2>$null
    $rc = $LASTEXITCODE
    $ErrorActionPreference = $prevErr
    if ($rc -eq 0 -and $out) {
        return ($out | Select-Object -Last 1).ToString().Trim()
    }
    return $null
}

function Resolve-GameDirFromToml {
    param([string]$RootPath)
    $tomlPath = Join-Path $RootPath 'nascar09.toml'
    if (-not (Test-Path -LiteralPath $tomlPath -PathType Leaf)) { return $null }
    $keys = @('game_dir', 'nascar_game_path', 'nascar_game_dir', 'game_path', 'nascar_game_files')
    $lines = Get-Content -LiteralPath $tomlPath -ErrorAction SilentlyContinue
    foreach ($line in $lines) {
        $m = [regex]::Match($line, '^\s*([A-Za-z0-9_\-]+)\s*=\s*"([^"]*)"')
        if (-not $m.Success) { $m = [regex]::Match($line, '^\s*([A-Za-z0-9_\-]+)\s*=\s*''([^'']*)''') }
        if (-not $m.Success) { $m = [regex]::Match($line, '^\s*([A-Za-z0-9_\-]+)\s*=\s*([^\s#]+)') }
        if ($m.Success) {
            $k = $m.Groups[1].Value.ToLowerInvariant()
            if ($keys -contains $k) {
                $v = $m.Groups[2].Value.Trim()
                if ($v) {
                    if (-not [System.IO.Path]::IsPathRooted($v)) { $v = Join-Path $RootPath $v }
                    return $v
                }
            }
        }
    }
    return $null
}

function Find-NascarGameRoot {
    $candidates = New-Object System.Collections.Generic.List[string]
    # Check relative to repo first (in case user unzipped inside/beside game folder)
    $parent = Split-Path -Parent $RepoRoot
    if ($parent) {
        $candidates.Add($parent)
        $grand = Split-Path -Parent $parent
        if ($grand) { $candidates.Add($grand) }
    }

    # All fixed local drives (C:\, D:\, E:\, ...)
    $drives = @()
    try {
        $drives = @([System.IO.DriveInfo]::GetDrives() |
            Where-Object { $_.DriveType -eq 'Fixed' -and $_.IsReady } |
            ForEach-Object { $_.RootDirectory.FullName })
    } catch {
        $drives = @('C:\', 'D:\')
    }
    $folderGlobs = @('NASCAR*09*', 'NASCAR09*')
    foreach ($drv in $drives) {
        foreach ($baseSub in @('', 'Games', 'Oyunlar', 'Games\NOBK')) {
            $base = if ($baseSub) { Join-Path $drv $baseSub } else { $drv }
            if (-not (Test-Path -LiteralPath $base -PathType Container)) { continue }
            foreach ($g in $folderGlobs) {
                foreach ($d in (Get-ChildItem -LiteralPath $base -Filter $g -Directory -ErrorAction SilentlyContinue)) {
                    $candidates.Add($d.FullName)
                }
            }
        }
    }
    # User Desktop / Downloads (works for localized Turkish folders too via Environment.GetFolderPath)
    $userDirs = @(
        [Environment]::GetFolderPath('Desktop'),
        (Join-Path $env:USERPROFILE 'Downloads')
    ) | Where-Object { $_ -and (Test-Path -LiteralPath $_ -PathType Container) }
    foreach ($ud in $userDirs) {
        foreach ($g in $folderGlobs) {
            foreach ($d in (Get-ChildItem -LiteralPath $ud -Filter $g -Directory -ErrorAction SilentlyContinue)) {
                $candidates.Add($d.FullName)
            }
        }
    }

    $seen = @{}
    foreach ($c in $candidates) {
        if (-not $c) { continue }
        $key = $c.ToLowerInvariant()
        if ($seen.ContainsKey($key)) { continue }
        $seen[$key] = $true
        if (Test-Path -LiteralPath (Join-Path $c 'nascar09.exe') -PathType Leaf) {
            return $c
        }
    }
    return ''
}

function Select-FolderDialog {
    param([string]$Title)
    if ($NonInteractive) { return '' }
    try {
        Add-Type -AssemblyName System.Windows.Forms -ErrorAction Stop
        $dlg = New-Object System.Windows.Forms.FolderBrowserDialog
        $dlg.Description = $Title
        $dlg.ShowNewFolderButton = $false
        $res = $dlg.ShowDialog()
        if ($res -eq [System.Windows.Forms.DialogResult]::OK) {
            return $dlg.SelectedPath
        }
    } catch { }
    return ''
}

function Select-FileDialog {
    param([string]$Title, [string]$Filter = 'ZIP Files (*.zip)|*.zip|All Files (*.*)|*.*')
    if ($NonInteractive) { return '' }
    try {
        Add-Type -AssemblyName System.Windows.Forms -ErrorAction Stop
        $dlg = New-Object System.Windows.Forms.OpenFileDialog
        $dlg.Title = $Title
        $dlg.Filter = $Filter
        $dlg.Multiselect = $false
        $res = $dlg.ShowDialog()
        if ($res -eq [System.Windows.Forms.DialogResult]::OK) {
            return $dlg.FileName
        }
    } catch { }
    return ''
}

function Find-PcrsZip {
    param([string]$ExtraDir = '')
    $searchDirs = @(
        $RepoRoot,
        $ExtraDir,
        (Join-Path $env:USERPROFILE 'Downloads'),
        (Join-Path $env:USERPROFILE 'Downloads\Compressed'),
        [Environment]::GetFolderPath('Desktop')
    ) | Where-Object { $_ -and (Test-Path -LiteralPath $_ -PathType Container) }

    $hits = @()
    foreach ($dir in $searchDirs) {
        foreach ($pat in @('*Piston*Cup*2006*.zip', '*PCRS2006*.zip')) {
            $hits += @(Get-ChildItem -LiteralPath $dir -Filter $pat -File -ErrorAction SilentlyContinue)
        }
        # Also check 1 level deep on Desktop/Downloads (e.g. extracted MediaFire folder)
        foreach ($sub in (Get-ChildItem -LiteralPath $dir -Filter '*Piston*Cup*' -Directory -ErrorAction SilentlyContinue)) {
            $hits += @(Get-ChildItem -LiteralPath $sub.FullName -Filter '*PCRS2006*.zip' -File -ErrorAction SilentlyContinue)
        }
    }
    # Filter out tiny/corrupted placeholder zips (< 20 MB) and pick the largest match
    $valid = @($hits | Where-Object { $_.Length -ge 20MB } | Sort-Object Length -Descending)
    if ($valid.Count -gt 0) {
        return $valid[0].FullName
    }
    return ''
}

function Test-PcrsZipValid {
    param([string]$ZipPath)
    $prevErr = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    $pyCheck = @"
import sys, zipfile
p = sys.argv[1]
try:
    with zipfile.ZipFile(p, 'r') as zf:
        names = [n.lower() for n in zf.namelist()]
        has_direct = any(n.endswith('/cars.lst') or n == 'cars.lst' for n in names) and any(n.endswith('make_a.3do') for n in names)
        has_nested = any(n.endswith('pcrs2006.zip') for n in names)
        if not (has_direct or has_nested):
            print('INVALID_CONTENTS')
            sys.exit(2)
        print('OK')
except Exception as e:
    print('ERR:', e)
    sys.exit(1)
"@
    $out = & $script:PythonExe -c $pyCheck $ZipPath 2>&1
    $rc = $LASTEXITCODE
    $ErrorActionPreference = $prevErr
    return ($rc -eq 0)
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

function Get-FileSha256([string]$Path) {
    return (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash.ToUpperInvariant()
}

function Write-Utf8NoBom {
    param([string]$Path, [string]$Text)
    [System.IO.File]::WriteAllText($Path, $Text, [System.Text.UTF8Encoding]::new($false))
}

# ===========================================================================
# Banner
# ===========================================================================
Write-Host '================================================================' -ForegroundColor Cyan
Write-Host '  NASCAR 09 (NOBK.Online) - Piston Cup 2006 Mod Installer       ' -ForegroundColor Cyan
Write-Host '  NOBK Online uyumlu | Tek tikla Vanilla donus | Coklu cekirdek ' -ForegroundColor Cyan
Write-Host '================================================================' -ForegroundColor Cyan
Write-Host ''

# ===========================================================================
# [1/6] Python 3.10+ & Pillow (DDS DXT5 encoder)
# ===========================================================================
Write-Host '[1/6] Python 3.10+ ve Pillow (DDS) kontrol ediliyor ...' -ForegroundColor Cyan
$script:PythonExe = Find-Python310
$script:PythonPrefixArgs = @()

if (-not $script:PythonExe) {
    Write-Host '      Python 3.10+ bulunamadi / not found.' -ForegroundColor Yellow
    $winget = Get-Command winget -ErrorAction SilentlyContinue
    if ($winget -and -not $NonInteractive) {
        $ans = Read-Host '      Python 3.12 otomatik kurulsun mu? (E/H) [Install Python 3.12 via winget? Y/N]'
        if ($ans -match '^[EeYy]') {
            Write-Host '      winget ile Python 3.12 kuruluyor...' -ForegroundColor Yellow
            & winget install -e --id Python.Python.3.12 --accept-package-agreements --accept-source-agreements
            $script:PythonExe = Find-Python310
        }
    }
    if (-not $script:PythonExe) {
        Fail `
            'Python 3.10 veya yenisi bulunamadi. https://www.python.org/downloads/ adresinden indirip "Add python.exe to PATH" kutusunu isaretleyerek kurun.' `
            'Python 3.10+ not found. Install from https://www.python.org/downloads/ and check "Add python.exe to PATH".'
    }
}
Write-Host "      Python: $script:PythonExe" -ForegroundColor Green

$pilVer = Test-PillowDdsSupport
if (-not $pilVer) {
    Write-Host '      Pillow eksik veya eski (DDS yazma destegi yok). Guncelleniyor ...' -ForegroundColor Yellow
    $prevErr = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    & $script:PythonExe -m pip install --upgrade "Pillow>=10.0.0"
    if ($LASTEXITCODE -ne 0) {
        Write-Host '      --user ile tekrar deneniyor ...' -ForegroundColor Yellow
        & $script:PythonExe -m pip install --user --upgrade "Pillow>=10.0.0"
    }
    $ErrorActionPreference = $prevErr
    $pilVer = Test-PillowDdsSupport
    if (-not $pilVer) {
        Fail `
            'Pillow >= 10.0.0 (DDS destegi) kurulamadi. PowerShell acip su komutu deneyin: python -m pip install --upgrade pillow' `
            'Failed to install Pillow >= 10.0.0 with DDS encoder support.'
    }
}
Write-Host "      Pillow $pilVer (DDS DXT5 OK)" -ForegroundColor Green

# ===========================================================================
# [2/6] Locate NASCAR 09 NOBK Online folder
# ===========================================================================
Write-Host '[2/6] NASCAR 09 NOBK Online klasoru araniyor (tum disklerde) ...' -ForegroundColor Cyan
if (-not $GameRoot) {
    $GameRoot = Find-NascarGameRoot
}
if (-not $GameRoot -or -not (Test-Path -LiteralPath (Join-Path $GameRoot 'nascar09.exe') -PathType Leaf)) {
    if (-not $NonInteractive) {
        Write-Host '      Otomatik bulunamadi. Lutfen nascar09.exe bulunan oyun klasorunu secin...' -ForegroundColor Yellow
        $picked = Select-FolderDialog -Title 'nascar09.exe dosyasinin bulundugu NASCAR 09 klasorunu secin'
        if ($picked) {
            $GameRoot = $picked
        } else {
            $GameRoot = Read-Host '      NASCAR 09 klasor yolunu yapistirin (ornek: C:\Games\NASCAR09)'
        }
    }
}
$GameRoot = $GameRoot.Trim('"').Trim().TrimEnd('\')
# If user picked the inner Game\ folder by mistake, walk up one level
if ($GameRoot -and -not (Test-Path -LiteralPath (Join-Path $GameRoot 'nascar09.exe') -PathType Leaf)) {
    $up = Split-Path -Parent $GameRoot
    if ($up -and (Test-Path -LiteralPath (Join-Path $up 'nascar09.exe') -PathType Leaf)) {
        Write-Host "      Not: Game alt klasoru secildi -> ust klasor kullaniliyor: $up" -ForegroundColor Yellow
        $GameRoot = $up
    }
}
if (-not $GameRoot -or -not (Test-Path -LiteralPath (Join-Path $GameRoot 'nascar09.exe') -PathType Leaf)) {
    Fail `
        "Secilen klasorde nascar09.exe bulunamadi: $GameRoot" `
        "nascar09.exe not found in: $GameRoot"
}
Write-Host "      Oyun klasoru / Game root: $GameRoot" -ForegroundColor Green

if (Get-Process -Name nascar09 -ErrorAction SilentlyContinue) {
    Fail `
        'NASCAR 09 (nascar09.exe) su an acik! Lutfen oyunu kapatip kurulumu tekrar calistirin.' `
        'Please close NASCAR 09 (nascar09.exe) before installing.'
}

$GameDir = Resolve-GameDirFromToml -RootPath $GameRoot
if (-not $GameDir) { $GameDir = Join-Path $GameRoot 'Game' }
$ExtractedDir = Join-Path $GameRoot 'Game_Extracted_Vanilla'
$VanillaIsoDir = Join-Path $GameRoot 'Game_Vanilla_ISO'
$ModdedDir = Join-Path $GameRoot 'Game_Modded'
$WorkDir = Join-Path $GameRoot '_pistoncup_build_tmp'

# Check free disk space on GameRoot drive
try {
    $rootDrive = [System.IO.Path]::GetPathRoot($GameRoot)
    $driveInfo = [System.IO.DriveInfo]::new($rootDrive)
    $freeGB = [math]::Round($driveInfo.AvailableFreeSpace / 1GB, 2)
    $needGB = if (Test-HasAllRequiredFiles $ExtractedDir) { 4.0 } else { 7.0 }
    Write-Host "      Disk bos alani ($rootDrive): $freeGB GB (gereken: ~$needGB GB)" -ForegroundColor Gray
    if ($freeGB -lt $needGB) {
        Fail `
            "$rootDrive surucusunde yeterli bos alan yok ($freeGB GB bos, yaklasik $needGB GB gerekli)." `
            "Not enough free space on $rootDrive ($freeGB GB free, need ~$needGB GB)."
    }
} catch { }

# ===========================================================================
# [3/6] Locate & validate PCRS2006 zip
# ===========================================================================
Write-Host '[3/6] Piston Cup 2006 araba paketi (.zip) araniyor ...' -ForegroundColor Cyan
if (-not $PcrsZip) {
    $PcrsZip = Find-PcrsZip -ExtraDir $GameRoot
}
if (-not $PcrsZip -or -not (Test-Path -LiteralPath $PcrsZip -PathType Leaf)) {
    Write-Host ''
    Write-Host '      Araba paketi otomatik bulunamadi. Henuz indirmediyseniz:' -ForegroundColor Yellow
    Write-Host '      https://www.mediafire.com/file/psa298r0128n30q/Piston+Cup+2006+++no+patcher+by+racerspeed22.zip/file' -ForegroundColor White
    Write-Host '      (Indirdiginiz .zip dosyasini cikarmadan direkt secebilirsiniz.)' -ForegroundColor Gray
    Write-Host ''
    if (-not $NonInteractive) {
        $pickedZip = Select-FileDialog -Title 'Piston Cup 2006 (.zip) dosyasini secin'
        if ($pickedZip) {
            $PcrsZip = $pickedZip
        } else {
            $PcrsZip = Read-Host '      Piston Cup 2006 .zip dosyasini buraya surukleyip Enter''a basin'
        }
    }
}
$PcrsZip = $PcrsZip.Trim('"').Trim()
if (-not $PcrsZip -or -not (Test-Path -LiteralPath $PcrsZip -PathType Leaf)) {
    Fail `
        "Zip dosyasi bulunamadi: $PcrsZip" `
        "PCRS2006 zip not found: $PcrsZip"
}
if (-not (Test-PcrsZipValid -ZipPath $PcrsZip)) {
    Fail `
        "Secilen zip dosyasi bozuk veya eksik inmis (PCRS2006 icerigi yok): $PcrsZip`n       MediaFire'dan tekrar indirin (~120 MB)." `
        "Zip file is corrupt or does not contain PCRS2006 files: $PcrsZip"
}
Write-Host "      PCRS2006 zip (dogrulandi / verified): $PcrsZip" -ForegroundColor Green

# ===========================================================================
# [4/6] Prepare untouched vanilla files (ISO OR already-extracted Game\)
# ===========================================================================
Write-Host '[4/6] Orijinal (Vanilla) oyun dosyalari hazirlaniyor ...' -ForegroundColor Cyan
if (Test-HasAllRequiredFiles $ExtractedDir) {
    $xexHash = Get-FileSha256 (Join-Path $ExtractedDir 'default.xex')
    if ($xexHash -ne $ExpectedXexSha256) {
        Fail `
            "Game_Extracted_Vanilla\default.xex Avrupa (PAL) surumu degil (SHA256: $xexHash)." `
            "Game_Extracted_Vanilla\default.xex does not match NASCAR 09 (Europe PAL) SHA-256."
    }
    Write-Host "      Orijinal dosyalar zaten hazir: $ExtractedDir" -ForegroundColor Green
} else {
    # Look for ANY *.iso in Game\ or Game_Vanilla_ISO\
    $isoFile = Get-ChildItem -LiteralPath $GameDir -Filter '*.iso' -File -ErrorAction SilentlyContinue | Sort-Object Length -Descending | Select-Object -First 1
    if (-not $isoFile -and (Test-Path -LiteralPath $VanillaIsoDir -PathType Container)) {
        $isoFile = Get-ChildItem -LiteralPath $VanillaIsoDir -Filter '*.iso' -File -ErrorAction SilentlyContinue | Sort-Object Length -Descending | Select-Object -First 1
    }

    if ($isoFile) {
        Write-Host "      ISO bulundu (salt-okunur cikariliyor): $($isoFile.Name)" -ForegroundColor Yellow
        & $script:PythonExe (Join-Path $RepoRoot 'tools\convert\iso_extract.py') --iso $isoFile.FullName --out-dir $ExtractedDir
        if ($LASTEXITCODE -ne 0) {
            Fail `
                'ISO cikarma basarisiz oldu. ISO dosyasinin NASCAR 09 (Europe / PAL) oldugundan emin olun.' `
                'ISO extraction failed. Verify your ISO is NASCAR 09 (Europe / PAL).'
        }
    } elseif ((Test-HasAllRequiredFiles $GameDir) -and -not (Test-Path -LiteralPath (Join-Path $GameDir '.pistoncup_mod_manifest.json') -PathType Leaf)) {
        # User already extracted vanilla ISO directly into Game\ (supported by NOBK Online!)
        $xexHash = Get-FileSha256 (Join-Path $GameDir 'default.xex')
        if ($xexHash -ne $ExpectedXexSha256) {
            Fail `
                "Game\default.xex Avrupa (PAL) surumu ile eslesmiyor (SHA256: $xexHash). NOBK Online Avrupa (PAL) surumu gerektirir." `
                "Game\default.xex does not match NASCAR 09 (Europe PAL) SHA-256."
        }
        Write-Host "      Cikarilmis Vanilla dosyalar bulundu ($GameDir) -> yedekleniyor ($ExtractedDir) ..." -ForegroundColor Yellow
        New-Item -ItemType Directory -Path $ExtractedDir -Force | Out-Null
        foreach ($f in $RequiredFiles) {
            Copy-Item -LiteralPath (Join-Path $GameDir $f) -Destination (Join-Path $ExtractedDir $f) -Force
        }
        Write-Host "      Vanilla yedegi hazir: $ExtractedDir" -ForegroundColor Green
    } else {
        Fail `
            "$GameDir klasorunde ne bir NASCAR 09 .iso dosyasi ne de orijinal cikarilmis oyun dosyalari (default.xex + *.ast) bulundu." `
            "No NASCAR 09 .iso or untouched extracted vanilla files found in $GameDir."
    }
}

# ===========================================================================
# [5/6] Build Piston Cup 2006 4th series (multi-core fast build)
# ===========================================================================
$cpuCount = [Environment]::ProcessorCount
$effJobs = if ($Jobs -gt 0) { $Jobs } else { [math]::Max(1, [math]::Min($cpuCount, 8)) }
Write-Host "[5/6] Piston Cup 2006 derleniyor ($Preset, $effJobs cekirdek — yaklasik 1-2 dakika) ..." -ForegroundColor Cyan
$buildArgs = @(
    (Join-Path $RepoRoot 'tools\convert\build_pistoncup_series.py'),
    '--extracted-dir', $ExtractedDir,
    '--zip', $PcrsZip,
    '--out-dir', $ModdedDir,
    '--work-dir', $WorkDir,
    '--preset', $Preset,
    '--jobs', "$effJobs",
    '--no-previews'
)
if ($NoSuperspeedwayWorkaround) {
    $buildArgs += '--no-superspeedway-workaround'
}
& $script:PythonExe @buildArgs
if ($LASTEXITCODE -ne 0) {
    Fail `
        'Mod derleme sirasinda hata olustu. Detaylar install_log.txt dosyasinda.' `
        'Mod build failed. See install_log.txt for details.'
}

# Clean up temporary build workspace to save disk space unless -KeepWorkDir
if (-not $KeepWorkDir -and (Test-Path -LiteralPath $WorkDir -PathType Container)) {
    try {
        Remove-Item -LiteralPath $WorkDir -Recurse -Force -ErrorAction SilentlyContinue
    } catch { }
}

# ===========================================================================
# [6/6] Activate Modded mode & install self-contained toggle shortcuts
# ===========================================================================
Write-Host '[6/6] Mod etkinlestiriliyor ve tek tikla gecis kisayollari olusturuluyor ...' -ForegroundColor Cyan

# Copy switcher right into GameRoot so toggle .bat files keep working even if
# the user later moves/deletes this GitHub folder!
$srcSwitcher = Join-Path $RepoRoot 'tools\switch_game_mode.ps1'
$dstSwitcher = Join-Path $GameRoot 'PistonCup_Switcher.ps1'
Copy-Item -LiteralPath $srcSwitcher -Destination $dstSwitcher -Force

# Restore Vanilla first if already in Modded mode (ignore if already Vanilla), then activate Modded
$prevErr = $ErrorActionPreference
$ErrorActionPreference = 'Continue'
& powershell -NoProfile -ExecutionPolicy Bypass -File $dstSwitcher -Mode Vanilla -Root $GameRoot 2>$null | Out-Null
$ErrorActionPreference = $prevErr

& powershell -NoProfile -ExecutionPolicy Bypass -File $dstSwitcher -Mode Modded -Root $GameRoot
if ($LASTEXITCODE -ne 0) {
    Fail `
        'Mod etkinlestirme basarisiz oldu. Orijinal dosyalariniz guvende; detaylar install_log.txt icinde.' `
        'Failed to activate Modded mode. Your original files are untouched.'
}

# Self-contained UTF-8 .bat shortcuts (no hardcoded C:\ or D:\, Turkish-path safe!)
$enableBat = Join-Path $GameRoot 'Switch_To_PistonCup_Mod.bat'
$vanillaBat = Join-Path $GameRoot 'Switch_To_Vanilla_ISO.bat'

$batHeader = "@echo off`r`nchcp 65001 >nul`r`nsetlocal`r`nset `"ROOT=%~dp0`"`r`nif `"%ROOT:~-1%`"==`"\`" set `"ROOT=%ROOT:~0,-1%`"`r`n"
$modBatText = $batHeader + "powershell -NoProfile -ExecutionPolicy Bypass -File `"%ROOT%\PistonCup_Switcher.ps1`" -Mode Modded -Root `"%ROOT%`"`r`necho.`r`npause`r`n"
$vanBatText = $batHeader + "powershell -NoProfile -ExecutionPolicy Bypass -File `"%ROOT%\PistonCup_Switcher.ps1`" -Mode Vanilla -Root `"%ROOT%`"`r`necho.`r`npause`r`n"

Write-Utf8NoBom -Path $enableBat -Text $modBatText
Write-Utf8NoBom -Path $vanillaBat -Text $vanBatText

$TotalTimer.Stop()
$elapsed = [math]::Round($TotalTimer.Elapsed.TotalSeconds, 1)

Write-Host ''
Write-Host '================================================================' -ForegroundColor Green
Write-Host "  KURULUM TAMAMLANDI! ($elapsed saniye)" -ForegroundColor Green
Write-Host '  nascar09.exe''yi ac -> RACE NOW -> seri afislerinde saga git' -ForegroundColor Green
Write-Host '  -> Piston Cup 2006!' -ForegroundColor Green
Write-Host '' -ForegroundColor Green
Write-Host '  Tek tikla gecis kisayollari oyun klasorunde olusturuldu:' -ForegroundColor Green
Write-Host "    Normal oyun (Vanilla) : $vanillaBat" -ForegroundColor White
Write-Host "    Piston Cup Mod        : $enableBat" -ForegroundColor White
Write-Host '' -ForegroundColor Green
Write-Host '  Not: Modsuz online odalara girmeden once Switch_To_Vanilla_ISO.bat' -ForegroundColor Yellow
Write-Host '       ile normal oyuna donun. NOBK Online ayarlariniz degismedi.' -ForegroundColor Yellow
Write-Host '================================================================' -ForegroundColor Green

Stop-LogSafe
exit 0
