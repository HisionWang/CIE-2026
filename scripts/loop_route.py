"""Route the mapped register paths of the two-port vector execution loop."""

import argparse
from functools import lru_cache
import hashlib
import json
from pathlib import Path
import re
import shutil
import tempfile

from common import BUILD, RESULTS, main_guard, require, sha256, write_json
import equivalence
import network_route
import partition
from ppa import PHYS, execute, merge_tt, platforms, tool_versions
from sta_report import cells, is_digest, one, write_csv

TOP = "DotLoop"
FLATTEN = network_route.LIB + """
read_verilog return.v
hierarchy -check -top VFReturn
flatten
check -assert
write_json flat.json
"""


def registers(module, selectors):
    """Find the real FFs before trimming, including all 5 operands per issue port."""
    groups = {}
    for source, kind, pins in re.findall(r"set pins\((\d+),(\w+)\) \{([^}]+)\}", selectors):
        groups[kind + source] = [s.removesuffix("/CK").replace("/", ".") for s in pins.split()]
    data = {cell["connections"]["Q"][0]: name for name, cell in module["cells"].items()
            if name.startswith("pipe") and cell["type"].startswith("DFF")}
    for port in ("pipe13", "pipe15"):
        bits = [module["netnames"][f"{port}.data_src_{i}[{j}]"]["bits"][0]
                for i in range(5) for j in range(128)]
        groups[port] = [data[bit] for bit in bits]
    return groups


def extract(work):
    """Retain exactly the union of FF-to-FF combinational paths.

    Stop at the first register in each fanin cone. Other fanins become independent
    side inputs, with one input per net even when the same net feeds multiple pins.
    Do not propagate constants, merge gates, or assume a particular instruction.
    """
    module = json.loads((work / "flat.json").read_text())["modules"]["VFReturn"]
    groups = registers(module, (work / "groups.tcl").read_text())
    keep = {n for names in groups.values() for n in names}
    require(len(keep) == sum(map(len, groups.values())), "Overlapping register groups")
    gates = module["cells"]
    clk, = module["ports"]["clock"]["bits"]

    def nets(name, direction):
        gate = gates[name]
        for pin, bits in gate["connections"].items():
            if gate["port_directions"][pin] == direction:
                bit, = bits
                yield bit

    driver = {}
    for name in gates:
        for bit in nets(name, "output"):
            require(bit not in driver, "Multiple drivers")
            driver[bit] = name

    @lru_cache(None)
    def reachable(bit):
        name = driver.get(bit)
        if not name:
            return False
        if gates[name]["type"].startswith("DFF"):
            return name in keep
        # Walk all fanins, including reconvergent branches.
        if any([reachable(b) for b in nets(name, "input")]):
            keep.add(name)
            return True
        return False

    for name in sorted(keep):
        gate = gates[name]
        require(gate["type"].startswith("DFF"), f"Expected FF at {name}")
        clock, = gate["connections"]["CK"]
        if clock != clk:
            icg = driver[clock]
            require(gates[icg]["type"] == "CLKGATETST_X8"
                    and gates[icg]["connections"]["CK"] == [clk], f"Unexpected clock at {name}")
            keep.add(icg)
        reachable(gate["connections"]["D"][0])
    reachable.cache_clear()

    def rename(name):
        return name.replace(".", "_")

    groups = {k: list(map(rename, v)) for k, v in groups.items()}
    write_json(work / "registers.json", groups)
    inputs = {b for n in keep for b in nets(n, "input") if driver.get(b) not in keep}
    outputs = [gates[n]["connections"]["Q"][0] for n in sorted(keep) if n.startswith("pipe")
               and gates[n]["type"].startswith("DFF")]
    require(len(outputs) == 1280 and clk in inputs, "Missing pipe register or clock")
    wires = {b for n in keep for b in nets(n, "output")} - set(outputs)

    def signal(bit):
        if bit == clk:
            return "clock"
        if isinstance(bit, str):
            require(bit in ("0", "1"), "Undriven cell input")
            return "1'b" + bit
        return "n" + str(bit)

    ports = [signal(b) for b in sorted(b for b in inputs if isinstance(b, int))]
    results = list(map(signal, outputs))
    lines = [f"module {TOP}(" + ", ".join(ports + results) + ");"]
    lines.extend("  input " + p + ";" for p in ports)
    lines.extend("  output " + p + ";" for p in results)
    lines.extend("  wire " + signal(b) + ";" for b in sorted(wires))
    for name in sorted(keep):
        gate = gates[name]
        pins = [f".{pin}({signal(bits[0])})" for pin, bits in gate["connections"].items()]
        lines.append(f"  {gate['type']} {rename(name)} (" + ", ".join(pins) + ");")
    (work / "mapped.v").write_text("\n".join(lines) + "\nendmodule\n")
    print(f"Loop: {len(keep)}/{len(gates)} gates, {len(ports)} inputs, {len(outputs)} outputs", flush=True)
    return groups


