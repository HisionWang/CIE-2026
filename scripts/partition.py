#!/usr/bin/env python3
"""Measure hierarchical execution paths using the exact FU gates passed to OpenROAD.

The normal feedback run maps all logic within each parent together. Here only
the parent glue is resynthesized, preserving VIAluFix and VIMacU boundaries.
The bypass and pipeline netlists, top-level wiring, libraries, budgets and
STA path selectors are held fixed.
"""

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import re
import shutil
import tempfile

from apply_patches import check_sources
from artifacts import validate_build
from common import BUILD, RESULTS, XS, architecture, main_guard, require, sha256, write_json
import feedback
import network_sta
import parent_check
import ppa
from ppa import PHYS, UNITS, execute, hierarchy, tool_versions
from sta_report import is_digest, write_csv

PARENTS = {"ExeUnit_13": ("VIAluFix", "VIMacU"), "ExeUnit_15": ("VIAluFix",)}
FILES = ("groups.tcl", "feedback.sta", "wrapper.v")


def control():
    return {**feedback.controls(), "partition.py": sha256(Path(__file__))}


def read(path):
    return json.loads(path.read_text())


def mapped_inputs(route):
    return {r["top"]: r["netlist_sha256"] for r in route["runs"]
            if r["stage"] == "mapped" and r["platform"] == "nangate45"}


def inputs(flat, route):
    arch = flat["architecture"]
    require(arch == route["architecture"] and flat["source"] == route["source"]
            and route["scope"] == "fu" and set(mapped_inputs(route)) == set(UNITS),
            "Parent and physical runs disagree")
    for top, children in PARENTS.items():
        for child in children:
            require(all(flat["modules"][top].get(k) == v for k, v in route["modules"][child].items()),
                    f"Different {child} RTL in {top}")
    return dict(architecture=arch, controls=control(), flat=flat["mapped"],
                source=flat["source"], units=mapped_inputs(route), versions=flat["versions"])


def groups(arch, gates):
    """Select the same sequential boundaries by signal name, relative to each FU."""
    mac = feedback.FF.findall(gates["VIMacU"])
    pins = {}

    def select(group, port, inst, flops, pattern, expected):
        regs = [name for name, net in flops if re.fullmatch(pattern, net)]
        require(len(set(regs)) == len(regs) == expected, f"Wrong {group} register count")
        pins[port, group] = [f"vf{port}/{inst}/{n}/CK" for n in regs]

    select("mac", "13", "Vimac", mac, r"vimacs_[01]\..+", 543 if arch == "pipe" else 554)
    select("products", "13", "Vimac", mac, r"fold\.io_products\[\d+\]", 256)
    if arch == "fast":
        alu = feedback.FF.findall(gates["VIAluFix"])
        for port in ("13", "15"):
            select("byte", port, "VialuFix", alu, r"dot\.io_vd\[\d+\]", 19)
    elif arch == "pipe":
        select("byte", "13", "Vimac", mac, r"byteResult_dot\.io_vd\[\d+\]", 19)
        select("cut", "13", "Vimac", mac, r"byteResult_dot\.result_r(?:_\d+)?", 66)
    return "".join(f"set pins({src},{mode}) {{{' '.join(bits)}}}\n"
                   for (src, mode), bits in pins.items())


def prepare(top, folder, lib, rtl):
    folder.mkdir()
    (folder / "cells.lib").symlink_to(lib)
    modules = hierarchy(rtl, top)
    if "ClockGate" in modules:
        modules["ClockGate"] = (PHYS / "clockgate.v").read_text()
    file = folder / "source.sv"
    file.write_text("\n".join(modules.values()) + "\n")
    with (folder / "dut.v").open("w") as stream:
        execute(["sv2v", "-DSYNTHESIS", file], folder, "sv2v.log", stdout=stream)
    params = ppa.CONFIG["nangate45"]
    mapper = "read_liberty -lib -ignore_miss_dir -ignore_miss_func cells.lib\n"
    mapper += (PHYS / "map.ys").read_text().replace("-noabc", "-noabc -noshare")
    command = "read_verilog dut.v\nblackbox " + " ".join(PARENTS[top])
    (folder / "map.ys").write_text(mapper.format(read=command, top=top, **params))
    (folder / "abc.constr").write_text("set_driving_cell {driver}\nset_load {load}\n".format(**params))
    (folder / "mapper.abc").write_text((PHYS / "mapper.abc").read_text().format(**params))


