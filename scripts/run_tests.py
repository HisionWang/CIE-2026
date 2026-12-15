#!/usr/bin/env python3
"""Verify attested artifacts and run the RTL, NEMU and application suites."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import os
import sys

from acceptance import FAILURE, KERNEL_MARKERS, SUITES, UNIT_MARKERS, validate_simulation
from apply_patches import check_sources
from artifacts import test_sources, validate_build
from common import (APP_IMAGES, BUILD, EMU, REF, RESULTS, ROOT, architecture,
                    main_guard, require, run, sha256, write_json)


def simulate(image, name, *, markers=()):
    directory = BUILD / "sim" / image
    directory.mkdir(parents=True, exist_ok=True)
    command = [EMU, f"--diff={REF}", "-F", BUILD / "boot.bin",
               "-i", BUILD / "images" / f"{image}.bin",
               "--ram-size=128MB", "-C", os.environ.get("MAX_CYCLES", "3000000")]
    proc = run(command, cwd=directory, log=RESULTS / name,
               env={"OMP_NUM_THREADS": "1", "OMP_THREAD_LIMIT": "1"})
    validate_simulation(proc.stdout, image, name, markers, REF)
    print(f"SIMULATION PASS {name}")
    return name


def unit(script, options, log, markers):
    proc = run([sys.executable, ROOT / "tests" / script, REF, *options], log=RESULTS / log)
    require(not FAILURE.search(proc.stdout) and
            all(proc.stdout.splitlines().count(m) == 1 for m in markers),
            f"Reference tests failed: {log}")
    return log


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suite", choices=("all", "unit", "kernels", *APP_IMAGES), default="all")
    args = parser.parse_args()
    jobs = int(os.environ.get("SIM_JOBS", "1"))
    require(jobs > 0, "SIM_JOBS must be positive")
    check_sources()
    RESULTS.mkdir(parents=True, exist_ok=True)
    BUILD.mkdir(parents=True, exist_ok=True)
    suites = [k for k in APP_IMAGES if args.suite in ("all", k)]
    components = ["nemu"]
    if args.suite != "unit":
        components.append("apps")
    if suites:
        components.append("emu")
    records = {c: validate_build(c) for c in components}
    tests = test_sources()
    report = RESULTS / f"run-{args.suite}.json"
    report.unlink(missing_ok=True)
    logs = []
    if args.suite in ("all", "unit"):
        logs.append(unit("test_nemu.py", ["--extended"], "nemu_unit.log", UNIT_MARKERS))
    if args.suite in ("all", "kernels"):
        logs.append(unit("test_gemv.py", [BUILD / "images"], "nemu_gemv.log", KERNEL_MARKERS))

    def guest(image):
        name, markers = SUITES[image]
        return simulate(image, name, markers=markers)

    if suites:
        with ThreadPoolExecutor(max_workers=min(jobs, len(suites))) as pool:
            logs.extend(pool.map(guest, suites))
    require(records == {c: validate_build(c) for c in components} and tests == test_sources(),
            "Build or tests changed while tests were running")
    provenance = {
        "schema": 2, "suite": args.suite, "architecture": architecture(),
        "emulator": str(EMU), "reference": str(REF), "build": records, "tests": tests,
        "logs": {name: sha256(RESULTS / name) for name in logs},
    }
    write_json(report, provenance)
    print(f"TEST PASS suite={args.suite}")


if __name__ == "__main__":
    main_guard(main)
