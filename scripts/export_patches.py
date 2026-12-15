#!/usr/bin/env python3
"""Export patches for selected files against the locked dependency revisions."""

import argparse
import hashlib
from pathlib import Path
import subprocess

from common import ROOT, load_lock, require, write_json


XS_FILES = [
    "src/main/scala/xiangshan/backend/datapath/BypassNetwork.scala",
    "src/main/scala/xiangshan/backend/Bundles.scala",
    "src/main/scala/xiangshan/backend/exu/ExeUnit.scala",
    "src/main/scala/xiangshan/backend/fu/wrapper/CSR.scala",
    "src/main/scala/xiangshan/backend/issue/IssueQueue.scala",
    "src/main/scala/xiangshan/backend/rob/ExceptionGen.scala",
    "src/main/scala/xiangshan/backend/rob/Rob.scala",
    "src/main/scala/xiangshan/backend/rob/RobBundles.scala",
    "src/main/scala/xiangshan/backend/decode/DecodeUnit.scala",
    "src/main/scala/xiangshan/backend/decode/VecDecoder.scala",
    "src/main/scala/xiangshan/backend/decode/VecExceptionGen.scala",
    "src/main/scala/xiangshan/backend/decode/isa/bitfield/RiscvInst.scala",
    "src/main/scala/xiangshan/backend/fu/wrapper/VDotConfig.scala",
    "src/main/scala/xiangshan/backend/fu/wrapper/VIAluFix.scala",
    "src/main/scala/xiangshan/backend/fu/wrapper/VIMacU.scala",
]
YUN_FILES = [
    "src/main/scala/yunsuan/encoding/Opcode/VialuOpcode.scala",
    "src/main/scala/yunsuan/encoding/Opcode/VimacOpcode.scala",
    "src/main/scala/yunsuan/package.scala",
    "src/main/scala/yunsuan/vector/VectorALU/VAluDecode.scala",
    "src/main/scala/yunsuan/vector/VectorALU/VDot64b.scala",
    "src/main/scala/yunsuan/vector/VectorALU/EmitVDot.scala",
    "src/main/scala/yunsuan/vector/vectorIMAC/VIMac64b.scala",
]
NEMU_FILES = [
    "src/isa/riscv64/include/isa-all-instr.h",
    "src/isa/riscv64/instr/decode.c",
    "src/isa/riscv64/instr/rvv/vcompute.h",
]
AM_FILES = [
    "apps/hello_stage1/Makefile", "apps/hello_stage1/hello_stage1.c",
    "apps/vdot/Makefile", "apps/vdot/vdot_test.c",
    "apps/vdot_bench/Makefile", "apps/vdot_bench/vdot_bench.c",
    "apps/vdot_stage3/Makefile", "apps/vdot_stage3/main.c",
    "apps/vdot_stage3/kernels.S", "apps/vdot_stage3/probe.c",
]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True,
                        help="Patched xs-env source root; read only")
    args = parser.parse_args()
    source = args.source.resolve()
    jobs = {
        "XiangShan": [XS_FILES, ["src/main/scala/xiangshan/Parameters.scala"]],
        "yunsuan": [YUN_FILES],
        "rocket-chip": [["src/main/scala/rocket/Instructions.scala"]],
        "NEMU": [NEMU_FILES, ["src/memory/paddr.c"]],
        "nexus-am": [AM_FILES],
    }
    expected = {}
    patch_hashes = {}
    for repo in load_lock():
        if repo["name"] not in jobs:
            continue
        checkout = source / repo["path"]
        expected[repo["name"]] = {}
        for patch_name, files in zip(repo["patches"], jobs[repo["name"]], strict=True):
            # git diff <commit> omits untracked new files (including Chisel
            # sources). Do not require git add or mutate the user's index.
            existing = subprocess.check_output(
                ["git", "ls-tree", "-r", "--name-only", repo["commit"], "--", *files],
                cwd=checkout, text=True).splitlines()
            chunks = []
            if existing:
                chunks.append(subprocess.check_output(
                    ["git", "-c", "diff.suppressBlankEmpty=true", "diff", "--binary", repo["commit"], "--", *existing],
                    cwd=checkout))
            for name in files:
                if name in existing:
                    continue
                proc = subprocess.run(
                    ["git", "diff", "--no-index", "--", "/dev/null", name],
                    cwd=checkout, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                require(proc.returncode == 1, f"Cannot export new source {name}")
                chunks.append(proc.stdout)
            content = b"".join(chunks)
            require(content, f"Empty patch: {patch_name}")
            path = ROOT / patch_name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
            patch_hashes[patch_name] = hashlib.sha256(content).hexdigest()
            for name in files:
                expected[repo["name"]][name] = hashlib.sha256(
                    (checkout / name).read_bytes()).hexdigest()
    write_json(ROOT / "patches/expected-files.json", expected)
    write_json(ROOT / "patches/checksums.json", patch_hashes)
    print(f"Exported {len(patch_hashes)} patches without changing source repositories.")


if __name__ == "__main__":
    main()