def measure(work, base, physical, flat, lib):
    arch = flat["architecture"]
    mapped = {}
    for top, digest in flat["mapped"].items():
        require(sha256(base / top / "mapped.v") == digest, "Different flattened feedback work")
        path = (work if top in PARENTS else base) / top / "mapped.v"
        mapped[top] = path.read_text()
        for child in PARENTS.get(top, ()):
            require(len(re.findall(rf"^  {child} \w+ \(", mapped[top], re.M)) == 1,
                    f"Missing preserved {child} instance in {top}")
    gates = {t: (physical / t / "nangate45/mapped.v").read_text() for t in UNITS}
    shell = feedback.wrapper(feedback.wiring(XS / "build/rtl", feedback.blocks(arch)),
                             mapped, feedback.blocks(arch))
    require(shell == (base / "wrapper.v").read_text(), "Parent port connections changed")
    (work / "wrapper.v").write_text(shell)
    (work / "return.v").write_text("\n".join([*gates.values(), *mapped.values(), shell]))
    (work / "groups.tcl").write_text(groups(arch, gates))
    env = dict(LIBERTY=lib, PERIOD=feedback.PERIOD/1000, PLATFORM="nangate45", VDOT_TCL=PHYS)
    execute(["sta", "-no_init", "-exit", PHYS / "feedback.tcl"], work, "feedback.sta", env)
    return feedback.measure(work / "feedback.sta", arch)


def verify(directory, flat_dir, route):
    flat = read(flat_dir / "manifest.json")
    meta = read(directory / "manifest.json")
    require(all(meta[k] == v for k, v in inputs(flat, route).items())
            and set(meta["parents"]) == set(PARENTS) and all(map(is_digest, meta["parents"].values()))
            and all(meta["parents"][k] != flat["mapped"][k] for k in PARENTS)
            and meta["files"] == {f: sha256(directory / f) for f in FILES}
            and meta["files"]["wrapper.v"] == flat["files"]["wrapper.v"], "Changed partition inputs")
    rows = feedback.measure(directory / "feedback.sta", meta["architecture"])
    single = feedback.measure(flat_dir / "feedback.sta", meta["architecture"])
    fields = ("producer", "consumer", "group", "period_ps", "launch_bits", "capture_bits")
    require([[r[k] for k in fields] for r in rows] == [[r[k] for k in fields] for r in single],
            "Different register groups in hierarchical run")
    with tempfile.TemporaryDirectory() as tmp:
        output = Path(tmp) / "summary.csv"
        write_csv(output, rows)
        require(output.read_bytes() == (directory / "summary.csv").read_bytes(),
                "Stale hierarchical path summary")
    print(f"PARTITION PASS {meta['architecture']} groups={len(rows)} "
          f"min_setup={min(r['setup_ps'] for r in rows)}ps min_hold={min(r['hold_ps'] for r in rows)}ps")
    return rows


def publish(work, flat_dir, route, starting, out, rows):
    meta = inputs(read(flat_dir / "manifest.json"), route)
    require(meta == starting, "Hierarchy inputs changed during mapping")
    meta["parents"] = {t: sha256(work / t / "mapped.v") for t in PARENTS}
    meta["files"] = {f: sha256(work / f) for f in FILES}
    write_json(work / "manifest.json", meta)
    write_csv(work / "summary.csv", rows)
    verify(work, flat_dir, route)
    out.mkdir(parents=True, exist_ok=True)
    (out / "manifest.json").unlink(missing_ok=True)
    for name in [*FILES, "summary.csv", "manifest.json"]:
        shutil.copyfile(work / name, out / name)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--physical", type=Path, required=True, help="Work directory printed by make fu-route")
    parser.add_argument("--feedback", type=Path, help="Matching work directory from make feedback")
    args = parser.parse_args()
    check_sources()
    core = validate_build("emu")
    parents = parent_check.verify(RESULTS / "parents", core["rtl"])
    network, _ = network_sta.verify(RESULTS / "network", core)
    flat_dir = RESULTS / "feedback"
    feedback.verify(flat_dir, parents, network)
    flat = read(flat_dir / "manifest.json")
    physical = args.physical.resolve()
    route, _ = ppa.verify(physical / "evidence")
    starting = inputs(flat, route)
    candidates = [args.feedback.resolve()] if args.feedback else sorted(BUILD.glob("feedback-*"))
    base = next((p for p in candidates if all((p / t / "mapped.v").is_file()
                 and sha256(p / t / "mapped.v") == v for t, v in flat["mapped"].items())), None)
    require(base is not None and architecture() == starting["architecture"], "Need matching feedback work")
    work = Path(tempfile.mkdtemp(dir=BUILD, prefix="partition-"))
    print(f"Partition work directory: {work}", flush=True)
    lib = base / "nangate45.lib"

    def check():
        require(sha256(lib) == sha256(physical / "nangate45.lib") and
                tool_versions("fu", True, False) == starting["versions"] and
                all(sha256(physical / t / "nangate45/mapped.v") == v for t, v in starting["units"].items()),
                "Physical inputs changed or tools differ")

    def implement(top):
        folder = work / top
        prepare(top, folder, lib, XS / "build/rtl")
        execute(["yosys", "-s", "map.ys"], folder, "map.log")

    check()
    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(implement, PARENTS))
    rows = measure(work, base, physical, flat, lib)
    check()
    publish(work, flat_dir, route, starting, RESULTS / "partition", rows)


if __name__ == "__main__":
    main_guard(main)
