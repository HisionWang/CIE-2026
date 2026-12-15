#!/usr/bin/env python3
"""Check full-core evidence, independent numerical oracles and paired measurements."""

import argparse
import csv
import json
from pathlib import Path
import re
import statistics as stats

from acceptance import FAILURE, KERNEL_MARKERS, SUITES, UNIT_MARKERS, plain, validate_simulation
from artifacts import modules_for, source_id, test_sources
from common import (APP_IMAGES, ARCHITECTURES, BASE_IMAGES, RESULTS, main_guard,
                    require, sha256, write_json)
from workloads import (CHAINS, KERNELS, LENGTHS, SAMPLES, SHAPES, TRAP_WORDS, extended_golden, gemv_hashes,
                       gemv_retired, redirect_oracle, stream_hashes, sweep_hashes)

FIELDS = ("sample", "n", "base_cycles", "custom_cycles", "base_instret",
          "custom_instret", "base_result", "custom_result", "expected")
EXT_FIELDS = ("sample", "wide", *FIELDS[1:6], "lo", "hi")
STREAM_FIELDS = FIELDS[:6] + ("checksum",)
SWEEP_FIELDS = ("sample", "chains", "n", "add_cycles", "dot_cycles",
                "add_instret", "dot_instret", "checksum")
GEMV_FIELDS = ("sample", "rows", "cols", *(f"{k}_cycles" for k in KERNELS),
               *(f"{k}_instret" for k in KERNELS), "checksum")
POSITIVE_LOGS = tuple(SUITES[name][0] for name in APP_IMAGES)
LEGACY_LOGS = tuple(SUITES[name][0] for name in BASE_IMAGES)
LOG_FILES = (*POSITIVE_LOGS, "nemu_unit.log", "nemu_gemv.log")
RESULT_FILES = (*LOG_FILES, "run-all.json", "latency.csv", "throughput.csv", "gemv.csv", "sweep.csv", "extended.csv",
                "metrics.json", "metrics_table.md")


def read_log(here, name):
    return plain((here / name).read_text())


def records(text, tag, fields):
    rows = []
    for line in text.splitlines():
        if not line.startswith(tag + ","):
            continue
        values = line.split(",")[1:]
        require(len(values) == len(fields) and all(re.fullmatch(r"-?[0-9]+", v) for v in values),
                f"Malformed {tag} record: {line}")
        rows.append(dict(zip(fields, map(int, values))))
    return rows


