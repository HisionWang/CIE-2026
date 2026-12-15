#!/usr/bin/env python3
"""Replay the generated VFEX0/VFEX2 parents with real ROB redirects and clock gates."""

from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
import gzip
import json
from pathlib import Path
import re
import shutil
import tempfile

from apply_patches import check_sources
from artifacts import source_id, validate_build
from common import (ARCHITECTURES, BUILD, RESULTS, ROOT, XS, architecture, main_guard,
                    require, sha256, write_json)
from ppa import execute, hierarchy
from sta_report import is_digest
from workloads import words

DRIVER = ROOT / "tests/parent_driver.cpp"
COUNT = 8192
TOPS = ("ExeUnit_13", "ExeUnit_15")
ADD, MUL, HIGH, MAC = 0x40, 0x60, 0x61, 0x72
SHORT, SHARED, WIDE, ACC = 0x78, 0x67, 0xe7, 0x167
DOTS = (SHORT, SHARED, WIDE, ACC)
ALU = (ADD, SHORT)
HEADER = ("cycle,ready,valid,rob,pdest,vec_wen,v0_wen,exception,trap_valid,fields,"
          "vxsat,wflags,forward,vector,v0\n")


@dataclass(frozen=True)
class Request:
    cycle: int
    valid: bool
    op: int
    dest: int
    vl: int
    fields: int
    redirect: bool
    target: int
    inclusive: bool
    operands: tuple

    def line(self):
        data = (self.valid, self.op, self.cycle % 96, self.dest, self.vl, self.fields,
                self.redirect, self.target % 96, self.inclusive, *self.operands)
        return " ".join(str(int(v)) for v in data) + "\n"

    def kills(self, item):
        # Use the increasing tag, independently of the hardware flag/index compare.
        return self.redirect and (item.cycle > self.target or
                                  (self.inclusive and item.cycle == self.target))

    def fault(self):
        return self.op in DOTS and self.vl != (16 if self.op == ACC else 8)

    def result(self):
        width = 16 if self.op == WIDE else 8
        size = width // 8
        x, y, z = [b"".join(word.to_bytes(4, "little") for word in self.operands[i:i+4])
                   for i in (0, 4, 8)]
        total = int.from_bytes(z[:4], "little") if self.op == ACC else 0
        for offset in range(0, 8 if self.op in (SHORT, SHARED) else 16, size):
            a, b = (int.from_bytes(v[offset:offset+size], "little", signed=True) for v in (x, y))
            if self.op in DOTS:
                total += a * b
            else:
                value = {ADD: a+b, MUL: a*b, HIGH: (a*b) >> 8, MAC: a*b+z[offset]}[self.op]
                total += (value & 255) << (8 * offset)
        bits = 64 if self.op == WIDE else 32 if self.op in DOTS else 128
        return total % (1 << bits)


def operations(top, arch):
    alu = [ADD, SHORT] if arch == "fast" else [ADD]
    if top == TOPS[1]:
        return alu
    return alu + [MUL, HIGH, MAC, WIDE, ACC] + ([] if arch == "fast" else [SHARED])


def stimulus(top, arch):
    """One reserved WB port. An ALU cannot launch one cycle behind a MAC."""
    ops = operations(top, arch)
    rng = words(0x44C10000 + TOPS.index(top))
    reserved = False
    for t in range(COUNT + 2):
        op = ops[next(rng) % len(ops)]
        valid = 0 < t <= COUNT and next(rng) % 12 != 0 and not (reserved and op in ALU)
        reserved = valid and op not in ALU
        dest = next(rng) % 128
        width = 8 if op in (SHORT, SHARED, WIDE) else 16
        vl = (width + next(rng) % 16 + 1) % 17 if op in DOTS and next(rng) % 7 == 0 else width
        fields = (next(rng) & 0x7fff) | {WIDE: 1 << 15, ACC: 2 << 15}.get(op, 0)
        redirect = t > 2 and next(rng) % 5 == 0
        target = t - next(rng) % 3
        yield Request(t, valid, op, dest, vl, fields, redirect, target, bool(next(rng) & 1),
                      tuple(next(rng) for _ in range(12)))