def recipe():
    script = network_route.recipe("Scheduler_2")
    # This graph contains no tied outputs.
    return script.replace("insert_tiecells LOGIC0_X1/Z\nrepair_tie_fanout LOGIC0_X1/Z\n", "")


def implement(work, base):
    require("1'b" not in (work / "mapped.v").read_text(), "Unexpected constant input in loop")
    (work / "route.tcl").write_text(recipe())
    network_route.route(TOP, work, base, work / "cells.lib")


def arcs(arch):
    """Every feedback target, including same-port and cross-port paths."""
    pairs = [("pipe13", "mac13"), ("mac13", "products13")]
    producers = ["products13"]
    if arch == "fast":
        pairs += [("pipe13", "byte13"), ("pipe15", "byte15")]
        producers.extend(("byte13", "byte15"))
    elif arch == "pipe":
        pairs += [("pipe13", "cut13"), ("cut13", "byte13")]
        producers.append("byte13")
    return pairs + [(src, dst) for src in producers for dst in ("pipe13", "pipe15")]


def validate_groups(groups, arch, selectors):
    expected = dict(pipe13=640, pipe15=640, products13=256, mac13=543 if arch == "pipe" else 554)
    if arch == "fast":
        expected.update(byte13=19, byte15=19)
    if arch == "pipe":
        expected.update(byte13=19, cut13=66)
    require({k: len(v) for k, v in groups.items()} == expected, "Missing loop register groups")
    names = {n for group in groups.values() for n in group}
    require(len(names) == sum(expected.values()) and
            all(re.fullmatch(r"\w+", name) for name in names), "Invalid loop instance names")
    for port, kind, pins in re.findall(r"set pins\((\d+),(\w+)\) \{([^}]+)\}", selectors):
        require(groups[kind + port] == [p.removesuffix("/CK").replace("/", "_") for p in pins.split()],
                "Different FU registers from partition experiment")
    for key in ("pipe13", "pipe15"):
        require(all(name.startswith(key + "_") for name in groups[key]), "Wrong input registers")


def run_checks(work, arch, groups, stage):
    """Measure the same path groups with and without local wire parasitics."""
    lines = ["read_liberty cells.lib", f"read_verilog {stage}.v", f"link_design {TOP}",
             "source $::env(VDOT_TCL)/constraints.tcl"]
    if stage == "routed":
        lines += ["read_spef routed.spef", "set_propagated_clock [get_clocks core]"]
    for src, dst in arcs(arch):
        for name, group, pin in (("a", src, "CK"), ("b", dst, "D")):
            selection = " ".join(f"{ff}/{pin}" for ff in groups[group])
            lines.append(f"set {name} [get_pins {{{selection}}}]")
        lines.append(f'puts "ARC {src} {dst} [llength $a] [llength $b]"')
        for mode in ("max", "min"):
            lines.append(f"report_checks -from $a -to $b -path_delay {mode} "
                         "-fields {nets slew cap fanout} -digits 6")
    lines.append('puts "ARCS_DONE"')
    (work / "arcs.tcl").write_text("\n".join(lines) + "\n")
    execute(["sta", "-no_init", "-exit", "arcs.tcl"], work, stage + ".arcs", dict(
        PERIOD=network_route.PERIOD/1000, PLATFORM="nangate45", VDOT_TCL=PHYS))
    return measure_arcs(work, arch, groups, stage)


def measure_arcs(work, arch, groups, stage):
    text = (work / (stage + ".arcs")).read_text()
    blocks = text.split("\nARC ")[1:]
    require(text.endswith("ARCS_DONE\n") and "Warning:" not in text and "Error:" not in text
            and len(blocks) == len(arcs(arch)), "Incomplete loop timing")
    rows = []
    period = network_route.PERIOD
    for (src, dst), block in zip(arcs(arch), blocks, strict=True):
        header, *paths = block.split("Startpoint: ")
        require(header.strip() == f"{src} {dst} {len(groups[src])} {len(groups[dst])}"
                and len(paths) == 2, f"Unexpected path set for {src} -> {dst}")
        row = dict(stage=stage, launch=src, capture=dst, period_ps=period)
        for part, mode, label in zip(paths, ("max", "min"), ("setup", "hold"), strict=True):
            start = part.split()[0]
            end = one(r"^Endpoint: (\S+)", part, "FF endpoint")
            edges = [float(v) for v in re.findall(r" +([\d.]+)\s+clock core \(rise edge\)$", part, re.M)]
            clock = "propagated" if stage == "routed" else "ideal"
            require(start in groups[src] and end in groups[dst] and
                    part.count("(rising edge-triggered flip-flop clocked by core)") == 2 and
                    part.count(f"clock network delay ({clock})") == 2 and
                    edges == [0, period/1000 if mode == "max" else 0] and
                    "Path Type: " + mode in part and "Path Group: core" in part,
                    f"Unexpected {src} -> {dst} path")
            slack = one(r"^\s*(-?\d+\.\d+)\s+slack \(\w+\)$", part, "group slack")
            row[label + "_ps"] = round(1000 * float(slack), 3)
            row[label + "_start"], row[label + "_end"] = start, end
        rows.append(row)
    return rows


