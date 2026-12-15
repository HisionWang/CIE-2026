#!/usr/bin/env python3
"""Check the actual arithmetic RTL by exact Boolean polynomial substitution.

This checker is intentionally limited to the small Yosys cell vocabulary used
by the generated dot modules. It rejects unsupported structures. It does not
model unknown values, the MAC that supplies packed products, or the core.
"""

import argparse
from collections import defaultdict
from functools import cache
import json
from pathlib import Path
import shutil
import subprocess
import tempfile

from apply_patches import check_sources
from artifacts import source_id, validate_build
from common import (ARCHITECTURES, BUILD, RESULTS, XS, architecture, main_guard,
                    require, sha256, write_json)
from ppa import execute
from sta_report import is_digest


SCRIPT = Path(__file__).resolve()
READ = "read_verilog -DSYNTHESIS -sv dut.sv; prep -top {} -flatten; opt -full; check -assert; write_json dut.json"
WIDTH = {"VDot64b": 19, "VDotFold": 35}
GATES = {"and": 2, "or": 2, "xor": 2, "not": 1, "mux": 3, "reg": 2, "valid": 2}


def targets(arch):
    return ("VDotFold",) if arch == "shared" else ("VDotFold", "VDot64b")


def graph_from_yosys(module):
    """Flatten unsigned vector gates into single-bit equations, preserving the final add."""
    graph = {"ports": {k: p["bits"] for k, p in module["ports"].items()},
             "gates": [], "add": None, "propagate": None}
    for name, port in module["ports"].items():
        require(port["direction"] == ("output" if name == "io_vd" else "input"), "Unexpected port")
    for cell in module["cells"].values():
        op, con = cell["type"], cell["connections"]
        p = {key: int(value, 2) for key, value in cell["parameters"].items()}
        if op in ("$dffe", "$adff", "$sdff"):
            require(con["CLK"] == graph["ports"]["clock"] and p["CLK_POLARITY"] == 1 and
                    p["WIDTH"] == len(con["D"]) == len(con["Q"]), "Unsupported register")
            if op == "$dffe":
                require(p["EN_POLARITY"] == 1 and len(con["EN"]) == 1, "Wrong enable polarity")
                kind, control = "reg", con["EN"][0]
            else:
                reset = "ARST" if op == "$adff" else "SRST"
                require(p[reset + "_POLARITY"] == 1 and p[reset + "_VALUE"] == 0 and
                        len(con[reset]) == 1, "Wrong valid reset")
                kind, control = "valid", con[reset][0]
            graph["gates"].extend([q, kind, d, control] for q, d in zip(con["Q"], con["D"]))
            continue
        require(op in ("$xor", "$and", "$or", "$not", "$mux", "$add") and
                not p.get("A_SIGNED") and not p.get("B_SIGNED"), f"Unsupported arithmetic gate {op}")
        if op == "$add":
            require(graph["add"] is None, "More than one carry-propagating adder")
            graph["add"] = con
            continue
        w = len(con["Y"])
        keys = ("A",) if op == "$not" else ("A", "B")
        require(all(len(con[k]) == w for k in keys) and
                (op != "$mux" or len(con["S"]) == 1), "Unexpected gate widths")
        for i, y in enumerate(con["Y"]):
            graph["gates"].append([y, op[1:], *(con[k][i] for k in keys), *con.get("S", [])])
    if graph["add"] is None:
        # This is only a cut-point hint. Both sides are verified independently.
        graph["propagate"] = module["netnames"]["_result_p_T" if "io_fire" in graph["ports"] else "_io_vd_p_T"]["bits"]
    return graph