def validate_dots(rows, stream=False):
    expected = {(sample, n) for sample in range(SAMPLES) for n in LENGTHS}
    require(len(rows) == len(expected), "Expected 21 windows")
    require({(r["sample"], r["n"]) for r in rows} == expected, "Missing or duplicate sample/length pair")
    hashes = stream_hashes() if stream else {}
    for row in rows:
        n = row["n"]
        if stream:
            require(row["checksum"] == hashes[row["sample"], n], "Independent-chain checksum mismatch")
            retired = (5 * n // 2 + 4, 5 * n // 4 + 4)
        else:
            require(row["base_result"] == row["custom_result"] == row["expected"] == 36,
                    f"Different numerical result: {row}")
            retired = (4 * n + n // 4 + 6, n + n // 4 + 6)
        require((row["base_instret"], row["custom_instret"]) == retired,
                f"Retirement boundary drift: {row}")
        require(row["base_cycles"] > 0 and row["custom_cycles"] > 0, "Nonpositive cycle count")


def validate_sweep(rows):
    hashes = sweep_hashes()
    require(len(rows) == len(hashes) and
            {(r["sample"], r["chains"], r["n"]) for r in rows} == set(hashes),
            "Missing or duplicate dependency sweep window")
    for row in rows:
        sample, chains, n = (row[key] for key in ("sample", "chains", "n"))
        require(row["checksum"] == hashes[sample, chains, n], "Dependency checksum mismatch")
        require(row["add_instret"] == row["dot_instret"] == n // 16 * 18 + 4,
                "Dependency sweep retirement drift")
        require(min(row["add_cycles"], row["dot_cycles"]) > 0, "Invalid sweep cycles")


def validate_gemv(rows):
    hashes = gemv_hashes()
    require(len(rows) == len(hashes) and
            {(r["sample"], r["rows"], r["cols"]) for r in rows} == set(hashes),
            "Missing or duplicate GEMV window")
    for r in rows:
        m, k = r["rows"], r["cols"]
        require(hashes[r["sample"], m, k] == r["checksum"], f"GEMV checksum mismatch: {r}")
        for name, count in gemv_retired(m, k).items():
            require(r[f"{name}_instret"] == count, f"GEMV retirement drift for {name}: {r}")
            require(r[f"{name}_cycles"] > 0, f"Invalid GEMV cycles for {name}")


def validate_extended(rows):
    oracle = {key: value for key, (_, value) in extended_golden()}
    require(len(rows) == len(oracle) and
            {(r["sample"], r["wide"], r["n"]) for r in rows} == set(oracle),
            "Missing or duplicate wide/accumulate sample")
    for r in rows:
        n = r["n"]
        expected = oracle[r["sample"], r["wide"], n]
        require((r["lo"], r["hi"]) == (expected & 0xffffffff, expected >> 32) and
                r["base_instret"] == n // 8 * 34 + 4 and
                r["custom_instret"] == n // 8 * 10 + 4 and
                min(r["base_cycles"], r["custom_cycles"]) > 0,
                "Extended arithmetic, instruction count or timing mismatch")


def validate_contract(text):
    fields = ("id", "cause", "epc", "count", "dest", "tval")
    rows = records(text, "TRAP", fields)
    expected = [(i, 2, 1, 1, 1, word) for i, word in enumerate(TRAP_WORDS)]
    require([tuple(r.values()) for r in rows] == expected,
            "Illegal-instruction cause, PC, count, destination or mtval mismatch")


def validate_provenance(here, reference):
    data = json.loads((here / "run-all.json").read_text())
    require(data.get("schema") == 2 and data["suite"] == "all" and
            data["architecture"] in ARCHITECTURES and data["reference"] == reference,
            "Run provenance and logs disagree")
    require(data.get("tests") == test_sources(), "Test source hashes differ from this run")
    build = data["build"]
    emu = build["emu"]
    require(emu["architecture"] == data["architecture"] and emu["num_cores"] == 1 and
            emu["config"] == "MinimalConfig" and emu["dramsim3"] == 0 and
            emu["wakeup"] in ("0", "1") and emu["trace"] in ("0", "1"), "Inconsistent emulator configuration")
    require(set(emu["rtl"]) == set(modules_for(data["architecture"])),
            "Inconsistent module manifest")
    required = {"emu": {"emu"}, "nemu": {"riscv64-nemu-interpreter-so"},
                "apps": {"boot.bin", *(f"{n}.{e}" for n in APP_IMAGES for e in ("bin", "txt", "elf"))}}
    digests = list(emu["rtl"].values())
    for component, names in required.items():
        record = build[component]
        require(record["source"] == source_id(component), f"Stale build: {component}")
        require(set(record["files"]) == names, f"Incomplete {component} manifest")
        digests.extend([record["source"], *record["files"].values()])
    require(all(isinstance(d, str) and re.fullmatch(r"[0-9a-f]{64}", d)
                for d in digests), "Malformed SHA256")
    require(data["logs"] == {name: sha256(here / name) for name in LOG_FILES},
            "Mixed or modified logs. Run make test to create one consistent evidence set.")
    return data


def validate_logs(here, *, legacy=False):
    references = set()
    logs = {}
    for image in BASE_IMAGES if legacy else APP_IMAGES:
        name, markers = SUITES[image]
        text = read_log(here, name)
        references.add(validate_simulation(text, image, name, markers))
        logs[image] = text
    require(len(references) == 1, "Positive runs used different reference libraries")
    latency = records(logs["latency"], "LAT", FIELDS)
    validate_dots(latency)
    overhead = [list(r.values()) for r in
                records(logs["latency"], "OVH", ("sample", "cycles", "instret"))]
    require(len(overhead) == SAMPLES and {r[0] for r in overhead} == set(range(SAMPLES)),
            "Incorrect overhead sample IDs")
    require(all(r[1] > 0 and r[2] == 4 for r in overhead), "Invalid counter overhead")
    unit = read_log(here, "nemu_unit.log")
    if legacy:
        require(not FAILURE.search(unit) and "NEMU_UNIT PASS random=2048 illegal=9 "
                "store_abi=168 abi_bytes=1400" in unit, "Incomplete historical NEMU tests")
        return latency, overhead
    require(not FAILURE.search(unit) and all(unit.splitlines().count(m) == 1 for m in UNIT_MARKERS),
            "NEMU ABI unit tests incomplete")
    kernels = read_log(here, "nemu_gemv.log")
    require(not FAILURE.search(kernels) and all(kernels.splitlines().count(m) == 1 for m in KERNEL_MARKERS),
            "GEMV kernel tests incomplete")
    validate_contract(logs["contract"])
    ordered = records(logs["hazards"], "ORDER", ("id", "cause", "offset", "mtval"))
    require([tuple(r.values()) for r in ordered] == [
        (0, 2, 0, 0xC220820B), (1, 2, 4, 0xC020820B)],
        "The two adjacent illegal instructions did not trap precisely in program order")
    stream = records(logs["throughput"], "STREAM", STREAM_FIELDS)
    gemv = records(logs["gemv"], "GEMV", GEMV_FIELDS)
    validate_dots(stream, stream=True)
    validate_gemv(gemv)
    sweep = records(logs["sweep"], "SWEEP", SWEEP_FIELDS)
    validate_sweep(sweep)
    redirects = records(logs["redirect"], "BRANCH", ("op", "taken", "checksum"))
    require([tuple(r.values()) for r in redirects] == redirect_oracle()[0],
            "Branch count or post-recovery vector checksum mismatch")
    extended = records(logs["extended"], "EXT", EXT_FIELDS)
    validate_extended(extended)
    data = validate_provenance(here, references.pop())
    return latency, overhead, stream, gemv, sweep, extended, data


def summarize(rows, overhead=None):
    summary = []
    for n in LENGTHS:
        group = [row for row in rows if row["n"] == n]
        base = [r["base_cycles"] for r in group]
        custom = [r["custom_cycles"] for r in group]
        summary.append({
            "n": n, "base_median_cycles": stats.median(base),
            "custom_median_cycles": stats.median(custom),
            "raw_speedup": stats.median(base) / stats.median(custom),
            "base_min": min(base), "base_max": max(base),
            "custom_min": min(custom), "custom_max": max(custom),
            "base_instret": group[0]["base_instret"], "custom_instret": group[0]["custom_instret"],
        })
    slopes = []
    for sample in range(SAMPLES):
        pair = {r["n"]: r for r in rows if r["sample"] == sample}
        base = (pair[256]["base_cycles"] - pair[64]["base_cycles"]) / 192
        custom = (pair[256]["custom_cycles"] - pair[64]["custom_cycles"]) / 192
        require(base > 0 and custom > 0, "Nonpositive paired slope")
        slopes.append({"sample": sample, "base_cycles_per_dot": base,
                       "custom_cycles_per_dot": custom, "speedup": base / custom})
    result = {
        "samples": SAMPLES, "window_summary": summary, "paired_slopes": slopes,
        "slope_base_median": stats.median(s["base_cycles_per_dot"] for s in slopes),
        "slope_custom_median": stats.median(s["custom_cycles_per_dot"] for s in slopes),
        "slope_speedup_median": stats.median(s["speedup"] for s in slopes),
    }
    if overhead is not None:
        result.update(counter_overhead_cycles=[r[1] for r in overhead],
                      counter_overhead_instret=[r[2] for r in overhead])
    return result


def summarize_sweep(rows):
    # vadd is a scheduler control with a different numerical result. Never
    # interpret the ratio between these two series as a workload speedup.
    out = []
    for chains in CHAINS:
        group = {(r["sample"], r["n"]): r for r in rows if r["chains"] == chains}
        item = {"chains": chains}
        for op in ("add", "dot"):
            field = op + "_cycles"
            values = [(group[s, 256][field] - group[s, 64][field]) / 192 for s in range(SAMPLES)]
            require(min(values) > 0, "Nonpositive dependency sweep slope")
            item[op] = dict(median=stats.median(values), minimum=min(values),
                            maximum=max(values), paired_slopes=values)
        out.append(item)
    return out


def summarize_gemv(rows):
    summary = []
    for m, k in SHAPES:
        group = [r for r in rows if (r["rows"], r["cols"]) == (m, k)]
        cost = {}
        for kernel in KERNELS:
            values = [r[f"{kernel}_cycles"] for r in group]
            cost[kernel] = dict(median=stats.median(values), minimum=min(values),
                                maximum=max(values), instret=group[0][f"{kernel}_instret"],
                                cycles_per_element=stats.median(values) / (m * k))
        best = min(("reduce", "mac", "mac4", "mul4"), key=lambda x: cost[x]["median"])
        best_dot = min(("dot", "dot4"), key=lambda x: cost[x]["median"])
        ratios = {}
        for a, b in (("reduce", "dot"), ("mac4", "acc4"), (best, "acc4"),
                     (best, "dot"), (best, "dot4")):
            values = [r[f"{a}_cycles"] / r[f"{b}_cycles"] for r in group]
            ratios[f"{a}_over_{b}"] = {
                "paired_median": stats.median(values), "minimum": min(values),
                "maximum": max(values), "wins": sum(v > 1 for v in values)}
        summary.append(dict(rows=m, cols=k, kernels=cost, best_rvv=best, best_dot=best_dot, ratios=ratios))
    return summary


def table(metrics):
    lines = []
    for name, data in (("RAW", metrics), ("8 independent chains", metrics.get("throughput")),
                       ("INT16 RAW", metrics.get("wide")), ("INT8 accumulate RAW", metrics.get("acc"))):
        if not data:
            continue
        lines += [f"### {name}", "",
                  "| Dots | RVV median (min–max) | Vdot median (min–max) | Ratio | RVV instret | Vdot instret |",
                  "| ---: | ---: | ---: | ---: | ---: | ---: |"]
        for r in data["window_summary"]:
            lines.append(f"| {r['n']} | {r['base_median_cycles']} ({r['base_min']}–{r['base_max']}) "
                         f"| {r['custom_median_cycles']} ({r['custom_min']}–{r['custom_max']}) "
                         f"| {r['raw_speedup']:.3f}× | {r['base_instret']} | {r['custom_instret']} |")
        lines += ["", f"Median paired slope ratio **{data['slope_speedup_median']:.3f}×**", ""]
    if "sweep" in metrics:
        lines += ["### Dependency sweep, paired cycles per operation", "",
                  "Vadd is a scheduling control. The two instructions perform different work.", "",
                  "| Chains | Vadd median (min–max) | Vdot median (min–max) |",
                  "| ---: | ---: | ---: |"]
        for row in metrics["sweep"]:
            values = [f"{s['median']:.3f} ({s['minimum']:.3f}–{s['maximum']:.3f})"
                      for s in (row["add"], row["dot"])]
            lines.append(f"| {row['chains']} | {' | '.join(values)} |")
        lines.append("")
    if "gemv" in metrics:
        lines += ["### GEMV", "",
                  "| M × K | " + " | ".join(KERNELS) +
                  " | Fastest RVV | Fastest vdot | RVV / vdot | RVV / acc4 |",
                  "| --- |" + " ---: |" * len(KERNELS) + " --- | --- | ---: | ---: |"]
        for row in metrics["gemv"]:
            times = " | ".join(str(row["kernels"][name]["median"]) for name in KERNELS)
            best = row["best_rvv"]
            ratio = row["ratios"][f"{best}_over_acc4"]["paired_median"]
            dot = row["best_dot"]
            dot_ratio = row["ratios"][f"{best}_over_{dot}"]["paired_median"]
            lines.append(f"| {row['rows']} × {row['cols']} | {times} | {best} | {dot} | "
                         f"{dot_ratio:.3f}× | {ratio:.3f}× |")
        lines += ["", "Each kernel column gives the median guest cycles. Select the fastest "
                 "median per family and shape, then report the median of seven paired ratios."]
    return "\n".join(lines).rstrip() + "\n"


def analyze(here, *, legacy=False):
    latency, overhead, *extra = validate_logs(here, legacy=legacy)
    metrics = summarize(latency, overhead)
    metrics.update(functional_pass=1224, nemu_random_pass=2048, store_abi_pass=168,
                   nemu_illegal_pass=9 if legacy else len(TRAP_WORDS))
    outputs = [("latency", FIELDS, latency)]
    if not legacy:
        stream, gemv, sweep, extended, data = extra
        metrics.update(architecture=data["architecture"], wakeup=data["build"]["emu"]["wakeup"],
                       redirect_vectors=768, adjacent_traps=2, mask_pass=128, vector_fp_pass=128, branch_pass=128,
                       nemu_wide_pass=2048, nemu_acc_pass=2048,
                       rtl_traps=len(TRAP_WORDS), wide_pass=792, acc_pass=924, mixed_pass=132,
                       gemv_row_checks=1323, nemu_gemv_calls=931, nemu_sweep_calls=30,
                       sweep_vectors=868, sweep=summarize_sweep(sweep), nemu_extended_calls=84,
                       wide=summarize([r for r in extended if r["wide"]]),
                       acc=summarize([r for r in extended if not r["wide"]]),
                       throughput=summarize(stream), gemv=summarize_gemv(gemv))
        outputs.extend([("throughput", STREAM_FIELDS, stream), ("gemv", GEMV_FIELDS, gemv),
                        ("sweep", SWEEP_FIELDS, sweep), ("extended", EXT_FIELDS, extended)])
    for name, fields, rows in outputs:
        with (here / f"{name}.csv").open("w", newline="") as output:
            writer = csv.DictWriter(output, fieldnames=fields, lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)
    write_json(here / "metrics.json", metrics)
    report = table(metrics)
    (here / "metrics_table.md").write_text(report)
    print(report)
    print("ANALYSIS PASS")
    return metrics


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", type=Path, default=RESULTS)
    parser.add_argument("--legacy", action="store_true", help="Read the original four-image format")
    args = parser.parse_args()
    analyze(args.results.resolve(), legacy=args.legacy)


if __name__ == "__main__":
    main_guard(main)
