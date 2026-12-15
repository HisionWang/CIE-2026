#!/usr/bin/env python3
"""Emit the actual Chisel designs, simulate, map, and optionally place and route them."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import gzip
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

from apply_patches import check_sources
from artifacts import rtl_identity, source_id, validate_build
from common import (ARCHITECTURES, BUILD, ROOT, RESULTS, XS, architecture, environment, main_guard,
                    require, sha256, write_json)
from sta_report import PERIOD_PS, SCORE, collect, is_digest, measurements, write_csv

SLICES = ("linear-1", "tree-1", "tree-2", "csa-1", "csa-2", "baugh-1", "baugh-2",
          "booth-1", "booth-2", "ordered-1", "prefix-1", "quiet-1", "gated-2", "shared-2")
UNITS = {"VIAluFix": 2, "VIMacU": 1}
PHYS = ROOT / "physical"
LOCK = PHYS / "platforms.lock.json"
BENCH = ROOT / "tests/vdot_slice.cpp"
CONFIG = {
    "nangate45": dict(delay=1000, driver="BUF_X2", buffer="BUF_X1 A Z", load=4, ps=1000),
    "asap7": dict(delay=500, driver="BUFx2_ASAP7_75t_R",
                  buffer="BUFx2_ASAP7_75t_R A Y", load=2, ps=1),
}


def execute(cmd, cwd, log, env=None, *, stdout=None):
    child = environment()
    child.update({k: str(v) for k, v in (env or {}).items()})
    with (cwd / log).open("w") as stream:
        proc = subprocess.run(cmd, cwd=cwd, text=True, env=child,
                              stdout=stdout or stream, stderr=stream)
    if proc.returncode:
        tail = (cwd / log).read_text(errors="replace")[-1400:]
        raise RuntimeError(f"{cmd[0]} failed, see {cwd / log}\n{tail}")


def platforms(names):
    """Use a verified local ORFS tree or fetch a sparse, pinned checkout."""
    data = json.loads(LOCK.read_text())
    root = Path(os.environ.get("ORFS_ROOT", BUILD / "orfs")).resolve()
    if "ORFS_ROOT" not in os.environ and not root.exists():
        root.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=root.parent) as temp:
            work = Path(temp)
            upstream = data["url"]
            require(upstream == "https://github.com/The-OpenROAD-Project/OpenROAD-flow-scripts.git"
                    and re.fullmatch("[0-9a-f]{40}", data["commit"]), "Invalid platform lock")
            repo = work / "repo"
            for index, argv in enumerate((
                ["init", "-q", repo], ["-C", repo, "remote", "add", "origin", upstream],
                ["-C", repo, "sparse-checkout", "set", "flow/platforms/nangate45",
                 "flow/platforms/asap7/lib/NLDM"],
                ["-C", repo, "fetch", "--no-tags", "--depth=1", "--filter=blob:none",
                 "origin", data["commit"]],
                ["-C", repo, "checkout", "--detach", data["commit"]],
            )):
                execute(["git", *argv], work, f"fetch-{index}.log")
            repo.rename(root)
    base = root / "flow/platforms"
    for name, digest in data["files"].items():
        if name.split("/")[0] in names:
            require(sha256(base / name) == digest, f"Platform file mismatch: {name}")
    return base, {n: {corner: [base / f for f in files] for corner, files
                 in data["libraries"][n].items()} for n in names}


def merge_tt(files, target):
    """ABC needs one library. Preserve the distinct NLDM template definitions."""
    if len(files) == 1:
        shutil.copyfile(files[0], target)
        return
    header = ""
    templates, cells = {}, []
    for f in files:
        text = gzip.open(f, "rt").read() if f.suffix == ".gz" else f.read_text()
        i = text.index("  cell (")
        if not header:
            header = text[:i]
        for block in re.findall(r"^  \w+_template \(.*?^  }", text[:i], re.M | re.S):
            key = block.splitlines()[0]
            require(templates.setdefault(key, block) == block, f"Conflicting Liberty template {key}")
        require(text.rstrip().endswith("}"), f"Truncated library {f.name}")
        cells.append(text[i:].rstrip()[:-1])
    extra = "\n".join(block for name, block in templates.items() if name not in header)
    target.write_text(header + extra + "\n" + "".join(cells) + "}\n")


def hierarchy(rtl, top):
    """CIRCT emits one file per module. Yosys hierarchy -check checks this closure."""
    files = {}

    def visit(name):
        if name in files:
            return
        files[name] = (rtl / f"{name}.sv").read_text()
        for child in re.findall(r"^\s+(\w+)\s+\w+\s*\(", files[name], re.M):
            if (rtl / f"{child}.sv").is_file():
                visit(child)
    visit(top)
    return files


def emit_units(rtl, dest, arch):
    """Confirm that the actual one-core topology has two ALUs and one MAC."""
    instances = "\n".join(p.read_text() for p in sorted(rtl.glob("ExeUnit*.sv")))
    sources = {}
    for top, count in UNITS.items():
        require(len(re.findall(rf"^\s+{top}\s+\w+\s*\(", instances, re.M)) == count,
                f"Unexpected instance count for {top}")
        files = hierarchy(rtl, top)
        path = dest / f"{top}.sv"
        path.write_text("\n".join(files.values()) + "\n")
        sources[top] = {name: sha256(rtl / f"{name}.sv") for name in files}
    if arch == "original":
        require(sources == json.loads((PHYS / "original.json").read_text())["modules"],
                "Wrong original RTL. Use the recorded pre-optimization revision.")
    else:
        rtl_identity(rtl, arch)
    return sources


def simulate(source, models, name, directory, label):
    obj = directory / f"obj-{label}"
    files = [source] + ([models] if models else [])
    execute(["verilator", "--cc", "--exe", "--build", "-j", "2", "--top-module",
             "VDotSlice", "-Wno-fatal", "--Mdir", obj, *files, BENCH],
            directory, f"{label}.build.log")
    log = label + ".log"
    execute([obj / "VVDotSlice", name.split("-")[1]], directory, log)
    require((directory / log).read_text().strip() == SCORE,
            f"Incorrect simulation result in {directory / log}")


def map_design(source, top, folder, technology, controls):
    params = CONFIG[technology]
    if top != "VDotSlice":
        # The XiangShan wrappers have packed multidimensional arrays.
        with (folder / "dut.v").open("w") as stream:
            execute(["sv2v", "-DSYNTHESIS", source], folder, "sv2v.log", stdout=stream)
        read = "read_verilog dut.v"
    else:
        shutil.copyfile(source, folder / "dut.sv")
        read = "read_verilog -sv dut.sv"
    (folder / "abc.constr").write_text(
        "set_driving_cell {driver}\nset_load {load}\n".format(**params))
    (folder / "mapper.abc").write_text((controls / "mapper.abc").read_text().format(**params))
    (folder / "map.ys").write_text((controls / "map.ys").read_text().format(
        read=read, top=top, **params))
    execute(["yosys", "-q", "-l", "map.log", "map.ys"], folder, "map.stderr")
    require((folder / "mapped.v").stat().st_size > 0, "Missing mapped netlist")


def evaluate(design, top, scope, technology, base, libs, work, out, route, threads):
    folder = work / design / technology
    folder.mkdir(parents=True)
    result = out / design / technology
    result.mkdir(parents=True)
    controls = work / "controls"
    (folder / "cells.lib").symlink_to(work / (technology + ".lib"))
    map_design(work / f"{design}.sv", top, folder, technology, controls)
    shutil.copyfile(folder / "cells.json", result / "cells.json")
    period = PERIOD_PS[scope][technology]
    env = dict(TOP=top, VDOT_TCL=controls, PLATFORM=technology, PERIOD=period / CONFIG[technology]["ps"],
               PLATFORM_DIR=base / technology, NETLIST=folder / "mapped.v",
               OMP_NUM_THREADS=threads, OMP_THREAD_LIMIT=threads, OPENBLAS_NUM_THREADS=1)
    runs = []
    for stage in (["mapped", "routed"] if route and technology == "nangate45" else ["mapped"]):
        if stage == "routed":
            env["LIBERTY"] = libs["TT"][0]
            execute(["openroad", "-no_init", "-no_splash", "-threads", str(threads),
                     "-exit", controls / "route.tcl"], folder, "route.log", env)
            env.update(NETLIST=folder / "routed.v", ROUTED_SPEF=folder / "routed.spef")
            for filename in ("route.log", "drc.rpt"):
                shutil.copyfile(folder / filename, result / filename)
        if scope == "slice" and technology == "nangate45":
            simulate(env["NETLIST"], work / "models.v", design, folder, stage)
            shutil.copyfile(folder / f"{stage}.log", result / f"{stage}.log")
        netlist = sha256(env["NETLIST"])
        for corner, files in libs.items():
            env["LIBERTY"] = ":".join(map(str, files))
            log = f"{stage}-{corner}.sta"
            execute(["sta", "-no_init", "-exit", controls / "sta.tcl"], folder, log, env)
            shutil.copyfile(folder / log, result / log)
            record = dict(top=top, design=design, period_ps=period, stage=stage, platform=technology,
                          corner=corner, netlist_sha256=netlist)
            if stage == "routed":
                record["spef_sha256"] = sha256(env["ROUTED_SPEF"])
                shutil.copyfile(folder / "unannotated.log", result / "unannotated.log")
            row = measurements(out, record)
            runs.append(record)
            print(f"{design} {technology} {corner} {stage}: setup={row['setup_ps']:.3f} ps "
                  f"hold={row['hold_ps']:.3f} ps violations={row['slew_cap_violations']} "
                  f"area={row.get('routed_um2', row['mapped_um2']):.3f} um^2", flush=True)
    return runs


def tool_versions(scope, synth, route):
    commands = {"yosys": "-V", "sta": "-version"} if synth else {}
    if route:
        commands["openroad"] = "-version"
    commands["sv2v" if scope == "fu" else "verilator"] = "--version"
    versions = {}
    for tool, option in commands.items():
        require(shutil.which(tool), f"{tool} required on PATH")
        text = subprocess.check_output([tool, option], text=True, stderr=subprocess.STDOUT)
        versions[tool] = text.strip().splitlines()[-1]
    return versions


def publish(work, out, data):
    """Leave the previous complete run in place until every check succeeds."""
    report = work / "evidence"
    data["files"] = {str(f.relative_to(report)): sha256(f) for f in sorted(report.rglob("*"))
                     if f.is_file()}
    rows = collect(report, data)
    write_json(report / "manifest.json", data)
    write_csv(report / "summary.csv", rows)
    out.parent.mkdir(parents=True, exist_ok=True)
    # Only replace files produced by this flow. Keep unrelated files intact.
    for src in sorted(report.rglob("*")):
        if src.is_file():
            dest = out / src.relative_to(report)
            dest.parent.mkdir(parents=True, exist_ok=True)
            require(out.resolve() in dest.resolve().parents and not dest.is_symlink(),
                    f"Unsafe physical output {dest}")
            shutil.copyfile(src, dest)
    verify(out)


def validate_modules(modules, arch):
    """Match the closure of each generated wrapper to the architecture."""
    require(set(modules) == set(UNITS) and all(t in m and all(is_digest(v) for v in m.values())
            for t, m in modules.items()), "Incomplete execution-unit module hashes")
    if arch == "original":
        require(modules == json.loads((PHYS / "original.json").read_text())["modules"],
                "Different pre-change RTL")
        return
    require(arch in ARCHITECTURES, "Unknown VDOT_ARCH")
    alu = {"VDot64b"} if arch == "fast" else set()
    mac = {"VDotFold"}
    if arch == "pipe":
        mac.add("VDot64b")
    for top, expected in (("VIAluFix", alu), ("VIMacU", mac)):
        require({x for x in modules[top] if x.startswith("VDot")} == expected,
                f"Wrong dot implementations in {top} for {arch}")


def verify(directory):
    data = json.loads((directory / "manifest.json").read_text())
    require(data["platform_lock"] == sha256(LOCK), "Technology lock changed")
    require(data["controls"] == controls(data["scope"], data["route"]), "Physical flow inputs changed")
    component = "slice" if data["scope"] == "slice" else "emu"
    require(data["source"] == (json.loads((PHYS / "original.json").read_text())["commit"]
            if data["architecture"] == "original" else source_id(component)), "Hardware inputs changed")
    if data["scope"] == "fu":
        require(data["instances"] == UNITS and set(data["designs"]) == set(UNITS),
                "Unexpected execution-unit topology")
        validate_modules(data["modules"], data["architecture"])
    else:
        require(data["architecture"] == "sweep" and set(data["designs"]) <= set(SLICES),
                "Unrecognized arithmetic experiment")
    rows = collect(directory, data)
    with tempfile.TemporaryDirectory() as temp:
        csv_file = Path(temp) / "summary.csv"
        write_csv(csv_file, rows)
        require(csv_file.read_bytes() == (directory / "summary.csv").read_bytes(),
                f"Stale physical summary: {directory}")
    print(f"EVIDENCE PASS scope={data['scope']} designs={len(data['designs'])} "
          f"measurements={len(rows)} path={directory}")
    return data, rows


def controls(scope, route):
    files = ["map.ys", "mapper.abc", "constraints.tcl", "sta.tcl", "report.tcl"]
    if route:
        files.extend(["route.tcl", "annotation.tcl"])
        if scope == "fu":
            files.append("load_repair.tcl")
    tags = {name: sha256(PHYS / name) for name in files}
    if scope == "slice":
        tags[BENCH.name] = sha256(BENCH)
    return tags


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=("slice", "sta", "route", "fu-sta", "fu-route", "verify"))
    parser.add_argument("--designs", nargs="+", choices=SLICES)
    parser.add_argument("--platform", choices=("both", *CONFIG), default="both")
    parser.add_argument("--jobs", type=int, default=int(os.environ.get("PPA_JOBS", "2")))
    parser.add_argument("--threads", type=int, default=int(os.environ.get("PPA_THREADS", "4")))
    parser.add_argument("--original-rtl", type=Path, help="Check the old execution units against the baseline lock")
    parser.add_argument("--out", type=Path, help="Physical evidence directory")
    args = parser.parse_args()
    if args.stage == "verify":
        require(args.out, "Supply --out for offline verification")
        return verify(args.out.resolve())
    require(args.jobs > 0 and args.threads > 0, "PPA_JOBS and PPA_THREADS must be positive")
    scope = "fu" if args.stage.startswith("fu-") else "slice"
    route = args.stage.endswith("route")
    synth = args.stage != "slice"
    require(not route or args.platform != "asap7", "Routing uses Nangate45, select 'sta' for ASAP7 only")
    require(scope == "fu" or not args.original_rtl, "Baseline applies only to execution units")
    require(scope == "slice" or not args.designs, "--designs applies only to slices")
    arch = ("original" if args.original_rtl else architecture()) if scope == "fu" else "sweep"
    names = list(UNITS if scope == "fu" else args.designs or SLICES)
    require(len(set(names)) == len(names), "Duplicate design")
    techs = (list(CONFIG) if args.platform == "both" else [args.platform]) if synth else []
    label = args.stage + ("-" + arch if scope == "fu" else "")
    out = args.out or RESULTS / "physical" / label
    root = BUILD / "physical"
    root.mkdir(exist_ok=True, parents=True)
    work = Path(tempfile.mkdtemp(dir=root, prefix=label + "-"))
    print(f"Physical work directory: {work}", flush=True)
    report = work / "evidence"
    report.mkdir()
    tag = controls(scope, route)
    origin = json.loads((PHYS / "original.json").read_text())["commit"]
    data = dict(schema=1, scope=scope, architecture=arch, designs=names, platforms=techs,
                source=origin if args.original_rtl else source_id("slice" if scope == "slice" else "emu"),
                route=route,
                versions=tool_versions(scope, synth, route), controls=tag, platform_lock=sha256(LOCK),
                openroad_threads=args.threads if route else 0)
    if not args.original_rtl:
        check_sources()
        if scope == "fu":
            validate_build("emu")
    shutil.copytree(PHYS, work / "controls")
    if scope == "slice":
        execute(["mill", "-i", "yunsuan.runMain", "yunsuan.vector.alu.EmitVDot",
                 work, *names], XS, work / "elaborate.log")
    else:
        data["modules"] = emit_units(args.original_rtl or XS / "build/rtl", work, arch)
        data["instances"] = UNITS
    data["rtl"] = {d: sha256(work / f"{d}.sv") for d in names}
    if synth:
        base, libs = platforms(techs)
        for tech in techs:
            merge_tt(libs[tech]["TT"], work / f"{tech}.lib")
        if "nangate45" in techs and scope == "slice":
            execute(["yosys", "-q", "-p", "read_liberty -ignore_miss_dir -ignore_miss_func "
                     "nangate45.lib; write_verilog -noattr models.v"], work, "models.log")

    def task(name):
        top = name if scope == "fu" else "VDotSlice"
        dest = work / name
        dest.mkdir()
        (report / name).mkdir()
        if scope == "slice":
            simulate(work / f"{name}.sv", None, name, dest, "rtl")
            shutil.copyfile(dest / "rtl.log", report / name / "rtl.log")
            print(f"{name} {SCORE}", flush=True)
        return [row for tech in techs for row in evaluate(
            name, top, scope, tech, base, libs[tech], work, report, route, args.threads)]

    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        data["runs"] = [entry for group in pool.map(task, names) for entry in group]
    require(tag == controls(scope, route), "Physical scripts changed during execution")
    publish(work, out.resolve(), data)
    print("PPA PASS. Negative slacks and electrical violations, if any, are retained in summary.csv.")


if __name__ == "__main__":
    main_guard(main)
