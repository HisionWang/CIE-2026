#!/usr/bin/env python3
"""Execute all classifier paths and verify their complete results through the NEMU ABI."""

import argparse
import ctypes as ct
import gzip
import os
from pathlib import Path
import re
import struct
import sys

from model import ABI_ROWS, KERNELS, NSAMPLES, dataset, predict
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tests"))
from test_nemu import PC, U64, State

# Return to a safe loop after executing the function. A guest exception
# uses a distinct trap loop. The two PCs are checked independently.
TRAP, RETURN, BOOTSTRAP = (PC + n * 0x100000 for n in (1, 2, 3))
X, Y, COUNTERS, STACK = (PC + n * 0x100000 for n in (4, 5, 6, 7))
BUDGET = [30000, 1800, 1800, 2600, 1400]


def main():
    if not __debug__:
        raise RuntimeError("Run without -O")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reference")
    parser.add_argument("folder", type=Path)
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
    template.pc = BOOTSTRAP
    put(BOOTSTRAP, bytes.fromhex("73604474"))
    for addr in (TRAP, RETURN):
        put(addr, bytes.fromhex("6f000000"))
    lib.difftest_regcpy(ct.byref(template), True)
    lib.difftest_exec(1)
    template = read()
    assert template.pc == BOOTSTRAP + 4
    image = (args.folder / "digits.bin").read_bytes()
    assert len(image) < 0x100000
    text = (args.folder / "digits.txt").read_text()
    entry, = re.findall(r"^([a-f0-9]+) <measure>:", text, re.M)
    template.pc = int(entry, 16)
    assert PC <= template.pc < PC + len(image)
    put(PC, image)
    template.mode = 3
    template.mstatus = template.sstatus = (3 << 9) | (3 << 13)
    template.vl, template.vtype = 8, 0
    template.mtvec = TRAP
    preserved = {i: 0x55667700 | i for i in (3, 4, 8, 9, *range(18, 28))}
    preserved[2] = STACK
    for i, v in preserved.items():
        template.gpr[i] = v
    template.gpr[1] = RETURN
    poison = bytes([0xa5]) * 16
    results = bytearray()
    for sample, (x, _) in enumerate(dataset()):
        put(X, bytes(x))
        h, logits, pred = predict(x)
        expected = struct.pack("<11i", *logits, pred) + b"\x5a"*4 + bytes(h)
        for idx, name in enumerate(KERNELS):
            put(Y - 16, poison + b"\x5a"*80 + poison)
            template.gpr[10:14] = [idx, X, Y, COUNTERS]
            lib.difftest_regcpy(ct.byref(template), True)
            retired = 0
            if sample < NSAMPLES:
                # Single-step to count the exact distance between the two
                # CSRRS instret instructions. This is independent of the RTL.
                state = template
                boundaries = []
                for step in range(BUDGET[idx]):
                    assert PC <= state.pc < PC + len(image), (sample, name, hex(state.pc), hex(state.mepc))
                    word = struct.unpack_from("<I", image, state.pc - PC)[0]
                    if word & 0xfffff07f == 0xc0202073:
                        boundaries.append(step)
                    lib.difftest_exec(1)
                    state = read()
                    if state.pc == RETURN:
                        break
                assert len(boundaries) == 2, (sample, name, boundaries)
                retired = boundaries[1] - boundaries[0]
            else:
                # The pinned DiffTest reference permits at most one step per API call.
                for _ in range(BUDGET[idx]):
                    lib.difftest_exec(1)
                state = read()
            assert state.pc == RETURN and not state.mcause, (sample, name, hex(state.pc), hex(state.mepc))
            assert all(state.gpr[i] == v for i, v in preserved.items())
            assert state.gpr[10] == pred and get(X, 64) == bytes(x)
            actual = get(Y - 16, 112)
            assert actual == poison + expected + poison, (sample, name, actual.hex(), expected.hex())
            results.extend(struct.pack("<I", retired) + actual[16:-16])
        if sample == 0:
            print("All five paths match on the first image", flush=True)
    assert get(PC, len(image)) == image
    (args.folder / "abi.bin.gz").write_bytes(gzip.compress(bytes(results), mtime=0))
    print(f"DIGITS_ABI PASS samples={ABI_ROWS} paths={len(KERNELS)} logits={ABI_ROWS*len(KERNELS)*10}")


if __name__ == "__main__":
    main()
