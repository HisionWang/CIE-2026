"""Read OpenSTA and OpenROAD evidence. Distinguish measurements from timing closure."""

import csv
import json
import math
from pathlib import Path
import re

from common import require, sha256

SCORE = "SLICE PASS cycles=624296 pairs=524288 random_cycles=100000 checked=599329"
NUMBER = r"(-?\d+(?:\.\d+)?)"
ASAP_WARNINGS = {"FAx1_ASAP7_75t_R", "HAxp5_ASAP7_75t_R"}
PERIOD_PS = {"slice": {"nangate45": 1250, "asap7": 625},
             "fu": {"nangate45": 3250, "asap7": 1625}}


def is_digest(value):
    return isinstance(value, str) and re.fullmatch("[0-9a-f]{64}", value) is not None


def one(pattern, text, label):
    matches = re.findall(pattern, text, re.M)
    require(len(matches) == 1, f"Expected exactly one {label}, got {len(matches)}")
    return matches[0]


def cells(path, top):
    data = json.loads(Path(path).read_text())["modules"]
    require(set(data) == {"\\" + top}, f"Unexpected hierarchy in {path}")
    design = data["\\" + top]
    types = design["num_cells_by_type"]
    require(math.isfinite(design["area"]) and design["area"] > 0 and
            all(isinstance(n, int) and n > 0 for n in types.values()) and
            not design["num_memories"] and not design["num_processes"]
            and sum(types.values()) == design["num_cells"] and
            not any("$" in name for name in types), "Incomplete cell mapping")
    require(not ASAP_WARNINGS.intersection(types), "Mapped multi-output cell with unsupported timing arcs")
    flops = sum(count for name, count in types.items() if name.startswith(("DFF", "SDFF")))
    require(flops > 0, "Mapped design has no registers")
    return dict(mapped_um2=design["area"], cells=design["num_cells"], flops=flops)


