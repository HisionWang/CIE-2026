"""Probe mapped cross-unit feedback using the real FIRRTL interconnect."""

from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import re
import shutil
import tempfile

from apply_patches import check_sources
from artifacts import source_id, validate_build
from common import (ARCHITECTURES, BUILD, RESULTS, XS, architecture, main_guard, require,
                    sha256, wakeup, write_json)
from ppa import (LOCK, PHYS, execute, hierarchy, map_design, merge_tt, platforms, tool_versions)
from sta_report import NUMBER, PERIOD_PS, is_digest, one, write_csv

PERIOD = PERIOD_PS["fu"]["nangate45"]
PORT = re.compile(r"^  (input|output) (\[\d+:0\] )?(\w+);$", re.M)
FF = re.compile(r"^  DFF\w+ (\w+) \(\n[^;]+?\.Q\(\\([^ ]+) ", re.M)


def blocks(arch):
    return dict(bypass="BypassNetwork", pipe13="NewPipelineConnectPipe_13",
                pipe15="NewPipelineConnectPipe_13" if arch == "fast" else "NewPipelineConnectPipe_15",
                vf13="ExeUnit_13", vf15="ExeUnit_15")


def connections(source, module, instance):
    raw = one(rf"^\s+{module}\s+{instance}\s*\(([\s\S]*?)^  \);$", source, module + " " + instance)
    return dict(re.findall(r"\.(\w+)\s*\(\s*(\w+|1'h1)\s*\)", raw))


def wiring(rtl, units):
    """Trace generated direct net connections, following ExuBlock's instance bindings."""
    block = (rtl / "ExuBlock_2.sv").read_text()
    backend = (rtl / "Backend.sv").read_text()
    vf = connections(backend, "ExuBlock_2", "inner_vfExuBlock")
    nets = dict(bypass=connections(backend, units["bypass"], "inner_bypassNetwork"))
    for idx, tag in enumerate(("13", "15")):
        suffix = "_2" if idx else ""
        p = nets["pipe" + tag] = connections(backend, units["pipe" + tag],
                                             "inner_bypassNetwork2vfExuBlock" + suffix)
        pins = connections(block, units["vf" + tag], "exus" + suffix)
        v = nets["vf" + tag] = {pin: vf.get(wire, wire) for pin, wire in pins.items()}
        b = nets['bypass']
        for name in ["valid", *(f"bits_src_{i}" for i in range(5))]:
            require(b[f"io_toExus_vf_{idx}_0_{name}"] == p["io_in_" + name] and
                    p["io_out_" + name] == v["io_in_" + name], "Broken vector launch chain")
        require(b[f"io_fromExus_vf_{idx}_0_bits_data"] == v["io_out_bits_data_0"] and
                b[f"io_fromExus_vf_{idx}_0_valid"] == v["io_out_valid"] and
                v["io_out_ready"] == "1'h1", "Wrong vector feedback signals")
    return nets


def wrapper(links, mapped, units):
    """Watch the data path; leave external controls and unrelated interfaces at the boundary."""
    nets = defaultdict(list)
    instances = []
    for inst, top in units.items():
        args = []
        ports = PORT.findall(mapped[top])
        require(ports, f"No ports on {top}")
        for mode, width, pin in ports:
            wire = links[inst].get(pin, "")
            # Stitch only direct producer/sink connections present in this cut.
            if wire != "1'h1":
                if not wire.startswith(("_inner_bypassNetwork", "_inner_vfExuBlock")) and wire not in ("clock", "reset"):
                    wire = inst + "_" + pin
                nets[wire].append((mode, width))
            args.append(f"    .{pin}({wire})")
        instances.append(f"  {top} {inst} (\n" + ",\n".join(args) + "\n  );")
    header, signals = [], []
    for wire, pins in nets.items():
        drivers = sum(1 for m, _ in pins if m == "output")
        width = pins[0][1]
        require(drivers <= 1 and all(n == width for _, n in pins), f"Inconsistent net {wire}")
        mode = "input" if drivers == 0 else "output" if len(pins) == 1 else "wire"
        if mode != "wire":
            header.append(wire)
        signals.append(f"  {mode} {width}{wire};")
    return ("module VFReturn(\n  " + ",\n  ".join(header) + "\n);\n" +
            "\n".join(signals + instances) + "\nendmodule\n")


