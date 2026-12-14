#!/usr/bin/env python3
"""Build portable HamtaChat distribution archives (including zero-install self-contained runtimes)."""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import tarfile
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CACHE_DIR = ROOT / "build_cache"
WIN_EMBED_URL = "https://www.python.org/ftp/python/3.11.9/python-3.11.9-embed-amd64.zip"
WIN_EMBED_ZIP = "python-3.11.9-embed-amd64.zip"

INCLUDE_FILES = [
    "alembic.ini",
    "pyproject.toml",
    "requirements.txt",
    "requirements-voice.txt",
    ".env.example",
    "Dockerfile",
    "docker-compose.yml",
    "run.sh",
    "run.bat",
    "README.md",
    "README.fa.md",
]

DATA_SUBDIRS = [
    "db",
    "uploads",
    "vectors",
    "models-config",
    "logs",
    "knowledge-packs",
    "backups",
]


def _ignore_filter(_dir: str, names: list[str]) -> set[str]:
    return {
        n
        for n in names
        if n in {"__pycache__", ".pytest_cache", ".ruff_cache", "node_modules"} or n.endswith(".pyc")
    }


def _strip_pycache(target: Path) -> None:
    for pc in target.rglob("__pycache__"):
        if pc.is_dir():
            shutil.rmtree(pc, ignore_errors=True)


def _prepare_stage_dir(stage_dir: Path) -> None:
    if stage_dir.exists():
        shutil.rmtree(stage_dir)
    stage_dir.mkdir(parents=True)

    for fname in INCLUDE_FILES:
        src = ROOT / fname
        if src.is_file():
            dst = stage_dir / fname
            shutil.copy2(src, dst)
            if fname.endswith(".sh"):
                dst.write_bytes(dst.read_bytes().replace(b"\r\n", b"\n"))
                try:
                    dst.chmod(0o755)
                except OSError:
                    pass
            elif fname.endswith(".bat"):
                dst.write_bytes(dst.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))

    app_dst = stage_dir / "app"
    app_dst.mkdir(parents=True, exist_ok=True)
    shutil.copy2(ROOT / "app" / "__init__.py", app_dst / "__init__.py")
    shutil.copytree(ROOT / "app" / "backend", app_dst / "backend", ignore=_ignore_filter)
    if (ROOT / "app" / "static" / "index.html").is_file():
        shutil.copytree(ROOT / "app" / "static", app_dst / "static", ignore=_ignore_filter)

    shutil.copytree(ROOT / "scripts", stage_dir / "scripts", ignore=_ignore_filter)
    shutil.copytree(ROOT / "docs", stage_dir / "docs", ignore=_ignore_filter)

    for sub in DATA_SUBDIRS:
        d = stage_dir / "data" / sub
        d.mkdir(parents=True, exist_ok=True)
        (d / ".gitkeep").write_text("", encoding="utf-8")

    logs_dir = stage_dir / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)
    (logs_dir / ".gitkeep").write_text("", encoding="utf-8")


def _install_windows_embedded_runtime(stage_dir: Path) -> None:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    embed_zip = CACHE_DIR / WIN_EMBED_ZIP
    if not embed_zip.is_file() or embed_zip.stat().st_size < 1_000_000:
        print(f"Downloading {WIN_EMBED_URL} ...")
        part_file = CACHE_DIR / f"{WIN_EMBED_ZIP}.part"
        part_file.unlink(missing_ok=True)
        try:
            with urllib.request.urlopen(WIN_EMBED_URL, timeout=60) as resp, part_file.open("wb") as out:
                shutil.copyfileobj(resp, out)
            part_file.replace(embed_zip)
        except Exception:
            part_file.unlink(missing_ok=True)
            curl_bin = shutil.which("curl") or shutil.which("curl.exe")
            if not curl_bin:
                raise
            subprocess.run(
                [curl_bin, "-fSL", "--connect-timeout", "15", "--max-time", "120", "-o", str(part_file), WIN_EMBED_URL],
                check=True,
            )
            part_file.replace(embed_zip)

    runtime_dir = stage_dir / "runtime"
    runtime_dir.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(embed_zip, "r") as zf:
        zf.extractall(runtime_dir)

    pth_file = runtime_dir / "python311._pth"
    pth_file.write_text(
        "python311.zip\r\n.\r\nLib\\site-packages\r\n..\r\nimport site\r\n",
        encoding="utf-8",
    )

    site_packages = runtime_dir / "Lib" / "site-packages"
    site_packages.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            sys.executable,
            "-m",
            "pip",
            "install",
            "--only-binary=:all:",
            "--python-version",
            "3.11",
            "--platform",
            "win_amd64",
            "--upgrade",
            "--target",
            str(site_packages),
            "-r",
            str(ROOT / "requirements.txt"),
        ],
        check=True,
    )
    _strip_pycache(runtime_dir)


