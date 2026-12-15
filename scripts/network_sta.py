#!/usr/bin/env python3
"""Measure vector scheduling and bypass cost for both the old core and the new designs."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import re
import shutil
import tempfile

from apply_patches import check_sources
from artifacts import source_id, validate_build
from common import (ARCHITECTURES, BUILD, RESULTS, XS, architecture, main_guard,
                    require, sha256, wakeup, write_json)
from ppa import (LOCK, PHYS, controls, execute, hierarchy, map_design, merge_tt,
                 platforms, tool_versions)
from sta_report import NUMBER, PERIOD_PS, cells, is_digest, one, timing, write_csv

TOPS = {"BypassNetwork": "inner_bypassNetwork", "Scheduler_2": "inner_vfScheduler"}
PERIOD = PERIOD_PS["fu"]["nangate45"]
TIE = re.compile(r"  BUF_X1 \w+ \(\n    \.A\(1'b([01])\),\n    \.Z\(([^()]+)\)\n  \);")


def original_network():
    ref = json.loads((PHYS / "original-network.json").read_text())
    require(ref["source"] == json.loads((PHYS / "original.json").read_text())["commit"]
            and ref["modules"].keys() == TOPS.keys(), "Wrong baseline network lock")
    return ref


def inputs():
    return dict(controls("fu", False), **{"forward.tcl": sha256(PHYS / "forward.tcl"),
                                          LOCK.name: sha256(LOCK)})


def vector_paths(text, row):
    text, sep, paths = text.partition("VECTOR_PATH forward\n")
    require(sep and paths.endswith("VECTOR_PATH_END\n") and "Warning:" not in paths and
            "Error:" not in paths, "Missing vector bypass timing")
    pieces = paths.split("VECTOR_PATH select\n")
    require(len(pieces) == 2, "Missing vector selector path")
    for label, report, source in zip(("forward", "select"), pieces,
                                     ("io_fromExus_vf_", "io_fromDataPath_vf_"), strict=True):
        start = one(r"^Startpoint: (\S+)", report, "vector startpoint")
        end = one(r"^Endpoint: (\S+)", report, "vector endpoint")
        require(start.startswith(source) and end.startswith("io_toExus_vf_"),
                f"Path outside vector network: {start}, {end}")
        slack = float(one(r"^\s*" + NUMBER + r"\s+slack \(\w+\)$", report, "vector slack"))
        row[label + "_setup_ps"] = round(slack * 1000, 6)
    return text


def measure(directory, top, enabled):
    """Only exempt output bits proved constant by their actual tie buffers.

    Unused bits of one-hot opcodes and interface padding are tied off by
    synthesis. Preserve the original check_setup warning and every tie cell.
    """
    text = (directory / "report.sta").read_text()
    tied = (directory / "ties.v").read_text()
    require(not TIE.sub("", tied).strip(), "Malformed tie-cell evidence")
    ties = [name for _, name in TIE.findall(tied)]
    check = one(r"^VDOT_CHECK_BEGIN\n([\s\S]*?)^VDOT_CHECK_END$", text, "constraint check")
    lines = check.strip().splitlines()
    if lines:
        require(lines[0] == f"Warning: There are {len(ties)} unconstrained endpoints." and
                len(ties) == len(set(ties)) and sorted(ties) == sorted(s.strip() for s in lines[1:]),
                "A real endpoint in the scheduler or bypass network is unconstrained")
        text = text.replace(check, "", 1)
    else:
        require(not ties, "Unverified tied pins")
    row = dict(top=top, period_ps=PERIOD, constant_endpoints=len(ties))
    if top == "BypassNetwork" and enabled:
        text = vector_paths(text, row)
    row.update(cells(directory / "cells.json", top))
    row.update(timing(text, "nangate45", False, period_ps=PERIOD))
    return row


def verify(directory, emu=None):
    data = json.loads((directory / "manifest.json").read_text())
    original = data["architecture"] == "original"
    if original:
        ref = original_network()
        require(data["source"] == ref["source"] and data["wakeup"] == "0" and
                {k: v["modules"] for k, v in data["blocks"].items()} == ref["modules"],
                "Network STA does not use the pinned original RTL")
    else:
        require(data["architecture"] in ARCHITECTURES and data["wakeup"] in ("0", "1") and
                data["source"] == source_id("emu"), "Unrecognized network configuration")
    require(data["inputs"] == inputs() and
            set(data["blocks"]) == TOPS.keys(), "Network STA inputs changed")
    if emu:
        require(all(data[k] == emu[k] for k in ("architecture", "wakeup")),
                "Network and core use different configurations")
    rows = []
    for top in TOPS:
        record = data["blocks"][top]
        folder = directory / top
        require(record["files"] == {name: sha256(folder / name)
                for name in ("cells.json", "report.sta", "ties.v")} and
                is_digest(record["netlist"]) and top in record["modules"] and
                all(is_digest(h) for h in record["modules"].values()) and
                (emu is None or emu["rtl"][top] == record["modules"][top]),
                f"Network evidence changed: {top}")
        rows.append(measure(folder, top, data["wakeup"] == "1"))
    with tempfile.TemporaryDirectory() as temp:
        target = Path(temp) / "summary.csv"
        write_csv(target, rows)
        require(target.read_bytes() == (directory / "summary.csv").read_bytes(),
                "Network summary is stale")
    print(f"NETWORK PASS {data['architecture']} wakeup={data['wakeup']} " +
          " ".join(f"{r['top']}={r['mapped_um2']:.3f}um²" for r in rows))
    return data, rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--original-rtl", type=Path, help="Measure the pre-change core")
    args = parser.parse_args()
    if args.original_rtl:
        arch, enabled, rtl, emu = "original", False, args.original_rtl.resolve(), None
        ref = original_network()
        source_hash = ref["source"]
        require(ref["modules"] == {t: {m: sha256(rtl / f"{m}.sv") for m in hierarchy(rtl, t)}
                for t in TOPS}, "Unexpected pre-change network hierarchy")
    else:
        check_sources()
        emu = validate_build("emu")
        arch, enabled, rtl = architecture(), wakeup() == "1", XS / "build/rtl"
        source_hash = source_id("emu")
    backend = (rtl / "Backend.sv").read_text()
    BUILD.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(dir=BUILD, prefix="network-"))
    out = RESULTS / ("original/network" if args.original_rtl else "network")
    out.mkdir(parents=True, exist_ok=True)
    (out / "manifest.json").unlink(missing_ok=True)
    print(f"Network work directory: {work}", flush=True)
    _, libs = platforms(["nangate45"])
    merge_tt(libs["nangate45"]["TT"], work / "cells.lib")
    meta = dict(architecture=arch, wakeup=str(int(enabled)), source=source_hash, inputs=inputs(),
                versions=tool_versions("fu", True, False))

    def map_one(top):
        require(re.findall(rf"^\s*{top}\s+(\w+)\s*\(", backend, re.M) == [TOPS[top]],
                "Unexpected vector scheduler or bypass instance count")
        folder, evidence = work / top, out / top
        folder.mkdir()
        evidence.mkdir(exist_ok=True)
        (folder / "cells.lib").symlink_to(work / "cells.lib")
        modules = hierarchy(rtl, top)
        design = folder / "source.sv"
        design.write_text("\n".join(modules.values()) + "\n")
        map_design(design, top, folder, "nangate45", PHYS)
        net = folder / "mapped.v"
        script = "forward.tcl" if top == "BypassNetwork" and enabled else "sta.tcl"
        env = dict(TOP=top, VDOT_TCL=PHYS, PLATFORM="nangate45", PERIOD=PERIOD / 1000,
                   LIBERTY=folder / "cells.lib", NETLIST=net)
        execute(["sta", "-no_init", "-exit", PHYS / script], folder, "report.sta", env)
        for name in ("cells.json", "report.sta"):
            shutil.copyfile(folder / name, evidence / name)
        ties = "".join(m.group(0) + "\n" for m in TIE.finditer(net.read_text()))
        (evidence / "ties.v").write_text(ties)
        return dict(modules={name: sha256(rtl / f"{name}.sv") for name in modules},
                    netlist=sha256(net), files={name: sha256(evidence / name)
                    for name in ("cells.json", "report.sta", "ties.v")})

    with ThreadPoolExecutor(max_workers=2) as pool:
        meta["blocks"] = dict(zip(TOPS, pool.map(map_one, TOPS), strict=True))
    write_csv(out / "summary.csv", [measure(out / t, t, enabled) for t in TOPS])
    write_json(out / "manifest.json", meta)
    verify(out, emu)


if __name__ == "__main__":
    main_guard(main)
