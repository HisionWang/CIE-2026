#!/usr/bin/env python3
"""Exercise assembled GEMV and dependency-sweep kernels using NEMU's DiffTest ABI."""

import argparse
import ctypes as ct
import os
from pathlib import Path
import random
import re
import struct
import sys

from test_nemu import PC, State, U64

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from workloads import (CHAINS, EXT_COEFF, KERNELS, SHAPES, extended_golden,
                       gemv_retired, sweep_golden)


def main():
    if not __debug__:
        raise RuntimeError("Run without -O")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reference")
    parser.add_argument("images", type=Path)
    args = parser.parse_args()
    lib = ct.CDLL(args.reference, mode=os.RTLD_LOCAL | os.RTLD_DEEPBIND)
    assert ct.c_uint.in_dll(lib, "DIFFTEST_REG_SIZE").value == ct.sizeof(State)
    lib.difftest_set_ramsize.argtypes = [ct.c_size_t]
    lib.difftest_regcpy.argtypes = [ct.c_void_p, ct.c_bool]
    lib.difftest_memcpy.argtypes = [U64, ct.c_void_p, ct.c_size_t, ct.c_bool]
    lib.difftest_exec.argtypes = [U64]
    lib.difftest_set_ramsize(128 * 1024 * 1024)
    lib.difftest_init()

    def put(addr, data):
        buf = ct.create_string_buffer(data)
        lib.difftest_memcpy(addr, ct.byref(buf), len(data), True)

    def get(addr, n):
        buf = ct.create_string_buffer(n)
        lib.difftest_memcpy(addr, ct.byref(buf), n, False)
        return buf.raw

    def read():
        out = State()
        lib.difftest_regcpy(ct.byref(out), False)
        return out

    template = read()
    # Enable ordinary exception handling in the pinned reference.
    template.pc = PC + 0x300000
    put(template.pc, bytes.fromhex("73604474"))
    lib.difftest_regcpy(ct.byref(template), True)
    lib.difftest_exec(1)
    template = read()
    assert template.pc == PC + 0x300004

    def load(name, base):
        # The reference caches decoded blocks by PC. Keep position-independent
        # assembly in distinct address ranges even when the ELF entry matches.
        image = (args.images / f"{name}.bin").read_bytes()
        assert len(image) < 0x10000
        disassembly = (args.images / f"{name}.txt").read_text()
        put(base, image)
        symbols = {label: base + int(addr, 16) - PC for addr, label in
                   re.findall(rf"^([a-f0-9]+) <{name}_(\w+)>:", disassembly, re.M)}
        return image, symbols

    base = PC
    image, symbols = load("gemv", base)
    assert set(symbols) == set(KERNELS)

    def execute(name, arguments):
        state = State.from_buffer_copy(template)
        state.pc = symbols[name]
        state.mode = 3
        state.mstatus = state.sstatus = (3 << 9) | (3 << 13)
        state.vl, state.vtype = 8, 0
        state.mtvec = PC + 0x100000
        state.gpr[10:16] = arguments
        state.gpr[1] = PC + 0x200000
        preserved = {i: 0x55667700 | i for i in (2, 3, 4, 8, 9, *range(18, 28))}
        for i, value in preserved.items():
            state.gpr[i] = value
        lib.difftest_regcpy(ct.byref(state), True)
        observations = []
        for step in range(15000):
            insn = struct.unpack_from("<I", image, state.pc - base)[0]
            # Match CSRRS rd, instret, x0 independently of the destination.
            if insn & 0xFFFFF07F == 0xC0202073:
                observations.append(step)
            lib.difftest_exec(1)
            state = read()
            if state.pc == PC + 0x200000:
                assert len(observations) == 2
                assert all(state.gpr[i] == v for i, v in preserved.items()), name
                return observations[1] - observations[0]
            assert base <= state.pc < base + len(image), (
                name, step, hex(state.pc), hex(state.mcause), hex(state.mepc), hex(state.mtval))
        raise AssertionError(f"{name} did not return")

    rng = random.Random(0x47454D56)
    w, x, y, metrics = [PC + i * 0x10000 for i in range(1, 5)]
    sizes = [*SHAPES, *((1 + (i % 8), 64 + i) for i in range(64)),
             *((1 + (i % 5), i) for i in range(1, 64)),
             (1, 4095), (1, 4096), (2, 2048)]
    calls = 0
    for rows, cols in sizes:
        stride = (cols + 15) // 16 * 16
        a = [rng.randrange(-128, 128) for _ in range(stride * rows)]
        b = [rng.randrange(-128, 128) for _ in range(stride)]
        if cols == 4096:
            a = b = [-128] * stride
        if cols == 4095:
            a, b = [-128] * stride, [127] * stride
        put(w, bytes(v & 255 for v in a))
        put(x, bytes(v & 255 for v in b))
        expected = [sum(a[r * stride + i] * b[i] for i in range(cols)) for r in range(rows)]
        for name, count in gemv_retired(rows, cols).items():
            poison = b"\xa5" * 16
            put(y - 16, poison + b"\x5a" * (4 * rows) + poison)
            actual = execute(name, [w, x, y, rows, cols, metrics])
            assert actual == count, (name, rows, cols, actual, count)
            assert get(y - 16, 16) == get(y + 4 * rows, 16) == poison
            output = list(struct.unpack(f"<{rows}i", get(y, 4 * rows)))
            assert output == expected, (name, rows, cols, output, expected)
            assert get(w, len(a)) == bytes(v & 255 for v in a)
            assert get(x, len(b)) == bytes(v & 255 for v in b)
            calls += 1
    base = PC + 0x80000
    image, symbols = load("sweep", base)
    assert set(symbols) == {f"{op}_{c}" for op in ("add", "dot") for c in CHAINS}
    seeds = [rng.getrandbits(32) for _ in range(max(CHAINS))]
    put(w, b"".join(struct.pack("<I12x", v) for v in seeds))
    put(x, struct.pack("<4I", 0xFD05F53F, 0x02FF7F80, 0x57934513, 0x2D18714D))
    sweep_calls = 0
    for chains in CHAINS:
        for n in (16, 64, 256):
            for op, expected in zip(("add", "dot"), sweep_golden(seeds, chains, n)):
                length = 16 * chains
                put(y - 16, poison + b"\x5a" * length + poison)
                count = execute(f"{op}_{chains}", [n, w, x, metrics, y, 0])
                assert count == n // 16 * 18 + 4, (op, chains, n, count)
                assert get(y - 16, 16) == get(y + length, 16) == poison
                assert get(y, length) == struct.pack(f"<{4 * chains}I", *expected)
                sweep_calls += 1
    base = PC + 0x90000
    image, symbols = load("extended", base)
    assert set(symbols) == {"wide_rvv", "wide_dot", "acc_rvv", "acc_dot"}
    put(x, struct.pack("<2Q", *EXT_COEFF))
    extended_calls = 0
    for (_, wide, n), (seed, expected) in extended_golden():
        put(w, struct.pack("<Q8x", seed))
        for kind, body in (("rvv", 34), ("dot", 10)):
            name = ("wide_" if wide else "acc_") + kind
            put(y - 16, poison + b"\x5a" * 16 + poison)
            count = execute(name, [n, w, x, metrics, y, 0])
            assert count == n // 8 * body + 4, (name, n, count)
            assert get(y - 16, 48) == poison + struct.pack("<Q8x", expected) + poison, (
                name, n, seed, hex(expected), get(y, 16).hex())
            extended_calls += 1
    print(f"NEMU_EXTENDED PASS calls={extended_calls}")
    print(f"NEMU_SWEEP PASS calls={sweep_calls} chains={len(CHAINS)}")
    print(f"NEMU_GEMV PASS shapes={len(sizes)} calls={calls} tails=64")


if __name__ == "__main__":
    main()