def cut_clocks(text):
    """Compare CK, E and SE and treat each gated clock as an arbitrary shared state.

    The gate type and terminal order are checked separately. No test enable or
    functional enable is tied off, even if identical across both designs.
    """
    gates = {}

    def capture(match):
        cell, name, body = match.groups()
        pins = equivalence.PIN.findall(body)
        require(name not in gates and len(pins) == 4 and set(dict(pins)) == {"CK", "E", "SE", "GCK"}
                and not equivalence.PIN.sub("", body).replace(",", "").strip(), "Bad clock gate")
        gates[name] = cell, dict(pins)
        return ""

    text = re.sub(r"^ +(CLKGATETST_X\d+) (\w+) \(([^;]+)\);", capture, text, flags=re.M)
    require(gates and "CLKGATE" not in text and "icg_state" not in text, "Missing or uncut clock gate")
    header, body = text.split(");", 1)
    header = header.replace(f"module {TOP} (", f"module {TOP}(")
    header = header.replace(f"module {TOP}(", f"module {TOP}(icg_state, icg_inputs, ")
    require("icg_state" in header, "Bad loop header")
    lines = [header + ");", f"  input [{len(gates)-1}:0] icg_state;",
             f"  output [{3*len(gates)-1}:0] icg_inputs;"]
    for i, name in enumerate(sorted(gates)):
        _, pins = gates[name]
        lines.append(f"assign {pins['GCK']} = icg_state[{i}];")
        for j, pin in enumerate(("CK", "E", "SE")):
            lines.append(f"assign icg_inputs[{3*i+j}] = {pins[pin]} ;")
    return {n: v[0] for n, v in gates.items()}, "\n".join([*lines, body])


def prove(work, report, data, row):
    folder = work / "cut"
    folder.mkdir()
    for stage in ("mapped", "routed"):
        path = work / (stage + ".v")
        data["netlists"][stage] = sha256(path)
        clocks, design = cut_clocks(path.read_text())
        require(data.setdefault("gates", clocks) == clocks, "Clock gate types or names changed")
        target = folder / path.name
        target.write_text(design)
        data["runs"].append(dict(design=TOP, stage=stage, platform="nangate45",
                                 netlist_sha256=sha256(target)))
    for d in (work / "sat", report / "equivalence"):
        d.mkdir()
    equivalence.compare(work / "sat", report / "equivalence", data, [row], {TOP: folder},
                        (work / "cells.lib").resolve(), 1)


FILES = (*network_route.FILES, "registers.json", "mapped.arcs", "routed.arcs")


def origin(directory):
    meta = partition.read(directory / "manifest.json")
    return dict(architecture=meta["architecture"], source=meta["source"], scope="loop",
                designs=[TOP], route=True, threads=4, partition=sha256(directory / "manifest.json"),
                controls={**network_route.inputs(), "loop_route.py": sha256(Path(__file__))})


def verify(path, directory):
    data = partition.read(path / "manifest.json")
    require(all(data[k] == v for k, v in origin(directory).items()), "Different loop mapping or scripts")
    meta = partition.read(directory / "manifest.json")
    require(all(data["versions"][k] == v for k, v in meta["versions"].items())
            and data["versions"]["openroad"], "Inconsistent loop tools")
    arch = data["architecture"]
    groups = partition.read(path / "registers.json")
    validate_groups(groups, arch, (directory / "groups.tcl").read_text())
    require(data["files"] == {f: sha256(path / f) for f in FILES}, "Stale loop reports")
    legal = {"vf13_ClockGate_2_integrated"}
    if arch == "fast":
        legal.update(("vf13_ClockGate_1_integrated", "vf15_ClockGate_1_integrated"))
    require(data["gates"] == dict.fromkeys(legal, "CLKGATETST_X8"), "Clock gates changed")
    signatures = equivalence.signatures(data)[TOP]
    require(len(data["runs"]) == 2 and set(signatures) == set(data["netlists"]) == {"mapped", "routed"}
            and all(is_digest(d) for d in [*signatures.values(), *data["netlists"].values()]),
            "Missing loop netlist identities")
    row = network_route.measure(TOP, path, None)
    require(row["flops"] == sum(map(len, groups.values())), "Incorrect loop FF count")
    sat = equivalence.verify(path / "equivalence", data, [row])
    require(sat["proofs"][TOP]["output_bits"] == 1280 + 3*len(legal), "Wrong loop output count")
    rows = [r for stage in ("mapped", "routed") for r in measure_arcs(path, arch, groups, stage)]
    for label in ("setup_ps", "hold_ps"):
        require(min(r[label] for r in rows if r["stage"] == "routed") >= row[label] - 0.01,
                "Arc worse than global slack")
    with tempfile.TemporaryDirectory() as tmp:
        for name, records in (("summary.csv", [row]), ("arcs.csv", rows)):
            target = Path(tmp) / name
            write_csv(target, records)
            require(target.read_bytes() == (path / name).read_bytes(), "Stale loop summary")
    print(f"LOOP PASS {arch} setup={row['setup_ps']}ps hold={row['hold_ps']}ps "
          f"area={row['routed_um2']}um² violations={row['slew_cap_violations']}")
    return dict(block=row, arcs=rows)


