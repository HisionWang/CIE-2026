"""Long-window cross-check of the existing 16-operation, variable-chain loop."""

import argparse
from functools import lru_cache
import hashlib
import json
from pathlib import Path
import shutil
import statistics
import tempfile

from acceptance import validate_simulation
from analyze import records
from artifacts import validate_build
from build import CROSS
from common import BUILD, RESULTS, ROOT, EMU, REF, main_guard, require, run, sha256, write_json
from sta_report import is_digest, write_csv

APP = ROOT / "tests/steady"
CHAINS = (1, 2, 4, 8, 16)
LENGTHS = (1024, 4096)
MASK = 0xffffffff
FIELDS = ("sample", "chains", "n", "cycles", "instret", "checksum")


def inputs():
    return {str(p.relative_to(ROOT)): sha256(p) for p in (Path(__file__), APP / "Makefile",
            APP / "main.c", APP / "loop.S", ROOT / "tests/target/common.h", ROOT / "tests/target/sweep_asm.S")}


@lru_cache(maxsize=1)
def fixture():
    """Precompute the scalar recurrence outside the simulator and time only the kernel."""
    def literal(arr):
        if isinstance(arr, int):
            return hex(arr) + "u"
        return "{" + ",".join(map(literal, arr)) + "}"

    def signed(word):
        return [(word >> i & 255) - (256 if word >> i & 128 else 0) for i in range(0, 32, 8)]

    coeff = [0xfd05f53f, 0x02ff7f80, 0x57934513, 0x2d18714d]
    weights = signed(coeff[0]) + signed(coeff[1])
    seeds, expected, hashes = [], [], {}
    for s in range(7):
        seeds.append([[int.from_bytes(hashlib.sha256(bytes((s, j, w))).digest()[:4], "little")
                       for w in range(4)] for j in range(16)])
        expected.append([])
        for c in CHAINS:
            expected[-1].append([])
            for n in LENGTHS:
                values = []
                h = 2166136261
                for a, b, _, _ in seeds[-1][:c]:
                    for _ in range(n//c):
                        a = sum(x*y for x, y in zip(signed(a) + signed(b), weights, strict=True)) & MASK
                        b = 0
                    values.append(a)
                    for word in (a, 0, 0, 0):
                        h = ((h ^ word)*16777619) & MASK
                expected[-1][-1].append(values)
                hashes[s, c, n] = h
    header = "".join(f"static const uint32_t {name} ALIGNED = {literal(values)};\n" for name, values in
                     (("coeff[4]", coeff), ("seeds[7][16][4]", seeds), ("expected[7][5][2][16]", expected)))
    return header, hashes


def measure(directory, ref):
    text = (directory / "steady.log").read_text()
    validate_simulation(text, "steady", "steady.log", ["LONG_CHECK vectors=434 FAIL=0"], ref)
    rows = records(text, "LONG", FIELDS)
    hashes = fixture()[1]
    values = {}
    for r in rows:
        key = r["sample"], r["chains"], r["n"]
        n = r["n"]
        require(key not in values and hashes.get(key) == r["checksum"] and
                r["instret"] == n + n//8 + 4 and r["cycles"] >= n//2, "Bad long-window result")
        values[key] = r["cycles"]
    require(values.keys() == hashes.keys(), "Missing long-window measurements")
    summary = []
    for c in CHAINS:
        slopes = [(values[s, c, 4096] - values[s, c, 1024])/3072 for s in range(7)]
        require(min(slopes) > 0, "Non-positive long-window slope")
        summary.append(dict(chains=c, minimum=min(slopes), median=statistics.median(slopes),
                            maximum=max(slopes), slopes=slopes,
                            raw_4096=statistics.median(values[s, c, 4096] for s in range(7))/4096))
    return rows, summary


def identity(run_data):
    if "build" not in run_data:
        return {k: run_data["files"][k] for k in ("emu", "riscv64-nemu-interpreter-so", "boot.bin")}
    return {k: run_data["build"][part]["files"][k] for part, k in
            (("emu", "emu"), ("nemu", "riscv64-nemu-interpreter-so"), ("apps", "boot.bin"))}


def verify(directory, core):
    data = json.loads((directory / "manifest.json").read_text())
    require(data["inputs"] == inputs() and data["core"] == identity(core) and
            data["fixture"] == hashlib.sha256(fixture()[0].encode()).hexdigest()
            and is_digest(data["image"]) and data["log"] == sha256(directory / "steady.log"),
            "Stale steady-state experiment")
    rows, summary = measure(directory, core["reference"])
    with tempfile.TemporaryDirectory() as tmp:
        target = Path(tmp) / "timing.csv"
        write_csv(target, rows)
        require(target.read_bytes() == (directory / "timing.csv").read_bytes()
                and json.loads((directory / "summary.json").read_text()) == summary, "Bad steady timing")
    print("LONG PASS", *(round(r["median"], 4) for r in summary))
    return data["image"], summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--original-deps", type=Path)
    args = parser.parse_args()
    if args.original_deps:
        base = args.original_deps.resolve()
        emu, ref = base / "XiangShan/build/verilator-compile/emu", base / "NEMU/build" / REF.name
        folder = RESULTS / "original"
        core = json.loads((folder / "run.json").read_text())
    else:
        emu, ref = EMU, REF
        folder = RESULTS
        core = dict(build={k: validate_build(k) for k in ("emu", "nemu", "apps")}, reference=str(ref))
    work = Path(tempfile.mkdtemp(dir=BUILD, prefix="steady-"))
    print(f"Steady experiment directory: {work}", flush=True)
    sources = inputs()
    (work / "fixture.h").write_text(fixture()[0])
    run(["make", "ARCH=riscv64-xs", f"CROSS_COMPILE={CROSS}", f"VDOT_OUT={work}"],
        cwd=APP, log=work / "compile.log")
    binary = work / "steady.bin"

    def check():
        require(identity(core) == {p.name: sha256(p) for p in (emu, ref, BUILD / "boot.bin")}
                and inputs() == sources, "Wrong core or changed long-window inputs")
        return sha256(binary)

    image = check()
    run([emu, f"--diff={ref}", "-F", BUILD / "boot.bin", "-i", binary, "--ram-size=128MB",
         "-C", "3000000"], cwd=work, log=work / "steady.log",
        env={"OMP_NUM_THREADS": "1", "OMP_THREAD_LIMIT": "1"})
    require(check() == image, "Long-window binary changed")
    rows, summary = measure(work, ref)
    write_csv(work / "timing.csv", rows)
    write_json(work / "summary.json", summary)
    write_json(work / "manifest.json", dict(inputs=sources, core=identity(core), image=image,
               fixture=sha256(work / "fixture.h"), log=sha256(work / "steady.log")))
    verify(work, core)
    out = folder / "steady"
    out.mkdir(parents=True, exist_ok=True)
    for f in ("steady.log", "timing.csv", "summary.json", "manifest.json"):
        shutil.copyfile(work / f, out / f)


if __name__ == "__main__":
    main_guard(main)