def controls():
    paths = [PHYS / name for name in ("clockgate.v", "feedback.tcl", "constraints.tcl",
                                       "mapper.abc", "map.ys")]
    return {p.name: sha256(p) for p in [*paths, LOCK, Path(__file__)]}


def groups(arch):
    for source in ("13", "15"):
        yield source, "all", 128
        if arch == "fast" or (arch == "pipe" and source == "13"):
            yield source, "byte", 19
        if source == "13":
            yield source, "products", 256


def identify(arch, mapped):
    """Identify launch flops by RTL nets, never by unstable numeric cell indices."""
    tags = dict(products="Vimac._vimacs_{}_io_products",
                byte="VialuFix._dot_io_vd" if arch == "fast" else "Vimac._byteResult_dot_io_vd")
    pins = {}
    for src, mode, count in groups(arch):
        if mode == "all":
            continue
        registers = FF.findall(mapped[f"ExeUnit_{src}"])
        flops = {net: name for name, net in registers}
        wanted = [f"{tags[mode].format(i // 128)}[{i % 128}]" for i in range(count)]
        require(all(n in flops for n in wanted), f"Cannot identify launch flops for {src}/{mode}")
        pins[src, mode] = [f"vf{src}/{flops[n]}/CK" for n in wanted]
    # Capture every internal named register in the two MAC tiles, including
    # mode bits. Exclude their 256 product outputs (a separate group above).
    regs = FF.findall(mapped["ExeUnit_13"])
    mac = [n for n, net in regs if re.match(r"Vimac\.vimacs_[01]\.", net)]
    require(len(set(mac)) == len(mac) > 400, "Missing internal MAC registers")
    pins["13", "mac"] = [f"vf13/{n}/CK" for n in mac]
    if arch == "pipe":
        cut = [n for n, net in regs if re.fullmatch(r"Vimac\.byteResult_dot\.result_r(?:_\d+)?", net)]
        require(len(set(cut)) == len(cut) == 66, "Missing Booth intermediate registers")
        pins["13", "cut"] = [f"vf13/{n}/CK" for n in cut]
    return "".join(f"set pins({src},{mode}) {{{' '.join(bits)}}}\n"
                   for (src, mode), bits in pins.items())


