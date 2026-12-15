#!/usr/bin/env python3
"""Run a real quantized classifier, then check labels, features, logits and counters."""

from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
import gzip
import hashlib
import json
from pathlib import Path
import shutil
import statistics
import struct
import sys
import tempfile

from acceptance import FAILURE, validate_simulation
from analyze import records
from apply_patches import check_sources
from artifacts import validate_build
from build import CROSS
from common import BUILD, EMU, REF, RESULTS, ROOT, main_guard, require, run, sha256, write_json
from sta_report import is_digest, write_csv

APP = ROOT / "examples/digits"
sys.path.insert(0, str(APP))
from model import ABI_ROWS, KERNELS, NSAMPLES, checksum, dataset, fixture, predict
from train import raw

FIELDS = ("sample", "variant", "cycles", "instret", "label", "prediction", "checksum")
FILES = ("digits.log", "abi.log", "abi.bin.gz")
MARKER = f"DIGITS samples={NSAMPLES} paths={len(KERNELS)} FAIL=0"
ABI_PASS = f"DIGITS_ABI PASS samples={ABI_ROWS} paths={len(KERNELS)} logits={ABI_ROWS*len(KERNELS)*10}"
RECORD = struct.Struct("<I11iI32b")


def sources():
    inputs = [APP / n for n in ("abi.py", "model.json", "model.py", "train.py", "optdigits.tra.gz",
              "optdigits.tes.gz", "Makefile", "main.c", "vector.S")]
    inputs += [ROOT / "tests/target/common.h", ROOT / "tests/test_nemu.py"]
    return {str(p.relative_to(ROOT)): sha256(p) for p in inputs}


@lru_cache(maxsize=1)
def oracle():
    raw(training=True)
    return [predict(x) for x, _ in dataset()]


def read_abi(blob):
    """Check all results, including every channel rather than just argmax."""
    require(len(blob) == ABI_ROWS * len(KERNELS) * RECORD.size, "Incomplete digit ABI stream")
    retired = {}
    rows = iter(RECORD.iter_unpack(blob))
    for i, (hidden, logits, prediction) in enumerate(oracle()):
        for j in range(len(KERNELS)):
            count, *observed = next(rows)
            require(observed == [*logits, prediction, 0x5a5a5a5a, *hidden],
                    f"Digit ABI mismatch at row {i} on {KERNELS[j]}")
            if i < NSAMPLES:
                require(count > 0, "Missing instret measurement in ABI trace")
                retired[i, j] = count
            else:
                require(count == 0, "Unexpected measurement outside timing subset")
    return retired


def summarize(rows):
    costs = {}
    cycles = {}
    for j, name in enumerate(KERNELS):
        group = [r for r in rows if r["variant"] == j]
        cycles[name] = values = [r["cycles"] for r in group]
        costs[name] = dict(median=statistics.median(values), minimum=min(values), maximum=max(values),
                           median_instret=statistics.median(r["instret"] for r in group))
    rvv = min(("row", "column"), key=lambda k: costs[k]["median"])
    ratios = {}
    for key in ("dot", "acc"):
        r = [a/b for a, b in zip(cycles[rvv], cycles[key], strict=True)]
        ratios[key] = dict(paired_median=statistics.median(r), minimum=min(r), maximum=max(r),
                           wins=sum(x > 1 for x in r))
    correct = sum(g[2] == y for g, (_, y) in zip(oracle(), dataset(), strict=True))
    return dict(rtl_samples=NSAMPLES, windows=len(rows), test_images=ABI_ROWS, correct=correct,
                best_rvv=rvv, costs=costs, ratios=ratios)


