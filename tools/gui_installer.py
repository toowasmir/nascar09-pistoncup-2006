#!/usr/bin/env python3
"""Standalone Windows GUI Installer & Vanilla/Mod Switcher for
NASCAR 09 (NOBK.Online) — Piston Cup 2006 Mod.

Zero external dependencies beyond Python stdlib + Pillow (bundled inside
the PyInstaller --onefile executable). Works from any drive/folder with
Turkish characters and spaces, supports BOTH any *.iso filename AND
already-extracted Game\\default.xex layouts, and NEVER modifies NOBK Online
files, settings, or saves.
"""
from __future__ import annotations

import contextlib
import hashlib
import io
import json
import multiprocessing
import os
import queue
import re
import shutil
import string
import subprocess
import sys
import threading
import time
import traceback
import webbrowser
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

# Ensure repo root (or PyInstaller _MEIPASS) is on sys.path before tool imports
if getattr(sys, "frozen", False):
    _BUNDLE_ROOT = Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
else:
    _BUNDLE_ROOT = Path(__file__).resolve().parent.parent
if str(_BUNDLE_ROOT) not in sys.path:
    sys.path.insert(0, str(_BUNDLE_ROOT))

from tools.convert import build_pistoncup_series, iso_extract  # noqa: E402

MEDIAFIRE_URL = (
    "https://www.mediafire.com/file/psa298r0128n30q/"
    "Piston+Cup+2006+++no+patcher+by+racerspeed22.zip/file"
)
GITHUB_URL = "https://github.com/toowasmir/nascar09-pistoncup-2006"
MANIFEST_NAME = ".pistoncup_mod_manifest.json"
EXPECTED_XEX_SHA256 = iso_extract.XEX_SHA256
REQUIRED_FILES = tuple(iso_extract.REQUIRED_FILES)
APP_VERSION = "1.0.0"


