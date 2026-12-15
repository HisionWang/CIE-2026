#!/usr/bin/env python3
"""Use gate-level switching traces and extracted RC at common feasible clocks."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import re
import shutil
import tempfile

from common import BUILD, RESULTS, ROOT, main_guard, require, sha256, write_json
from fu_check import MODEL
from ppa import LOCK, PHYS, execute, verify as verify_ppa
from sta_report import is_digest, one, write_csv

BENCH = ROOT / "tests/activity.cpp"
FU_DRIVER = ROOT / "tests/fu_activity.cpp"
TCL = PHYS / "activity/power.tcl"
DUTIES = {"full": 1, "quarter": 4, "idle": 0}
# All candidates within a comparison have exactly the same operating point.
BUDGETS = {"slice": (2048, 2500), "fu": (1024, 4000)}


def traffic(layout, name):
    if layout["scope"] == "slice":
        return DUTIES
    arch = layout["architecture"]
    if name == "VIAluFix":
        modes = ["add", "dot"] if arch in ("original", "fast") else ["add"]
    else:
        modes = ["mul"]
        if arch != "original":
            modes += ["wide", "acc"]
        if arch in ("pipe", "shared"):
            modes.append("dot")
    return {m: 1 for m in modes}


def measurement(directory, name, mode, connected_pins, scope="slice", timing=None):
    text = (directory / name / f"{mode}.log").read_text()
    require(text.strip().endswith("VDOT_POWER_END") and "Error:" not in text and
            "Warning:" not in text, f"Power analysis failed for {name} {mode}")
    cycles, period = BUDGETS[scope]
    every = DUTIES[mode] if scope == "slice" else 1
    launches = cycles // every if every else 0
    banner = f"ACTIVITY PASS cycles={cycles} period_ps={period} launches={launches}"
    if scope == "fu":
        banner += f" op={mode}"
    require(text.splitlines()[0] == banner and text.count("ACTIVITY PASS") == 1,
            f"Missing switching trace check: {name} {mode}")
    pins = int(one(r"^Annotated (\d+) pin activities\.", text, "activity count"))
    require(pins >= connected_pins > 1000, f"Too few activities on {name}, verify VCD hierarchy")
    slacks = re.findall(r"^worst slack (-?[\d.]+)$", text, re.M)
    require(len(slacks) == 2 and min(map(float, slacks)) >= 0, "Power operating point violates timing")
    if timing:
        require(abs(float(slacks[0]) * 1000 - (timing["setup_ps"] + period - timing["period_ps"])) < 0.01
                and abs(float(slacks[1]) * 1000 - timing["hold_ps"]) < 0.01,
                f"RC or timing budget mismatch: {name} {mode}")
    numbers = one(r"^Total\s+(\S+)\s+(\S+)\s+(\S+)\s+(\S+)\s+100\.0%", text, "power totals")
    internal, switching, leakage, total = [float(x) * 1000 for x in numbers]
    require(min(internal, switching, leakage, total) > 0 and
            abs(total - internal - switching - leakage) < 1e-6 * total, "Invalid power components")
    # mW * ps / 1000 = pJ. Includes clock and leakage, amortized over launches.
    return dict(design=name, mode=mode, period_ps=period, cycles=cycles, launches=launches,
                annotations=pins, internal_mw=round(internal, 6), switching_mw=round(switching, 6),
                leakage_mw=round(leakage, 6), total_mw=round(total, 6),
                pj_per_issue=round(total * period * cycles / launches / 1000, 6) if launches else None)


def sources(scope):
    files = [BENCH] if scope == "slice" else [FU_DRIVER, MODEL]
    return {f.name: sha256(f) for f in [*files, TCL, PHYS / "constraints.tcl"]}


def route_inputs(route):
    return {r["design"]: [r["netlist_sha256"], r["spef_sha256"]]
            for r in route["runs"] if r["stage"] == "routed"}


def summarize(directory, data, route, sta):
    scope = route["scope"]
    require(data["schema"] == 2 and data["stage"] == "routed" and
            data["architecture"] == route["architecture"] and data["scope"] == scope and
            data["sources"] == sources(scope), "Activity method changed")
    require(data["inputs"] == route_inputs(route) and data["inputs"].keys() == set(route["designs"]),
            "Activity is from a different layout")
    timings = {row["design"]: row for row in sta if row["stage"] == "routed"}
    rows = []
    for name in route["designs"]:
        modes = traffic(route, name)
        require(set(modes) == data["logs"][name].keys() == data["traces"][name].keys() and
                all(map(is_digest, data["traces"][name].values())), f"Invalid switching set for {name}")
        for mode in modes:
            path = directory / name / f"{mode}.log"
            require(not path.is_symlink() and sha256(path) == data["logs"][name][mode],
                    "Power report hash mismatch")
            rows.append(measurement(directory, name, mode, data["connected_pins"][name],
                                    scope, timings[name]))
    return rows


def verify(directory, route, sta):
    data = json.loads((directory / "manifest.json").read_text())
    rows = summarize(directory, data, route, sta)
    with tempfile.TemporaryDirectory() as temp:
        path = Path(temp) / "power.csv"
        write_csv(path, rows)
        require(path.read_bytes() == (directory / "power.csv").read_bytes(), "Stale power.csv")
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--physical", type=Path, help="Work directory printed by make route or fu-route")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--jobs", type=int, default=int(os.environ.get("PPA_JOBS", "2")))
    args = parser.parse_args()
    require(args.jobs >= 1, "PPA_JOBS must be positive")
    if not args.physical:
        choices = sorted((BUILD / "physical").glob("route-*/evidence/manifest.json"),
                         key=lambda p: p.stat().st_mtime)
        require(choices, "Run make route or specify --physical")
        args.physical = choices[-1].parent.parent
    base = args.physical.resolve()
    layout, sta = verify_ppa(base / "evidence")
    scope = layout["scope"]
    require(layout["route"], "Need routed evidence")
    wrapper = scope == "fu"
    _, period = BUDGETS[scope]
    label = f"fu-power-{layout['architecture']}" if wrapper else "power"
    out = (args.out or RESULTS / "physical" / label).resolve()
    BUILD.mkdir(exist_ok=True, parents=True)
    work = Path(tempfile.mkdtemp(dir=BUILD, prefix=label + "-"))
    print(f"Power work directory: {work}", flush=True)
    evidence = work / "evidence"
    evidence.mkdir()
    inputs = route_inputs(layout)
    lib = base / "nangate45.lib"
    lock = json.loads(LOCK.read_text())
    require(sha256(lib) == lock["files"][lock["libraries"]["nangate45"]["TT"][0]],
            "Power library changed")
    (work / "cells.lib").symlink_to(lib)
    execute(["yosys", "-q", "-p", "read_liberty -ignore_miss_dir -ignore_miss_func "
             "cells.lib; write_verilog -noattr models.v"], work, "models.log")
    tag = sources(scope)

    def estimate(name):
        design = base / name / "nangate45"
        netlist, spef = design / "routed.v", design / "routed.spef"
        require([sha256(netlist), sha256(spef)] == inputs[name], "Layout changed after routing")
        # An incorrect VCD scope typically annotates just the primary IO pins.
        pins = len(re.findall(r"\.\w+\s*\(\s*[^)\s]", netlist.read_text()))
        require(pins > 1000, "Empty gate netlist")
        top = name if wrapper else "VDotSlice"
        env = dict(TOP=top, LIBERTY=lib, NETLIST=netlist, ROUTED_SPEF=spef,
                   VDOT_TCL=PHYS, PLATFORM="nangate45", PERIOD=period / 1000)
        wd = work / name
        wd.mkdir()
        (evidence / name).mkdir()
        flags = ["-CFLAGS", "-DMAC"] if top == "VIMacU" else []
        execute(["verilator", "-DSYNTHESIS", "--cc", "--exe", "--build", "-j", "2", "--trace",
                 "--trace-underscore", "--trace-depth", "2", "-Wno-fatal", "--top-module", top,
                 "--Mdir", "obj", *flags, netlist, work / "models.v", FU_DRIVER if wrapper else BENCH],
                wd, "compile.log")
        hashes = {}
        traces = {}
        for mode, every in traffic(layout, name).items():
            args = [mode] if wrapper else [str(every), name.split("-")[1]]
            execute([wd / f"obj/V{top}", *args], wd, "activity.log")
            vcd = wd / "activity.vcd"
            traces[mode] = sha256(vcd)
            execute(["sta", "-no_init", "-exit", TCL], wd, "power.log", env)
            result = evidence / name / f"{mode}.log"
            result.write_text((wd / "activity.log").read_text() + (wd / "power.log").read_text())
            row = measurement(evidence, name, mode, pins, scope)
            print(f"{name} {mode} {row['total_mw']:.3f} mW, activity pins={row['annotations']}", flush=True)
            hashes[mode] = sha256(result)
            vcd.unlink()
        return name, pins, hashes, traces

    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        entries = list(pool.map(estimate, layout["designs"]))
    data = dict(schema=2, scope=scope, architecture=layout["architecture"], stage="routed",
                inputs=inputs, sources=tag, logs={n: h for n, _, h, _ in entries},
                connected_pins={n: p for n, p, _, _ in entries}, traces={n: v for n, _, _, v in entries})
    write_csv(evidence / "power.csv", summarize(evidence, data, layout, sta))
    write_json(evidence / "manifest.json", data)
    for path in sorted(evidence.rglob("*")):
        if path.is_file():
            dest = out / path.relative_to(evidence)
            require(out in dest.resolve().parents and not dest.is_symlink(), f"Unsafe output {dest}")
            dest.parent.mkdir(exist_ok=True, parents=True)
            shutil.copyfile(path, dest)
    verify(out, layout, sta)
    print(f"POWER PASS {out}")


if __name__ == "__main__":
    main_guard(main)
