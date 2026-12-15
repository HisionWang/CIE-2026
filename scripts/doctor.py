#!/usr/bin/env python3
"""Check build tools without installing packages or changing the host."""

import os
import shutil

from common import BUILD, XS, main_guard, require, run, write_json


def main():
    cross = os.environ.get("CROSS_COMPILE", "riscv64-unknown-linux-gnu-")
    tools = ("git", "make", "cc", "gcc", "g++", "java", "mill", "verilator",
             "flex", "bison", "pkg-config", cross + "gcc", cross + "objcopy",
             cross + "objdump", cross + "ld", cross + "ar")
    versions = {}
    BUILD.mkdir(parents=True, exist_ok=True)
    for tool in tools:
        path = shutil.which(tool)
        require(path is not None, f"Missing tool: {tool}; see docs/REPRODUCE.md")
        if tool == "java":
            command = [tool, "-version"]
        else:
            command = [tool, "--version"]
        proc = run(command, cwd=XS if XS.is_dir() else BUILD)
        versions[tool] = dict(path=path, version=proc.stdout.splitlines()[0])
    write_json(BUILD / "tools.json", versions)
    print("DOCTOR PASS")


if __name__ == "__main__":
    main_guard(main)
