#!/usr/bin/env python3
"""Cross-platform HamtaChat server launcher with dual console + ./logs/ file logging."""
from __future__ import annotations

import argparse
import os
import platform
import subprocess
import sys
import traceback
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _load_dotenv_defaults(env_path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not env_path.is_file():
        return values
    for raw in env_path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        values[k.strip()] = v.strip().strip('"').strip("'")
    return values


def main() -> int:
    parser = argparse.ArgumentParser(description="HamtaChat Launcher")
    parser.add_argument("--log-file", type=Path, default=None)
    parser.add_argument("--host", default=None)
    parser.add_argument("--port", default=None)
    args = parser.parse_args()

    logs_dir = ROOT / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    log_path = args.log_file.resolve() if args.log_file else (logs_dir / f"run_{stamp}.log")
    log_path.parent.mkdir(parents=True, exist_ok=True)
    latest_path = logs_dir / "latest.log"

    dotenv_vals = _load_dotenv_defaults(ROOT / ".env")
    host = args.host or os.environ.get("HOST") or dotenv_vals.get("HOST") or "0.0.0.0"
    port = args.port or os.environ.get("PORT") or dotenv_vals.get("PORT") or "8080"
    data_dir = os.environ.get("DATA_DIR") or dotenv_vals.get("DATA_DIR") or "./data"

    mode = "a" if log_path.exists() else "w"
    with log_path.open(mode, encoding="utf-8", errors="replace") as lf:
        latest_f = (
            latest_path.open("w", encoding="utf-8", errors="replace")
            if log_path != latest_path
            else None
        )

        def emit(msg: str) -> None:
            line = msg if msg.endswith("\n") else msg + "\n"
            sys.stdout.write(line)
            sys.stdout.flush()
            lf.write(line)
            lf.flush()
            if latest_f is not None:
                latest_f.write(line)
                latest_f.flush()

        emit("=" * 68)
        emit(f"[HamtaChat] Launch timestamp : {datetime.now().isoformat(timespec='seconds')}")
        emit(f"[HamtaChat] Python           : {sys.executable} ({sys.version.split()[0]})")
        emit(f"[HamtaChat] OS               : {platform.platform()}")
        emit(f"[HamtaChat] CWD              : {Path.cwd()}")
        emit(f"[HamtaChat] DATA_DIR         : {data_dir}")
        emit(f"[HamtaChat] Listening on     : http://{host}:{port}")
        emit(f"[HamtaChat] Log file         : {log_path}")
        emit("=" * 68)

        try:
            cmd = [
                sys.executable,
                "-m",
                "uvicorn",
                "app.backend.main:app",
                "--host",
                str(host),
                "--port",
                str(port),
            ]
            proc = subprocess.Popen(
                cmd,
                cwd=str(ROOT),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
            )
            assert proc.stdout is not None
            for line in proc.stdout:
                emit(line.rstrip("\r\n"))
            rc = proc.wait()
            emit(f"[HamtaChat] Server exited with code {rc}")
            return rc
        except KeyboardInterrupt:
            emit("[HamtaChat] Stopped by user (Ctrl+C).")
            return 0
        except Exception:
            emit("[HamtaChat] FATAL ERROR during launch:")
            emit(traceback.format_exc())
            return 1
        finally:
            if latest_f is not None:
                latest_f.close()


if __name__ == "__main__":
    raise SystemExit(main())
