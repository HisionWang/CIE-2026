#!/usr/bin/env python3
"""Recompute and cross-check the published experiments without EDA tools or generated RTL."""

import argparse
import contextlib
import io
import json
from pathlib import Path
import shutil
import tempfile

import analyze
import baseline
import benchmark_original as original
import digits
import equivalence
import events
import feedback
import partition
import loop_route
import steady
import fu_check
import network_sta
import network_route
import mac_proof
import mac_sta
import layout
import parent_check
import power
import ppa
import prove
from acceptance import SUITES
from apply_patches import check_payload
from common import APP_IMAGES, ARCHITECTURES, ROOT, load_lock, main_guard, require, sha256, write_json
from sta_report import is_digest

ARCHIVE = ROOT / "reference-results/optimized"
SYSTEMS = {**{k: (k, "1") for k in ARCHITECTURES}, "nowake": ("fast", "0")}
INDEX = "SHA256.json"


def read(path):
    return json.loads(path.read_text())


def inventory(root):
    """The checksum covers every published input and every generated summary."""
    result = {}
    for path in sorted(root.rglob("*")):
        require(not path.is_symlink(), f"Evidence contains a link: {path}")
        if path.is_file() and path != root / INDEX:
            result[path.relative_to(root).as_posix()] = sha256(path)
    return result


def verify_inventory(root):
    index = read(root / INDEX)
    files = inventory(root)
    changed = [name for name in sorted(files.keys() | index.keys()) if index.get(name) != files.get(name)]
    require(files and not changed, f"Missing, modified or unexpected evidence: {changed[:5]}")
    return len(files)


def regenerate(path):
    """Perform analysis on temporary copies. A check never updates the reference data."""
    inputs = (*analyze.LOG_FILES, "run-all.json")
    with tempfile.TemporaryDirectory() as directory:
        work = Path(directory)
        for filename in inputs:
            shutil.copyfile(path / filename, work / filename)
        with contextlib.redirect_stdout(io.StringIO()):
            metrics = analyze.analyze(work)
        for filename in analyze.RESULT_FILES:
            require((work / filename).read_bytes() == (path / filename).read_bytes(),
                    f"Summary does not match logs: {path / filename}")
    return read(path / "run-all.json"), metrics


def images(build):
    # ELF and disassembly may include the local build path. The boot ROM and
    # the actual flat binaries consumed by the emulators must be identical.
    return {k: v for k, v in build["apps"]["files"].items() if k.endswith(".bin")}


def verify_original(path, binaries):
    result = original.metrics(path)
    run = read(path / "run.json")
    lock = read(original.LOCK)
    build = read(path / "build.json")
    require(build["source"] == baseline.check_archive() and
            build["files"].keys() == {"emu", "riscv64-nemu-interpreter-so"} and
            all(map(is_digest, build["files"].values())) and
            run["commit"] == lock["commit"] and
            run["logs"].keys() == {SUITES[k][0] for k in original.BENCHMARKS},
            "Reference core does not match the archived pre-change build")
    shared = {k + ".bin": binaries[k + ".bin"] for k in ("boot", *original.BENCHMARKS)}
    require(run["files"] == {**shared, **build["files"]}, "Different binaries in the original run")
    require(result == read(path / "metrics.json"), "Stale baseline measurements")
    network, rows = network_sta.verify(path / "network")
    require(network["architecture"] == "original", "Wrong baseline network")
    image, windows = steady.verify(path / "steady", run)
    return dict(metrics=result, network=rows, steady=windows, long_image=image)


def verify_physical(folder, name):
    scope, arch = ("slice", "sweep") if name == "slice" else ("fu", name)
    data, sta = ppa.verify(folder / "route")
    designs = ppa.SLICES if scope == "slice" else tuple(ppa.UNITS)
    require(data["scope"] == scope and data["architecture"] == arch and data["route"] and
            data["platforms"] == list(ppa.CONFIG) and data["designs"] == list(designs)
            and len(sta) == len(designs)*5 and set(data["rtl"]) == set(designs) and
            all(is_digest(v) for v in data["rtl"].values()), f"Incomplete physical comparison: {name}")
    energy = power.verify(folder / "power", data, sta)
    sat = equivalence.verify(folder / "equivalence", data, sta)
    placements = layout.verify(folder / "layout", data, sta) if scope == "slice" else {}
    return dict(manifest=data, timing=sta, power=energy, equivalence=sat["proofs"], layouts=placements)


