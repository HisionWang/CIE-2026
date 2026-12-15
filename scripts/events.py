#!/usr/bin/env python3
"""Link passive Verilator observers and follow speculative dots from ROB allocation to retirement."""

from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
import re
import gzip
import hashlib
import json
import os
from pathlib import Path
import shutil
import tempfile

from acceptance import SUITES, plain, validate_simulation
from apply_patches import check_sources
from artifacts import validate_build
from common import (BUILD, REF, RESULTS, ROOT, XS, architecture, main_guard, require,
                    run, sha256, wakeup, write_json)
from sta_report import is_digest
from waveform import vcd
from trace_model import analyze_issue, expected_retirements, replay_network, vadd

PROBE = ROOT / "tests/observe.sv"
IMAGES = ("existing", "redirect", "latency", "throughput")


def logs(image):
    return ["rob", "vf13", "vf15", "sources", "queue"] + (
        ["add13", "add15"] if image == "existing" else [])


def flushed(tag, event):
    target, inclusive = event
    age = (tag - target) % 96
    return 0 < age < 48 or (age == 0 and inclusive == 1)


def arithmetic(op, vl, src):
    size = 2 if op == 0xe7 else 1
    require(vl == (16 if op == 0x167 else 8), "Unexpected VL during observed execution")
    total = src[2] & 0xffffffff if op == 0x167 else 0
    for i in range(vl):
        a, b = (int.from_bytes(s.to_bytes(16, "little")[size*i:size*(i+1)],
                               "little", signed=True) for s in src[:2])
        total += a*b
    return total % (1 << (64 if size == 2 else 32))


def event_rows(text, allowed):
    last = -1
    for line in text.splitlines():
        t, kind, tag, *fields = line.split(",")
        t, tag = int(t), int(tag)
        require(t >= last and 0 <= tag < 96 and kind in allowed, f"Bad event {line}")
        last = t
        yield t, kind, tag, fields


def replay(arch, wake, image, records):
    """Reconstruct the 48-entry, two-epoch ROB, validating all custom retirements.

    Flush timing is observed at two separate interfaces. The ROB determines
    architectural cancellation. Parent redirects determine whether a result
    is still expected on the speculative writeback bus.
    """
    transactions, active, allocated = [], {}, defaultdict(list)
    retired = []
    for tick, kind, tag, values in event_rows(records["rob"], {"Q", "R", "C"}):
        if kind == "R":
            level, = map(int, values)
            require(level in (0, 1), "Invalid ROB redirect")
            for key in list(active):
                if flushed(key, (tag, level)):
                    active.pop(key)["redirect"] = tick
            continue
        pdest, pc, word = values
        detail = (int(pdest), int(pc, 16), int(word, 16))
        if kind == "Q":
            require(tag not in active, f"Unreleased ROB tag {tag} at {tick}")
            request = dict(allocated=tick, detail=detail, tag=tag)
            active[tag] = request
            allocated[tag].append(request)
            transactions.append(request)
        else:
            require(tag in active and active[tag]["detail"] == detail, f"Wrong commit at {tick}: {detail}")
            request = active.pop(tag)
            request["retired"] = tick
            retired.append(request)
    require(not active, "A custom instruction did not retire or redirect")
    summary = Counter()
    writes = {}
    for port in (13, 15):
        issued, redirects, wb = [], {}, {}
        writes[port] = wb
        for tick, kind, tag, values in event_rows(records[f"vf{port}"], {"F", "I", "W"}):
            if kind == "F":
                level, = map(int, values)
                require(tick not in redirects and level in (0, 1), "Corrupt execution redirect")
                redirects[tick] = (tag, level)
            elif kind == "I":
                dest, ready, encoded, fields, vl, *args = values
                op = int(encoded, 16)
                require(op in (0x78, 0x67, 0xe7, 0x167), "Unexpected custom opcode")
                mode = {0x78: 0, 0x67: 0, 0xe7: 1, 0x167: 2}[op]
                require(len(args) == 3 and ready == "1" and (port == 13 or op == 0x78) and
                        (mode or op == (0x78 if arch == "fast" else 0x67)),
                        "Unexpected producer or blocked parent")
                candidates = [q for q in allocated[tag] if q["allocated"] <= tick]
                require(candidates, f"Operation issued without matching allocation at {tick}")
                q = candidates[-1]
                pdest, _, word = q["detail"]
                packed = ((word >> 27) & 3) << 15 | ((word >> 15) & 1023) << 5 | ((word >> 7) & 31)
                require((word & 0xfe00707f) == (0xc200000b + (mode << 27)) and
                        packed == int(fields, 16) and int(dest) == pdest and "issued" not in q,
                        f"Instruction/producer mismatch at {tick} for {q}")
                operands = [int(x, 16) for x in args]
                q.update(issued=tick, port=port, op=op, packed=packed, operands=operands,
                         cycles=1 if op == 0x78 else 2, expected=arithmetic(op, int(vl), operands))
                issued.append(q)
            else:
                dest, ready, exception, value, equal = values
                require(tick not in wb and ready == equal == "1" and exception == "0",
                        f"Unexpected writeback bus state at {tick}")
                wb[tick] = (tag, int(dest), int(value, 16))
        for q in issued:
            tick = q["issued"]
            due = tick + q["cycles"]
            killed = any(t in redirects and flushed(q["tag"], redirects[t]) for t in range(tick, due))
            if killed:
                require("redirect" in q and (due not in wb or wb[due][:2] != (q["tag"], q["detail"][0])),
                        f"Killed instruction returned or committed: {q}")
            else:
                require(wb.get(due) == (q["tag"], q["detail"][0], q["expected"]),
                        f"Incorrect writeback at {due} for {q}, got {wb.get(due)}")
                q["wb"] = due
            summary[f"vf{port}_issued"] += 1
    for q in transactions:
        summary["allocated"] += 1
        if "retired" in q:
            require("wb" in q and q["wb"] <= q["retired"], f"No result before commit for {q}")
            summary["retired"] += 1
        elif "wb" in q:
            summary["speculative_wb"] += 1
        elif "issued" in q:
            summary["cancel_in_flight"] += 1
        else:
            summary["cancel_before_issue"] += 1
    expected = expected_retirements(image)
    require([(q["detail"][2], q["expected"]) for q in retired] == expected,
            "Custom retirement stream differs from program-order oracle")
    if image == "redirect":
        require(summary["allocated"] > len(expected) and
                summary["speculative_wb"] + summary["cancel_in_flight"] > 0,
                "No post-issue speculation observed")
    network = replay_network(arch, wake, records, transactions, event_rows, writes)
    stats = dict(counts=dict(summary), sources=network, **analyze_issue(image, retired))
    if image == "existing":
        stats["vadd"] = vadd(records)
    return stats


