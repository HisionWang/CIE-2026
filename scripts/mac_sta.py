"""Measure both pipeline stages of the same MACs used by mac_proof."""

from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import re
import shutil
import tempfile

from common import BUILD, require, sha256, write_json
from ppa import LOCK, PHYS, controls, execute, map_design, merge_tt, platforms, tool_versions
from sta_report import NUMBER, PERIOD_PS, cells, is_digest, one, timing, write_csv

TOP = "VIMac64b"
CLOCK = PERIOD_PS["fu"]["nangate45"]
SCRIPT = PHYS / "mac_stages.tcl"
NAMES = ("original", "retimed")


def inputs():
    return {**controls("fu", False), SCRIPT.name: sha256(SCRIPT),
            "mac_sta.py": sha256(Path(__file__)), LOCK.name: sha256(LOCK)}


def measure(directory, name):
    row = dict(design=name, period_ps=CLOCK, **cells(directory / "cells.json", TOP))
    raw = (directory / "mac.sta").read_text()
    require(raw.endswith("MAC_PATH_END\n") and "Error:" not in raw and "Warning:" not in raw
            and "No paths found" not in raw, "Invalid MAC timing report")
    full, *groups = raw.split("\nMAC_PATH ")
    row.update(timing(full, "nangate45", False, period_ps=CLOCK))
    for path, group in zip(("input", "internal", "output"), groups, strict=True):
        # all_registers -data_pins includes the async clear of the valid bit.
        # Keep that recovery/removal pair in the overall STA row, and verify
        # that the input group repeats the very same paths.
        header, *paths = group.split("Startpoint: ")
        resets = [p for p in paths if "Path Group: asynchronous" in p]
        require(len(resets) == (2 if path == "input" else 0), "Missing reset or extra paths")
        for report, key in zip(resets, ("recovery", "removal")):
            slack = float(one(r"^\s*" + NUMBER + r"\s+slack \(\w+\)$", report, "reset slack"))
            require(report.startswith("reset ") and abs(row[key + "_ps"] - 1000*slack) < 0.01,
                    "Asynchronous MAC timing mismatch")
        max_path, min_path = [p for p in paths if "Path Group: core" in p]
        label, start, end = header.split()
        require(label == path and (int(start) == row["flops"] if path != "input" else int(start) == 215)
                and int(end) == (200 if path == "output" else row["flops"]+1), "Wrong path group")
        for text, sense, title in ((max_path, "max", "setup"), (min_path, "min", "hold")):
            edges = [float(v) for v in re.findall(r" +([\d.]+)\s+clock core \(rise edge\)$", text, re.M)]
            require(edges == [0, CLOCK/1000 if sense == "max" else 0] and
                    "Path Type: " + sense in text and "Path Group: core" in text and
                    text.count("rising edge-triggered flip-flop clocked by core") ==
                    (2 if path == "internal" else 1), "Unexpected MAC timing path")
            value = float(one(r"^\s*" + NUMBER + r"\s+slack \(\w+\)$", text, "MAC path slack"))
            row[f"{path}_{title}_ps"] = round(value*1000, 3)
    return row


def verify(directory, proof):
    data = json.loads((directory / "manifest.json").read_text())
    require(data["controls"] == inputs() and data["rtl"] == [proof["original"], proof["current"]]
            and data["files"] == {f"{name}/{f}": sha256(directory / name / f)
            for name in NAMES for f in ("mac.sta", "cells.json")} and
            set(data["netlists"]) == set(NAMES) and all(map(is_digest, data["netlists"].values())),
            "Changed MAC timing evidence or different MACs")
    rows = [measure(directory / name, name) for name in NAMES]
    with tempfile.TemporaryDirectory() as td:
        f = Path(td) / "summary.csv"
        write_csv(f, rows)
        require(f.read_bytes() == (directory / "summary.csv").read_bytes(), "Stale MAC path summary")
    print("MAC STA PASS " + " ".join(f"{r['design']}={r['flops']} FFs" for r in rows))
    return rows


def run(proof_dir, proof, out):
    work = Path(tempfile.mkdtemp(dir=BUILD, prefix="mac-sta-"))
    print(f"MAC timing work directory: {work}", flush=True)
    _, libs = platforms(["nangate45"])
    lib = work / "cells.lib"
    merge_tt(libs["nangate45"]["TT"], lib)
    report = work / "evidence"
    report.mkdir()
    data = dict(controls=inputs(), versions=tool_versions("fu", True, False),
                rtl=[proof["original"], proof["current"]])

    def evaluate(item):
        name, file, module = item
        folder = work / name
        folder.mkdir()
        target = report / name
        target.mkdir()
        src = folder / "mac.sv"
        text = (proof_dir / file).read_text()
        require(text.count(f"module {module}(") == 1, "Wrong MAC module")
        src.write_text(text.replace(f"module {module}(", "module VIMac64b("))
        (folder / "cells.lib").symlink_to(lib)
        map_design(src, TOP, folder, "nangate45", PHYS)
        env = dict(TOP=TOP, VDOT_TCL=PHYS, PLATFORM="nangate45", PERIOD=CLOCK/1000,
                   LIBERTY=lib, NETLIST=folder / "mapped.v")
        execute(["sta", "-no_init", "-exit", SCRIPT], folder, "mac.sta", env)
        for f in ("mac.sta", "cells.json"):
            shutil.copyfile(folder / f, target / f)
        return sha256(folder / "mapped.v")

    with ThreadPoolExecutor(max_workers=2) as pool:
        jobs = zip(NAMES, ("old.sv", "new.sv"), ("old", "new_mac"), strict=True)
        data["netlists"] = dict(zip(NAMES, pool.map(evaluate, jobs), strict=True))
    data["files"] = {str(p.relative_to(report)): sha256(p) for p in report.glob("*/*")}
    write_json(report / "manifest.json", data)
    write_csv(report / "summary.csv", [measure(report / n, n) for n in NAMES])
    verify(report, proof)
    shutil.copytree(report, out, dirs_exist_ok=True)
