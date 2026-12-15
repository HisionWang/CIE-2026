#!/usr/bin/env python3
"""Route the vector operand cones and the complete vector scheduler at block scope."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import re
import shutil
import tempfile

import equivalence
import network_sta
from artifacts import validate_build
from common import BUILD, RESULTS, main_guard, require, sha256, write_json
from feedback import PORT
from network_sta import PERIOD
from ppa import PHYS, controls, execute, merge_tt, platforms, tool_versions
from sta_report import cells, is_digest, layout, one, timing, write_csv

TOPS = {"VFOperands": "BypassNetwork", "Scheduler_2": "Scheduler_2"}
FILES = ("cells.json", "route.log", "drc.rpt", "routed.sta", "unannotated.log")
LIB = "read_liberty -lib -ignore_miss_dir -ignore_miss_func cells.lib"
PRUNE = LIB + """
read_verilog filter.v
hierarchy -check -top VFOperands
clean -purge
check -assert
write_verilog -noattr -noexpr -nohex -nodec temp.v
"""


def operands(work, raw):
    """Keep four vector issue ports × five 128-bit sources including their real bypass state.

    Change only the output declarations and remove unused gates. No opt, abc,
    remapping, constant input constraints or new driver logic may enter this cut.
    """
    ports = PORT.findall(raw)
    selected = {n for mode, width, n in ports if mode == "output" and width == "[127:0] "
                and re.fullmatch(r"io_toExus_vf_[01]_[01]_bits_src_[0-4]", n)}
    require(len(selected) == 20, "Missing full-width vector operands")

    def header(names, body):
        return "module VFOperands(" + ", ".join(names) + ")" + body

    body = raw[raw.index(";", raw.index("module ")):]
    body = re.sub(r"^  output (?:\[\d+:0\] )?(\w+);$",
                  lambda m: m.group(0) if m[1] in selected else "", body, flags=re.M)
    keep = [n for m, w, n in ports if m == "input" or n in selected]
    (work / "filter.v").write_text(header(keep, body))
    (work / "prune.ys").write_text(PRUNE)
    execute(["yosys", "-q", "prune.ys"], work, "prune.log")
    raw = (work / "temp.v").read_text()
    ports = PORT.findall(raw)
    body = raw[raw.index(";", raw.index("module ")):]
    used = set(re.findall(r"\.\w+\((\w+)", body))
    keep = [n for m, w, n in ports if m == "output" or n in used]
    removed = {n for m, w, n in ports if n not in keep}
    require({n for m, w, n in ports if m == "output"} == selected, "Pruned a vector output")
    body = re.sub(r"^  (?:input|wire) (?:\[\d+:0\] )?(\w+);$",
                  lambda m: "" if m[1] in removed else m.group(0), body, flags=re.M)
    return header(keep, body)


def recipe(name):
    """Adapt the FU recipe for the extra pins, clock skew and routing load."""
    util, density, horizontal, vertical, pitch = {
        "VFOperands": (10, "0.24", "metal3 metal5", "metal4 metal6", 2),
        "Scheduler_2": (17, "0.32", "metal3 metal5", "metal4 metal6", 2),
    }[name]
    script = (PHYS / "route.tcl").read_text()
    for key, value in (
            ("? 25 :", f"? {util} :"), ("? 0.40 :", f"? {density} :"),
            ("metal5 -ver_layers metal6", f"{{{horizontal}}} -ver_layers {{{vertical}}} "
             f"-min_distance {pitch} -min_distance_in_tracks")):
        require(script.count(key) == 1, "Network floorplan template mismatch")
        script = script.replace(key, value)
    if name == "Scheduler_2":
        # Reify tied output buffers as legal cells and routable signal nets.
        script = script.replace("source $p/global_connect.tcl",
                                "insert_tiecells LOGIC0_X1/Z\nrepair_tie_fanout LOGIC0_X1/Z\nsource $p/global_connect.tcl")
        # High I/O count and clock skew require more than the default 20% budget.
        script = script.replace("repair_timing -hold ", "repair_timing -hold -max_buffer_percent 65 ")
        # Rebuild all guides after legalization. Incremental GRT in the locked
        # OpenROAD version crashes on orientation changes of scheduler cells.
        script = script.replace("source $here/load_repair.tcl", (PHYS / "load_repair.tcl").read_text())
        require(script.count("-start_incremental") == script.count("-end_incremental") == 2,
                "Changed incremental routing template")
        script = script.replace("global_route -start_incremental", "")
        script = script.replace("global_route -end_incremental", "global_route")
    return script


def inputs():
    return {**controls("fu", True), **network_sta.inputs(), "network_route.py": sha256(Path(__file__))}


def prepare(name, work, mapped, lib):
    work.mkdir()
    (work / "cells.lib").symlink_to(lib)
    gate = work / "mapped.v"
    if name == "VFOperands":
        gate.write_text(operands(work, mapped.read_text()))
    else:
        shutil.copyfile(mapped, gate)
    execute(["yosys", "-q", "-p", f"{LIB}; read_verilog mapped.v; hierarchy -check -top {name}; "
             "check -assert; tee -o cells.json stat -liberty cells.lib -json"], work, "check.log")
    area = cells(work / "cells.json", name)
    print(f"{name} mapped {area}", flush=True)
    (work / "route.tcl").write_text(recipe(name))


def route(name, work, base, lib):
    env = dict(TOP=name, VDOT_TCL=PHYS, PLATFORM="nangate45", PERIOD=PERIOD/1000,
               PLATFORM_DIR=base / "nangate45", LIBERTY=lib, NETLIST=work / "mapped.v",
               OMP_NUM_THREADS=4, OMP_THREAD_LIMIT=4, OPENBLAS_NUM_THREADS=1)
    execute(["openroad", "-no_init", "-no_splash", "-threads", "4", "-exit", work / "route.tcl"],
            work, "route.log", env)
    analyze(name, work, lib)


def analyze(name, work, lib):
    env = dict(TOP=name, VDOT_TCL=PHYS, PLATFORM="nangate45", PERIOD=PERIOD/1000,
               LIBERTY=lib, NETLIST=work / "routed.v", ROUTED_SPEF=work / "routed.spef")
    tcl = "forward.tcl" if name == "VFOperands" else "sta.tcl"
    execute(["sta", "-no_init", "-exit", PHYS / tcl], work, "routed.sta", env)


def measure(name, work, network):
    row = dict(top=name, design=name, period_ps=PERIOD, stage="routed")
    row.update(cells(work / "cells.json", name))
    row.update(layout((work / "route.log").read_text(), (work / "drc.rpt").stat().st_size))
    text = (work / "routed.sta").read_text()
    if name == "VFOperands":
        require(row["flops"] == 512, "Wrong VF bypass storage")
        text = network_sta.vector_paths(text, row)
    else:
        # SAT also checks these constants against the original mapped outputs.
        ties = (network / name / "ties.v").read_text()
        pins = {p for _, p in network_sta.TIE.findall(ties)}
        check = one(r"^VDOT_CHECK_BEGIN\n([\s\S]*?)^VDOT_CHECK_END$", text, "constraint check")
        lines = check.strip().splitlines()
        require(lines and lines[0] == f"Warning: There are {len(pins)+2} unconstrained endpoints."
                and sorted(s.strip() for s in lines[1:]) == sorted(pins | {"VDD", "VSS"}),
                "Unconstrained scheduler endpoints differ from mapped constants and supplies")
        text = text.replace(check, "Warning: There are 2 unconstrained endpoints.\n  VDD\n  VSS\n")
        require(cells(network / name / "cells.json", name) == cells(work / "cells.json", name),
                "Scheduler was altered before placement")
    row.update(timing(text, "nangate45", True, period_ps=PERIOD))
    rc = (work / "unannotated.log").read_text().splitlines()
    require(len(rc) == row["no_load_drivers"] + 2 and rc[-1] == "Found 0 partially unannotated drivers.",
            "Bad extraction coverage")
    row["met"] = min(row["setup_ps"], row["hold_ps"]) >= 0 and not row["slew_cap_violations"]
    return row


def origin(network):
    return dict(source=network["source"], architecture=network["architecture"], scope="network",
                designs=list(TOPS), route=True, controls=inputs(), threads=4,
                parents={k: network["blocks"][v]["netlist"] for k, v in TOPS.items()})


def verify(path, network_dir, network):
    data = json.loads((path / "manifest.json").read_text())
    require(network["wakeup"] == "1" and all(data[k] == v for k, v in origin(network).items()),
            "Network routing inputs changed")
    require(data["versions"]["yosys"] == network["versions"]["yosys"]
            and data["versions"]["sta"] == network["versions"]["sta"] and data["versions"]["openroad"],
            "Inconsistent network tools")
    require(data["files"] == {name + "/" + f: sha256(path / name / f)
            for name in TOPS for f in FILES}, "Modified network route evidence")
    signatures = equivalence.signatures(data)
    require(len(data["runs"]) == 2 * len(TOPS) and all(set(r) == {"mapped", "routed"}
            and all(map(is_digest, r.values())) for r in signatures.values())
            and signatures["Scheduler_2"]["mapped"] == data["parents"]["Scheduler_2"],
            "Network netlist identity mismatch")
    rows = [measure(t, path / t, network_dir) for t in TOPS]
    sat = equivalence.verify(path / "equivalence", data, rows)
    require(sat["proofs"]["VFOperands"]["output_bits"] == 20 * 128, "Wrong VF output count")
    with tempfile.TemporaryDirectory() as temp:
        target = Path(temp) / "summary.csv"
        write_csv(target, rows)
        require(target.read_bytes() == (path / "summary.csv").read_bytes(), "Stale route summary")
    for row in rows:
        print("NETWORK ROUTE {top} setup={setup_ps}ps hold={hold_ps}ps "
              "violations={slew_cap_violations} area={routed_um2}um²".format(**row))
    return rows


def publish(work, paths, lib, network_dir, network, out):
    data = origin(network)
    data["versions"] = tool_versions("fu", True, True)
    data["files"], data["runs"] = {}, []
    report = work / "evidence"
    report.mkdir()
    rows = []
    for name, folder in paths.items():
        dest = report / name
        dest.mkdir()
        for f in FILES:
            shutil.copyfile(folder / f, dest / f)
            data["files"][name + "/" + f] = sha256(dest / f)
        rows.append(measure(name, dest, network_dir))
        for stage in ("mapped", "routed"):
            data["runs"].append(dict(design=name, stage=stage, platform="nangate45",
                                     netlist_sha256=sha256(folder / (stage + ".v"))))
    for d in (work / "sat", report / "equivalence"):
        d.mkdir()
    equivalence.compare(work / "sat", report / "equivalence", data, rows, paths, lib, 2)
    write_csv(report / "summary.csv", rows)
    write_json(report / "manifest.json", data)
    verify(report, network_dir, network)
    shutil.copytree(report, out, dirs_exist_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mapped", type=Path, help="Work directory printed by make network-sta")
    args = parser.parse_args()
    network_dir = RESULTS / "network"
    network, _ = network_sta.verify(network_dir, validate_build("emu"))
    require(network["wakeup"] == "1", "VF forwarding is disabled in this core")
    candidates = [args.mapped] if args.mapped else sorted(BUILD.glob("network-*"))
    parent = next((p for p in candidates if all((p / top / "mapped.v").is_file() and
                   sha256(p / top / "mapped.v") == record["netlist"]
                   for top, record in network["blocks"].items())), None)
    require(parent, "Need matching netlists from make network-sta")
    base, libs = platforms(["nangate45"])
    work = Path(tempfile.mkdtemp(dir=BUILD, prefix="route-vf-"))
    print(f"Network implementation directory: {work}", flush=True)
    lib = work / "cells.lib"
    merge_tt(libs["nangate45"]["TT"], lib)
    paths = {n: work / n for n in TOPS}
    start = inputs()

    def implement(name):
        folder = paths[name]
        prepare(name, folder, parent / TOPS[name] / "mapped.v", lib)
        route(name, folder, base, lib)

    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(implement, TOPS))
    require(start == inputs(), "Network routing inputs changed during execution")
    publish(work, paths, lib, network_dir, network, RESULTS / "network-route")


if __name__ == "__main__":
    main_guard(main)