def prefix_terms(eq, output, propagate):
    """Prove every prefix output against a ripple sum using a reduced ordered BDD."""
    require(len(propagate) == len(output), "Missing prefix boundary")
    pairs = []
    for bit in propagate:
        if bit in ("0", "1"):
            pairs.append((bit, "0"))
            continue
        op, x, y = eq[bit]
        require(op == "xor", "Unexpected propagate bit")
        pairs.append((x, y))
    order = dict.fromkeys(x for pair in pairs for x in pair if isinstance(x, int))
    require(all(isinstance(x, int) for x in order), "Constant prefix input")
    # Terminal IDs 0 and 1. Each nonterminal is unique for (variable, low, high).
    nodes = [(len(order), 0, 0), (len(order), 1, 1)]
    unique = {}

    def node(v, lo, hi):
        if lo == hi:
            return lo
        key = (v, lo, hi)
        if key not in unique:
            unique[key] = len(nodes)
            nodes.append(key)
        return unique[key]

    leaves = {x: node(i, 0, 1) for i, x in enumerate(order)}
    leaves.update({"0": 0, "1": 1})

    @cache
    def apply(op, a, b):
        if a < 2 and b < 2:
            return {"xor": a ^ b, "and": a & b, "or": a | b}[op]
        i = min(nodes[a][0], nodes[b][0])
        x = nodes[a][1:] if nodes[a][0] == i else (a, a)
        y = nodes[b][1:] if nodes[b][0] == i else (b, b)
        return node(i, apply(op, x[0], y[0]), apply(op, x[1], y[1]))

    @cache
    def actual(wire):
        if wire in leaves:
            return leaves[wire]
        op, *bits = eq[wire]
        require(op in ("xor", "and", "or", "not"), "Not a combinational prefix")
        if op == "not":
            return apply("xor", 1, actual(bits[0]))
        return apply(op, actual(bits[0]), actual(bits[1]))

    carry = 0
    for i, (x, y) in enumerate(pairs):
        a, b = leaves[x], leaves[y]
        s = apply("xor", apply("xor", a, b), carry)
        require(actual(output[i]) == s, f"Prefix mismatch in column {i}")
        carry = apply("or", apply("and", a, b), apply("and", carry, apply("or", a, b)))
    return [list(row) for row in zip(*pairs)]


class Polynomial:
    """Multilinear monomials over Z/(2^width), with x^2=x for Boolean variables."""

    def __init__(self, width, ones, zeros=()):
        self.modulus = 1 << width
        self.ones = {"1", *ones}
        self.zeros = {"0", *zeros}
        self.coeff = {}
        self.uses = defaultdict(set)

    def add(self, variables, coefficient):
        if not self.zeros.isdisjoint(variables):
            return
        term = frozenset(variables) - self.ones
        value = (self.coeff.get(term, 0) + coefficient) % self.modulus
        if value == 0:
            if self.coeff.pop(term, None) is not None:
                for x in term:
                    self.uses[x].remove(term)
        else:
            if term not in self.coeff:
                for x in term:
                    self.uses[x].add(term)
            self.coeff[term] = value

    def word(self, bits, weight=1, signed=False):
        for i, bit in enumerate(bits):
            sign = -1 if signed and i == len(bits) - 1 else 1
            self.add([bit], sign * weight * (1 << i))

    def expand(self, y, gate):
        op, a, *args = gate
        for term in tuple(self.uses[y]):
            c = self.coeff[term]
            rest = term - {y}
            self.add(term, -c)
            if op == "not":
                self.add(rest, c)
                self.add(rest | {a}, -c)
            elif op == "reg":
                self.add(rest | {a}, c)
            elif op == "and":
                self.add(rest | {a, args[0]}, c)
            elif op in ("or", "xor"):
                self.add(rest | {a}, c)
                self.add(rest | {args[0]}, c)
                self.add(rest | {a, args[0]}, -c * (2 if op == "xor" else 1))
            elif op == "mux":
                b, select = args
                self.add(rest | {a}, c)
                self.add(rest | {a, select}, -c)
                self.add(rest | {b, select}, c)
            else:
                raise RuntimeError(f"Unexpected gate {op} in arithmetic")


