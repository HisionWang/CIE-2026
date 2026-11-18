#!/usr/bin/env python3
"""Run real RTL/NEMU DiffTest; timeout, missing markers and false passes fail."""

import argparse
import os
import re
import sys

from apply_patches import check_sources
from common import APP_IMAGES, BUILD, EMU, REF, RESULTS, ROOT, main_guard, require, run, sha256, write_json


def plain(text):
    return re.sub(r"\x1b\[[0-9;]*m", "", text)


def simulate(image, name, *, markers=()):
    command = [EMU, f"--diff={REF}", "-F", BUILD / "boot.bin",
               "-i", BUILD / "images" / f"{image}.bin",
               "--ram-size=128MB", "-C", os.environ.get("MAX_CYCLES", "2000000")]
    proc = run(command, cwd=BUILD, log=RESULTS / name)
    text = plain(proc.stdout)
    require("Difftest enabled." in text and
            f"The reference model is {REF}" in text,
            f"Reference model not enabled: {name}")
    require("HIT GOOD TRAP" in text, f"No GOOD TRAP: {name}")
    require(not re.search(r"ABORT|BAD TRAP|Mismatch|FAIL=[1-9]|STAGE3 FAIL", text),
            f"Simulation reported failure: {name}")
    for marker in markers:
        require(marker in text, f"Missing result marker {marker!r} in {name}")
    print(f"SIMULATION PASS {name}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suite", choices=("all", "unit", "hello", "existing",
                                           "regression", "latency"),
                        default="all")
    args = parser.parse_args()
    check_sources()
    RESULTS.mkdir(parents=True, exist_ok=True)
    BUILD.mkdir(parents=True, exist_ok=True)
    if args.suite in ("all", "unit"):
        proc = run([sys.executable, ROOT / "tests/test_nemu.py", REF],
                   log=RESULTS / "nemu_unit.log")
        require("NEMU_UNIT PASS random=2048 illegal=9 store_abi=168" in proc.stdout,
                "NEMU ABI unit tests failed")
    if args.suite in ("all", "hello"):
        simulate("hello", "hello.log", markers=("hello xiangshan, I am ", "IP address "))
    if args.suite in ("all", "existing"):
        simulate("existing", "existing_five_cases.log",
                 markers=("PASS=5", "FAIL=0", "vadd: 2 4 6 8 10 12 14 16"))
    if args.suite in ("all", "regression"):
        simulate("regression", "stage3_regression.log",
                 markers=("PASS=1224 FAIL=0", "STAGE3 PASS"))
    if args.suite in ("all", "latency"):
        simulate("latency", "latency_serialized.log",
                 markers=("LATENCY_CHECK FAIL=0", "STAGE3 PASS"))
    provenance = {
        "suite": args.suite, "emulator": str(EMU),
        "emulator_sha256": sha256(EMU) if EMU.is_file() else None,
        "reference": str(REF), "reference_sha256": sha256(REF),
        "boot_sha256": sha256(BUILD / "boot.bin") if (BUILD / "boot.bin").is_file() else None,
        "images": {f"{name}.bin": sha256(BUILD / "images" / f"{name}.bin")
                   for name in APP_IMAGES if (BUILD / "images" / f"{name}.bin").is_file()},
    }
    write_json(RESULTS / f"run-{args.suite}.json", provenance)
    print(f"TEST PASS suite={args.suite}")


if __name__ == "__main__":
    main_guard(main)