# ---------------------------------------------------------------------------
# Pure-Python helpers (drive scan, TOML, validation, safe mode switcher)
# ---------------------------------------------------------------------------
def _fixed_drives() -> List[str]:
    drives: List[str] = []
    if os.name == "nt":
        try:
            import ctypes
            bitmask = ctypes.windll.kernel32.GetLogicalDrives()
            for i, letter in enumerate(string.ascii_uppercase):
                if bitmask & (1 << i):
                    root = f"{letter}:\\"
                    # DRIVE_FIXED = 3
                    if ctypes.windll.kernel32.GetDriveTypeW(root) == 3:
                        drives.append(root)
        except Exception:
            pass
    if not drives:
        for letter in ("C", "D", "E", "F"):
            p = f"{letter}:\\"
            if os.path.isdir(p):
                drives.append(p)
    return drives


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while True:
            chunk = fh.read(4 * 1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest().upper()


def is_game_running() -> bool:
    if os.name != "nt":
        return False
    try:
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        res = subprocess.run(
            ["tasklist", "/FI", "IMAGENAME eq nascar09.exe", "/NH"],
            capture_output=True,
            text=True,
            timeout=5,
            creationflags=creationflags,
        )
        return "nascar09.exe" in (res.stdout or "").lower()
    except Exception:
        return False


def resolve_game_dir(root: Path) -> Path:
    toml_path = root / "nascar09.toml"
    keys = {"game_dir", "nascar_game_path", "nascar_game_dir", "game_path", "nascar_game_files"}
    if toml_path.is_file():
        try:
            for line in toml_path.read_text(encoding="utf-8", errors="replace").splitlines():
                m = re.match(r'^\s*([A-Za-z0-9_\-]+)\s*=\s*"([^"]*)"', line)
                if not m:
                    m = re.match(r"^\s*([A-Za-z0-9_\-]+)\s*=\s*'([^']*)'", line)
                if not m:
                    m = re.match(r"^\s*([A-Za-z0-9_\-]+)\s*=\s*([^\s#]+)", line)
                if m and m.group(1).lower() in keys:
                    val = m.group(2).strip()
                    if val:
                        p = Path(val)
                        return p if p.is_absolute() else (root / p)
        except Exception:
            pass
    return root / "Game"


def normalize_game_root(path_str: str) -> Optional[Path]:
    s = path_str.strip().strip('"').strip()
    if not s:
        return None
    p = Path(s)
    if (p / "nascar09.exe").is_file():
        return p
    if (p.parent / "nascar09.exe").is_file():
        return p.parent
    return p


def auto_find_game_root() -> str:
    candidates: List[Path] = []
    # 1. Next to executable / bundle
    exe_dir = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else _BUNDLE_ROOT
    for p in (exe_dir, exe_dir.parent, exe_dir.parent.parent):
        candidates.append(p)

    # 2. All fixed local drives
    for drv in _fixed_drives():
        for sub in ("", "Games", "Oyunlar", r"Games\NOBK"):
            base = Path(drv) / sub if sub else Path(drv)
            if not base.is_dir():
                continue
            try:
                for entry in base.iterdir():
                    if entry.is_dir() and "nascar" in entry.name.lower():
                        candidates.append(entry)
            except OSError:
                continue

    # 3. Desktop & Downloads
    home = Path.home()
    for base in (home / "Desktop", home / "Masaüstü", home / "Downloads", home / "İndirilenler"):
        if not base.is_dir():
            continue
        try:
            for entry in base.iterdir():
                if entry.is_dir() and "nascar" in entry.name.lower():
                    candidates.append(entry)
        except OSError:
            continue

    seen = set()
    for c in candidates:
        try:
            key = str(c.resolve()).lower()
        except Exception:
            key = str(c).lower()
        if key in seen:
            continue
        seen.add(key)
        if (c / "nascar09.exe").is_file():
            return str(c)
    return ""


def validate_pcrs_zip(zip_path: Path) -> Tuple[bool, str]:
    if not zip_path.is_file():
        return False, "Zip dosyası bulunamadı."
    if zip_path.stat().st_size < 10 * 1024 * 1024:
        return False, "Zip dosyası çok küçük / eksik inmiş görünüyor (~120 MB olmalı)."
    try:
        with zipfile.ZipFile(zip_path, "r") as zf:
            names = [n.lower() for n in zf.namelist()]
            has_direct = (
                any(n == "cars.lst" or n.endswith("/cars.lst") for n in names)
                and any(n.endswith("make_a.3do") for n in names)
            )
            has_nested = any(n.endswith("pcrs2006.zip") for n in names)
            if has_direct or has_nested:
                return True, "OK"
            return False, "Zip içinde Piston Cup 2006 (PCRS2006) dosyaları bulunamadı."
    except zipfile.BadZipFile:
        return False, "Zip dosyası bozuk (MediaFire'dan tekrar indirin)."
    except Exception as exc:
        return False, f"Zip okunamadı: {exc}"


def auto_find_pcrs_zip(extra_dir: str = "") -> str:
    exe_dir = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else _BUNDLE_ROOT
    home = Path.home()
    search_dirs = [
        exe_dir,
        Path(extra_dir) if extra_dir else None,
        home / "Downloads",
        home / "Downloads" / "Compressed",
        home / "Desktop",
        home / "Masaüstü",
    ]
    hits: List[Path] = []
    for d in search_dirs:
        if not d or not d.is_dir():
            continue
        try:
            for item in d.iterdir():
                low = item.name.lower()
                if item.is_file() and low.endswith(".zip"):
                    if ("piston" in low and "2006" in low) or "pcrs2006" in low:
                        hits.append(item)
                elif item.is_dir() and "piston" in low:
                    for sub in item.iterdir():
                        if sub.is_file() and sub.name.lower().endswith(".zip") and "pcrs2006" in sub.name.lower():
                            hits.append(sub)
        except OSError:
            continue

    hits = sorted(
        (h for h in hits if h.is_file() and h.stat().st_size >= 20 * 1024 * 1024),
        key=lambda p: p.stat().st_size,
        reverse=True,
    )
    for h in hits:
        ok, _ = validate_pcrs_zip(h)
        if ok:
            return str(h)
    return ""


def _has_all_required(folder: Path) -> bool:
    return folder.is_dir() and all((folder / f).is_file() and (folder / f).stat().st_size > 0 for f in REQUIRED_FILES)


def _valid_xex(folder: Path) -> bool:
    xex = folder / "default.xex"
    return xex.is_file() and _sha256_file(xex) == EXPECTED_XEX_SHA256


def _read_manifest(game_dir: Path) -> Optional[dict]:
    mp = game_dir / MANIFEST_NAME
    if not mp.is_file():
        return None
    # Use utf-8-sig to handle manifests written by PowerShell 5.1 Set-Content -Encoding UTF8 (UTF-8 BOM).
    return json.loads(mp.read_text(encoding="utf-8-sig"))


def _detect_iso_state(root: Path, game_dir: Path) -> dict:
    park_dir = root / "Game_Vanilla_ISO"
    game_isos = sorted(game_dir.glob("*.iso"), key=lambda p: p.stat().st_size, reverse=True) if game_dir.is_dir() else []
    park_isos = sorted(park_dir.glob("*.iso"), key=lambda p: p.stat().st_size, reverse=True) if park_dir.is_dir() else []
    manifest = _read_manifest(game_dir)
    resolved_name = ""
    if manifest and manifest.get("iso_name"):
        resolved_name = str(manifest["iso_name"])
    elif len(game_isos) >= 1:
        resolved_name = game_isos[0].name
    elif len(park_isos) >= 1:
        resolved_name = park_isos[0].name

    in_game = (game_dir / resolved_name) if resolved_name and (game_dir / resolved_name).is_file() else None
    in_park = (park_dir / resolved_name) if resolved_name and (park_dir / resolved_name).is_file() else None
    other_in_game = [p.name for p in game_isos if p.name != resolved_name]
    return {
        "resolved_name": resolved_name,
        "in_game": in_game,
        "in_park": in_park,
        "other_in_game": other_in_game,
    }


def detect_mode_status(root: Path) -> Tuple[str, str]:
    """Return (short_code, turkish_label)."""
    if not (root / "nascar09.exe").is_file():
        return "invalid", "Geçerli NASCAR 09 klasörü değil (nascar09.exe yok)"
    game_dir = resolve_game_dir(root)
    if not game_dir.is_dir():
        return "no_game", "Game klasörü bulunamadı"
    manifest = _read_manifest(game_dir)
    iso = _detect_iso_state(root, game_dir)
    ext_dir = root / "Game_Extracted_Vanilla"
    mod_dir = root / "Game_Modded"
    has_game_files = _has_all_required(game_dir)
    has_mod_build = _has_all_required(mod_dir)

    if manifest and has_game_files:
        if iso["in_park"] and not iso["in_game"]:
            return "modded", "Piston Cup 2006 Modu AKTİF (ISO güvenle yedekte)"
        if _has_all_required(ext_dir):
            return "modded", "Piston Cup 2006 Modu AKTİF (Vanilla dosyalar yedekte)"
    if not manifest and iso["in_game"] and not any((game_dir / f).is_file() for f in REQUIRED_FILES):
        if has_mod_build:
            return "vanilla_ready", f"Normal Oyun / Vanilla ({iso['in_game'].name}) — Mod kurulu, tek tıkla açılabilir"
        return "vanilla", f"Normal Oyun / Vanilla ({iso['in_game'].name})"
    if not manifest and has_game_files and not iso["in_game"]:
        if has_mod_build:
            return "vanilla_ready", "Normal Oyun / Vanilla (Çıkarılmış dosyalar) — Mod kurulu, tek tıkla açılabilir"
        return "vanilla", "Normal Oyun / Vanilla (Çıkarılmış dosyalar)"
    if has_mod_build:
        return "mixed", "Karışık durum — 'Normal Oyuna Dön' veya 'Modu Kur' kullanın"
    return "no_iso", "Game klasöründe NASCAR 09 .iso veya çıkarılmış oyun dosyaları bulunamadı"


def _remove_manifest_files(game_dir: Path, manifest: dict) -> None:
    for entry in manifest.get("files", []):
        name = str(entry.get("name", ""))
        if not name or "/" in name or "\\" in name or ".." in name or name.lower().endswith(".iso"):
            raise RuntimeError(f"Güvenlik: beklenmeyen manifest girdisi reddedildi: {name}")
        if name.lower() not in REQUIRED_FILES:
            raise RuntimeError(f"Güvenlik: mod dışı dosya silinmez: {name}")
        p = game_dir / name
        if p.is_file():
            p.unlink()


def _link_or_copy_set(src_dir: Path, dst_dir: Path) -> List[dict]:
    placed: List[dict] = []
    for name in REQUIRED_FILES:
        src = src_dir / name
        dst = dst_dir / name
        method = "hardlink"
        try:
            os.link(src, dst)
        except OSError:
            method = "copy"
            shutil.copy2(src, dst)
        if not dst.is_file() or dst.stat().st_size != src.stat().st_size:
            raise RuntimeError(f"{name} kopyalama/bağlama boyut doğrulaması başarısız")
        placed.append({
            "name": name,
            "source": str(src),
            "method": method,
            "size": dst.stat().st_size,
        })
    return placed


def _deploy_switcher_helpers(root: Path) -> None:
    src_ps1 = _BUNDLE_ROOT / "tools" / "switch_game_mode.ps1"
    dst_ps1 = root / "PistonCup_Switcher.ps1"
    if src_ps1.is_file():
        shutil.copy2(src_ps1, dst_ps1)

    bat_header = (
        "@echo off\r\n"
        "chcp 65001 >nul\r\n"
        "setlocal\r\n"
        "set \"ROOT=%~dp0\"\r\n"
        "if \"%ROOT:~-1%\"==\"\\\" set \"ROOT=%ROOT:~0,-1%\"\r\n"
    )
    (root / "Switch_To_PistonCup_Mod.bat").write_text(
        bat_header
        + "powershell -NoProfile -ExecutionPolicy Bypass -File \"%ROOT%\\PistonCup_Switcher.ps1\" -Mode Modded -Root \"%ROOT%\"\r\n"
        + "echo.\r\npause\r\n",
        encoding="utf-8",
    )
    (root / "Switch_To_Vanilla_ISO.bat").write_text(
        bat_header
        + "powershell -NoProfile -ExecutionPolicy Bypass -File \"%ROOT%\\PistonCup_Switcher.ps1\" -Mode Vanilla -Root \"%ROOT%\"\r\n"
        + "echo.\r\npause\r\n",
        encoding="utf-8",
    )


def switch_mode(root: Path, mode: str, *, allow_running_game: bool = False) -> str:
    """Safely switch between 'Modded' and 'Vanilla' in pure Python (NOBK-safe)."""
    if not allow_running_game and is_game_running():
        raise RuntimeError("NASCAR 09 (nascar09.exe) şu an açık! Önce oyunu kapatın.")
    game_dir = resolve_game_dir(root)
    if not game_dir.is_dir():
        raise RuntimeError(f"Game klasörü bulunamadı: {game_dir}")
    mod_dir = root / "Game_Modded"
    park_dir = root / "Game_Vanilla_ISO"
    ext_dir = root / "Game_Extracted_Vanilla"
    manifest = _read_manifest(game_dir)
    iso = _detect_iso_state(root, game_dir)

    if manifest and manifest.get("vanilla_mode"):
        v_mode = str(manifest["vanilla_mode"])
    elif iso["in_game"] or iso["in_park"]:
        v_mode = "iso"
    elif _has_all_required(ext_dir) or (not manifest and _has_all_required(game_dir)):
        v_mode = "extracted"
    else:
        v_mode = "none"

    if mode == "Modded":
        if not _has_all_required(mod_dir) or not _valid_xex(mod_dir):
            raise RuntimeError("Mod dosyaları henüz derlenmemiş (Game_Modded hazır değil). Önce 'Modu Kur' butonuna basın.")
        if iso["other_in_game"]:
            raise RuntimeError(f"Game klasöründe birden fazla .iso var: {', '.join(iso['other_in_game'])}")

        moved_iso = False
        iso_game: Optional[Path] = None
        iso_park: Optional[Path] = None

        if v_mode == "iso":
            park_dir.mkdir(parents=True, exist_ok=True)
            iso_game = game_dir / iso["resolved_name"]
            iso_park = park_dir / iso["resolved_name"]
            if iso["in_game"] and iso["in_park"]:
                raise RuntimeError("ISO hem Game hem Game_Vanilla_ISO klasöründe var; güvenlik için işlem durduruldu.")
            if iso["in_game"]:
                before_sz = iso_game.stat().st_size
                shutil.move(str(iso_game), str(iso_park))
                if not iso_park.is_file() or iso_park.stat().st_size != before_sz:
                    raise RuntimeError("ISO taşıma doğrulaması başarısız.")
                moved_iso = True
            if manifest:
                _remove_manifest_files(game_dir, manifest)
                (game_dir / MANIFEST_NAME).unlink(missing_ok=True)
            for f in REQUIRED_FILES:
                if (game_dir / f).exists():
                    if moved_iso and iso_park and iso_game:
                        shutil.move(str(iso_park), str(iso_game))
                    raise RuntimeError(f"Beklenmeyen dosya bulundu, üzerine yazılmıyor: {game_dir / f}")
        elif v_mode == "extracted":
            if not _has_all_required(ext_dir):
                if manifest or not _has_all_required(game_dir) or not _valid_xex(game_dir):
                    raise RuntimeError("Orijinal (PAL) çıkarılmış oyun dosyaları doğrulanamadı.")
                ext_dir.mkdir(parents=True, exist_ok=True)
                for f in REQUIRED_FILES:
                    shutil.move(str(game_dir / f), str(ext_dir / f))
            else:
                if not _valid_xex(ext_dir):
                    raise RuntimeError("Game_Extracted_Vanilla\\default.xex Avrupa (PAL) sürümüyle eşleşmiyor.")
                if manifest:
                    _remove_manifest_files(game_dir, manifest)
                    (game_dir / MANIFEST_NAME).unlink(missing_ok=True)
                else:
                    for f in REQUIRED_FILES:
                        (game_dir / f).unlink(missing_ok=True)
        else:
            raise RuntimeError("Game klasöründe ne .iso ne de orijinal çıkarılmış oyun dosyaları bulundu.")

        placed: List[dict] = []
        try:
            placed = _link_or_copy_set(mod_dir, game_dir)
        except Exception:
            for item in placed:
                (game_dir / item["name"]).unlink(missing_ok=True)
            if moved_iso and iso_park and iso_game:
                shutil.move(str(iso_park), str(iso_game))
            elif v_mode == "extracted" and _has_all_required(ext_dir):
                _link_or_copy_set(ext_dir, game_dir)
            raise

        manifest_obj = {
            "version": 2,
            "created": datetime.now(timezone.utc).isoformat(),
            "vanilla_mode": v_mode,
            "iso_name": iso["resolved_name"] if v_mode == "iso" else "",
            "iso_parked_at": str(iso_park) if (v_mode == "iso" and iso_park) else "",
            "vanilla_extracted_dir": str(ext_dir) if v_mode == "extracted" else "",
            "game_dir": str(game_dir),
            "modded_dir": str(mod_dir),
            "files": placed,
        }
        (game_dir / MANIFEST_NAME).write_text(json.dumps(manifest_obj, indent=2), encoding="utf-8")
        _deploy_switcher_helpers(root)
        return "Piston Cup 2006 modu etkinleştirildi! Oyunu açıp RACE NOW -> Piston Cup seçebilirsiniz."

    if mode == "Vanilla":
        if v_mode == "iso":
            iso_game = game_dir / iso["resolved_name"]
            iso_park = park_dir / iso["resolved_name"]
            if iso["in_game"] and iso["in_park"]:
                raise RuntimeError("ISO hem Game hem Game_Vanilla_ISO klasöründe var; güvenlik için işlem durduruldu.")
            if not iso["in_game"] and not iso["in_park"]:
                raise RuntimeError("Yedeklenmiş orijinal ISO bulunamadı; güvenlik için mod dosyaları silinmedi.")
            if not manifest and not iso["in_park"] and iso["in_game"] and not any((game_dir / f).is_file() for f in REQUIRED_FILES):
                return f"Zaten normal oyun (Vanilla) modundasınız ({iso['in_game'].name})."
            if iso["in_park"]:
                before_sz = iso_park.stat().st_size
                shutil.move(str(iso_park), str(iso_game))
                if not iso_game.is_file() or iso_game.stat().st_size != before_sz:
                    raise RuntimeError("ISO geri taşınırken boyut doğrulaması başarısız.")
            if manifest:
                _remove_manifest_files(game_dir, manifest)
                (game_dir / MANIFEST_NAME).unlink(missing_ok=True)
            else:
                left = [f for f in REQUIRED_FILES if (game_dir / f).is_file()]
                if left:
                    raise RuntimeError(f"Manifest olmadan dosya silinmez: {', '.join(left)}")
            return f"Normal oyuna (Vanilla) dönüldü! Orijinal ISO geri kondu ({iso_game.name})."

        if v_mode == "extracted":
            if not manifest and _has_all_required(game_dir):
                return "Zaten normal oyun (Vanilla) modundasınız."
            if not _has_all_required(ext_dir) or not _valid_xex(ext_dir):
                raise RuntimeError("Orijinal Vanilla yedeği (Game_Extracted_Vanilla) eksik veya bozuk.")
            if manifest:
                _remove_manifest_files(game_dir, manifest)
                (game_dir / MANIFEST_NAME).unlink(missing_ok=True)
            _link_or_copy_set(ext_dir, game_dir)
            return "Normal oyuna (Vanilla) dönüldü! Orijinal dosyalar geri yüklendi."

        raise RuntimeError("Orijinal NASCAR 09 ISO veya çıkarılmış dosya yedeği bulunamadı.")

    raise ValueError(f"Unknown mode: {mode}")


# ---------------------------------------------------------------------------
# Full installation pipeline (callable from GUI worker thread OR CLI test)
# ---------------------------------------------------------------------------
def run_full_install(
    game_root: Path,
    pcrs_zip: Path,
    preset: str = "full",
    jobs: int = 0,
    allow_running_game: bool = False,
) -> float:
    t0 = time.time()
    if not allow_running_game and is_game_running():
        raise RuntimeError("NASCAR 09 (nascar09.exe) şu an açık! Önce oyunu kapatın.")
    if not (game_root / "nascar09.exe").is_file():
        raise RuntimeError(f"Seçilen klasörde nascar09.exe bulunamadı: {game_root}")

    ok_zip, zip_msg = validate_pcrs_zip(pcrs_zip)
    if not ok_zip:
        raise RuntimeError(f"Piston Cup zip geçersiz: {zip_msg}")

    game_dir = resolve_game_dir(game_root)
    extracted_dir = game_root / "Game_Extracted_Vanilla"
    park_dir = game_root / "Game_Vanilla_ISO"
    modded_dir = game_root / "Game_Modded"
    work_dir = game_root / "_pistoncup_build_tmp"

    # Free space check on game drive
    usage = shutil.disk_usage(str(game_root))
    free_gb = usage.free / (1024 ** 3)
    need_gb = 4.0 if _has_all_required(extracted_dir) else 7.0
    print(f"[Hazırlık] Disk boş alanı: {free_gb:.2f} GB (gereken: ~{need_gb:.0f} GB)", flush=True)
    if free_gb < need_gb:
        raise RuntimeError(
            f"Oyun diskinde yeterli boş alan yok ({free_gb:.2f} GB boş, yaklaşık {need_gb:.0f} GB gerekli)."
        )

    # Step 1: Prepare untouched vanilla extracted files
    if _has_all_required(extracted_dir):
        if not _valid_xex(extracted_dir):
            raise RuntimeError("Game_Extracted_Vanilla\\default.xex Avrupa (PAL) sürümüyle eşleşmiyor.")
        print(f"[Adım 1/3] Orijinal Vanilla dosyalar zaten hazır: {extracted_dir}", flush=True)
    else:
        iso_candidates = []
        if game_dir.is_dir():
            iso_candidates += sorted(game_dir.glob("*.iso"), key=lambda p: p.stat().st_size, reverse=True)
        if not iso_candidates and park_dir.is_dir():
            iso_candidates += sorted(park_dir.glob("*.iso"), key=lambda p: p.stat().st_size, reverse=True)

        if iso_candidates:
            iso_file = iso_candidates[0]
            print(f"[Adım 1/3] Orijinal ISO salt-okunur çıkarılıyor: {iso_file.name} ...", flush=True)
            iso_extract.extract_iso(str(iso_file), str(extracted_dir))
        elif _has_all_required(game_dir) and not (game_dir / MANIFEST_NAME).is_file():
            if not _valid_xex(game_dir):
                raise RuntimeError("Game\\default.xex Avrupa (PAL) sürümüyle eşleşmiyor. NOBK Online Avrupa (PAL) gerektirir.")
            print(f"[Adım 1/3] Çıkarılmış Vanilla dosyalar yedekleniyor -> {extracted_dir} ...", flush=True)
            extracted_dir.mkdir(parents=True, exist_ok=True)
            for f in REQUIRED_FILES:
                shutil.copy2(game_dir / f, extracted_dir / f)
            print("    Vanilla yedeği hazır.", flush=True)
        else:
            raise RuntimeError(
                f"{game_dir} klasöründe ne bir NASCAR 09 .iso dosyası ne de çıkarılmış orijinal oyun dosyaları bulundu."
            )

    # Step 2: Build 4th series with multi-core workers
    eff_jobs = jobs if jobs > 0 else max(1, min(os.cpu_count() or 1, 8))
    print(f"[Adım 2/3] Piston Cup 2006 derleniyor ({preset}, {eff_jobs} çekirdek) ...", flush=True)
    build_pistoncup_series.build_pistoncup_series(
        extracted_dir=str(extracted_dir),
        zip_path=str(pcrs_zip),
        out_dir=str(modded_dir),
        work_dir=str(work_dir),
        preset=preset,
        superspeedway_workaround=True,
        jobs=eff_jobs,
        write_previews=False,
    )

    # Clean temporary build directory on success
    shutil.rmtree(work_dir, ignore_errors=True)

    # Step 3: Activate Modded mode & write standalone .bat + .ps1 toggle helpers
    print("[Adım 3/3] Mod etkinleştiriliyor ve tek tıkla geçiş kısayolları oluşturuluyor ...", flush=True)
    if (game_dir / MANIFEST_NAME).is_file():
        switch_mode(game_root, "Vanilla", allow_running_game=allow_running_game)
    msg = switch_mode(game_root, "Modded", allow_running_game=allow_running_game)
    print(f"    {msg}", flush=True)
    return time.time() - t0


# ---------------------------------------------------------------------------
# Tkinter Modern Dark GUI
# ---------------------------------------------------------------------------
class _QueueWriter(io.TextIOBase):
    def __init__(self, q: "queue.Queue[Tuple[str, str]]", log_fh):
        self._q = q
        self._log_fh = log_fh
        self._buf = ""

    def write(self, s: str) -> int:
        if not s:
            return 0
        if self._log_fh:
            try:
                self._log_fh.write(s)
                self._log_fh.flush()
            except Exception:
                pass
        self._buf += s
        while "\n" in self._buf:
            line, self._buf = self._buf.split("\n", 1)
            self._q.put(("log", line))
        return len(s)

    def flush(self) -> None:
        if self._buf:
            self._q.put(("log", self._buf))
            self._buf = ""


def _estimate_progress(line: str, cur: float) -> float:
    if "[Adım 1/3]" in line:
        return max(cur, 4.0)
    if "[1/10]" in line:
        return max(cur, 12.0)
    if "[2/10]" in line:
        return max(cur, 16.0)
    if "[3/10]" in line:
        return max(cur, 20.0)
    if "[4/10]" in line:
        return max(cur, 25.0)
    if "[5/10]" in line:
        return max(cur, 30.0)
    m = re.search(r"\[\s*(\d+)\s*/\s*(\d+)\s*\]", line)
    if m:
        idx, total = int(m.group(1)), int(m.group(2))
        if total >= 3 and idx <= total and "10" not in (m.group(2),):
            return max(cur, 30.0 + 48.0 * (idx / max(total, 1)))
    if "[6/10]" in line:
        return max(cur, 80.0)
    if "[7/10]" in line:
        return max(cur, 84.0)
    if "[8/10]" in line:
        return max(cur, 88.0)
    if "[9/10]" in line:
        return max(cur, 92.0)
    if "[10/10]" in line:
        return max(cur, 96.0)
    if "[Adım 3/3]" in line:
        return max(cur, 98.0)
    return cur


def launch_gui() -> int:
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk

    root = tk.Tk()
    root.title(f"NASCAR 09 — Piston Cup 2006 Kurulumu (v{APP_VERSION})")
    root.geometry("760x600")
    root.minsize(700, 540)
    root.configure(bg="#111827")

    style = ttk.Style()
    try:
        style.theme_use("clam")
    except Exception:
        pass
    style.configure("TProgressbar", troughcolor="#1f2937", background="#dc2626", thickness=14)

    BG = "#111827"
    CARD = "#1f2937"
    FG = "#f9fafb"
    MUTED = "#9ca3af"
    ACCENT = "#dc2626"
    GREEN = "#16a34a"
    BLUE = "#2563eb"
    AMBER = "#d97706"

    # Header
    hdr = tk.Frame(root, bg="#0b1220", padx=18, pady=14)
    hdr.pack(fill="x")
    tk.Label(
        hdr, text="NASCAR 09 (NOBK.Online) — Piston Cup 2006 Mod Kurulumu",
        bg="#0b1220", fg="#fbbf24", font=("Segoe UI", 14, "bold"),
    ).pack(anchor="w")
    tk.Label(
        hdr,
        text="4. Seri · 43 Araç · 9 Pixar Gövdesi · 3D Garaj Afişi · Lightyear Lastikler · 37 Pist · Python Gerekmez",
        bg="#0b1220", fg=MUTED, font=("Segoe UI", 9),
    ).pack(anchor="w", pady=(2, 0))

    body = tk.Frame(root, bg=BG, padx=18, pady=12)
    body.pack(fill="both", expand=True)

    game_var = tk.StringVar(value=auto_find_game_root())
    zip_var = tk.StringVar(value=auto_find_pcrs_zip(game_var.get()))
    status_var = tk.StringVar(value="Durum kontrol ediliyor...")

    # Status strip
    status_frame = tk.Frame(body, bg=CARD, padx=12, pady=8, highlightthickness=1, highlightbackground="#374151")
    status_frame.pack(fill="x", pady=(0, 10))
    tk.Label(status_frame, text="Oyun Durumu:", bg=CARD, fg=MUTED, font=("Segoe UI", 9, "bold")).pack(side="left")
    status_lbl = tk.Label(status_frame, textvariable=status_var, bg=CARD, fg="#34d399", font=("Segoe UI", 9, "bold"))
    status_lbl.pack(side="left", padx=(8, 0))

    def refresh_status(*_):
        p = normalize_game_root(game_var.get())
        if not p:
            status_var.set("NASCAR 09 klasörünü seçin")
            status_lbl.configure(fg="#fbbf24")
            return
        try:
            code, msg = detect_mode_status(p)
        except Exception as exc:
            code, msg = "mixed", f"Durum okunamadı ({exc})"
        status_var.set(msg)
        color_map = {
            "modded": "#34d399",
            "vanilla": "#60a5fa",
            "vanilla_ready": "#60a5fa",
            "mixed": "#fbbf24",
            "invalid": "#f87171",
            "no_game": "#f87171",
            "no_iso": "#f87171",
        }
        status_lbl.configure(fg=color_map.get(code, MUTED))

    # Row 1: Game folder
    r1 = tk.Frame(body, bg=CARD, padx=12, pady=10, highlightthickness=1, highlightbackground="#374151")
    r1.pack(fill="x", pady=(0, 8))
    tk.Label(
        r1, text="1. NASCAR 09 (NOBK.Online) Klasörü  (nascar09.exe bulunan klasör — C:\\, D:\\ fark etmez)",
        bg=CARD, fg=FG, font=("Segoe UI", 9, "bold"),
    ).pack(anchor="w")
    r1_in = tk.Frame(r1, bg=CARD)
    r1_in.pack(fill="x", pady=(6, 0))
    e_game = tk.Entry(r1_in, textvariable=game_var, bg="#111827", fg=FG, insertbackground=FG, relief="flat", font=("Segoe UI", 9))
    e_game.pack(side="left", fill="x", expand=True, ipady=5, padx=(0, 8))

    def browse_game():
        picked = filedialog.askdirectory(title="nascar09.exe dosyasının bulunduğu NASCAR 09 klasörünü seçin")
        if picked:
            norm = normalize_game_root(picked)
            game_var.set(str(norm or picked))
            if not zip_var.get():
                found_z = auto_find_pcrs_zip(game_var.get())
                if found_z:
                    zip_var.set(found_z)
            refresh_status()

    btn_browse_game = tk.Button(
        r1_in, text="Klasör Seç...", command=browse_game,
        bg="#374151", fg=FG, activebackground="#4b5563", activeforeground=FG,
        relief="flat", padx=12, pady=4, font=("Segoe UI", 9, "bold"), cursor="hand2",
    )
    btn_browse_game.pack(side="right")

    # Row 2: PCRS2006 zip
    r2 = tk.Frame(body, bg=CARD, padx=12, pady=10, highlightthickness=1, highlightbackground="#374151")
    r2.pack(fill="x", pady=(0, 10))
    r2_top = tk.Frame(r2, bg=CARD)
    r2_top.pack(fill="x")
    tk.Label(
        r2_top, text="2. Piston Cup 2006 Araba Paketi (.zip — çıkarmadan seçin, ~120 MB)",
        bg=CARD, fg=FG, font=("Segoe UI", 9, "bold"),
    ).pack(side="left")
    tk.Button(
        r2_top, text="MediaFire'dan İndir ↗", command=lambda: webbrowser.open(MEDIAFIRE_URL),
        bg="#1e3a8a", fg="#dbeafe", activebackground="#1d4ed8", activeforeground="#ffffff",
        relief="flat", padx=8, pady=1, font=("Segoe UI", 8, "bold"), cursor="hand2",
    ).pack(side="right")

    r2_in = tk.Frame(r2, bg=CARD)
    r2_in.pack(fill="x", pady=(6, 0))
    e_zip = tk.Entry(r2_in, textvariable=zip_var, bg="#111827", fg=FG, insertbackground=FG, relief="flat", font=("Segoe UI", 9))
    e_zip.pack(side="left", fill="x", expand=True, ipady=5, padx=(0, 8))

    def browse_zip():
        picked = filedialog.askopenfilename(
            title="Piston Cup 2006 (.zip) dosyasını seçin",
            filetypes=[("ZIP Dosyaları", "*.zip"), ("Tüm Dosyalar", "*.*")],
        )
        if picked:
            zip_var.set(picked)

    btn_browse_zip = tk.Button(
        r2_in, text="Zip Seç...", command=browse_zip,
        bg="#374151", fg=FG, activebackground="#4b5563", activeforeground=FG,
        relief="flat", padx=12, pady=4, font=("Segoe UI", 9, "bold"), cursor="hand2",
    )
    btn_browse_zip.pack(side="right")

    # Buttons row
    btn_row = tk.Frame(body, bg=BG)
    btn_row.pack(fill="x", pady=(0, 10))

    btn_install = tk.Button(
        btn_row, text="Modu Kur / Güncelle (43 Araç)",
        bg=ACCENT, fg="#ffffff", activebackground="#b91c1c", activeforeground="#ffffff",
        relief="flat", padx=16, pady=9, font=("Segoe UI", 10, "bold"), cursor="hand2",
    )
    btn_install.pack(side="left", padx=(0, 8))

    btn_vanilla = tk.Button(
        btn_row, text="Normal Oyuna Dön (Vanilla / Online)",
        bg=BLUE, fg="#ffffff", activebackground="#1d4ed8", activeforeground="#ffffff",
        relief="flat", padx=14, pady=9, font=("Segoe UI", 9, "bold"), cursor="hand2",
    )
    btn_vanilla.pack(side="left", padx=(0, 8))

    btn_modded = tk.Button(
        btn_row, text="Piston Cup Modunu Aç",
        bg=GREEN, fg="#ffffff", activebackground="#15803d", activeforeground="#ffffff",
        relief="flat", padx=14, pady=9, font=("Segoe UI", 9, "bold"), cursor="hand2",
    )
    btn_modded.pack(side="left")

    # Progress bar + elapsed
    prog_row = tk.Frame(body, bg=BG)
    prog_row.pack(fill="x", pady=(0, 6))
    prog_var = tk.DoubleVar(value=0.0)
    prog_bar = ttk.Progressbar(prog_row, variable=prog_var, maximum=100.0, mode="determinate")
    prog_bar.pack(side="left", fill="x", expand=True, padx=(0, 10))
    timer_var = tk.StringVar(value="Hazır")
    tk.Label(prog_row, textvariable=timer_var, bg=BG, fg=MUTED, font=("Segoe UI", 9), width=16, anchor="e").pack(side="right")

    # Log box
    log_frame = tk.Frame(body, bg="#0b1220", highlightthickness=1, highlightbackground="#374151")
    log_frame.pack(fill="both", expand=True)
    log_text = tk.Text(
        log_frame, bg="#0b1220", fg="#e5e7eb", font=("Consolas", 9),
        relief="flat", wrap="word", state="disabled", padx=8, pady=6,
    )
    scroll = tk.Scrollbar(log_frame, command=log_text.yview)
    log_text.configure(yscrollcommand=scroll.set)
    scroll.pack(side="right", fill="y")
    log_text.pack(side="left", fill="both", expand=True)

    # Footer
    footer = tk.Frame(root, bg="#0b1220", padx=18, pady=8)
    footer.pack(fill="x")
    tk.Label(
        footer,
        text="NOBK Online (nascar09.exe, ayarlar, kayıtlar) korunur · Modsuz online odalardan önce 'Normal Oyuna Dön'e basın.",
        bg="#0b1220", fg="#fbbf24", font=("Segoe UI", 8),
    ).pack(side="left")
    tk.Button(
        footer, text="GitHub ↗", command=lambda: webbrowser.open(GITHUB_URL),
        bg="#1f2937", fg=MUTED, relief="flat", padx=8, pady=1, font=("Segoe UI", 8), cursor="hand2",
    ).pack(side="right")

    msg_q: "queue.Queue[Tuple[str, str]]" = queue.Queue()
    busy = {"flag": False, "t0": 0.0}

    def append_log(line: str):
        log_text.configure(state="normal")
        log_text.insert("end", line + "\n")
        log_text.see("end")
        log_text.configure(state="disabled")

    def set_busy(is_busy: bool):
        busy["flag"] = is_busy
        st = "disabled" if is_busy else "normal"
        for w in (btn_install, btn_vanilla, btn_modded, btn_browse_game, btn_browse_zip, e_game, e_zip):
            w.configure(state=st)

    def start_worker(title: str, fn):
        if busy["flag"]:
            return
        set_busy(True)
        prog_var.set(2.0)
        busy["t0"] = time.time()
        timer_var.set("Çalışıyor...")
        append_log(f"=== {title} ===")

        def _runner():
            log_path = (
                Path(sys.executable).resolve().parent / "pistoncup_install_log.txt"
                if getattr(sys, "frozen", False)
                else _BUNDLE_ROOT / "pistoncup_install_log.txt"
            )
            log_fh = None
            try:
                log_fh = open(log_path, "w", encoding="utf-8", errors="replace")
            except Exception:
                try:
                    log_fh = open(Path(os.environ.get("TEMP", ".")) / "pistoncup_install_log.txt", "w", encoding="utf-8")
                except Exception:
                    log_fh = None
            writer = _QueueWriter(msg_q, log_fh)
            try:
                with contextlib.redirect_stdout(writer), contextlib.redirect_stderr(writer):
                    result_msg = fn()
                writer.flush()
                msg_q.put(("done", result_msg or "İşlem tamamlandı."))
            except Exception as exc:
                tb = traceback.format_exc()
                writer.write(tb + "\n")
                writer.flush()
                msg_q.put(("error", str(exc)))
            finally:
                if log_fh:
                    try:
                        log_fh.close()
                    except Exception:
                        pass

        threading.Thread(target=_runner, daemon=True).start()

    def on_install():
        g = normalize_game_root(game_var.get())
        z = Path(zip_var.get().strip().strip('"').strip())
        if not g or not (g / "nascar09.exe").is_file():
            messagebox.showerror("Klasör Hatası", "Lütfen nascar09.exe dosyasının bulunduğu NASCAR 09 klasörünü seçin.")
            return
        game_var.set(str(g))
        ok_z, z_msg = validate_pcrs_zip(z)
        if not ok_z:
            messagebox.showerror("Zip Hatası", f"Piston Cup 2006 araba paketi (.zip) geçersiz:\n\n{z_msg}")
            return

        def _work():
            secs = run_full_install(g, z, preset="full")
            return (
                f"Kurulum {secs:.1f} saniyede tamamlandı!\n\n"
                "Artık nascar09.exe'yi açıp RACE NOW -> seri afişlerinde sağa giderek\n"
                "Piston Cup 2006'yı seçebilirsiniz."
            )

        start_worker("Piston Cup 2006 Kurulumu (43 Araç)", _work)

    def on_switch(target_mode: str):
        g = normalize_game_root(game_var.get())
        if not g or not (g / "nascar09.exe").is_file():
            messagebox.showerror("Klasör Hatası", "Lütfen geçerli NASCAR 09 klasörünü seçin.")
            return
        game_var.set(str(g))
        label = "Normal Oyuna Dönüş (Vanilla)" if target_mode == "Vanilla" else "Piston Cup Modunu Açma"
        start_worker(label, lambda: switch_mode(g, target_mode))

    btn_install.configure(command=on_install)
    btn_vanilla.configure(command=lambda: on_switch("Vanilla"))
    btn_modded.configure(command=lambda: on_switch("Modded"))
    game_var.trace_add("write", refresh_status)

    def poll_queue():
        try:
            while True:
                kind, payload = msg_q.get_nowait()
                if kind == "log":
                    append_log(payload)
                    prog_var.set(_estimate_progress(payload, prog_var.get()))
                elif kind == "done":
                    prog_var.set(100.0)
                    elapsed = time.time() - busy["t0"]
                    timer_var.set(f"Tamam ({elapsed:.1f}s)")
                    set_busy(False)
                    refresh_status()
                    append_log(f"[OK] {payload}")
                    messagebox.showinfo("Tamamlandı", payload)
                elif kind == "error":
                    timer_var.set("Hata!")
                    set_busy(False)
                    refresh_status()
                    append_log(f"[HATA] {payload}")
                    messagebox.showerror("Kurulum Hatası", f"{payload}\n\nDetaylar: pistoncup_install_log.txt")
        except queue.Empty:
            pass
        if busy["flag"]:
            elapsed = time.time() - busy["t0"]
            timer_var.set(f"Geçen: {elapsed:.0f} sn")
        root.after(120, poll_queue)

    refresh_status()
    append_log("Hazır. Klasör ve zip otomatik bulunduysa doğrudan 'Modu Kur / Güncelle'ye basın.")
    root.after(120, poll_queue)
    root.mainloop()
    return 0


def _cli_main(argv: List[str]) -> int:
    import argparse
    ap = argparse.ArgumentParser(description="Piston Cup 2006 Installer (CLI / self-test mode)")
    ap.add_argument("--cli-install", action="store_true", help="Run headless install")
    ap.add_argument("--cli-switch", choices=["Modded", "Vanilla", "Status"], default=None)
    ap.add_argument("--game-root", default="")
    ap.add_argument("--zip", default="")
    ap.add_argument("--preset", choices=["full", "trio"], default="full")
    ap.add_argument("--jobs", type=int, default=0)
    ap.add_argument("--allow-running-game", action="store_true")
    ap.add_argument("--log-file", default="")
    args = ap.parse_args(argv)

    log_fh = None
    if args.log_file:
        log_fh = open(args.log_file, "w", encoding="utf-8", errors="replace")
        sys.stdout = log_fh
        sys.stderr = log_fh
    elif sys.stdout is None:
        sys.stdout = io.StringIO()
        sys.stderr = sys.stdout

    try:
        root = normalize_game_root(args.game_root) if args.game_root else None
        if args.cli_switch:
            if not root:
                print("error: --game-root required", file=sys.stderr)
                return 2
            if args.cli_switch == "Status":
                code, msg = detect_mode_status(root)
                print(f"[{code}] {msg}")
                return 0
            print(switch_mode(root, args.cli_switch, allow_running_game=args.allow_running_game))
            return 0
        if args.cli_install:
            if not root or not args.zip:
                print("error: --game-root and --zip required", file=sys.stderr)
                return 2
            secs = run_full_install(
                root, Path(args.zip), preset=args.preset, jobs=args.jobs,
                allow_running_game=args.allow_running_game,
            )
            print(f"CLI INSTALL OK in {secs:.1f}s")
            return 0
        return launch_gui()
    except Exception:
        traceback.print_exc()
        return 1
    finally:
        if log_fh:
            log_fh.close()


if __name__ == "__main__":
    # CRITICAL for PyInstaller --onefile + ProcessPoolExecutor on Windows!
    multiprocessing.freeze_support()
    if len(sys.argv) > 1 and any(a.startswith("--cli") for a in sys.argv[1:]):
        sys.exit(_cli_main(sys.argv[1:]))
    sys.exit(launch_gui())