def observation_files(image):
    extra = ("vadd.vcd",) if image == "existing" else ()
    return (SUITES[image][0], *(f"{l}.csv.gz" for l in logs(image)), *extra)


def counters(text):
    """Only compare guest observations. Different host execution times are expected."""
    lines = plain(text).splitlines()
    guest = [line for line in lines if re.search(r"^Core-0 instrCnt = ", line)]
    require(len(guest) == 1, "Missing guest instruction and cycle totals")
    return guest + [line for line in lines if line.startswith(("STREAM,", "LAT,", "OVH,", "BRANCH,"))]


def verify(directory, run_all, core=None):
    meta = json.loads((directory / "manifest.json").read_text())
    build = run_all["build"]
    arch = run_all["architecture"]
    require(meta["build"] == build and meta["probe"] == sha256(PROBE) and
            is_digest(meta["observed_emu"]) and is_digest(meta["rtl_tree"]) and
            set(meta["experiments"]) == set(IMAGES),
            "Event run does not match the measured RTL and images")
    for image in IMAGES:
        folder = directory / image
        record = meta["experiments"][image]
        name, markers = SUITES[image]
        require(record["files"] == {f: sha256(folder / f) for f in observation_files(image)},
                "Event files changed")
        text = (folder / name).read_text()
        validate_simulation(text, image, name, markers, run_all["reference"])
        if core is not None:
            require(counters(text) == counters((core / name).read_text()),
                    "The probe instrumented emulator changed guest execution")
        evidence = {l: gzip.decompress((folder / f"{l}.csv.gz").read_bytes()).decode() for l in logs(image)}
        stats = replay(arch, build["emu"]["wakeup"], image, evidence)
        if image == "existing":
            require((folder / "vadd.vcd").read_text() == vcd(evidence), "VADD trace is stale")
        require(stats == record["summary"], "Event summary is stale")
        print(f"EVENTS PASS {arch} {image} {stats['counts']}")
    return meta


