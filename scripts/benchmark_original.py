#!/usr/bin/env python3
"""Run the identical eight-byte microbenchmarks on the pinned pre-change core."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path

from acceptance import SUITES, validate_simulation
from analyze import (FIELDS, STREAM_FIELDS, SWEEP_FIELDS, read_log, records, summarize,
                     summarize_sweep, validate_dots, validate_sweep)
from artifacts import validate_build
from common import (BUILD, RESULTS, ROOT, git, load_lock, main_guard, require, run,
                    sha256, write_json)
from ppa import emit_units

LOCK = ROOT / "physical/original.json"
BENCHMARKS = {"latency": ("LAT", FIELDS), "throughput": ("STREAM", STREAM_FIELDS),
              "sweep": ("SWEEP", SWEEP_FIELDS)}


def metrics(directory):
    data = json.loads((directory / "run.json").read_text())
    require(data["original"] == sha256(LOCK), "Original RTL lock mismatch")
    results = {}
    for name, (tag, fields) in BENCHMARKS.items():
        filename, markers = SUITES[name]
        text = read_log(directory, filename)
        require(sha256(directory / filename) == data["logs"][filename], "Original core log changed")
        validate_simulation(text, name, filename, markers, data["reference"])
        rows = records(text, tag, fields)
        if name == "sweep":
            validate_sweep(rows)
            results[name] = summarize_sweep(rows)
        else:
            validate_dots(rows, stream=name == "throughput")
            results[name] = summarize(rows)
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--original-deps", type=Path, required=True)
    args = parser.parse_args()
    deps = args.original_deps.resolve()
    source = json.loads(LOCK.read_text())
    for repo in load_lock():
        if repo["name"] in source["sources"]:
            tree = deps / repo["path"]
            require(git(tree, "rev-parse", "HEAD") == repo["commit"], "Wrong baseline HEAD")
            for name, digest in source["sources"][repo["name"]].items():
                require(sha256(tree / name) == digest, f"Unexpected baseline file {name}")
    run_dir = BUILD / "sim-original"
    run_dir.mkdir(parents=True, exist_ok=True)
    out = RESULTS / "original"
    out.mkdir(parents=True, exist_ok=True)
    emit_units(deps / "XiangShan/build/rtl", run_dir, "original")
    emulator = deps / "XiangShan/build/verilator-compile/emu"
    reference = deps / "NEMU/build/riscv64-nemu-interpreter-so"
    inputs = [emulator, reference, BUILD / "boot.bin",
              *(BUILD / "images" / f"{k}.bin" for k in BENCHMARKS)]
    validate_build("apps")
    digests = {f.name: sha256(f) for f in inputs}
    (out / "run.json").unlink(missing_ok=True)

    def measure(image):
        folder = run_dir / image
        folder.mkdir(exist_ok=True)
        filename, markers = SUITES[image]
        command = [emulator, f"--diff={reference}", "-F", BUILD / "boot.bin",
                   "-i", BUILD / "images" / f"{image}.bin", "--ram-size=128MB", "-C", "3000000"]
        proc = run(command, cwd=folder, log=out / filename,
                   env={"OMP_NUM_THREADS": "1", "OMP_THREAD_LIMIT": "1"})
        validate_simulation(proc.stdout, image, filename, markers, reference)
        return filename, sha256(out / filename)

    with ThreadPoolExecutor(max_workers=3) as pool:
        logs = dict(pool.map(measure, BENCHMARKS))
    require(digests == {f.name: sha256(f) for f in inputs}, "Original benchmark inputs changed")
    write_json(out / "run.json", dict(original=sha256(LOCK), commit=source["commit"],
                                       reference=str(reference), files=digests, logs=logs))
    write_json(out / "metrics.json", metrics(out))
    print(f"BASELINE PASS {out}")


if __name__ == "__main__":
    main_guard(main)