def prove(graph, top, arch):
    ports = graph["ports"]
    width = WIDTH[top]
    stages = (2 if arch == "pipe" else 1) if top == "VDot64b" else 0
    expected = {"io_vd": 35 if top == "VDotFold" else 32}
    if stages:
        expected.update(clock=1, io_fire=1, io_vs1=64, io_vs2=64)
        if stages == 2:
            expected["reset"] = 1
    else:
        expected.update(io_products=256, io_acc=32, io_low=1, io_high=1,
                        io_wide=1, io_accumulate=1)
    require({p: len(bits) for p, bits in ports.items()} == expected, "Bad arithmetic interface")
    inputs = [x for k, v in ports.items() if k != "io_vd" for x in v]
    require(all(type(x) is int for x in inputs) and len(set(inputs)) == len(inputs), "Aliased input")
    eq = {y: (op, *args) for y, op, *args in graph["gates"]}
    require(len(eq) == len(graph["gates"]) and not set(inputs).intersection(eq) and
            all(type(y) is int and op in GATES and GATES[op] == len(args)
                for y, (op, *args) in eq.items()), "Invalid or repeated driver")
    result = ports["io_vd"]
    fire = ports.get("io_fire", [])
    cut = set()
    if stages:
        enable = fire[0]
        if stages == 2:
            delayed = [y for y, gate in eq.items() if gate == ("valid", enable, ports["reset"][0])]
            require(len(delayed) == 1, "No resettable delayed launch")
            enable = delayed[0]
        require(all(eq[x][0] == "reg" and eq[x][2] == enable for x in result), "Bad write enable")
        cut = {x for x, gate in eq.items() if gate[0] == "reg"} - set(result)
        require((stages == 2) == bool(cut) and all(eq[x][2] == fire[0] for x in cut),
                "Bad intermediate launch or pipeline depth")
        result = [eq[x][1] for x in result]
    require(all(x == result[width - 1] for x in result[width:]), "Wrong result sign extension")
    output = result[:width]
    adder = graph["add"]
    if adder is None:
        words = prefix_terms(eq, output, graph["propagate"])
    else:
        require(adder["Y"] == output and not set(output).intersection(eq) and
                not set(output).intersection(inputs) and len(set(output)) == width,
                "Wrong final sum")
        words = [adder["A"], adder["B"]]

    # Move an accepted transaction through each register exactly once. Bubbles
    # hold the cut registers. The delayed launch still writes the preceding dot.
    sources = set(inputs) - set(ports.get("clock", []) + ports.get("reset", []))
    ranks = {}

    @cache
    def depth(x, registers):
        if x in ("0", "1"):
            return 0
        if x in sources:
            require(registers == 0, "Input bypasses a pipeline cut")
            return 0
        require(x in eq and x not in ports["io_vd"], "Feedback or undriven arithmetic signal")
        op, *bits = eq[x]
        if op == "reg":
            require(registers == 1 and x in cut, "Unexpected pipeline register")
            rank = 1 + depth(bits[0], 0)
        else:
            require(op != "valid", "Valid bit used as operand")
            rank = 1 + max(depth(w, registers) for w in bits)
        ranks[x] = rank
        return rank

    for word in words:
        for bit in word:
            depth(bit, max(0, stages - 1))

    def expand(ones, zeros=()):
        p = Polynomial(width, ones, zeros)
        for word in words:
            p.word(word)
        for y in sorted(ranks, key=ranks.get, reverse=True):
            p.expand(y, eq[y])
        return p

    terms = {}
    if stages:
        p = expand(fire)
        terms["dot"] = len(p.coeff)
        for lane in range(8):
            for i in range(8):
                for j in range(8):
                    sign = -1 if (i == 7) == (j == 7) else 1
                    p.add([ports["io_vs1"][8 * lane + i], ports["io_vs2"][8 * lane + j]],
                          sign << (i + j))
        require(not p.coeff, f"{top}: nonzero difference ({len(p.coeff)} terms)")
        data_inputs = 128
    else:
        # Check every mode including idle. All 256 product and 32 accumulator
        # bits remain independent, even the lanes which must have no effect.
        controls = [ports["io_" + k][0] for k in ("low", "high", "wide", "accumulate")]
        for mode, settings, n, count in (
                ("idle", (0, 0, 0, 0), 16, 0), ("dot", (1, 0, 0, 0), 16, 8),
                ("acc", (1, 1, 0, 1), 16, 16), ("wide", (1, 1, 1, 0), 32, 8)):
            ones = {x for x, high in zip(controls, settings) if high}
            p = expand(ones, set(controls) - ones)
            terms[mode] = len(p.coeff)
            products = ports["io_products"]
            for start in range(0, count * n, n):
                p.word(products[start:start + n], -1, signed=True)
            if mode == "acc":
                p.word(ports["io_acc"], -1)
            require(not p.coeff, f"{top}/{mode}: nonzero difference ({len(p.coeff)} terms)")
        data_inputs = 288
    return dict(data_inputs=data_inputs, width=width, pipeline=stages,
                intermediate_bits=len(cut), monomials=terms, remainder=0, prefix=adder is None)


