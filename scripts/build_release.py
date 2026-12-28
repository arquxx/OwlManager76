"""Unified OwlManager76 release builder.

Produces all 5 release artifacts:
  1. OwlManager76-<ver>-windows-installer.exe  (standard Inno Setup 6 installer, no Admin/UAC)
  2. OwlManager76-<ver>-windows-x64.zip        (portable standalone PyInstaller bundle)
  3. OwlManager76-<ver>-linux.run              (one-click self-extracting bash installer, SHA-256 check)
  4. OwlManager76-<ver>-linux.tar.gz           (portable Linux / Steam Deck tarball + .desktop + PNG icon)
  5. OwlManager76-<ver>.zip                    (cross-platform source / in-app updater archive)
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import time
import zipfile
from pathlib import Path

_MIN_ZIP_MTIME = 315532800  # 1980-01-01 00:00:00 UTC (minimum valid ZIP DOS timestamp)

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from owlmanager76 import display_version  # noqa: E402

EXCLUDED_SCRIPTS = {
    "scripts/generate_site_assets.py",
    "scripts/make_site_art.py",
    "scripts/verify_site.py",
    "scripts/verify_app.py",
    "scripts/verify_windows_update.py",
    "scripts/build_release.py",
    "scripts/owlmanager76.iss",
    "scripts/linux_sfx_stub.sh",
    "scripts/build_mod_db.py",
    "scripts/build_site_pl.py",
    "scripts/site_pl.json",
    "scripts/make_fonts.py",
    "scripts/make_support_codes.py",
    "scripts/check_translations.py",
}

DESKTOP_PORTABLE_CONTENT = (
    "[Desktop Entry]\n"
    "Type=Application\n"
    "Name=OwlManager76\n"
    "GenericName=Fallout 76 Mod Manager\n"
    "Comment=Fallout 76 Mod Manager, INI Studio & Proton/Vulkan Suite\n"
    "Exec=sh -c 'cd \"$(dirname \"$1\")\" && exec ./launch_linux.sh' _ %k\n"
    "Icon=applications-games\n"
    "Terminal=false\n"
    "StartupWMClass=OwlManager76\n"
    "Categories=Game;Utility;\n"
)


def read_version() -> str:
    init_text = (ROOT / "owlmanager76" / "__init__.py").read_text(encoding="utf-8")
    m = re.search(r'__version__\s*=\s*["\']([^"\']+)["\']', init_text)
    if not m:
        raise RuntimeError("Could not read __version__ from owlmanager76/__init__.py")
    return m.group(1)


def sha256_file(path: Path) -> tuple[str, bytes]:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest().lower(), h.digest()


def include_file(rel: str) -> bool:
    p = rel.replace("\\", "/")
    if p in EXCLUDED_SCRIPTS:
        return False
    if p.startswith(("owlmanager76/", "presets/", "assets/", "scripts/")):
        return "__pycache__" not in p and not p.endswith((".pyc", ".pyo"))
    return p in (
        "main.py",
        "requirements.txt",
        "README.md",
        "README.pl.md",
        "LICENSE",
        "CHANGELOG.md",
        "SECURITY.md",
        "CODE_SIGNING.md",
        "launch_linux.sh",
        "launch_owlmanager76.bat",
        "launch_owlmanager76.ps1",
        "launch_owlmanager76.vbs",
    )


def ensure_png_icon() -> Path:
    png_path = ROOT / "assets" / "owlmanager76.png"
    ico_path = ROOT / "assets" / "owlmanager76.ico"
    if not png_path.is_file() and ico_path.is_file():
        from PIL import Image

        img = Image.open(ico_path).convert("RGBA").resize((256, 256), Image.Resampling.LANCZOS)
        img.save(png_path, format="PNG")
        print(f"Generated {png_path}")
    return png_path


def build_source_zip(out_dir: Path, ver: str) -> Path:
    src_zip = out_dir / f"OwlManager76-{ver}.zip"
    with zipfile.ZipFile(src_zip, "w", zipfile.ZIP_DEFLATED, strict_timestamps=False) as zf:
        for f in sorted(ROOT.rglob("*")):
            if not f.is_file():
                continue
            rel = f.relative_to(ROOT).as_posix()
            if include_file(rel):
                if rel.endswith(".sh"):
                    data = f.read_bytes().replace(b"\r\n", b"\n")
                    info = zipfile.ZipInfo(
                        f"OwlManager76-{ver}/{rel}",
                        date_time=time.gmtime(max(int(f.stat().st_mtime), _MIN_ZIP_MTIME))[:6],
                    )
                    info.external_attr = 0o755 << 16
                    zf.writestr(info, data)
                else:
                    zf.write(f, f"OwlManager76-{ver}/{rel}")
    return src_zip


def build_linux_tarball(out_dir: Path, ver: str) -> Path:
    lin_tgz = out_dir / f"OwlManager76-{ver}-linux.tar.gz"
    with tarfile.open(lin_tgz, "w:gz") as tf:
        for f in sorted(ROOT.rglob("*")):
            if not f.is_file():
                continue
            rel = f.relative_to(ROOT).as_posix()
            if not include_file(rel) or rel.endswith((".bat", ".ps1", ".vbs")):
                continue
            data = f.read_bytes()
            if rel.endswith(".sh"):
                data = data.replace(b"\r\n", b"\n")
            info = tarfile.TarInfo(name=f"OwlManager76-{ver}/{rel}")
            info.size = len(data)
            info.mode = 0o755 if rel == "launch_linux.sh" else 0o644
            info.mtime = max(int(f.stat().st_mtime), _MIN_ZIP_MTIME)
            tf.addfile(info, io.BytesIO(data))

        # Include portable clickable .desktop launcher
        desk_bytes = DESKTOP_PORTABLE_CONTENT.encode("utf-8")
        desk_info = tarfile.TarInfo(name=f"OwlManager76-{ver}/OwlManager76.desktop")
        desk_info.size = len(desk_bytes)
        desk_info.mode = 0o755
        desk_info.mtime = int(time.time())
        tf.addfile(desk_info, io.BytesIO(desk_bytes))
    return lin_tgz


def build_linux_run(out_dir: Path, ver: str, lin_tgz: Path) -> Path:
    stub_path = ROOT / "scripts" / "linux_sfx_stub.sh"
    stub_text = stub_path.read_text(encoding="utf-8").replace("\r\n", "\n").replace("\r", "\n")
    tgz_sha, _ = sha256_file(lin_tgz)
    tgz_size = lin_tgz.stat().st_size

    rendered = (
        stub_text.replace("__APP_VERSION_NAME__", display_version(ver))
        .replace("__PAYLOAD_SHA256__", tgz_sha)
        .replace("__PAYLOAD_BYTES__", str(tgz_size))
    )
    if not rendered.endswith("\n"):
        rendered += "\n"
    if "__OWLMANAGER76_ARCHIVE__\n" not in rendered:
        raise RuntimeError("linux_sfx_stub.sh must end with sentinel line __OWLMANAGER76_ARCHIVE__")

    run_path = out_dir / f"OwlManager76-{ver}-linux.run"
    with run_path.open("wb") as out_fh:
        out_fh.write(rendered.encode("utf-8"))
        with lin_tgz.open("rb") as in_fh:
            shutil.copyfileobj(in_fh, out_fh, length=1024 * 1024)
    os.chmod(run_path, 0o755)
    return run_path


def _drop_video_codecs(app_dir: Path) -> None:
    """Remove FFmpeg, which comes with Qt Multimedia. The app only passes sound between devices, without it."""
    dropped = 0
    for pattern in ("avcodec-*.dll", "avformat-*.dll", "avutil-*.dll", "swresample-*.dll", "swscale-*.dll", "ffmpegmediaplugin.dll"):
        for path in app_dir.rglob(pattern):
            dropped += path.stat().st_size
            path.unlink()
    print(f"Removed unused video codecs: {dropped / 1e6:.1f} MB")


def build_windows_zip(out_dir: Path, ver: str, reuse_pyinstaller: Path | None) -> tuple[Path, Path]:
    if reuse_pyinstaller is not None:
        app_dir = reuse_pyinstaller.resolve()
        if not (app_dir / "OwlManager76.exe").is_file():
            raise FileNotFoundError(f"Reused PyInstaller dir missing OwlManager76.exe: {app_dir}")
        print(f"Reusing PyInstaller bundle: {app_dir}")
    else:
        pyi_exe = ROOT / ".venv" / "Scripts" / "pyinstaller.exe"
        which_pyi = shutil.which("pyinstaller")
        if pyi_exe.is_file():
            pyi_cmd = [str(pyi_exe)]
        elif which_pyi:
            pyi_cmd = [which_pyi]
        else:
            pyi_cmd = [sys.executable, "-m", "PyInstaller"]
        pyi_root = out_dir / f"pyi_build_{ver.replace('.', '')}"
        if pyi_root.exists():
            shutil.rmtree(pyi_root)
        dist_dir = pyi_root / "dist"
        work_dir = pyi_root / "work"
        cmd = [
            *pyi_cmd,
            "--noconfirm",
            "--clean",
            "--windowed",
            "--name",
            "OwlManager76",
            "--icon",
            str(ROOT / "assets" / "owlmanager76.ico"),
            "--distpath",
            str(dist_dir),
            "--workpath",
            str(work_dir),
            "--specpath",
            str(pyi_root),
            "--exclude-module",
            "tkinter",
            "--exclude-module",
            "_tkinter",
            "--add-data",
            f"{ROOT / 'presets'};presets",
            "--add-data",
            f"{ROOT / 'assets'};assets",
            "--add-data",
            f"{ROOT / 'owlmanager76' / 'locale'};owlmanager76/locale",
            str(ROOT / "main.py"),
        ]
        subprocess.run(cmd, check=True)
        app_dir = dist_dir / "OwlManager76"
        _drop_video_codecs(app_dir)

    win_zip = out_dir / f"OwlManager76-{ver}-windows-x64.zip"
    with zipfile.ZipFile(win_zip, "w", zipfile.ZIP_DEFLATED, strict_timestamps=False) as zf:
        for f in sorted(app_dir.rglob("*")):
            if f.is_file():
                rel = f.relative_to(app_dir).as_posix()
                zf.write(f, f"OwlManager76/{rel}")
    return win_zip, app_dir


def _numeric_assembly_ver(ver: str) -> str:
    parts = [p for p in re.split(r"[^0-9]+", ver) if p][:4]
    while len(parts) < 4:
        parts.append("0")
    return ".".join(parts)


def find_iscc() -> Path:
    candidates: list[Path] = []
    env_iscc = os.environ.get("ISCC_EXE", "").strip()
    if env_iscc:
        candidates.append(Path(env_iscc))
    which_iscc = shutil.which("ISCC")
    if which_iscc:
        candidates.append(Path(which_iscc))
    local_app = os.environ.get("LOCALAPPDATA", "").strip()
    if local_app:
        candidates.append(Path(local_app) / "Programs" / "Inno Setup 6" / "ISCC.exe")
    candidates.extend([
        Path(r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe"),
        Path(r"C:\Program Files\Inno Setup 6\ISCC.exe"),
    ])
    for cand in candidates:
        if cand.is_file():
            return cand
    raise FileNotFoundError(
        "Inno Setup 6 compiler (ISCC.exe) not found. Install via: "
        "winget install --id JRSoftware.InnoSetup --exact --scope user"
    )


def build_windows_installer(out_dir: Path, ver: str, app_dir: Path) -> Path:
    iscc = find_iscc()
    iss_path = ROOT / "scripts" / "owlmanager76.iss"
    icon_path = ROOT / "assets" / "owlmanager76.ico"
    if not iss_path.is_file():
        raise FileNotFoundError(f"Missing Inno Setup script: {iss_path}")
    if not icon_path.is_file():
        raise FileNotFoundError(f"Missing icon file: {icon_path}")

    asm_ver = _numeric_assembly_ver(ver)
    cmd = [
        str(iscc),
        "/Q",
        f"/DMyAppVersion={ver}",
        f"/DMyAppVersionName={display_version(ver)}",
        f"/DMyAsmVersion={asm_ver}",
        f"/DMySourceDir={app_dir}",
        f"/DMyOutDir={out_dir}",
        f"/DMyIconPath={icon_path}",
        str(iss_path),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        raise RuntimeError(f"ISCC.exe failed:\nSTDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}")

    installer_exe = out_dir / f"OwlManager76-{ver}-windows-installer.exe"
    if not installer_exe.is_file():
        raise FileNotFoundError(f"Expected Inno Setup output not created: {installer_exe}")
    return installer_exe


def main() -> None:
    ap = argparse.ArgumentParser(description="Build OwlManager76 release artifacts")
    ap.add_argument(
        "--out-dir",
        type=Path,
        default=ROOT / "dist_release",
        help="Output directory for release artifacts",
    )
    ap.add_argument(
        "--reuse-pyinstaller",
        type=Path,
        default=None,
        help="Path to an existing PyInstaller dist/OwlManager76 directory",
    )
    args = ap.parse_args()

    ver = read_version()
    out_dir = args.out_dir.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    ensure_png_icon()
    src_zip = build_source_zip(out_dir, ver)
    lin_tgz = build_linux_tarball(out_dir, ver)
    lin_run = build_linux_run(out_dir, ver, lin_tgz)
    win_zip, app_dir = build_windows_zip(out_dir, ver, args.reuse_pyinstaller)
    win_installer = build_windows_installer(out_dir, ver, app_dir)

    artifacts = [
        ("windows_sfx", win_installer),
        ("windows", win_zip),
        ("linux_run", lin_run),
        ("linux", lin_tgz),
        ("source", src_zip),
    ]
    manifest: dict[str, object] = {"version": ver, "name": display_version(ver), "artifacts": {}}
    for key, path in artifacts:
        hex_sha, _ = sha256_file(path)
        size = path.stat().st_size
        manifest["artifacts"][key] = {  # type: ignore[index]
            "filename": path.name,
            "path": str(path),
            "size_bytes": size,
            "sha256": hex_sha,
        }
        print(f"ARTIFACT {key:11s} {path.name} size={size} sha256={hex_sha}")

    checksum_file = out_dir / "release_checksums.json"
    checksum_file.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"Saved checksums: {checksum_file}")


if __name__ == "__main__":
    main()
