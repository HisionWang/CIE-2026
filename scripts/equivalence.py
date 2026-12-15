#!/usr/bin/env python3
"""Use the Nangate Liberty functions and Yosys SAT to check OpenROAD rewrites."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import tempfile

from common import BUILD, RESULTS, main_guard, require, sha256, write_json
from ppa import LOCK, PHYS, execute, verify as verify_ppa
from sta_report import is_digest, one

FLOW = PHYS / "equivalence.ys"
FF = re.compile(r"^ +(DFFR?)_X[12] (\w+) \(([^;]+)\);", re.M)
PIN = re.compile(r"\.(\w+)\(([^()]+)\)")
PORT = re.compile(r"^ +(input|output) +(?:\[(\d+):0\] +)?(\w+);", re.M)
SUCCESS = "SAT proof finished - no model found: SUCCESS!"


def cut(text, top, role):
    """Cut every state element by instance name, preserving CK, RN, D and both outputs.

    This flow does not retime or add registers. It can change drive strength
    within DFF_X1/X2 and DFFR_X1/X2. Fail closed on different storage cells,
    missing pins, power ports used as logic, or a non-identical register set.
    """
    storage = {}

    def capture(match):
        kind, name, body = match.groups()
        pins = PIN.findall(body)
        expected = {"D", "CK", "Q", "QN"} | ({"RN"} if kind == "DFFR" else set())
        require(len(pins) == len(expected) and set(dict(pins)) == expected and name not in storage
                and not PIN.sub("", body).replace(",", "").strip(), f"Unexpected register {name}")
        storage[name] = (kind, dict(pins))
        return ""

    design = FF.sub(capture, text)
    require(storage and not re.search(r"\b\w*(?:DFF|LATCH|DLH|DLL)\w*_X\d+\b", design),
            "Unsupported, missing or uncut sequential cell")
    if role == "gate":
        design = re.sub(r",\s+(?:VSS,\s+VDD|VDD,\s+VSS)\);", ");", design)
        design = re.sub(r"^ +inout (?:VSS|VDD);$", "", design, flags=re.M)
        require(not re.search(r"\b(?:VSS|VDD)\b", design), "Power ports have logical loads")
    ports = {name: (kind, int(msb or 0) + 1) for kind, msb, name in PORT.findall(design)}
    require(len(ports) == len(re.findall(r"^ *(?:input|output|inout)\b", design, re.M))
            and "clock" in ports and any(k == "output" for k, _ in ports.values()),
            "Missing or unsupported port declaration")
    require(design.count("endmodule") == 1 and not re.search(r"\d+'[bhd][01_]*[xz]", design, re.I),
            "Unresolved hierarchy or unknown constants")
    header, body = design.split(");", 1)
    header, hits = re.subn(rf"^module {top}\s*\(", f"module {role} (state, din, clocks, resets, ",
                            header, flags=re.M)
    require(hits == 1, "Wrong comparison top")
    size = len(storage)
    out = [header + ");", f"input [{size-1}:0] state;", f"output [{size-1}:0] din, clocks, resets;"]
    names = {}
    for i, (name, (kind, pins)) in enumerate(sorted(storage.items())):
        names[name] = kind
        # Keep whitespace after an escaped Verilog identifier.
        rn = pins.get("RN", "1'b1")
        out.extend([f"assign {pins['Q']} = state[{i}];", f"assign {pins['QN']} = ~state[{i}];",
                    f"assign din[{i}] = {pins['D']} ;", f"assign clocks[{i}] = {pins['CK']} ;",
                    f"assign resets[{i}] = {rn} ;"])
    return ports, names, "\n".join([*out, body])


def signatures(route):
    return {name: {r["stage"]: r["netlist_sha256"] for r in route["runs"]
                   if r["design"] == name and r["platform"] == "nangate45"}
            for name in route["designs"]}


def library():
    lock = json.loads(LOCK.read_text())
    return lock["files"][lock["libraries"]["nangate45"]["TT"][0]]


def verify(directory, route, sta):
    info = json.loads((directory / "manifest.json").read_text())
    require(info["source"] == route["source"] and info["architecture"] == route["architecture"]
            and route["route"] and info["inputs"] == signatures(route)
            and info["proofs"].keys() == set(route["designs"]) and info["library"] == library()
            and info["flow"] == sha256(FLOW) and info["cut"] == sha256(Path(__file__)),
            "Different netlists, library or equivalence method")
    flops = {r["design"]: r["flops"] for r in sta if r["stage"] == "routed"}
    for name, record in info["proofs"].items():
        path = directory / f"{name}.log"
        log = path.read_text()
        require(record["states"] == flops[name] > 0 and
                all(record[k] > 0 for k in ("input_bits", "output_bits"))
                and all(is_digest(record[k]) for k in ("matching", "gold", "gate")) and
                not path.is_symlink() and record["log"] == sha256(path)
                and log.count(SUCCESS) == 1 and "Warning:" not in log and "ERROR:" not in log and
                route["versions"]["yosys"] in log, f"Missing or failed SAT check for {name}")
        for top in ("gold", "gate"):
            counts = one(rf"^=== {top} ===[\s\S]*?Number of cells:\s+(\d+)", log, "cell count")
            require(int(counts) > 0, "Empty equivalence input")
        require(log.count("Import proof-constraint: \\trigger = 1'0") == 1 and
                log.count("Found and reported 0 problems.") >= 2, "Wrong SAT property or unchecked netlist")
    print(f"EQUIVALENCE PASS {info['architecture']} designs={len(flops)} state_bits={sum(flops.values())}")
    return info


def compare(work, report, route, sta, paths, lib, jobs):
    """Check every retained register and every output of a routed design."""
    require(sha256(lib) == library(), "Unexpected Liberty file")
    inputs = signatures(route)

    def prove(name):
        top = name if route["scope"] != "slice" else "VDotSlice"
        wd = work / name
        wd.mkdir()
        (wd / "cells.lib").symlink_to(lib)
        shutil.copyfile(FLOW, wd / "compare.ys")
        item = {}
        for stage, role in (("mapped", "gold"), ("routed", "gate")):
            raw = (paths[name] / (stage + ".v")).read_bytes()
            require(hashlib.sha256(raw).hexdigest() == inputs[name][stage], "Changed gate netlist")
            ports, storage, design = cut(raw.decode(), top, role)
            fingerprint = hashlib.sha256(json.dumps([ports, storage], sort_keys=True).encode()).hexdigest()
            require(item.setdefault("matching", fingerprint) == fingerprint,
                    "Ports or registers changed after physical implementation")
            item["states"] = len(storage)
            for kind in ("input", "output"):
                item[kind + "_bits"] = sum(w for direction, w in ports.values() if direction == kind)
            file = wd / (role + ".v")
            file.write_text(design)
            item[role] = sha256(file)
        execute(["yosys", "compare.ys"], wd, "compare.log")
        target = report / f"{name}.log"
        shutil.copyfile(wd / "compare.log", target)
        item["log"] = sha256(target)
        print(f"SAT {name} states={item['states']} outputs={item['output_bits']}", flush=True)
        return item

    with ThreadPoolExecutor(max_workers=jobs) as pool:
        proofs = dict(zip(route["designs"], pool.map(prove, route["designs"]), strict=True))
    write_json(report / "manifest.json", dict(source=route["source"], architecture=route["architecture"],
               inputs=inputs, library=library(), flow=sha256(FLOW), cut=sha256(Path(__file__)), proofs=proofs))
    verify(report, route, sta)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--physical", type=Path, required=True, help="Work directory from route or fu-route")
    parser.add_argument("--jobs", type=int, default=int(os.environ.get("PPA_JOBS", "2")))
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    base = args.physical.resolve()
    route, sta = verify_ppa(base / "evidence")
    require(args.jobs > 0 and route["route"] and sha256(base / "nangate45.lib") == library(),
            "Need routed Nangate45 netlists and the locked library")
    tag = "equivalence" if route["scope"] == "slice" else "fu-equivalence-" + route["architecture"]
    directory = args.out or RESULTS / "physical" / tag
    BUILD.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(dir=BUILD, prefix=tag+"-"))
    print(f"Equivalence work directory: {work}", flush=True)
    report = work / "evidence"
    report.mkdir()
    paths = {name: base / name / "nangate45" for name in route["designs"]}
    compare(work, report, route, sta, paths, base / "nangate45.lib", args.jobs)
    directory.mkdir(parents=True, exist_ok=True)
    for file in report.iterdir():
        shutil.copyfile(file, directory / file.name)


if __name__ == "__main__":
    main_guard(main)
