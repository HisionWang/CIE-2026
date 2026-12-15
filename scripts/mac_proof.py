#!/usr/bin/env python3
"""Compare all outputs of the actual retimed 64-bit MAC with the pre-change RTL.

One arbitrary fire is accepted at edge zero. Neither the preceding contents
of either pipeline nor the following issue are constrained. Two rising edges
later all 200 result bits must match, including the full precision product tap.
"""

import argparse
from collections import defaultdict
from itertools import count
import json
from pathlib import Path
import shutil
import tempfile

from common import BUILD, RESULTS, XS, main_guard, require, sha256, write_json
from equivalence import SUCCESS
from ppa import PHYS, execute
from sta_report import is_digest, one

EXTRACT = """read_verilog -sv -DSYNTHESIS old.sv new.sv
proc
opt_clean
miter -equiv -flatten old new_mac compare
hierarchy -top compare -check
opt_clean
check -assert
write_json input.json
"""
CHECK = """read_json unroll.json
hierarchy -top golden -check
opt_clean -purge
opt -full
check -assert
stat
techmap
opt -full
select -assert-none t:$*ff* t:$*latch*
check -assert
stat
sat -verify -prove trigger 0
"""
COMBINATIONAL = {"$mux", "$or", "$and", "$not", "$eq", "$xor", "$ne", "$reduce_and",
                 "$reduce_or", "$add", "$logic_not", "$eqx"}
REGISTERS = {"$adff", "$dff"}
PORTS = dict(clock=1, reset=1, io_fire=1, io_info_uopIdx=6, io_info_vxrm=2, io_srcType_0=4,
             io_srcType_1=4, io_vs1=64, io_vs2=64, io_oldVd=64, io_highHalf=1,
             io_isMacc=1, io_isSub=1, io_widen=1, io_isFixP=1)
WIDTHS = [8, 64, 128]


def unroll(module):
    """Inline the transition equations, Q(t+1) = D(t), including all enable muxes.

    Only positive edge DFFs on the same clock are accepted. Async resets must
    be active high on the common reset line, which is inactive in all frames.
    Sharing is preserved by the bit numbers in the *flattened* Yosys miter.
    In particular, every initial state bit is an independent primary input.
    """
    ports, cells = module["ports"], module["cells"]
    require({k: len(v["bits"]) for k, v in ports.items() if v["direction"] == "input"}
            == {"in_" + k: w for k, w in PORTS.items()} and
            {k: len(v["bits"]) for k, v in ports.items() if v["direction"] == "output"}
            == {"trigger": 1}, "Unexpected MAC comparison interface")
    comparisons = sorted(len(c["connections"]["A"]) for c in cells.values() if c["type"] == "$eqx")
    require(comparisons == WIDTHS, "Not all MAC outputs are compared")
    require(not module.get("memories") and all(c["type"] in COMBINATIONAL | REGISTERS and
            all(type(x) is int or x in ("0", "1") for bits in c["connections"].values() for x in bits)
            for c in cells.values()), "Unknown signal or unsupported cell in MAC comparison")
    registers = [c for c in cells.values() if c["type"] in REGISTERS]
    require(registers, "Missing pipeline registers")
    out = dict(ports={}, cells={}, netnames={}, attributes={})
    number = count(2)
    frames = [defaultdict(lambda: next(number)) for _ in range(3)]
    for t, ids in enumerate(frames):
        ids.update({"0": "0", "1": "1"})
        for name, port in ports.items():
            if port["direction"] != "input":
                continue
            if name == "in_reset" or (name == "in_io_fire" and t == 0):
                ids[port["bits"][0]] = "0" if name == "in_reset" else "1"
            else:
                key = f"{name}_t{t}"
                out["ports"][key] = dict(direction="input", bits=[ids[b] for b in port["bits"]])
        for i, cell in enumerate(registers):
            pins, params = cell["connections"], cell["parameters"]
            require(pins["CLK"] == ports["in_clock"]["bits"] and int(params["CLK_POLARITY"], 2) == 1,
                    "Unexpected MAC clock")
            if cell["type"] == "$adff":
                require(pins["ARST"] == ports["in_reset"]["bits"] and
                        int(params["ARST_POLARITY"], 2) == 1, "Unexpected MAC reset")
            if t:
                for d, q in zip(pins["D"], pins["Q"], strict=True):
                    require(q not in ids, "Repeated MAC register driver")
                    ids[q] = frames[t-1][d]
            else:
                out["ports"][f"init_{i}"] = dict(direction="input", bits=[ids[b] for b in pins["Q"]])
        for cell in cells.values():
            if cell["type"] in REGISTERS:
                continue
            wiring = {k: [ids[b] for b in v] for k, v in cell["connections"].items()}
            key = "gate" + str(len(out["cells"]))
            out["cells"][key] = {**cell, "attributes": {}, "connections": wiring}
    out["ports"]["trigger"] = dict(direction="output", bits=[frames[2][ports["trigger"]["bits"][0]]])
    for name, port in out["ports"].items():
        out["netnames"][name] = dict(bits=port["bits"], attributes={}, hide_name=0)
    return out


