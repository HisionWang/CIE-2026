#!/usr/bin/env python3
"""Build the offline design review directly from the verified evidence."""

import argparse
import csv
import gzip
import json
import os
from pathlib import Path
import tempfile

import evidence
from common import ROOT, main_guard, require, sha256

ASSETS = ROOT / "scripts/report"
TARGET = ROOT / "docs/report.html"


def subset(rows, keys):
    return [{k: r[k] for k in keys.split() if k in r} for r in rows]


def issue(samples):
    """Keep the actual samples around the one VADD selected by the trace checker."""
    rows = [r.split(",") for r in samples.splitlines()]
    return [[int(row[i]) for i in (0, 1, 2, 3, 4, 11, 12, 13, 14)] for row in rows]


def payload(verified, archive):
    systems, physical = verified["systems"], verified["physical"]
    out = dict(index=sha256(archive / evidence.INDEX), systems={}, physical={},
               layouts=physical["slice"]["layouts"])
    for name, core in systems.items():
        item = out["systems"][name] = {}
        metrics = core["metrics"]
        item["raw"] = metrics["latency"] if name == "original" else subset([metrics],
            "window_summary paired_slopes slope_base_median slope_custom_median slope_speedup_median")[0]
        item["stream"] = metrics["throughput"]
        item["sweep"] = metrics["sweep"]
        item["network"] = subset(core["network"], "top mapped_um2 flops data_setup_ps data_hold_ps "
                                 "setup_ps hold_ps slew_cap_violations")
        if name == "original":
            continue
        for k in ("digits", "feedback", "partition", "parents"):
            item[k] = core[k]
        for k in ("wide", "acc", "gemv"):
            item[k] = metrics[k]
        item["events"] = core["events"]
        add = item["events"]["existing"]["vadd"]
        trace = archive / name / "events/existing" / f"add{add['port']}.csv.gz"
        with gzip.open(trace, "rt") as stream:
            item["wave"] = [r for r in issue(stream.read()) if -3 <= r[0] - add["issue"] <= 4]
        require(len(item["wave"]) == 8, "Missing cycles around VADD")
        with (archive / name / "digits/timing.csv").open() as stream:
            item["images"] = [[int(row[k]) for k in ("sample", "variant", "cycles", "label", "prediction")]
                              for row in csv.DictReader(stream)]
    out["network_route"] = systems["fast"]["network_route"]
    out["mac"] = systems["fast"]["mac_timing"]
    for name, section in physical.items():
        out["physical"][name] = dict(
            timing=subset(section["timing"], "design platform corner stage period_ps setup_ps hold_ps "
                          "data_setup_ps data_hold_ps tns_ps slew_cap_violations mapped_um2 routed_um2 "
                          "flops wire_um drc met"),
            power=subset(section["power"], "design mode period_ps total_mw pj_per_issue"),
            states=sum(p["states"] for p in section["equivalence"].values()))
    return out


def render(data):
    raw = json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False).replace("<", r"\u003c")
    template = (ASSETS / "index.html").read_text()
    for key, value in [("STYLE", (ASSETS / "style.css").read_text()),
                       ("SCRIPT", (ASSETS / "main.js").read_text()), ("DATA", raw)]:
        token = "@@" + key + "@@"
        require(template.count(token) == 1, f"Bad template marker {token}")
        template = template.replace(token, value)
    return template


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Check a report without modifying it")
    args = parser.parse_args()
    doc = render(payload(evidence.verify(), evidence.ARCHIVE))
    if args.check:
        require(TARGET.read_text() == doc, "Report is stale. Regenerate with make report")
    else:
        with tempfile.TemporaryDirectory(dir=TARGET.parent) as tmp:
            path = Path(tmp) / TARGET.name
            path.write_text(doc)
            os.replace(path, TARGET)
    print(f"REPORT PASS {sha256(TARGET)} {TARGET}")


if __name__ == "__main__":
    main_guard(main)
