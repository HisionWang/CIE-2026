#!/usr/bin/env python3
"""Exercise mixed operations on generated execution units and preserve short VCDs."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import re
import shutil
import tempfile

from apply_patches import check_sources
from artifacts import source_id, validate_build
from common import (ARCHITECTURES, BUILD, RESULTS, ROOT, XS, architecture,
                    main_guard, require, sha256, write_json)
from ppa import LOCK, UNITS, emit_units, execute, validate_modules, verify as verify_ppa
from sta_report import is_digest

BENCH = ROOT / "tests/fu_scoreboard.cpp"
MODEL = ROOT / "tests/fu_model.h"
PASS = (r"FU PASS depth=(\d+) cycles=(\d+) issued=(\d+) checked=(\d+) "
        r"bubbles=(\d+) killed=(\d+) faults=(\d+)")


def check(text, top, arch):
    lines = text.strip().splitlines()
    stats = re.fullmatch(PASS, lines[-1]) if lines else None
    require(stats, f"Incomplete FU test {top}")
    depth, cycles, issued, checked, bubbles, killed, faults = map(int, stats.groups())
    mac = top == "VIMacU"
    ops = {0x60, 0x61, 0x72, 0xe7, 0x167} if mac else {0x40}
    if mac and arch != "fast":
        ops.add(0x67)
    if not mac and arch == "fast":
        ops.add(0x78)
    counts = {int(k, 16): int(v) for k, v in re.findall(r"^OP 0x(\w+) checked=(\d+)$", text, re.M)}
    require(depth == (2 if mac else 1) and cycles == 65536 == issued + bubbles and
            issued == checked + killed + faults and min(checked, killed, bubbles) > 0 and
            (faults > 0) == (mac or arch == "fast") and set(counts) == ops and
            len(lines) == len(counts) + 1 and sum(counts.values()) == checked and min(counts.values()) > 0,
            f"Impossible test counts or incomplete operation coverage: {top}")
    return lines[-1]


def verify(directory):
    data = json.loads((directory / "manifest.json").read_text())
    arch = data["architecture"]
    require(arch in ARCHITECTURES and data["source"] == source_id("emu") and
            data["driver"] == sha256(BENCH) and data["model"] == sha256(MODEL) and
            data["stage"] in ("rtl", "mapped", "routed"),
            "Unexpected wrapper evidence configuration")
    validate_modules(data["modules"], arch)
    require(data["netlists"].keys() == UNITS.keys() and all(map(is_digest, data["netlists"].values())),
            "Incomplete DUT signatures")
    require(set(data["files"]) == {f"{t}.{e}" for t in UNITS for e in ("vcd", "log")},
            "Missing wrapper log or trace")
    for top in UNITS:
        for ext in ("vcd", "log"):
            filename = f"{top}.{ext}"
            require(sha256(directory / filename) == data["files"][filename],
                    f"Changed wrapper evidence: {filename}")
        summary = check((directory / f"{top}.log").read_text(), top, arch)
        vcd = (directory / f"{top}.vcd").read_text()
        require("io_out_bits_res_data" in vcd and "io_in_bits_ctrl_fuOpType" in vcd and
                "#31500\n" in vcd, "Missing or truncated waveform")
        print(arch, top, summary)
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stage", choices=("rtl", "mapped", "routed"), default="rtl")
    parser.add_argument("--physical", type=Path, help="Work directory printed by make fu-sta or fu-route")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    arch = architecture()
    check_sources()
    validate_build("emu")
    stage = args.stage
    out = args.out or RESULTS / "fu" / stage
    out.mkdir(parents=True, exist_ok=True)
    (out / "manifest.json").unlink(missing_ok=True)
    work = Path(tempfile.mkdtemp(dir=BUILD, prefix="fu-check-"))
    print(f"FU work directory: {work}", flush=True)
    modules = emit_units(XS / "build/rtl", work, arch)
    netlists = {}
    if stage != "rtl":
        require(args.physical, "Select --physical <work directory> for netlists")
        base = args.physical.resolve()
        meta, _ = verify_ppa(base / "evidence")
        require(meta["architecture"] == arch and meta["modules"] == modules and
                meta["source"] == source_id("emu"), "Wrong netlist or source for the selected RTL")
        netlists = {r["top"]: r["netlist_sha256"] for r in meta["runs"]
                    if r["stage"] == stage and r["platform"] == "nangate45"}
        require(set(netlists) == set(UNITS), "Missing Nangate45 netlist")
        shutil.copyfile(base / "nangate45.lib", work / "cells.lib")
        lock = json.loads(LOCK.read_text())
        require(sha256(work / "cells.lib") == lock["files"][lock["libraries"]["nangate45"]["TT"][0]],
                "Unexpected library for the gate model")
        execute(["yosys", "-q", "-p", "read_liberty -ignore_miss_dir -ignore_miss_func "
                 "cells.lib; write_verilog -noattr models.v"], work, "models.log")
    else:
        netlists = {t: sha256(work / f"{t}.sv") for t in UNITS}

    def run(top):
        directory = work / top
        directory.mkdir()
        flags = ["-O2"]
        if arch == "fast":
            flags.append("-DFAST")
        if top == "VIMacU":
            flags.append("-DMAC")
        files = [work / f"{top}.sv"] if stage == "rtl" else [
            base / top / "nangate45" / f"{stage}.v", work / "models.v"]
        require(sha256(files[0]) == netlists[top], f"Changed DUT for {top}")
        execute(["verilator", "-DSYNTHESIS", "--cc", "--exe", "--build", "-j", "2",
                 "--trace", "--trace-depth", "1", "-Wno-fatal", "--top-module", top,
                 "--Mdir", "obj", "-CFLAGS", " ".join(flags), *files, BENCH], directory, "build.log")
        execute([directory / f"obj/V{top}"], directory, "fu.log")
        check((directory / "fu.log").read_text(), top, arch)
        for ext in ("log", "vcd"):
            shutil.copyfile(directory / f"fu.{ext}", out / f"{top}.{ext}")

    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(run, UNITS))
    files = {f"{t}.{e}": sha256(out / f"{t}.{e}") for t in UNITS for e in ("log", "vcd")}
    write_json(out / "manifest.json", dict(architecture=arch, source=source_id("emu"), stage=stage,
              modules=modules, driver=sha256(BENCH), model=sha256(MODEL), netlists=netlists, files=files))
    verify(out)


if __name__ == "__main__":
    main_guard(main)