def rtl_digest():
    """Include all generated modules in the auxiliary simulator cache key."""
    sources = {}
    for folder in ("rtl", "generated-src"):
        for file in sorted((XS / "build" / folder).rglob("*")):
            if file.is_file() and file.suffix in {".v", ".sv", ".vh", ".svh", ".h", ".cpp"}:
                sources[str(file.relative_to(XS / "build"))] = sha256(file)
    require("rtl/SimTop.sv" in sources and len(sources) > 1000, "Incomplete generated RTL")
    return hashlib.sha256(json.dumps(sources, sort_keys=True).encode()).hexdigest()


def observe(work, arch):
    jobs = int(os.environ.get("JOBS", 16))
    require(jobs > 0, "JOBS must be positive")
    source = work / "events.sv"
    source.write_text(("`define FAST_DOT\n" if arch == "fast" else "") +
                      ("`define EARLY_WAKEUP\n" if wakeup() == "1" else "") + PROBE.read_text())
    command = ["make", "-C", XS / "difftest", "verilator-emu", "NUM_CORES=1",
               "RTL_SUFFIX=sv", "EMU_TRACE=0", "WITH_DRAMSIM3=0", f"VERILATOR_BUILD_DIR={work}",
               f"TIMELOG={work}/timing.log", f"SIM_TOP_V={XS}/build/rtl/SimTop.sv {source}", f"-j{jobs}"]
    run(command, log=work / "build.log")
    return work / "emu"


def main():
    check_sources()
    arch = architecture()
    components = {name: validate_build(name) for name in ("emu", "apps", "nemu")}
    top = BUILD / "observe"
    top.mkdir(parents=True, exist_ok=True)
    key = dict(rtl=rtl_digest(), probe=sha256(PROBE), emu=components["emu"])
    cache = top / "build.json"
    cached = json.loads(cache.read_text()) if cache.is_file() else {}
    binary = top / cached.get("folder", "none") / "emu"
    if not (cached.get("key") == key and binary.is_file() and sha256(binary) == cached["binary"]):
        work = Path(tempfile.mkdtemp(dir=top, prefix="observed-"))
        binary = observe(work, arch)
        require(key["rtl"] == rtl_digest(), "Generated RTL changed while linking observers")
        write_json(cache, dict(folder=work.name, key=key, binary=sha256(binary)))
    observed = sha256(binary)
    report = Path(tempfile.mkdtemp(dir=top, prefix="trace-"))
    print(f"Observer data: {report}", flush=True)

    def simulate(image):
        folder = report / image
        folder.mkdir()
        name, markers = SUITES[image]
        command = [binary, f"--diff={REF}", "-F", BUILD / "boot.bin", "-i",
                   BUILD / "images" / (image + ".bin"), "--ram-size=128MB", "-C", "3000000"]
        proc = run(command, cwd=folder, log=folder / name,
                   env={"OMP_NUM_THREADS": "1", "OMP_THREAD_LIMIT": "1"})
        validate_simulation(proc.stdout, image, name, markers, REF)
        traces = {l: (folder / (l + ".csv")).read_text() for l in logs(image)}
        stats = replay(arch, wakeup(), image, traces)
        if image == "existing":
            (folder / "vadd.vcd").write_text(vcd(traces))
        for label, trace in traces.items():
            (folder / f"{label}.csv.gz").write_bytes(gzip.compress(trace.encode(), mtime=0))
        files = {f: sha256(folder / f) for f in observation_files(image)}
        return dict(files=files, summary=stats)

    jobs = int(os.environ.get("SIM_JOBS", "2"))
    require(jobs > 0, "SIM_JOBS must be positive")
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        experiments = dict(zip(IMAGES, pool.map(simulate, IMAGES), strict=True))
    require(all(validate_build(k) == v for k, v in components.items()) and
            observed == sha256(binary) and key["rtl"] == rtl_digest() and
            key["probe"] == sha256(PROBE), "Associated build changed")
    write_json(report / "manifest.json", dict(build=components, observed_emu=observed,
               rtl_tree=key["rtl"], probe=key["probe"], experiments=experiments))
    verify(report, dict(architecture=arch, reference=str(REF), build=components))
    out = RESULTS / "events"
    out.mkdir(parents=True, exist_ok=True)
    (out / "manifest.json").unlink(missing_ok=True)
    for image in IMAGES:
        (out / image).mkdir(exist_ok=True)
        for name in observation_files(image):
            shutil.copyfile(report / image / name, out / image / name)
    shutil.copyfile(report / "manifest.json", out / "manifest.json")


if __name__ == "__main__":
    main_guard(main)
