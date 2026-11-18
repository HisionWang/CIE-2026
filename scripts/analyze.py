#!/usr/bin/env python3
"""Validate actual acceptance logs and derive latency from every paired sample."""

import argparse
import csv
import io
import json
from pathlib import Path
import re
import statistics as stats

from common import RESULTS, main_guard, require, write_json


FIELDS = (
    "sample", "n", "base_cycles", "custom_cycles", "base_instret",
    "custom_instret", "base_result", "custom_result", "expected",
)
POSITIVE_LOGS = ("hello.log", "existing_five_cases.log", "stage3_regression.log",
                 "latency_serialized.log")
RESULT_FILES = (*POSITIVE_LOGS, "nemu_unit.log", "run-all.json",
                "latency.csv", "metrics.json", "metrics_table.md")


def read_log(here, name):
    return re.sub(r"\x1b\[[0-9;]*m", "", (here / name).read_text())


def validate_logs(here):
    references = set()
    for name in POSITIVE_LOGS:
        text = read_log(here, name)
        require("Difftest enabled." in text and "HIT GOOD TRAP" in text,
                f"Missing real DiffTest/GOOD TRAP: {name}")
        require(not re.search(r"ABORT|BAD TRAP|Mismatch|FAIL=[1-9]|STAGE3 FAIL", text),
                f"Failure marker in {name}")
        match = re.search(r"^The reference model is (.+)$", text, flags=re.M)
        require(match is not None, f"Missing reference path: {name}")
        references.add(match.group(1))
    require(len(references) == 1, "Positive runs used different reference libraries")
    hello = read_log(here, "hello.log")
    require("hello xiangshan, I am " in hello and "IP address " in hello,
            "Hello identity missing")
    existing = read_log(here, "existing_five_cases.log")
    require("PASS=5" in existing and "FAIL=0" in existing, "Basic five cases failed")
    regression = read_log(here, "stage3_regression.log")
    require("PASS=1224 FAIL=0" in regression and "STAGE3 PASS" in regression,
            "Incomplete functional regression")
    text = read_log(here, "latency_serialized.log")
    require("LATENCY_CHECK FAIL=0" in text and "STAGE3 PASS" in text,
            "Latency self-check failed")
    rows, overhead = [], []
    for line in text.splitlines():
        if line.startswith("LAT,"):
            values = list(map(int, next(csv.reader([line]))[1:]))
            require(len(values) == len(FIELDS), "Malformed latency record")
            rows.append(dict(zip(FIELDS, values)))
        elif line.startswith("OVH,"):
            values = list(map(int, next(csv.reader([line]))[1:]))
            require(len(values) == 3, "Malformed overhead record")
            overhead.append(values)
    require(len(rows) == 21 and len(overhead) == 7, "Expected 21 windows and 7 overhead samples")
    require({(r["sample"], r["n"]) for r in rows} == {
        (sample, n) for sample in range(7) for n in (16, 64, 256)},
        "Missing or duplicate sample/length pair")
    require({r[0] for r in overhead} == set(range(7)), "Incorrect overhead sample IDs")
    require(all(r[1] > 0 and r[2] == 4 for r in overhead), "Invalid counter overhead")
    for row in rows:
        n = row["n"]
        require(row["base_result"] == row["custom_result"] == row["expected"] == 36,
                f"Different numerical result: {row}")
        require(row["base_instret"] == 4 * n + n // 4 + 6 and
                row["custom_instret"] == n + n // 4 + 6,
                f"Retirement boundary drift: {row}")
        require(row["base_cycles"] > 0 and row["custom_cycles"] > 0,
                "Nonpositive cycle count")
    unit = read_log(here, "nemu_unit.log")
    require("NEMU_UNIT PASS random=2048 illegal=9 store_abi=168 abi_bytes=1400" in unit,
            "NEMU ABI unit tests incomplete")
    if (here / "run-all.json").exists():
        provenance = json.loads((here / "run-all.json").read_text())
        require(provenance["reference"] in references, "Run provenance and logs disagree")
    return rows, overhead


def summarize(rows, overhead):
    summary = []
    for n in (16, 64, 256):
        group = [row for row in rows if row["n"] == n]
        base = stats.median(row["base_cycles"] for row in group)
        custom = stats.median(row["custom_cycles"] for row in group)
        summary.append({
            "n": n, "base_median_cycles": base, "custom_median_cycles": custom,
            "raw_speedup": base / custom,
            "base_min": min(row["base_cycles"] for row in group),
            "base_max": max(row["base_cycles"] for row in group),
            "custom_min": min(row["custom_cycles"] for row in group),
            "custom_max": max(row["custom_cycles"] for row in group),
            "base_instret": group[0]["base_instret"],
            "custom_instret": group[0]["custom_instret"],
        })
    slopes = []
    for sample in range(7):
        pair = {r["n"]: r for r in rows if r["sample"] == sample}
        base = (pair[256]["base_cycles"] - pair[64]["base_cycles"]) / 192
        custom = (pair[256]["custom_cycles"] - pair[64]["custom_cycles"]) / 192
        require(base > 0 and custom > 0, "Nonpositive dependency-chain slope")
        slopes.append({"sample": sample, "base_cycles_per_dot": base,
                       "custom_cycles_per_dot": custom, "speedup": base / custom})
    return {
        "samples": 7, "window_summary": summary, "paired_slopes": slopes,
        "slope_base_median": stats.median(s["base_cycles_per_dot"] for s in slopes),
        "slope_custom_median": stats.median(s["custom_cycles_per_dot"] for s in slopes),
        "slope_speedup_median": stats.median(s["speedup"] for s in slopes),
        "counter_overhead_cycles": [r[1] for r in overhead],
        "counter_overhead_instret": [r[2] for r in overhead],
        "functional_pass": 1224, "nemu_random_pass": 2048,
        "nemu_illegal_pass": 9, "store_abi_pass": 168,
    }


def analyze(here):
    rows, overhead = validate_logs(here)
    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(buffer, fieldnames=FIELDS)
    writer.writeheader()
    writer.writerows(rows)
    (here / "latency.csv").write_text(buffer.getvalue())
    metrics = summarize(rows, overhead)
    write_json(here / "metrics.json", metrics)
    lines = [
        "| Dots | RVV Median Cycles | Vdot Median Cycles | Raw Speedup | RVV Instret | Vdot Instret |",
        "| ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for row in metrics["window_summary"]:
        lines.append(f"| {row['n']} | {row['base_median_cycles']} | "
                     f"{row['custom_median_cycles']} | {row['raw_speedup']:.3f}x | "
                     f"{row['base_instret']} | {row['custom_instret']} |")
    (here / "metrics_table.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))
    print(f"Paired-slope speedup: {metrics['slope_speedup_median']:.3f}x")
    print("ANALYSIS PASS")
    return metrics


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", type=Path, default=RESULTS)
    args = parser.parse_args()
    analyze(args.results.resolve())


if __name__ == "__main__":
    main_guard(main)
