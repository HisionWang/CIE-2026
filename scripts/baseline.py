#!/usr/bin/env python3
"""Rebuild the submitted pre-optimization core without modifying the current checkout."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys

from apply_patches import apply, check_payload, check_sources, patch_root
from build import JOBS, build_nemu, preserve_generated
from common import (BUILD, DEPS, EMU, LOCK, REF, ROOT, XS, main_guard, require, run,
                    sha256, write_json)
from fetch_deps import fetch
from ppa import emit_units

ORIGINAL = ROOT / "physical/original.json"


def check_archive():
    check_payload(original=True)
    expected = json.loads((patch_root(True) / "expected-files.json").read_text())
    source = json.loads(ORIGINAL.read_text())
    require({k: v for k, v in expected.items() if k != "nexus-am"} == source["sources"],
            "Original source hashes do not match the RTL lock")
    return dict(revision=source["commit"], dependencies=sha256(LOCK),
                rtl_lock=sha256(ORIGINAL), archive=sha256(patch_root(True) / "checksums.json"),
                nemu_config=sha256(ROOT / "config/nemu.config"))


def build(cache):
    BUILD.mkdir(parents=True, exist_ok=True)
    require(JOBS > 0, "JOBS must be positive")
    identity = check_archive()
    fetch(cache)
    apply(original=True)
    stamp = BUILD / "original.json"
    cached = json.loads(stamp.read_text()) if stamp.is_file() else {}

    def binaries():
        return {p.name: sha256(p) for p in (EMU, REF) if p.is_file() and not p.is_symlink()}

    if (cached.get("source") == identity and len(cached.get("files", {})) == 2 and
            cached.get("files") == binaries() and (XS / "build/rtl").is_dir()):
        emit_units(XS / "build/rtl", BUILD, "original")
        print(f"Reusing verified pre-change core under {DEPS}")
        return
    stamp.unlink(missing_ok=True)
    build_nemu()
    preserve_generated()
    run(["make", "emu", "CONFIG=MinimalConfig", "EMU_TRACE=0", "NUM_CORES=1",
         "WITH_DRAMSIM3=0", f"-j{JOBS}"], cwd=XS, log=BUILD / "logs/build-emu.log")
    check_sources(original=True)
    emit_units(XS / "build/rtl", BUILD, "original")
    files = binaries()
    require(len(files) == 2, "Baseline build did not produce real emu and NEMU binaries")
    write_json(stamp, dict(source=identity, files=files))
    print(f"ORIGINAL BUILD PASS {DEPS}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", type=Path, default=DEPS)
    parser.add_argument("--isolated", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    cache = args.cache.resolve()
    if args.isolated:
        require(DEPS == BUILD.parent / "xs-env" and BUILD.name == "meta" and
                BUILD.parent.name == "original", "Expected an isolated baseline build")
        return build(cache)
    base = BUILD / "original"
    require(not base.is_symlink() and not (base / "xs-env").is_symlink() and
            (base / "xs-env").resolve() != DEPS, "Use a separate original dependency directory")
    env = dict(os.environ, VDOT_BUILD=str(base / "meta"), VDOT_DEPS=str(base / "xs-env"),
               TMPDIR=str(base / "meta/tmp"))
    subprocess.run([sys.executable, __file__, "--isolated", "--cache", cache], env=env, check=True)


if __name__ == "__main__":
    main_guard(main)
