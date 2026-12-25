#!/usr/bin/env python3
"""Build and run the Go structural/content verifier plus search/sitemap/a11y checks."""
from __future__ import annotations
import argparse, os, subprocess, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MODE = "agent"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", default=os.environ.get("SMITHSONIAN_RAW", "/data/raw/metadata/edan"))
    ap.add_argument("--sample", type=int, default=240)
    ap.add_argument("--skip-outputs", action="store_true")
    ap.add_argument("--fast-files", action="store_true")
    a = ap.parse_args()
    src = ROOT / "scripts" / "verify_go"
    binp = ROOT / ".build" / "verify-go"
    binp.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["go", "build", "-buildvcs=false", "-o", str(binp), "."], cwd=src, check=True)
    cmd = [str(binp), "--root", str(ROOT), "--mode", MODE, "--raw", a.raw, "--sample", str(a.sample), "--out", str(ROOT / "generated" / "verify-go-report.json")]
    if a.skip_outputs:
        cmd.append("--skip-outputs")
    if a.fast_files:
        cmd.append("--fast-files")
    rc1 = subprocess.run(cmd).returncode
    rc2 = subprocess.run([sys.executable, str(ROOT / "scripts" / "verify_support.py"), "--all"], cwd=ROOT).returncode
    print(f"verify summary: go_rc={rc1} support_rc={rc2}")
    if rc1 or rc2:
        sys.exit(1)


if __name__ == "__main__":
    main()
