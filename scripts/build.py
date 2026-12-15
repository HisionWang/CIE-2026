#!/usr/bin/env python3
"""Build NEMU, MinimalConfig RTL and the required test images."""

import argparse
import os
import re
import shutil
import socket
import tempfile

from apply_patches import check_sources
from artifacts import artifacts, emulator_id, rtl_identity, source_id, validate_build
from common import (AM, APP, BUILD, EMU, EXTRA_IMAGES, NEMU, REF, ROOT, XS,
                    architecture, main_guard, require, run, sha256, wakeup, write_json)


CROSS = os.environ.get("CROSS_COMPILE", "riscv64-unknown-linux-gnu-")
JOBS = int(os.environ.get("JOBS", "32"))


def build_nemu():
    config = ROOT / "config/nemu.config"
    require(config.read_bytes() == (NEMU / "configs/riscv64-xs-ref_defconfig").read_bytes(),
            "Recorded NEMU config differs from pinned upstream defconfig")
    flags = ["__NOT_DEFINED=1", "git_commit="]
    run(["make", *flags, "riscv64-xs-ref_defconfig"],
        cwd=NEMU, log=BUILD / "logs/nemu-config.log")
    run(["make", *flags, f"-j{JOBS}"], cwd=NEMU, log=BUILD / "logs/build-nemu.log")
    require(REF.is_file(), f"Reference library missing: {REF}")


def preserve_generated():
    generated = XS / "build"
    stale = [generated / name for name in
             ("rtl", "generated-src", "verilator-compile", "emu")]
    stale = [p for p in stale if p.exists() or p.is_symlink()]
    if stale:
        backup = tempfile.mkdtemp(prefix=".vdot-previous-", dir=generated)
        print(f"Preserving prior generated files under {backup}")
        for path in stale:
            path.rename(f"{backup}/{path.name}")
    return generated


def build_emu():
    trace = os.environ.get("EMU_TRACE", "0")
    require(trace in ("0", "1"), "EMU_TRACE must be 0 or 1")
    signature = emulator_id(trace)
    stamp = BUILD / "build-emu.json"
    # The upstream Makefile omits environment and YunSuan changes. On a
    # mismatch, isolate the generated files instead of reusing stale Verilog.
    if stamp.is_file():
        try:
            cached = validate_build("emu")
        except (RuntimeError, KeyError, ValueError, OSError):
            cached = {}
        if all(cached.get(k) == v for k, v in signature.items()):
            print(f"Reusing verified {architecture()} emulator")
            return cached
    generated = preserve_generated()
    proc = run(["make", "emu", "CONFIG=MinimalConfig", f"EMU_TRACE={trace}", "NUM_CORES=1",
         "WITH_DRAMSIM3=0", f"-j{JOBS}"],
        cwd=XS, log=BUILD / "logs/build-emu.log", env={"VDOT_ARCH": architecture(), "VDOT_WAKEUP": wakeup()})
    require(f"VDOT_ARCH={architecture()} VDOT_WAKEUP={wakeup()}" in proc.stdout,
            "Did not observe the selected VDOT_ARCH during elaboration")
    require(EMU.is_file() and not EMU.is_symlink(), f"Missing real emulator: {EMU}")
    signature["rtl"] = rtl_identity(generated / "rtl", architecture())
    return signature


def copy_image(app, name, target):
    images = BUILD / "images"
    images.mkdir(parents=True, exist_ok=True)
    for ext in ("bin", "elf", "txt"):
        shutil.copy2(app / "build" / f"{name}-riscv64-xs.{ext}",
                     images / f"{target}.{ext}")


def build_apps():
    run([CROSS + "gcc", "-c", "-o", BUILD / "boot.o", ROOT / "tests/boot.S"],
        log=BUILD / "logs/build-boot.log")
    run([CROSS + "objcopy", "-j", ".text", "-O", "binary",
         BUILD / "boot.o", BUILD / "boot.bin"])
    require((BUILD / "boot.bin").read_bytes() == bytes.fromhex(
        "9b0210009392f2016780020000000000"), "Unexpected boot ROM")
    team = os.environ.get("TEAM_NAME", "wanghao")
    ip = os.environ.get("TEAM_IP")
    if ip is None:
        ip = socket.gethostbyname(socket.gethostname())
    require(bool(re.fullmatch(r"[A-Za-z0-9_.-]+", team)), "TEAM_NAME must be a simple identifier")
    require(bool(re.fullmatch(r"[A-Za-z0-9_.:-]+", ip)), "Invalid TEAM_IP")
    cppflags = f'-DTEAM_NAME=\\"{team}\\" -DTEAM_IP=\\"{ip}\\"'
    # Refresh identity flags without overriding output paths in recursive library builds.
    run(["make", "ARCH=riscv64-xs", f"CROSS_COMPILE={CROSS}",
         f"CPPFLAGS={cppflags}", "--what-if=hello_stage1.c"], cwd=AM / "apps/hello_stage1",
        log=BUILD / "logs/build-hello.log")
    copy_image(AM / "apps/hello_stage1", "hello_stage1", "hello")
    run(["make", "ARCH=riscv64-xs", f"CROSS_COMPILE={CROSS}"], cwd=AM / "apps/vdot",
        log=BUILD / "logs/build-existing.log")
    copy_image(AM / "apps/vdot", "vdot_test", "existing")
    for mode, name in (("regression", "vdot_stage3"), ("latency", "vdot_stage3_latency")):
        run(["make", "ARCH=riscv64-xs", f"CROSS_COMPILE={CROSS}", f"MODE={mode}"],
            cwd=APP, log=BUILD / f"logs/build-{mode}.log")
        copy_image(APP, name, mode)
    for mode in EXTRA_IMAGES:
        run(["make", "ARCH=riscv64-xs", f"CROSS_COMPILE={CROSS}", f"MODE={mode}",
             f"VDOT_OUT={BUILD}", f"--what-if={mode}.c", f"--what-if={mode}_asm.S"],
            cwd=ROOT / "tests/target", log=BUILD / f"logs/build-{mode}.log")
    write_json(BUILD / "hello-identity.json", dict(team_name=team, ip_address=ip))


def manifest(component, metadata):
    paths = artifacts(component)
    for path in paths:
        require(path.is_file() and not path.is_symlink(), f"Missing build output: {path}")
    entry = dict(metadata or {}, source=source_id(component),
                 files={p.name: sha256(p) for p in paths})
    write_json(BUILD / f"build-{component}.json", entry)
    # Keep the original binary listing for users of the stage-three workflow.
    records = {str(p): sha256(p) for key in ("emu", "nemu", "apps")
               for p in artifacts(key) if p.is_file()}
    write_json(BUILD / "binaries.json", records)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--component", choices=("all", "nemu", "emu", "apps"), default="all")
    args = parser.parse_args()
    require(JOBS > 0, "JOBS must be positive")
    BUILD.mkdir(parents=True, exist_ok=True)
    check_sources()
    for component, build in (("nemu", build_nemu), ("apps", build_apps), ("emu", build_emu)):
        if args.component in ("all", component):
            manifest(component, build())
    print(f"BUILD PASS component={args.component}")


if __name__ == "__main__":
    main_guard(main)
