#!/usr/bin/env python3
"""Build portable HamtaChat distribution archives (.zip / .tar.gz + optional offline wheelhouse)."""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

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
    return {n for n in names if n in {"__pycache__", ".pytest_cache", ".ruff_cache", "node_modules"} or n.endswith(".pyc")}


def build_portable(version: str, out_dir: Path, with_wheels: bool = False) -> list[Path]:
    out_dir = out_dir.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    stage_name = f"HamtaChat-portable-v{version}"
    stage_dir = out_dir / stage_name
    if stage_dir.exists():
        shutil.rmtree(stage_dir)
    stage_dir.mkdir(parents=True)

    # Copy top-level files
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
                raw = dst.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
                dst.write_bytes(raw)

    # Copy app/__init__.py, app/backend, app/static (prebuilt frontend!)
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

    artifacts: list[Path] = []

    zip_path = out_dir / f"{stage_name}.zip"
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for f in stage_dir.rglob("*"):
            if f.is_file():
                zf.write(f, f"{stage_name}/{f.relative_to(stage_dir).as_posix()}")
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
    args = parser.parse_args()

    created = build_portable(args.version, args.out_dir, with_wheels=args.with_wheels)
    for p in created:
        print(f"Built portable artifact: {p}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
