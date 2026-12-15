#!/usr/bin/env python3
"""Reproduce individual experiment groups and assemble an independently checked archive.

The default prints a plan. Each execution uses isolated builds, no Git worktrees,
and never writes the published reference directory.
"""

import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

import analyze
import evidence
from common import ARCHITECTURES, BUILD, ROOT, main_guard, require, write_json

GROUPS = ("core", "observe", "baseline", "slice", "units", "network", "collect")


def copy(source, dest):
    require(source.exists() and not source.is_symlink(), f"Missing input or symlink: {source}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    if source.is_dir():
        require(not any(p.is_symlink() for p in source.rglob("*")), f"Symlink under {source}")
        shutil.copytree(source, dest)
    else:
        shutil.copyfile(source, dest)


def assemble(root, dest):
    """Only move small logs, measurements and proof inputs. Exclude generated tool directories."""
    require(not dest.exists() and not dest.is_symlink() and not dest.is_relative_to(ROOT / "reference-results"),
            "Choose a new directory outside reference-results")
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent, prefix="collect-") as tmp:
        out = Path(tmp) / "evidence"
        for name in evidence.SYSTEMS:
            source = root / name / "results"
            for file in (*analyze.RESULT_FILES, "proof", "parents", "network", "digits", "steady", "events", "fu/rtl"):
                copy(source / file, out / name / file)
            if name != "nowake":
                for file in ("feedback", "partition", "loop", "fu/mapped", "fu/routed"):
                    copy(source / file, out / name / file)
        copy(root / "fast/results/mac-proof", out / "fast/mac-proof")
        copy(root / "fast/results/network-route", out / "fast/network-route")
        copy(root / "fast/results/original", out / "original")
        copy(root / "fast/meta/original/meta/original.json", out / "original/build.json")
        for name in ("slice", "original", *ARCHITECTURES):
            source = root / ("fast" if name in ("slice", "original") else name) / "results/physical"
            for kind in ("route", "power", "equivalence"):
                tag = kind if name == "slice" else f"fu-{kind}-{name}"
                copy(source / tag, out / "physical" / name / kind)
        copy(root / "fast/results/physical/layout", out / "physical/slice/layout")
        evidence.verify(out, check_index=False)
        write_json(out / evidence.INDEX, evidence.inventory(out))
        evidence.verify_inventory(out)
        out.rename(dest)
    print(f"Verified archive saved under {dest}")


def perform(root, group, system, cache, plan):
    """Use the same CLI as a single experiment. Stop immediately on any failure."""
    folder = root / system
    arch, wake = evidence.SYSTEMS[system]
    env = dict(os.environ, VDOT_BUILD=str(folder / "meta"), VDOT_DEPS=str(folder / "xs-env"),
               VDOT_RESULTS=str(folder / "results"), VDOT_ARCH=arch, VDOT_WAKEUP=wake,
               EMU_TRACE="0", TMPDIR=str(folder / "meta/tmp"))
    env.setdefault("PPA_THREADS", "4")
    env.setdefault("OMP_NUM_THREADS", "1")
    env.setdefault("OMP_THREAD_LIMIT", "1")
    if not plan:
        Path(env["TMPDIR"]).mkdir(parents=True, exist_ok=True)

    def run(*args):
        print(f"[{system}/{group}]", *args, flush=True)
        if not plan:
            subprocess.run([sys.executable, ROOT / "scripts/run.py", *args], cwd=ROOT, env=env, check=True)

    def implement(label, *args):
        path = folder / "meta/physical"
        before = set(path.glob(label + "-*"))
        run("ppa", "route" if label == "route" else "fu-route", *args)
        physical = "<new-" + label + ">"
        if not plan:
            new = set(path.glob(label + "-*")) - before
            require(len(new) == 1, f"Ambiguous physical work directory: {new}")
            physical = new.pop()
        for action in ("equivalence", "power"):
            run(action, "--physical", physical)
        if group == "slice":
            run("layout", "--physical", physical)
        if group == "units":
            run("partition", "--physical", physical)
            run("loop-route")
            for stage in ("mapped", "routed"):
                run("fu-test", "--physical", physical, "--stage", stage)

    if group == "core":
        run("all", *(["--cache", cache] if cache else []))
        for action in ("prove", "fu-test", "parent-test", "network-sta"):
            run(action)
    elif group == "observe":
        run("events")
        run("digits")
        run("steady")
        if wake == "1":
            run("feedback")
    elif group == "baseline":
        original = folder / "meta/original/xs-env"
        run("baseline")
        run("original", "--original-deps", original)
        run("steady", "--original-deps", original)
        run("mac-proof", "--sta", "--original-rtl", original / "XiangShan/build/rtl")
        run("network-sta", "--original-rtl", original / "XiangShan/build/rtl")
        implement("fu-route-original", "--original-rtl", original / "XiangShan/build/rtl")
    elif group == "slice":
        implement("route")
    elif group == "units":
        implement("fu-route-" + arch)
    elif group == "network":
        run("network-route")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, default=BUILD / "matrix")
    parser.add_argument("--cache", type=Path, help="Optional local Git cache for core builds")
    parser.add_argument("--group", choices=GROUPS, action="append", help="Repeat for multiple phases")
    parser.add_argument("--system", choices=evidence.SYSTEMS, action="append",
                        help="Limit core, observe and units phases to the listed configurations")
    parser.add_argument("--out", type=Path, help="New directory for the verified result set")
    parser.add_argument("--execute", action="store_true", help="Run the plan, potentially many hours")
    args = parser.parse_args()
    root = args.work.resolve()
    require(not root.is_relative_to(ROOT / "reference-results"), "Work outside reference-results")
    cache = args.cache.resolve() if args.cache else None
    dest = args.out.resolve() if args.out else root / "archive"
    for group in GROUPS:
        if args.group and group not in args.group:
            continue
        if group == "collect":
            print("Verify and collect the complete matrix in", dest, flush=True)
            if args.execute:
                assemble(root, dest)
            continue
        for system in evidence.SYSTEMS:
            if group in ("core", "observe", "units"):
                if (args.system and system not in args.system) or (group == "units" and system == "nowake"):
                    continue
            elif system != "fast":
                continue
            perform(root, group, system, cache, not args.execute)
    if not args.execute:
        print("Plan only. Add --execute to run.")


if __name__ == "__main__":
    main_guard(main)