def _install_linux_portable_runtime(stage_dir: Path) -> None:
    uv_bin = shutil.which("uv")
    if not uv_bin:
        raise RuntimeError("'uv' is required to fetch relocatable Linux Python 3.11 runtime.")

    py_tmp = stage_dir.parent / "_uv_py_tmp"
    if py_tmp.exists():
        shutil.rmtree(py_tmp)
    py_tmp.mkdir(parents=True)

    try:
        subprocess.run(
            [uv_bin, "python", "install", "3.11", "--install-dir", str(py_tmp)],
            check=True,
        )
        candidates = [p for p in py_tmp.iterdir() if p.is_dir() and (p / "bin" / "python3").exists()]
        if not candidates:
            raise RuntimeError("uv did not produce a bin/python3 directory")
        src_runtime = candidates[0]
        runtime_dir = stage_dir / "runtime"
        shutil.copytree(src_runtime, runtime_dir, symlinks=True)

        for marker in runtime_dir.rglob("EXTERNALLY-MANAGED"):
            marker.unlink(missing_ok=True)
        py_exe = runtime_dir / "bin" / "python3"
        subprocess.run(
            [
                uv_bin,
                "pip",
                "install",
                "--break-system-packages",
                "--python",
                str(py_exe),
                "-r",
                str(ROOT / "requirements.txt"),
            ],
            check=True,
        )
        _strip_pycache(runtime_dir)
    finally:
        shutil.rmtree(py_tmp, ignore_errors=True)


def _write_zip(stage_dir: Path, stage_name: str, zip_path: Path) -> None:
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for f in stage_dir.rglob("*"):
            if f.is_file():
                zf.write(f, f"{stage_name}/{f.relative_to(stage_dir).as_posix()}")


def build_portable(
    version: str,
    out_dir: Path,
    with_wheels: bool = False,
    bundle_windows_runtime: bool = False,
    bundle_linux_runtime: bool = False,
) -> list[Path]:
    out_dir = out_dir.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    artifacts: list[Path] = []

    if bundle_windows_runtime:
        stage_name = f"HamtaChat-windows-portable-v{version}"
        stage_dir = out_dir / stage_name
        _prepare_stage_dir(stage_dir)
        _install_windows_embedded_runtime(stage_dir)
        zip_path = out_dir / f"{stage_name}.zip"
        _write_zip(stage_dir, stage_name, zip_path)
        artifacts.append(zip_path)
        shutil.rmtree(stage_dir)

    if bundle_linux_runtime:
        stage_name = f"HamtaChat-linux-portable-v{version}"
        stage_dir = out_dir / stage_name
        _prepare_stage_dir(stage_dir)
        _install_linux_portable_runtime(stage_dir)
        tgz_path = out_dir / f"{stage_name}.tar.gz"
        with tarfile.open(tgz_path, "w:gz") as tf:
            tf.add(stage_dir, arcname=stage_name)
        artifacts.append(tgz_path)
        shutil.rmtree(stage_dir)

    if not bundle_windows_runtime and not bundle_linux_runtime:
        stage_name = f"HamtaChat-portable-v{version}"
        stage_dir = out_dir / stage_name
        _prepare_stage_dir(stage_dir)

        zip_path = out_dir / f"{stage_name}.zip"
        _write_zip(stage_dir, stage_name, zip_path)
        artifacts.append(zip_path)

        tgz_path = out_dir / f"{stage_name}.tar.gz"
        with tarfile.open(tgz_path, "w:gz") as tf:
            tf.add(stage_dir, arcname=stage_name)
        artifacts.append(tgz_path)

        if with_wheels:
            wheel_stage = out_dir / "wheelhouse"
            if wheel_stage.exists():
                shutil.rmtree(wheel_stage)
            wheel_stage.mkdir(parents=True)
            subprocess.run(
                [sys.executable, "-m", "pip", "download", "-r", str(ROOT / "requirements.txt"), "-d", str(wheel_stage)],
                check=True,
            )
            wheel_tgz = out_dir / f"HamtaChat-offline-wheels-v{version}.tar.gz"
            with tarfile.open(wheel_tgz, "w:gz") as tf:
                tf.add(wheel_stage, arcname="wheelhouse")
            artifacts.append(wheel_tgz)
            shutil.rmtree(wheel_stage)

        shutil.rmtree(stage_dir)

    return artifacts


def main() -> int:
    parser = argparse.ArgumentParser(description="Build HamtaChat portable packages")
    parser.add_argument("--version", default="1.0.0")
    parser.add_argument("--out-dir", type=Path, default=ROOT / "dist")
    parser.add_argument("--with-wheels", action="store_true")
    parser.add_argument("--bundle-windows-runtime", action="store_true")
    parser.add_argument("--bundle-linux-runtime", action="store_true")
    args = parser.parse_args()

    created = build_portable(
        args.version,
        args.out_dir,
        with_wheels=args.with_wheels,
        bundle_windows_runtime=args.bundle_windows_runtime,
        bundle_linux_runtime=args.bundle_linux_runtime,
    )
    for p in created:
        print(f"Built portable artifact: {p}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