def original_hash():
    return json.loads((PHYS / "original.json").read_text())["modules"]["VIMacU"]["VIMac64b"]


def verify(directory, current):
    info = json.loads((directory / "manifest.json").read_text())
    require(info["script"] == sha256(Path(__file__)) and info["original"] == original_hash() and
            info["current"] == current and is_digest(current) and current != original_hash() and
            info["widths"] == WIDTHS and all(is_digest(info[k]) for k in ("unrolled", "miter")),
            "Wrong MAC identity, compared outputs or proof procedure")
    for name, digest in info["logs"].items():
        require(name in ("extract.log", "verify.log") and sha256(directory / name) == digest,
                "Changed MAC proof log")
    require(len(info["logs"]) == 2, "Missing MAC proof step")
    text = (directory / "verify.log").read_text()
    require(text.count(SUCCESS) == 1 and text.count("Import proof-constraint: \\trigger = 1'0") == 1
            and text.count("Found and reported 0 problems.") == 2 and "ERROR:" not in text
            and "Warning:" not in text and int(one(r"^Imported (\d+) cells to SAT database\.",
            text, "MAC cell count")) > 0, "No proof of MAC equivalence")
    print(f"MAC EQUIVALENCE PASS outputs={sum(WIDTHS)} latency=2")
    return info


def compare(old, new, out):
    require(sha256(old) == original_hash(), "Wrong pre-change VIMac64b.sv")
    hashes = dict(script=sha256(Path(__file__)), original=original_hash(), current=sha256(new))
    # Observe the existing product register; do not modify any logic or timing.
    original = old.read_text()
    require(original.count("module VIMac64b(") == original.count("endmodule") == 1
            and "reg  [127:0] walOut_r;" in original and "io_products" not in original,
            "Cannot identify the original full precision product")
    original = original.replace("module VIMac64b(", "module old(\n  output [127:0] io_products,")
    original = original.replace("endmodule", "  assign io_products = walOut_r;\nendmodule")
    BUILD.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(dir=BUILD, prefix="mac-proof-"))
    print(f"MAC proof work directory: {work}", flush=True)
    (work / "old.sv").write_text(original)
    (work / "new.sv").write_text(new.read_text().replace("module VIMac64b(", "module new_mac("))
    (work / "extract.ys").write_text(EXTRACT)
    (work / "check.ys").write_text(CHECK)
    execute(["yosys", "extract.ys"], work, "extract.log")
    model = json.loads((work / "input.json").read_text())["modules"]["compare"]
    (work / "unroll.json").write_text(json.dumps({"modules": {"golden": unroll(model)}}))
    execute(["yosys", "check.ys"], work, "verify.log")
    require(sha256(new) == hashes["current"] and sha256(old) == hashes["original"],
            "MAC RTL changed during proof")
    logs = {name: sha256(work / name) for name in ("extract.log", "verify.log")}
    write_json(work / "manifest.json", dict(**hashes, widths=WIDTHS, logs=logs,
               miter=sha256(work / "input.json"), unrolled=sha256(work / "unroll.json")))
    info = verify(work, hashes["current"])
    out.mkdir(parents=True, exist_ok=True)
    for file in (*logs, "manifest.json"):
        shutil.copyfile(work / file, out / file)
    return work, info


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--original-rtl", type=Path,
                        default=BUILD / "original/xs-env/XiangShan/build/rtl")
    parser.add_argument("--sta", action="store_true", help="Also compare MAC pipeline timing")
    args = parser.parse_args()
    work, info = compare(args.original_rtl / "VIMac64b.sv", XS / "build/rtl/VIMac64b.sv", RESULTS / "mac-proof")
    if args.sta:
        import mac_sta
        mac_sta.run(work, info, RESULTS / "mac-proof/sta")


if __name__ == "__main__":
    main_guard(main)