def measure(path, arch):
    text = path.read_text()
    text, sep, pipeline = text.partition("\nFEEDBACK_END\n")
    require(sep and pipeline.endswith("STAGE_END\n") and "Error:" not in pipeline
            and "Warning:" not in pipeline and "No paths found" not in pipeline and "Error:" not in text and
            "No paths found" not in text, "Incomplete register-to-register STA")
    # Time the specified feedback arcs only. Keep all other diagnostics visible.
    check = one(r"^VDOT_CHECK_BEGIN\n([\s\S]*?)^VDOT_CHECK_END$", text, "constraint check")
    require("Warning:" not in text.replace(check, "", 1), "Unexpected feedback warning")
    if check.strip():
        warnings = check.strip().splitlines()
        require(warnings[0] == f"Warning: There are {len(warnings)-1} unconstrained endpoints." and
                all(re.fullmatch(r"  _inner_(?:bypassNetwork_io_fromDataPath_vf_[01]_0_ready|"
                                 r"vfExuBlock_io_out_[01]_0_bits_fflags\[3\])", w)
                    for w in warnings[1:]), f"Unexpected unconstrained endpoint: {check}")
    wanted = {(mode, s, t, str(n)) for s, mode, n in groups(arch) for t in ("13", "15")}
    rows = []
    for block in text.split("\nFEEDBACK ")[1:]:
        header, *paths = block.split("Startpoint: ")
        mode, s, t, bits, sinks = header.split()
        require((mode, s, t, bits) in wanted and sinks == "640" and len(paths) == 2,
                f"Wrong path group: {header}")
        wanted.remove((mode, s, t, bits))
        row = dict(group=mode, producer=int(s), consumer=int(t), launch_bits=int(bits),
                   capture_bits=int(sinks), period_ps=PERIOD)
        for direction, part, label in zip(("max", "min"), paths, ("setup", "hold"), strict=True):
            start = part.split()[0]
            end = one(r"^Endpoint: (\S+)", part, "capture")
            require(start.startswith("vf" + s + "/") and end.startswith("pipe" + t + "/")
                    and part.count("(rising edge-triggered flip-flop clocked by core)") == 2
                    and "bypass/" in part and "Path Type: " + direction in part
                    and "Path Group: core" in part, "Wrong endpoints or clock in feedback path")
            edges = [float(v) for v in re.findall(r" +([\d.]+)\s+clock core \(rise edge\)$", part, re.M)]
            require(edges == [0, PERIOD/1000 if direction == "max" else 0], "Wrong capture edge")
            slack = float(one(r"^\s*" + NUMBER + r"\s+slack \(\w+\)$", part, "slack"))
            row[label + "_ps"] = round(slack * 1000, 3)
            row[label + "_start"], row[label + "_end"] = start, end
        rows.append(row)
    require(not wanted, "Missing feedback paths")
    # Unlike the return arcs, these paths terminate inside the execution unit.
    expected = {("13", "mac_in"): (640, None), ("13", "mac_product"): (None, 256)}
    if arch == "fast":
        expected.update({(n, "booth_in"): (640, 19) for n in ("13", "15")})
    elif arch == "pipe":
        expected.update({("13", "booth_in"): (640, 66), ("13", "booth_add"): (66, 19)})
    mac_bits = set()
    for block in ("\n" + pipeline).split("\nSTAGE ")[1:]:
        header, *paths = block.split("Startpoint: ")
        unit, group, sources, targets = header.split()
        require((unit, group) in expected and len(paths) == 2, "Extra or incomplete MAC/Booth path")
        for actual, count in zip((int(sources), int(targets)), expected.pop((unit, group))):
            if count is None:
                require(actual > 400, "Too few internal MAC pins")
                mac_bits.add(actual)
            else:
                require(actual == count, "Unexpected pipeline endpoints")
        row = dict(group=group, producer=int(unit), consumer=int(unit), launch_bits=int(sources),
                   capture_bits=int(targets), period_ps=PERIOD)
        for direction, part, label in zip(("max", "min"), paths, ("setup", "hold"), strict=True):
            start = part.split()[0]
            end = one(r"^Endpoint: (\S+)", part, "pipeline capture")
            source = ("pipe" if group.endswith("_in") else "vf") + unit
            require(start.startswith(source + "/") and end.startswith("vf" + unit + "/") and
                    part.count("(rising edge-triggered flip-flop clocked by core)") == 2 and
                    "Path Type: " + direction in part and "Path Group: core" in part,
                    "Wrong clock or pipeline stage")
            edges = [float(v) for v in re.findall(r" +([\d.]+)\s+clock core \(rise edge\)$", part, re.M)]
            require(edges == [0, PERIOD/1000 if direction == "max" else 0], "Wrong pipeline capture edge")
            slack = float(one(r"^\s*" + NUMBER + r"\s+slack \(\w+\)$", part, "pipeline slack"))
            row[label + "_ps"] = round(slack * 1000, 3)
            row[label + "_start"], row[label + "_end"] = start, end
        rows.append(row)
    require(not expected and len(mac_bits) == 1, "Missing or unmatched pipeline paths")
    return rows


def verify(directory, parents, network):
    meta = json.loads((directory / "manifest.json").read_text())
    arch = meta["architecture"]
    require(arch in ARCHITECTURES and arch == parents["architecture"] == network["architecture"]
            and network["wakeup"] == "1" and meta["source"] == source_id("emu")
            and meta["controls"] == controls(), "Wrong feedback inputs")
    tops = set(blocks(arch).values())
    require(set(meta["modules"]) == tops == set(meta["mapped"]) and
            all(is_digest(v) for v in meta["mapped"].values()) and
            meta["modules"]["BypassNetwork"] == network["blocks"]["BypassNetwork"]["modules"] and
            all(meta["modules"][p] == r["modules"] for p, r in parents["parents"].items()) and
            all(t in m and all(map(is_digest, m.values())) for t, m in meta["modules"].items()),
            "Feedback network and measured parents differ")
    require(meta["files"] == {f: sha256(directory / f)
            for f in ("feedback.sta", "wrapper.v", "groups.tcl")}, "Feedback data changed")
    rows = measure(directory / "feedback.sta", arch)
    with tempfile.TemporaryDirectory() as tmp:
        output = Path(tmp) / "summary.csv"
        write_csv(output, rows)
        require(output.read_bytes() == (directory / "summary.csv").read_bytes(),
                "Feedback summary is stale")
    print(f"FEEDBACK PASS {arch} pairs={len(rows)}")
    return rows