def verify_fu(path, arch, emu, physical, parents, routed):
    """Follow each actual RTL module through its parent instance, STA and gate tests."""
    route = physical["manifest"]
    modules = route["modules"]
    require(arch == route["architecture"], "Wrong physical architecture")
    for top, block in modules.items():
        for module, digest in block.items():
            if module in emu["rtl"]:
                require(emu["rtl"][module] == digest, f"Wrong generated module: {module}")
            for parent in parents["parents"].values():
                if top in parent["modules"]:
                    require(parent["modules"].get(module) == digest,
                            f"Parent and standalone logic differ: {module}")
    stages = ("rtl", "mapped", "routed") if routed else ("rtl",)
    for stage in stages:
        dut = fu_check.verify(path / stage)
        signatures = route["rtl"] if stage == "rtl" else {
            r["top"]: r["netlist_sha256"] for r in route["runs"]
            if r["stage"] == stage and r["platform"] == "nangate45"}
        require(dut["stage"] == stage and dut["architecture"] == arch and
                dut["modules"] == modules and dut["netlists"] == signatures,
                f"Unrelated {stage} simulations for {arch}")
        if stage != "rtl":
            for top in ppa.UNITS:
                log = top + ".log"
                require((path / stage / log).read_bytes() == (path / "rtl" / log).read_bytes(),
                        f"Changed stimulus coverage for {stage} {top}")


def verify_system(path, name, physical):
    arch, wake = SYSTEMS[name]
    run, metrics = regenerate(path)
    core = run["build"]["emu"]
    require((core["architecture"], core["wakeup"], core["trace"]) == (arch, wake, "0"),
            f"Wrong core configuration for {name}")
    proof = prove.verify(path / "proof", core["rtl"])
    parents = parent_check.verify(path / "parents", core["rtl"])
    require(proof["architecture"] == parents["architecture"] == arch, "Wrong proof or parent")
    verify_fu(path / "fu", arch, core, physical, parents, wake == "1")
    network, rows = network_sta.verify(path / "network", core)
    paths = feedback.verify(path / "feedback", parents, network) if wake == "1" else []
    split = partition.verify(path / "partition", path / "feedback", physical["manifest"]) if wake == "1" else []
    loop = loop_route.verify(path / "loop", path / "partition") if wake == "1" else {}
    probe = events.verify(path / "events", run, path)
    model, stats = digits.verify(path / "digits", run)
    image, windows = steady.verify(path / "steady", run)
    print(f"CORE PASS {name} images={len(APP_IMAGES)} RAW={metrics['slope_custom_median']:.3f} "
          f"stream={metrics['throughput']['slope_custom_median']:.3f}")
    return dict(metrics=metrics, build=run["build"], network=rows, feedback=paths, partition=split, loop=loop,
                events={k: v["summary"] for k, v in probe["experiments"].items()},
                parents={k: v["summary"] for k, v in parents["parents"].items()},
                steady=windows, long_image=image, digits=stats, digit_binary=model["images"]["digits.bin"])


def verify(root=ARCHIVE, *, check_index=True):
    load_lock()
    check_payload()
    baseline.check_archive()
    if check_index:
        print(f"CHECKSUM PASS files={verify_inventory(root)}")
    physical = {name: verify_physical(root / "physical" / name, name)
                for name in ("slice", "original", *ARCHITECTURES)}
    reports = [v["manifest"] for v in physical.values()]
    for tool in ("sta", "yosys", "openroad"):
        require(len({m["versions"][tool] for m in reports}) == 1,
                f"Mixed {tool} versions in the comparison")
    require(len({m["openroad_threads"] for m in reports}) == 1, "Different routing parallelism")
    systems = {name: verify_system(root / name, name, physical[arch])
               for name, (arch, _) in SYSTEMS.items()}
    fast = root / "fast"
    macs = {physical[arch]["manifest"]["modules"]["VIMacU"]["VIMac64b"]
            for arch in ARCHITECTURES}
    require(len(macs) == 1, "Different multiplier implementations among the three cores")
    systems["fast"]["mac_proof"] = mac_proof.verify(fast / "mac-proof", macs.pop())
    systems["fast"]["mac_timing"] = mac_sta.verify(fast / "mac-proof/sta", systems["fast"]["mac_proof"])
    systems["fast"]["network_route"] = network_route.verify(
        fast / "network-route", fast / "network", read(fast / "network/manifest.json"))
    binaries = images(systems["fast"]["build"])
    require(all(images(v["build"]) == binaries for v in systems.values()) and
            len({v["digit_binary"] for v in systems.values()}) == 1, "Mismatched test binaries")
    require(len({v["build"]["emu"]["files"]["emu"] for v in systems.values()}) == len(systems),
            "Repeated emulator in architecture comparison")
    systems["original"] = verify_original(root / "original", binaries)
    require(len({v["long_image"] for v in systems.values()}) == 1, "Long-window binaries differ")
    print("VERIFY PASS original, fast, pipe, shared, nowake")
    return dict(systems=systems, physical=physical)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ARCHIVE)
    parser.add_argument("--index", action="store_true",
                        help="Create the SHA256 index for a newly assembled, validated experiment set")
    args = parser.parse_args()
    root = args.root.resolve()
    if args.index:
        require(not (root / INDEX).exists(), "Choose a new experiment directory to create an index")
        verify(root, check_index=False)
        write_json(root / INDEX, inventory(root))
        verify_inventory(root)
    else:
        verify(root)


if __name__ == "__main__":
    main_guard(main)
