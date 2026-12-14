#!/usr/bin/env python3
"""Run local CI checks: ruff lint, pytest suite, and static frontend verification."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def main() -> int:
    subprocess.run([sys.executable, "-m", "ruff", "check", "app", "tests", "scripts"], cwd=ROOT, check=True)
    subprocess.run([sys.executable, "-m", "pytest", "-v"], cwd=ROOT, check=True)
    index_html = ROOT / "app" / "static" / "index.html"
    if not index_html.is_file():
        raise FileNotFoundError("Frontend build missing: app/static/index.html")
    print("All CI checks passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