def run_analysis(rtl, arch, work, out, parents, network):
    units = blocks(arch)
    tops = sorted(set(units.values()), key=lambda name: (not name.startswith("Exe"), name))
    links = wiring(rtl, units)
    source = controls()
    _, libs = platforms(["nangate45"])
    lib = work / "nangate45.lib"
    merge_tt(libs["nangate45"]["TT"], lib)
    ctrl = work / "controls"
    ctrl.mkdir(exist_ok=True)
    # Bind the actual latch + AND gate to the platform integrated clock gate.
    # Skip global SAT resource sharing on the large unrelated permute cone.
    mapper = "read_liberty -lib -ignore_miss_dir -ignore_miss_func cells.lib\n"
    mapper += (PHYS / "map.ys").read_text().replace("-noabc", "-noabc -noshare")
    (ctrl / "map.ys").write_text(mapper)
    shutil.copyfile(PHYS / "mapper.abc", ctrl / "mapper.abc")

    def synth(top):
        folder = work / top
        folder.mkdir()
        modules = hierarchy(rtl, top)
        if "ClockGate" in modules:
            gate = modules["ClockGate"]
            require("if(!CK) EN = TE | E;" in gate and "assign Q = CK & EN;" in gate,
                    "Unsupported clock gate binding")
            modules["ClockGate"] = (PHYS / "clockgate.v").read_text()
        file = folder / "source.sv"
        file.write_text("\n".join(modules.values()) + "\n")
        (folder / "cells.lib").symlink_to(lib)
        map_design(file, top, folder, "nangate45", ctrl)
        return {k: sha256(rtl / f"{k}.sv") for k in modules}

    with ThreadPoolExecutor(max_workers=2) as pool:
        modules = dict(zip(tops, pool.map(synth, tops), strict=True))
    mapped = {t: (work / t / "mapped.v").read_text() for t in tops}
    shell = wrapper(links, mapped, units)
    (work / "wrapper.v").write_text(shell)
    (work / "return.v").write_text("\n".join(mapped.values()) + shell)
    (work / "groups.tcl").write_text(identify(arch, mapped))
    env = dict(LIBERTY=lib, PERIOD=PERIOD/1000, PLATFORM="nangate45", VDOT_TCL=PHYS)
    execute(["sta", "-no_init", "-exit", PHYS / "feedback.tcl"], work, "feedback.sta", env)
    rows = measure(work / "feedback.sta", arch)
    require(controls() == source, "Feedback flow changed during execution")
    out.mkdir(parents=True, exist_ok=True)
    (out / "manifest.json").unlink(missing_ok=True)
    files = {}
    for name in ("feedback.sta", "wrapper.v", "groups.tcl"):
        shutil.copyfile(work / name, out / name)
        files[name] = sha256(work / name)
    write_csv(out / "summary.csv", rows)
    write_json(out / "manifest.json", dict(source=source_id("emu"), controls=source, architecture=arch,
               versions=tool_versions("fu", True, False), files=files, modules=modules,
               mapped={t: sha256(work / t / "mapped.v") for t in tops}))
    verify(out, parents, network)


def main():
    import network_sta
    import parent_check
    require(wakeup() == "1", "There are no early feedback paths with VDOT_WAKEUP=0")
    check_sources()
    core = validate_build("emu")
    parents = parent_check.verify(RESULTS / "parents", core["rtl"])
    network, _ = network_sta.verify(RESULTS / "network", core)
    work = Path(tempfile.mkdtemp(dir=BUILD, prefix="feedback-"))
    print(f"Feedback work directory: {work}", flush=True)
    run_analysis(XS / "build/rtl", architecture(), work, RESULTS / "feedback", parents, network)


if __name__ == "__main__":
    main_guard(main)