def verify(directory, rtl=None):
    """Replay the small logic graphs without a compiler or a technology library."""
    data = json.loads((directory / "manifest.json").read_text())
    arch = data["architecture"]
    require(data["schema"] == 1 and arch in ARCHITECTURES and data["source"] == source_id("emu")
            and data["checker"] == sha256(SCRIPT) and data["yosys"].startswith("Yosys ")
            and set(data["proofs"]) == set(targets(arch)), "Invalid arithmetic proof manifest")
    for name in targets(arch):
        record = data["proofs"][name]
        path = directory / f"{name}.json"
        require(is_digest(record["rtl"]) and (rtl is None or record["rtl"] == rtl[name]) and
                not path.is_symlink() and record["graph"] == sha256(path), "Mismatched proof inputs")
        result = prove(json.loads(path.read_text()), name, arch)
        require(result == record["result"], f"Stale {name} proof")
        print(f"PROOF PASS {arch} {name} inputs={result['data_inputs']} "
              f"width={result['width']} stages={result['pipeline']} remainder=0")
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=RESULTS / "proof")
    parser.add_argument("--replay", action="store_true", help="Check an existing proof directory")
    args = parser.parse_args()
    out = args.out.resolve()
    if args.replay:
        verify(out)
        return
    arch = architecture()
    check_sources()
    emu = validate_build("emu")
    version = subprocess.check_output(["yosys", "-V"], text=True).strip()
    data = dict(schema=1, architecture=arch, source=source_id("emu"), yosys=version,
                checker=sha256(SCRIPT), proofs={})
    with tempfile.TemporaryDirectory(dir=BUILD, prefix="dot-proof-") as tmp:
        work = Path(tmp)
        for name in targets(arch):
            source = XS / f"build/rtl/{name}.sv"
            shutil.copyfile(source, work / "dut.sv")
            require(sha256(work / "dut.sv") == emu["rtl"][name], f"Changed RTL: {name}")
            execute(["yosys", "-q", "-p", READ.format(name)], work, "read.log")
            design = json.loads((work / "dut.json").read_text())
            require(set(design["modules"]) == {name}, f"Unresolved submodule in {name}")
            graph = graph_from_yosys(design["modules"][name])
            result = prove(graph, name, arch)
            path = work / f"{name}.json"
            path.write_text(json.dumps(graph, separators=(",", ":")) + "\n")
            data["proofs"][name] = dict(rtl=emu["rtl"][name], graph=sha256(path), result=result)
        write_json(work / "manifest.json", data)
        verify(work, emu["rtl"])
        out.mkdir(parents=True, exist_ok=True)
        for filename in [*(f"{name}.json" for name in targets(arch)), "manifest.json"]:
            dest = out / filename
            require(not dest.is_symlink(), f"Unsafe proof path {dest}")
            shutil.copyfile(work / filename, dest)


if __name__ == "__main__":
    main_guard(main)
