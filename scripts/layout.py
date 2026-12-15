#!/usr/bin/env python3
"""Extract reproducible cell placements and the routed nets on a worst setup path."""

import argparse
import json
from pathlib import Path
import re
import tempfile

from common import RESULTS, main_guard, require, sha256, write_json
from ppa import platforms, verify as verify_physical
from sta_report import one, is_digest

DESIGNS = ("tree-1", "quiet-1", "gated-2", "shared-2")
SITE = (380, 2800)  # 2000 units per micrometre
COMPONENT = re.compile(r"^    - (\S+) (\S+) .*?\+ PLACED \( (\d+) (\d+) \) (?:N|FS) ;$", re.M)
SEGMENT = re.compile(r"(?:ROUTED|NEW) metal(\d+) \( (\d+) (\d+)(?: \d+)? \) \( (\*|\d+) (\*|\d+)(?: \d+)? \)")
POINT = re.compile(r"([\d.]+)\s+([\d.]+) [\^v] (\S+) \((\w+)\)$", re.M)


def critical(text):
    report = text.split("Startpoint: ", 1)[1].split("data arrival time", 1)[0]
    require("Path Group: core" in report and "Path Type: max" in report, "Wrong STA path")
    points = [[pin, gate, round(float(delay)*1000, 3), round(float(time)*1000, 3)]
              for delay, time, pin, gate in POINT.findall(report) if not pin.endswith("/CK")]
    nets = re.findall(r"^\s+(\S+) \(net\)$", report, re.M)
    require(len(points) == len(nets) + 1 and nets, "Incomplete STA path")
    return points, nets


def extract(folder, sizes):
    raw = (folder / "routed.def").read_text()
    require("UNITS DISTANCE MICRONS 2000 ;" in raw, "Wrong coordinate scale")
    die = [int(s) for s in one(r"^DIEAREA \( 0 0 \) \( (\d+) (\d+) \) ;$", raw, "outline")]
    points, nets = critical((folder / "routed-TT.sta").read_text())
    placed = {}
    groups = {}
    for name, gate, x, y in COMPONENT.findall(raw):
        w, h = sizes[gate]
        require(h == SITE[1] and int(x) % SITE[0] == int(y) % SITE[1] == w % SITE[0] == 0,
                "Misaligned standard cell")
        cell = [int(x)//SITE[0], int(y)//SITE[1], w//SITE[0]]
        placed[name] = (gate, cell)
        group = ("state" if gate.startswith("DFF") else "buffer" if "BUF" in gate else
                 "xor" if gate.startswith(("XOR", "XNOR")) else "logic")
        groups.setdefault(group, []).extend(cell)
    require(len(placed) == int(one(r"^COMPONENTS (\d+) ;$", raw, "cell count")), "Missing placed cell")
    pins = raw.split("\nPINS ", 1)[1].split("END PINS")[0]
    locations = []
    for pin, kind, _, _ in points:
        if kind in ("in", "out"):
            record = pins.split("    - " + pin + " ", 1)[1].split(";", 1)[0]
            xy = one(r"\+ PLACED \( (\d+) (\d+) \)", record, "port")
            locations.append([int(v) for v in xy])
        else:
            gate, (x, y, w) = placed[pin.split("/")[0]]
            require(gate == kind, "STA and DEF disagree on critical cell")
            locations.append([(2*x+w)*SITE[0]//2, (2*y+1)*SITE[1]//2])
    routed = raw.split("\nNETS ", 1)[1].split("END NETS")[0]
    records = {row.split(" ", 1)[0].replace("\\", ""): row for row in routed.split("\n    - ")[1:]}
    traces = []
    for name in nets:
        # Include all branches of each net. Vias and patch rectangles are omitted.
        lines = []
        for layer, x, y, a, b in SEGMENT.findall(records[name]):
            lines.extend(map(int, (layer, x, y, x if a == "*" else a, y if b == "*" else b)))
        traces.append(lines)
    return dict(die=die, sites=groups, path=points, nets=nets, wires=traces, pins=locations,
                def_sha256=sha256(folder / "routed.def"), verilog=sha256(folder / "routed.v"),
                spef=sha256(folder / "routed.spef"))


def verify(directory, route, rows):
    files = json.loads((directory / "manifest.json").read_text())
    require(files == {n: sha256(directory / (n + ".json")) for n in DESIGNS}, "Changed layout data")
    result = {}
    for name in DESIGNS:
        record = next(r for r in route["runs"] if r["design"] == name and r["stage"] == "routed")
        row = next(r for r in rows if r["design"] == name and r["stage"] == "routed")
        data = json.loads((directory / (name + ".json")).read_text())
        require(is_digest(data["def_sha256"]) and data["verilog"] == record["netlist_sha256"]
                and data["spef"] == record["spef_sha256"], "Layout from different routed design")
        source = directory.parent / "route" / name / "nangate45/routed-TT.sta"
        path, nets = critical(source.read_text())
        require(path == data["path"] and nets == data["nets"] and len(data["wires"]) == len(nets)
                and len(data["pins"]) == len(path), "Layout path differs from STA")
        groups = data["sites"]
        require(set(groups) == {"state", "buffer", "xor", "logic"} and
                len(groups["state"]) == row["flops"]*3, "Wrong physical register count")
        xmax, ymax = data["die"]
        used = set()
        for coords in groups.values():
            require(len(coords) % 3 == 0, "Truncated cell placement")
            for x, y, w in zip(coords[0::3], coords[1::3], coords[2::3], strict=True):
                require(0 <= x < x + w <= xmax / SITE[0] and 0 <= y < ymax / SITE[1],
                        "Cell outside die")
                for i in range(x, x+w):
                    require((i, y) not in used, "Overlapping physical cells")
                    used.add((i, y))
        area = len(used)*SITE[0]*SITE[1] / 4e6
        require(abs(area - row["routed_um2"]) <= 0.51, "Layout cell area mismatch")
        for segments in data["wires"]:
            require(len(segments) % 5 == 0, "Truncated route segments")
            for i in range(0, len(segments), 5):
                layer, x, y, a, b = segments[i:i+5]
                require(1 <= layer <= 10 and (x == a or y == b) and 0 <= min(x, a)
                        and max(x, a) <= xmax and 0 <= min(y, b) and max(y, b) <= ymax,
                        "Invalid routing segment")
        result[name] = data
    print("LAYOUT PASS", *result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--physical", type=Path, required=True, help="Physical work directory from make route")
    args = parser.parse_args()
    work = args.physical.resolve()
    root = RESULTS / "physical"
    route, rows = verify_physical(root / "route")
    require(route["scope"] == "slice" and route["route"], "Need routed slices")
    base, _ = platforms(["nangate45"])
    lef = (base / "nangate45/lef/NangateOpenCellLibrary.macro.mod.lef").read_text()
    sizes = {n: (round(float(w)*2000), round(float(h)*2000))
             for n, w, h in re.findall(r"^MACRO (\S+)\n(?:  .*\n)*?  SIZE (\S+) BY (\S+) ;", lef, re.M)}
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        out = Path(tmp)
        for name in DESIGNS:
            record = extract(work / name / "nangate45", sizes)
            (out / (name + ".json")).write_text(json.dumps(record, separators=(",", ":")) + "\n")
        write_json(out / "manifest.json", {n: sha256(out / (n + ".json")) for n in DESIGNS})
        verify(out, route, rows)
        dest = root / "layout"
        dest.mkdir(exist_ok=True)
        for f in out.iterdir():
            f.replace(dest / f.name)


if __name__ == "__main__":
    main_guard(main)