def timing(text, platform, routed, *, period_ps=None, corner=None):
    """Slacks on the interface are recorded in ps regardless of library time unit."""
    require("Error:" not in text and "No paths found" not in text and
            text.strip().endswith("VDOT_REPORT_END"), "OpenSTA report incomplete or invalid")
    factor = {"asap7": 1, "nangate45": 1000}[platform]
    if period_ps is not None:
        # The required edge of each max path carries the actual STA period.
        edges = {float(v) * factor for v in re.findall(
            r" +([\d.]+)\s+clock core \(rise edge\)$", text, re.M)}
        require(edges == {0, period_ps}, f"Wrong clock period in OpenSTA report: {edges}")
    check = one(r"^VDOT_CHECK_BEGIN\n([\s\S]*?)^VDOT_CHECK_END$", text, "constraint check")
    # OpenROAD adds two inout supply ports. They have no incident logic.
    supplies = check.splitlines()
    require(not supplies or (routed and len(supplies) == 3 and
            supplies[0] == "Warning: There are 2 unconstrained endpoints." and
            {s.strip() for s in supplies[1:]} == {"VSS", "VDD"}),
            f"Missing clock, delay, or unconstrained logic: {check}")
    warnings = [line for line in text.replace(check, "").splitlines() if line.startswith("Warning:")]
    require(all(platform == "asap7" and "_SIMPLE_RVT_" in line and
                line.endswith("timing group from output port.") for line in warnings),
            f"Unexpected STA warning: {warnings[:2]}")
    if corner:
        require(all(f"_RVT_{corner}_nldm_" in line for line in warnings),
                "Corner in library diagnostics differs from the manifest")
    annotation = 0
    if routed:
        annotation = int(one(r"^Found (\d+) unannotated drivers?\.", text, "RC coverage"))
        require(one(r"^Found (\d+) partially unannotated drivers?\.", text,
                    "partial RC coverage") == "0" and
                int(one(r"^VDOT_NO_LOAD (\d+)$", text, "RC connectivity")) == annotation and
                "clock network delay (propagated)" in text,
                "Missing RC or clock propagation")
    block = one(r"^VDOT_TIMING_BEGIN\n([\s\S]*?)^VDOT_TIMING_END$", text, "slack summary")
    slacks = re.findall(r"^worst slack " + NUMBER + "$", block, re.M)
    require(len(slacks) == 2, "Expected both max and min slack")
    setup, hold = [float(v) for v in slacks]
    tns = float(one(r"^tns " + NUMBER + "$", block, "TNS"))
    paths = {}
    for chunk in text.split("\nStartpoint: ")[1:]:
        group = one(r"^Path Group: (\S+)", chunk, "clock group")
        direction = one(r"^Path Type: (min|max)", chunk, "path direction")
        key = (group, direction)
        require(key not in paths and group in ("core", "asynchronous"), "Unexpected path group")
        slack, status = one(r"^\s*" + NUMBER + r"\s+slack \((MET|VIOLATED)\)", chunk, "path slack")
        require(float(slack) == 0 or (float(slack) > 0) == (status == "MET"),
                "Inconsistent slack and path status")
        paths[key] = (float(slack), chunk.splitlines()[0].split()[0],
                      one(r"^Endpoint: (\S+)", chunk, "path endpoint"))
    for direction, value in (("max", setup), ("min", hold)):
        require(("core", direction) in paths, f"Missing {direction} data path")
        worst = min(v[0] for k, v in paths.items() if k[1] == direction)
        require(math.isclose(value, worst, abs_tol=0.00001), "Critical path and summary disagree")
    drivers = text.split("VDOT_TIMING_END")[1].count("(VIOLATED)")
    result = dict(setup_ps=round(factor * setup, 6), hold_ps=round(factor * hold, 6),
                  tns_ps=round(factor * tns, 6), slew_cap_violations=drivers,
                  library_warnings=len(warnings), no_load_drivers=annotation,
                  supply_ports=2 if supplies else 0)
    for group, direction, label in (("core", "max", "data_setup"), ("core", "min", "data_hold"),
                                    ("asynchronous", "max", "recovery"), ("asynchronous", "min", "removal")):
        if (group, direction) in paths:
            value, start, end = paths[group, direction]
            result.update({label + "_ps": round(factor * value, 6),
                           label + "_start": start, label + "_end": end})
    return result


def layout(text, drc_bytes):
    require(text.strip().endswith("VDOT_ROUTED") and "VDOT_PLACED" in text and
            "[ERROR" not in text and "Error:" not in text, "Placement or routing failed")
    area, util = one(r"^Design area ([\d.]+) u\^2 (\d+)% utilization\.", text, "final area")
    lengths = re.findall(r"^Total wire length = ([\d.]+) um\.", text, re.M)
    drc = re.findall(r"Number of violations = (\d+)\.", text)
    nets = one(r"Extract (\d+) nets, \d+ rsegs,", text, "extracted nets")
    require(drc and int(drc[-1]) == drc_bytes == 0, "Unresolved routing violations")
    require(lengths and float(lengths[-1]) > 0 and float(area) > 0 and int(nets) > 0,
            "Empty routed design or missing parasitics")
    return dict(routed_um2=float(area), utilization_pct=int(util), drc=0,
                wire_um=float(lengths[-1]), rc_nets=int(nets))


def measurements(directory, entry):
    """Derive a row from original reports. No favorable slack is assumed."""
    name, platform, corner, stage = (entry[k] for k in ("design", "platform", "corner", "stage"))
    routed = stage == "routed"
    prefix = f"{name}/{platform}"
    folder = directory / prefix
    row = dict(design=name, top=entry["top"], platform=platform, corner=corner, stage=stage,
               period_ps=entry["period_ps"], netlist_sha256=entry["netlist_sha256"])
    row.update(cells(folder / "cells.json", row["top"]))
    if routed:
        require(platform == "nangate45" and corner == "TT", "Unexpected routed corner")
        row.update(layout((folder / "route.log").read_text(), (folder / "drc.rpt").stat().st_size))
    row.update(timing((folder / f"{stage}-{corner}.sta").read_text(), platform, routed,
                      period_ps=entry["period_ps"], corner=corner))
    if routed:
        rc = (folder / "unannotated.log").read_text().strip().splitlines()
        require(len(rc) == row["no_load_drivers"] + 2 and
                rc[0].startswith(f"Found {row['no_load_drivers']} unannotated driver") and
                rc[-1] == "Found 0 partially unannotated drivers.", "Inconsistent RC coverage")
    row["met"] = min(row["setup_ps"], row["hold_ps"]) >= 0 and not row["slew_cap_violations"]
    return row