def scoreboard(top, arch, raw):
    """Separate tag oracle for operations squashed at launch or in the second stage."""
    lines = raw.splitlines()
    require(len(lines) == COUNT + 2, "Truncated parent trace")
    counts = Counter()
    checked = Counter()
    prior = None
    for req, line in zip(stimulus(top, arch), lines, strict=True):
        fields = line.split(",")
        require(len(fields) == 15 and all(re.fullmatch("[0-9a-f]{32}", s) for s in fields[12:]),
                f"Malformed parent trace {top} at {req.cycle}")
        cycle, ready, valid, tag, dest, vec, v0, exc, fault, meta, sat, flags = map(int, fields[:12])
        where = f"{top} cycle {cycle}"
        require(cycle == req.cycle and ready == 1, f"Unexpected issue time or blocked FU at {where}")
        due = prior
        prior = None
        if due and req.kills(due):
            counts["killed_stage1"] += 1
            due = None
        if req.valid:
            counts["issued"] += 1
            if req.kills(req):
                counts["killed_at_issue"] += 1
            elif req.op in ALU:
                require(not due, "Generator scheduled a WB collision")
                due = req
            else:
                prior = req
        if req.redirect:
            counts["redirects"] += 1
        require(valid == int(due is not None), f"Lost operation or invalid writeback at {where}")
        require((fault, meta) == ((1, due.fields) if due and due.fault() else (0, 0)),
                f"Unqualified or misaligned deferred trap payload at {where}: {line}")
        if due is None:
            continue
        expected = due.fault()
        mask = due.fields & 31 == 0
        require((tag, dest, vec, v0, exc, fault, sat, flags) ==
                (due.cycle % 96, due.dest, not mask, mask, expected, expected, 0, 0),
                f"Wrong response controls at {where}: {line}")
        if expected:
            counts["faults"] += 1
        else:
            require(all(int(s, 16) == due.result() for s in fields[12:]),
                    f"Forward/WB result mismatch at {where}: {line}")
            checked[f"0x{due.op:03x}"] += 1
            counts["checked"] += 1
            counts["mask_dest"] += mask
    require(not prior and counts["issued"] == sum(counts[k] for k in
            ("killed_stage1", "killed_at_issue", "checked", "faults")) and
            min(counts["killed_at_issue"], counts["mask_dest"], counts["checked"]) > 0 and
            (top != TOPS[0] or counts["killed_stage1"] > 0) and
            set(checked) == {f"0x{x:03x}" for x in operations(top, arch)},
            "Insufficient operation or redirect coverage")
    return dict(counts=dict(counts), checked_by_op=dict(checked))


def verify(directory, rtl=None):
    data = json.loads((directory / "manifest.json").read_text())
    arch = data["architecture"]
    require(arch in ARCHITECTURES and data["source"] == source_id("emu") and
            data["driver"] == sha256(DRIVER) and set(data["parents"]) == set(TOPS),
            "Unexpected parent driver, sources or target set")
    for top in TOPS:
        record = data["parents"][top]
        modules = record["modules"]
        require({top, "ClockGate", "VIAluFix", top.replace("ExeUnit", "Dispatcher")} <= modules.keys()
                and ("VIMacU" in modules) == (top == TOPS[0]) and
                all(is_digest(v) and (not rtl or name not in rtl or v == rtl[name])
                    for name, v in modules.items()), "Unexpected parent hierarchy")
        waveform = directory / f"{top}.vcd"
        trace = directory / f"{top}.csv.gz"
        require(sha256(waveform) == record["vcd"] and sha256(trace) == record["events"] and
                "#63500\n" in waveform.read_text(), "Parent trace missing or modified")
        with gzip.open(trace, "rt") as stream:
            require(stream.readline() == HEADER, "Parent trace schema changed")
            summary = scoreboard(top, arch, stream.read())
        require(summary == record["summary"], "Stale parent results")
        print(f"PARENT PASS {arch} {top} {summary['counts']}")
    return data


def exercise(top, arch, rtl, work, out):
    folder = work / top
    folder.mkdir()
    modules = hierarchy(rtl, top)
    source = folder / "parent.sv"
    source.write_text("\n".join(modules.values()) + "\n")
    flags = ["-O2"]
    if top == TOPS[0]:
        flags.append("-DHAS_MAC")
    if top == TOPS[0] or arch == "fast":
        flags.append("-DHAS_DOT")
    execute(["verilator", "-DSYNTHESIS", "--cc", "--exe", "--build", "-j", "2",
             "--prefix", "VParent", "--trace", "--trace-depth", "1", "-Wno-fatal",
             "--top-module", top, "--Mdir", "obj", "-CFLAGS", " ".join(flags), source, DRIVER],
            folder, "build.log")
    import subprocess
    proc = subprocess.run([folder / "obj/VParent"], cwd=folder, capture_output=True, text=True,
                          input="".join(r.line() for r in stimulus(top, arch)))
    require(proc.returncode == 0, f"Parent simulation failed: {proc.stderr[-500:]}")
    summary = scoreboard(top, arch, proc.stdout)
    waveform = out / f"{top}.vcd"
    trace = out / f"{top}.csv.gz"
    shutil.copyfile(folder / "parent.vcd", waveform)
    trace.write_bytes(gzip.compress((HEADER + proc.stdout).encode(), mtime=0))
    return dict(modules={name: sha256(rtl / f"{name}.sv") for name in modules},
                vcd=sha256(waveform), events=sha256(trace), summary=summary)


def main():
    arch = architecture()
    check_sources()
    emu = validate_build("emu")
    work = Path(tempfile.mkdtemp(dir=BUILD, prefix="parent-"))
    out = RESULTS / "parents"
    out.mkdir(parents=True, exist_ok=True)
    (out / "manifest.json").unlink(missing_ok=True)
    print(f"Parent work directory: {work}", flush=True)
    with ThreadPoolExecutor(max_workers=len(TOPS)) as pool:
        runs = pool.map(lambda t: exercise(t, arch, XS / "build/rtl", work, out), TOPS)
        parents = dict(zip(TOPS, runs, strict=True))
    write_json(out / "manifest.json", dict(architecture=arch, source=source_id("emu"),
                                           driver=sha256(DRIVER), parents=parents))
    verify(out, emu["rtl"])


if __name__ == "__main__":
    main_guard(main)
