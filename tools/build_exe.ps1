<#
.SYNOPSIS
    Build the standalone Windows GUI executable (dist\PistonCup2006_Installer.exe)
    using PyInstaller --onefile --windowed.

    Requires: Python 3.10+, Pillow>=10.0.0, PyInstaller (pip install pyinstaller).
    Does NOT bundle any copyrighted game files or PCRS2006.zip.
#>
$ErrorActionPreference = 'Stop'
$RepoRoot = Split-Path -Parent $PSScriptRoot
Push-Location $RepoRoot
try {
    Write-Host '[1/2] Checking Pillow (DDS) and PyInstaller ...' -ForegroundColor Cyan
    & python -c "import io, PIL, PyInstaller; from PIL import Image; b=io.BytesIO(); Image.new('RGBA',(4,4)).save(b,format='DDS',pixel_format='DXT5'); print('Pillow', PIL.__version__, 'PyInstaller', PyInstaller.__version__)"
    if ($LASTEXITCODE -ne 0) {
        throw 'Missing Pillow>=10.0.0 (DDS) or PyInstaller. Run: pip install --upgrade pillow pyinstaller'
    }

    Write-Host '[2/2] Building dist\PistonCup2006_Installer.exe ...' -ForegroundColor Cyan
    & python -m PyInstaller `
        --noconfirm `
        --clean `
        --onefile `
        --windowed `
        --name PistonCup2006_Installer `
        --distpath dist `
        --workpath work\pyinstaller_build `
        --specpath work\pyinstaller_build `
        --paths . `
        --add-data "$RepoRoot\tools\switch_game_mode.ps1;tools" `
        --hidden-import tools.convert.build_pistoncup_series `
        --hidden-import tools.convert.build_add_driver `
        --hidden-import tools.convert.build_poc_mcqueen `
        --hidden-import tools.convert.car_to_n09 `
        --hidden-import tools.convert.garage_banner `
        --hidden-import tools.convert.iso_extract `
        --hidden-import tools.convert.threedo_to_rsf `
        --hidden-import tools.convert.xpr_mip `
        --hidden-import tools.nascar09.bgfa `
        --hidden-import tools.nascar09.rsf `
        --hidden-import tools.nascar09.xpr `
        --hidden-import tools.nr2003.car_reader `
        --hidden-import tools.nr2003.dat_reader `
        --hidden-import tools.nr2003.dcl `
        --hidden-import tools.nr2003.mip_reader `
        --hidden-import tools.nr2003.threedo_reader `
        --hidden-import PIL.DdsImagePlugin `
        tools\gui_installer.py

    if ($LASTEXITCODE -ne 0) {
        throw "PyInstaller failed with exit code $LASTEXITCODE"
    }

    $exe = Join-Path $RepoRoot 'dist\PistonCup2006_Installer.exe'
    $item = Get-Item -LiteralPath $exe
    $sha = (Get-FileHash -LiteralPath $exe -Algorithm SHA256).Hash
    Write-Host ''
    Write-Host ("[OK] Built {0} ({1:N2} MB)" -f $exe, ($item.Length / 1MB)) -ForegroundColor Green
    Write-Host ("     SHA-256: {0}" -f $sha) -ForegroundColor Green
} finally {
    Pop-Location
}
