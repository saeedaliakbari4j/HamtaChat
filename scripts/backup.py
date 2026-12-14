#!/usr/bin/env python3
"""Portable one-command Backup & Restore for HamtaChat ./data directory."""
from __future__ import annotations

import argparse
import shutil
import sys
import zipfile
from datetime import UTC, datetime
from pathlib import Path


def create_backup(data_dir: Path, output_path: Path | None = None) -> Path:
    data_dir = data_dir.resolve()
    backups_dir = data_dir / "backups"
    backups_dir.mkdir(parents=True, exist_ok=True)
    if output_path is None:
        stamp = datetime.now(UTC).strftime("%Y%m%d_%H%M%S")
        output_path = backups_dir / f"hamtachat_backup_{stamp}.zip"
    else:
        output_path = output_path.resolve()
        output_path.parent.mkdir(parents=True, exist_ok=True)

    with zipfile.ZipFile(output_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for item in data_dir.rglob("*"):
            if not item.is_file():
                continue
            rel = item.relative_to(data_dir)
            # Do not recursively include backups folder
            if rel.parts and rel.parts[0] == "backups":
                continue
            zf.write(item, rel.as_posix())
    return output_path


def restore_backup(archive_path: Path, data_dir: Path) -> int:
    archive_path = archive_path.resolve()
    data_dir = data_dir.resolve()
    if not archive_path.is_file():
        raise FileNotFoundError(f"Backup archive not found: {archive_path}")

    with zipfile.ZipFile(archive_path, "r") as zf:
        for member in zf.namelist():
            if ".." in Path(member).parts or member.startswith("/") or member.startswith("\\"):
                raise ValueError(f"Unsafe path in backup archive: {member}")

        # Clean existing non-backup folders
        for sub in ("db", "uploads", "vectors", "models-config", "logs", "knowledge-packs"):
            target = data_dir / sub
            if target.exists():
                shutil.rmtree(target)
            target.mkdir(parents=True, exist_ok=True)

        restored = 0
        for info in zf.infolist():
            if info.is_dir():
                continue
            dest = (data_dir / info.filename).resolve()
            dest.relative_to(data_dir)
            dest.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info, "r") as src, dest.open("wb") as dst:
                shutil.copyfileobj(src, dst)
            restored += 1
    return restored


def main() -> int:
    parser = argparse.ArgumentParser(description="HamtaChat Portable Backup & Restore")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_bak = sub.add_parser("backup", help="Create a compressed backup of ./data")
    p_bak.add_argument("--data-dir", type=Path, default=Path("./data"))
    p_bak.add_argument("--out", type=Path, default=None)

    p_res = sub.add_parser("restore", help="Restore ./data from a backup archive")
    p_res.add_argument("archive", type=Path)
    p_res.add_argument("--data-dir", type=Path, default=Path("./data"))

    args = parser.parse_args()
    if args.cmd == "backup":
        out = create_backup(args.data_dir, args.out)
        print(f"Backup created: {out}")
        return 0
    if args.cmd == "restore":
        count = restore_backup(args.archive, args.data_dir)
        print(f"Restored {count} files into {args.data_dir}")
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