def measurements(directory, reference):
    text = (directory / "digits.log").read_text()
    validate_simulation(text, "digits", "digits.log", (MARKER,), reference)
    log = (directory / "abi.log").read_text()
    require(not FAILURE.search(log) and log.splitlines().count(ABI_PASS) == 1, "Digit ABI test failed")
    counts = read_abi(gzip.decompress((directory / "abi.bin.gz").read_bytes()))
    rows = records(text, "DIGIT", FIELDS)
    order = [(i, (i+j) % len(KERNELS)) for i in range(NSAMPLES) for j in range(len(KERNELS))]
    require([(r["sample"], r["variant"]) for r in rows] == order, "Missing or reordered digit sample")
    for row in rows:
        i, j = row["sample"], row["variant"]
        h, z, p = oracle()[i]
        require(row["label"] == dataset()[i][1] and row["prediction"] == p and
                row["checksum"] == checksum(h, z) and row["cycles"] > 0 and
                row["instret"] == counts[i, j], f"Incorrect inference or counter boundary: {row}")
    return rows, summarize(rows)


def verify(directory, run_all):
    data = json.loads((directory / "manifest.json").read_text())
    require(data["build"] == run_all["build"] and data["sources"] == sources() and
            data["fixture"] == hashlib.sha256(fixture().encode()).hexdigest() and
            set(data["images"]) == {"digits.bin", "digits.txt", "digits.elf"} and
            all(is_digest(v) for v in data["images"].values()) and
            data["files"] == {f: sha256(directory / f) for f in FILES},
            "Stale digit experiment or unrelated binaries")
    rows, summary = measurements(directory, run_all["reference"])
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "timing.csv"
        write_csv(path, rows)
        require(path.read_bytes() == (directory / path.name).read_bytes() and
                summary == json.loads((directory / "summary.json").read_text()), "Digit summary is stale")
    print(f"DIGITS PASS {run_all['architecture']} {summary['correct']}/{ABI_ROWS} "
          f"{NSAMPLES} RTL images × {len(KERNELS)} kernels")
    return data, summary


def main():
    check_sources()
    build = {k: validate_build(k) for k in ("emu", "nemu", "apps")}
    inputs = sources()
    work = Path(tempfile.mkdtemp(dir=BUILD, prefix="digits-"))
    print(f"Digit work directory: {work}", flush=True)
    header = work / "fixture.h"
    header.write_text(fixture())
    run(["make", "ARCH=riscv64-xs", f"CROSS_COMPILE={CROSS}", f"VDOT_OUT={work}"],
        cwd=APP, log=work / "compile.log")

    def binaries():
        return {f"digits.{ext}": sha256(work / f"digits.{ext}") for ext in ("bin", "elf", "txt")}

    images = binaries()
    with ThreadPoolExecutor(max_workers=2) as pool:
        abi = pool.submit(run, [sys.executable, APP / "abi.py", REF, work],
                          cwd=work, log=work / "abi.log")
        sim = pool.submit(run, [EMU, f"--diff={REF}", "-F", BUILD / "boot.bin", "-i",
                          work / "digits.bin", "--ram-size=128MB", "-C", "1500000"],
                          cwd=work, log=work / "digits.log",
                          env={"OMP_NUM_THREADS": "1", "OMP_THREAD_LIMIT": "1"})
        abi.result()
        sim.result()
    require(build == {k: validate_build(k) for k in build} and inputs == sources() and
            images == binaries() and header.read_text() == fixture(), "Digit experiment inputs changed")
    data = dict(build=build, sources=inputs, fixture=sha256(header), images=images,
                files={k: sha256(work / k) for k in FILES})
    rows, summary = measurements(work, str(REF))
    write_csv(work / "timing.csv", rows)
    write_json(work / "summary.json", summary)
    write_json(work / "manifest.json", data)
    verify(work, dict(build=build, reference=str(REF), architecture=build["emu"]["architecture"]))
    out = RESULTS / "digits"
    out.mkdir(parents=True, exist_ok=True)
    (out / "manifest.json").unlink(missing_ok=True)
    for name in [*FILES, "timing.csv", "summary.json", "manifest.json"]:
        shutil.copyfile(work / name, out / name)


if __name__ == "__main__":
    main_guard(main)