def collect(directory, data):
    """Validate a portable, small evidence bundle without the PDK or netlists."""
    scope = data["scope"]
    names, platforms = data["designs"], data["platforms"]
    require(data["schema"] == 1 and scope in PERIOD_PS and names and
            len(set(names)) == len(names) and set(data["rtl"]) == set(names) and
            all(is_digest(x) for x in data["rtl"].values()) and
            len(set(platforms)) == len(platforms) and set(platforms) <= PERIOD_PS[scope].keys() and
            (platforms or scope == "slice") and type(data["route"]) is bool and
            (not data["route"] or "nangate45" in platforms), "Unexpected physical result format")
    require((data["openroad_threads"] > 0 if data["route"] else data["openroad_threads"] == 0),
            "Inconsistent routing parameters")
    versions = {"verilator" if scope == "slice" else "sv2v"}
    if platforms:
        versions.update(["yosys", "sta"])
    if data["route"]:
        versions.add("openroad")
    require(set(data["versions"]) == versions and all(data["versions"].values()), "Missing tool version")
    recorded = set()
    for relative, digest in data["files"].items():
        path = directory / relative
        require(directory.resolve() in path.resolve().parents and path.is_file() and
                not path.is_symlink() and sha256(path) == digest, f"Changed physical evidence: {relative}")
    wanted = set()
    for design in data["designs"]:
        for platform in data["platforms"]:
            for corner in (["TT"] if platform == "nangate45" else ["TT", "SS", "FF"]):
                wanted.add((design, platform, corner, "mapped"))
            if data["route"] and platform == "nangate45":
                wanted.add((design, platform, "TT", "routed"))
    rows = []
    mapped = {}
    for entry in data["runs"]:
        key = tuple(entry[k] for k in ("design", "platform", "corner", "stage"))
        require(key in wanted, f"Unexpected or repeated PPA record {key}")
        wanted.remove(key)
        name, platform, corner, stage = key
        digest = entry["netlist_sha256"]
        require(entry["top"] == ("VDotSlice" if scope == "slice" else name) and
                entry["period_ps"] == PERIOD_PS[scope][platform], "Wrong top or clock period")
        require(is_digest(digest), "Missing netlist digest")
        if stage == "mapped":
            require(mapped.setdefault((name, platform), digest) == digest, "Corner netlists differ")
        folder = f"{name}/{platform}"
        required = [f"{folder}/cells.json", f"{folder}/{stage}-{corner}.sta"]
        if stage == "routed":
            require(is_digest(entry.get("spef_sha256")), "Missing SPEF digest")
            required += [f"{folder}/{n}" for n in ("route.log", "drc.rpt", "unannotated.log")]
        require(set(required) <= data["files"].keys(), "Unrecorded physical report")
        recorded.update(required)
        rows.append(measurements(directory, entry))
    require(not wanted, f"Incomplete corner data: {wanted}")
    for name in data["designs"]:
        if data["scope"] == "slice":
            checks = [f"{name}/rtl.log"]
            if "nangate45" in data["platforms"]:
                checks.append(f"{name}/nangate45/mapped.log")
                if data["route"]:
                    checks.append(f"{name}/nangate45/routed.log")
            for log in checks:
                require(log in data["files"] and (directory / log).read_text().strip() == SCORE,
                        f"Missing arithmetic verification: {log}")
                recorded.add(log)
    require(recorded == data["files"].keys(), "Extraneous reports in physical manifest")
    return rows


def write_csv(path, rows):
    fields = list(dict.fromkeys(k for r in rows for k in r))
    with path.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
