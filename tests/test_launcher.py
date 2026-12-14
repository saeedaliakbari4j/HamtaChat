from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
import zipfile
from pathlib import Path

import httpx
import pytest

from scripts.build_portable import build_portable

ROOT = Path(__file__).resolve().parent.parent


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def test_launcher_scripts_line_endings_and_portable_archive(tmp_path: Path):
    bat_bytes = (ROOT / "run.bat").read_bytes()
    assert b"\r\n" in bat_bytes
    assert b"\n" not in bat_bytes.replace(b"\r\n", b"")

    sh_bytes = (ROOT / "run.sh").read_bytes()
    assert b"\r\n" not in sh_bytes

    artifacts = build_portable("9.9.9", tmp_path / "dist", with_wheels=False)
    zip_path = next(p for p in artifacts if p.suffix == ".zip")
    with zipfile.ZipFile(zip_path, "r") as zf:
        names = set(zf.namelist())
        assert "HamtaChat-portable-v9.9.9/logs/.gitkeep" in names
        assert "HamtaChat-portable-v9.9.9/scripts/launch.py" in names
        packaged_bat = zf.read("HamtaChat-portable-v9.9.9/run.bat")
        assert b"\r\n" in packaged_bat
        assert b"\n" not in packaged_bat.replace(b"\r\n", b"")
        packaged_sh = zf.read("HamtaChat-portable-v9.9.9/run.sh")
        assert b"\r\n" not in packaged_sh


def test_launch_py_writes_error_log_on_bad_port(tmp_path: Path):
    log_file = tmp_path / "err_test.log"
    env = os.environ.copy()
    env["DATA_DIR"] = str(tmp_path / "data")
    proc = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "launch.py"), "--log-file", str(log_file), "--port", "invalid_port"],
        cwd=str(ROOT),
        env=env,
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert proc.returncode != 0
    assert log_file.is_file()
    content = log_file.read_text(encoding="utf-8", errors="replace")
    assert "Launch timestamp" in content
    assert "Server exited with code" in content
    assert (ROOT / "logs" / "latest.log").is_file()


@pytest.mark.skipif(os.name != "nt", reason="Windows cmd.exe run.bat test")
def test_windows_run_bat_starts_and_logs(tmp_path: Path):
    port = _free_port()
    data_dir = tmp_path / "bat_data"
    env = os.environ.copy()
    env["HAMTACHAT_NO_PAUSE"] = "1"
    env["HOST"] = "127.0.0.1"
    env["PORT"] = str(port)
    env["DATA_DIR"] = str(data_dir)
    env["SECRET_KEY"] = "test-bat-secret-key-at-least-32-chars"

    proc = subprocess.Popen(
        ["cmd.exe", "/c", "run.bat"],
        cwd=str(ROOT),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    try:
        ok = False
        for _ in range(40):
            if proc.poll() is not None:
                break
            try:
                r = httpx.get(f"http://127.0.0.1:{port}/health", timeout=1.0)
                if r.status_code == 200:
                    ok = True
                    break
            except Exception:
                pass
            time.sleep(0.25)
        assert ok, "run.bat did not bring /health up cleanly"
        assert (ROOT / "logs" / "latest.log").is_file()
    finally:
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True)
