#!/usr/bin/env python3
"""Build and run the native Go preparation engine."""
from __future__ import annotations
import os, subprocess, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "scripts" / "prepare_go"
BIN = ROOT / ".build" / "prepare-go"
MODE = "agent"


def ensure_binary() -> None:
    if BIN.exists():
        newest = max((SRC / "main.go").stat().st_mtime_ns, (SRC / "go.mod").stat().st_mtime_ns)
        if BIN.stat().st_mtime_ns >= newest:
            return
    BIN.parent.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ)
    env.setdefault("GOFLAGS", "-buildvcs=false")
    subprocess.run(["go", "build", "-buildvcs=false", "-o", str(BIN), "."], cwd=SRC, check=True, env=env)


if __name__ == "__main__":
    ensure_binary()
    os.environ.setdefault("GOGC", "400")
    raw = os.environ.get("SMITHSONIAN_RAW", "/data/raw/metadata/edan")
    args = sys.argv[1:]
    if "--raw" not in args and not any(a.startswith("--raw=") for a in args):
        args = ["--raw", raw, *args]
    # resolve --raw value for optional duplicate pre-pass
    raw_used = raw
    for i, a in enumerate(args):
        if a == "--raw" and i + 1 < len(args):
            raw_used = args[i + 1]
        elif a.startswith("--raw="):
            raw_used = a.split("=", 1)[1]
    skip_path = ROOT / "generated" / "duplicate-skip.json"
    if not skip_path.exists() and os.environ.get("SMITHSONIAN_AUTO_DUPLICATES", "1") != "0" and Path(raw_used).is_dir():
        subprocess.run([sys.executable, str(ROOT / "scripts" / "find_duplicates.py"), "--raw", raw_used, "--out", str(skip_path)], check=True)
    (ROOT / "content").mkdir(exist_ok=True)
    os.execv(str(BIN), [str(BIN), "--root", str(ROOT), "--mode", MODE, *args])