def publish(work, directory, out):
    require(recipe() == (work / "route.tcl").read_text(), "Different routing script")
    data = origin(directory)
    arch = data["architecture"]
    groups = partition.read(work / "registers.json")
    validate_groups(groups, arch, (directory / "groups.tcl").read_text())
    data.update(versions=tool_versions("fu", True, True), netlists={}, runs=[])
    report = work / "evidence"
    report.mkdir()
    rows = [r for stage in ("mapped", "routed") for r in run_checks(work, arch, groups, stage)]
    row = network_route.measure(TOP, work, None)
    for f in FILES:
        shutil.copyfile(work / f, report / f)
    data["files"] = {f: sha256(report / f) for f in FILES}
    prove(work, report, data, row)
    write_csv(report / "summary.csv", [row])
    write_csv(report / "arcs.csv", rows)
    write_json(report / "manifest.json", data)
    verify(report, directory)
    shutil.copytree(report, out, dirs_exist_ok=True)


def check_parent(folder, meta):
    """Verify every module embedded by partition.measure, including the unmodified bypass."""
    path = folder / "return.v"
    require(path.is_file() and all((folder / f).is_file() and sha256(folder / f) == digest
            for f, digest in meta["files"].items()), "Wrong partition directory")
    modules = {**meta["units"], **meta["flat"], **meta["parents"]}
    # partition.measure joins the standalone Yosys Verilog files with one newline.
    parts = path.read_text().removesuffix("\n" + (folder / "wrapper.v").read_text())
    offset = 0
    for name, digest in modules.items():
        end = parts.index("endmodule\n", offset) + len("endmodule\n")
        block = parts[offset:end]
        require(f"module {name}(" in block and hashlib.sha256(block.encode()).hexdigest() == digest,
                f"Different parent netlist: {name}")
        offset = end + 1
    require(offset == len(parts) + 1, "Unexpected extra netlist")


def prepare(work, folder, lib):
    (work / "cells.lib").symlink_to(lib)
    for name in ("return.v", "groups.tcl"):
        (work / name).symlink_to(folder / name)
    (work / "flatten.ys").write_text(FLATTEN)
    execute(["yosys", "-s", "flatten.ys"], work, "flat.log")
    extract(work)
    execute(["yosys", "-q", "-p", f"{network_route.LIB}; read_verilog mapped.v; "
             f"hierarchy -check -top {TOP}; check -assert; tee -o cells.json stat -liberty cells.lib -json"],
            work, "check.log")
    print(cells(work / "cells.json", TOP), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--partition", type=Path, help="Working directory printed by make partition")
    args = parser.parse_args()
    directory = RESULTS / "partition"
    meta = partition.read(directory / "manifest.json")
    route, _ = partition.ppa.verify(RESULTS / "physical" / ("fu-route-" + meta["architecture"]))
    partition.verify(directory, RESULTS / "feedback", route)
    matches = [args.partition.resolve()] if args.partition else sorted(BUILD.glob("partition-*"))
    folder = next((p for p in matches if (p / "manifest.json").is_file()
                   and partition.read(p / "manifest.json") == meta), None)
    require(folder, "Need matching partition work")
    check_parent(folder, meta)
    work = Path(tempfile.mkdtemp(dir=BUILD, prefix="dot-loop-"))
    print(f"Execution loop directory: {work}", flush=True)
    start = origin(directory)
    base, libs = platforms(["nangate45"])
    lib = work / "nangate45.lib"
    merge_tt(libs["nangate45"]["TT"], lib)
    prepare(work, folder, lib)
    implement(work, base)
    check_parent(folder, meta)
    require(start == origin(directory), "Inputs changed during loop experiment")
    publish(work, directory, RESULTS / "loop")


if __name__ == "__main__":
    main_guard(main)
