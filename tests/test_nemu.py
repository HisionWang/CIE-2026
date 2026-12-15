#!/usr/bin/env python3
"""Exercise the real NEMU decoder/helper through its public DiffTest ABI."""

import argparse
import ctypes as ct
import os
import random


U64 = ct.c_uint64
PC = 0x80000000


class State(ct.Structure):
    _fields_ = (
        [("gpr", U64 * 32), ("fpr", U64 * 32)]
        + [(name, U64) for name in (
            "mode mstatus sstatus mepc sepc mtval stval mtvec stvec mcause "
            "scause satp mip mie mscratch sscratch mideleg medeleg pc "
            "v mtval2 mtinst hstatus hideleg hedeleg hcounteren htval htinst "
            "hgatp vsstatus vstvec vsepc vscause vstval vsatp vsscratch"
        ).split()]
        + [("vr", (ct.c_uint8 * 16) * 32)]
        + [(name, U64) for name in (
            "vstart vxsat vxrm vcsr vl vtype vlenb fcsr tselect tdata1 tinfo"
        ).split()]
    )


def instruction(vd, vs2, vs1, *, wide=False, acc=False):
    code = 0xD200000B if acc else 0xCA00000B if wide else 0xC200000B
    return code | (vs2 << 20) | (vs1 << 15) | (vd << 7)


def main():
    if not __debug__:
        raise RuntimeError("Run ABI validation without Python -O/PYTHONOPTIMIZE.")
    parser = argparse.ArgumentParser()
    parser.add_argument("reference")
    parser.add_argument("--cases", type=int, default=2048)
    parser.add_argument("--extended", action="store_true",
                        help="Check INT16, full-width accumulation and additional illegal cases")
    args = parser.parse_args()
    lib = ct.CDLL(args.reference, mode=os.RTLD_LOCAL | os.RTLD_DEEPBIND)
    abi_size = ct.c_uint.in_dll(lib, "DIFFTEST_REG_SIZE").value
    assert abi_size == ct.sizeof(State), (abi_size, ct.sizeof(State))
    lib.difftest_set_ramsize.argtypes = [ct.c_size_t]
    lib.difftest_regcpy.argtypes = [ct.c_void_p, ct.c_bool]
    lib.difftest_memcpy.argtypes = [U64, ct.c_void_p, ct.c_size_t, ct.c_bool]
    lib.difftest_exec.argtypes = [U64]
    lib.difftest_set_ramsize(128 * 1024 * 1024)
    lib.difftest_init()
    template = State()
    lib.difftest_regcpy(ct.byref(template), False)
    # NMIE resets to zero in this NEMU profile. Enable ordinary trap handling.
    template.pc = PC
    enable_nmie = ct.c_uint32(0x74446073)  # csrrsi zero, mnstatus, 8
    lib.difftest_memcpy(PC, ct.byref(enable_nmie), 4, True)
    lib.difftest_regcpy(ct.byref(template), True)
    lib.difftest_exec(1)
    lib.difftest_regcpy(ct.byref(template), False)
    assert template.pc == PC + 4
    rng = random.Random(0x56444F54)
    cursor = PC + 4

    def fresh():
        nonlocal cursor
        state = State.from_buffer_copy(template)
        # Give each encoded instruction a new address: NEMU caches decodes.
        state.pc = cursor
        cursor += 4
        state.mode = 3
        state.v = 0
        state.mstatus = (2 << 9) | (2 << 13)
        state.sstatus = state.mstatus
        state.vl = 8
        state.vtype = 0
        state.vstart = 0
        state.mtvec = PC + 0x100000
        state.mcause = 0
        state.mepc = 0
        for reg in state.vr:
            for i in range(16):
                reg[i] = rng.randrange(256)
        return state

    def step(state, word):
        code = ct.c_uint32(word)
        lib.difftest_memcpy(state.pc, ct.byref(code), 4, True)
        lib.difftest_regcpy(ct.byref(state), True)
        lib.difftest_exec(1)
        out = State()
        lib.difftest_regcpy(ct.byref(out), False)
        return out

    assert args.cases > 0
    for case in range(args.cases * (3 if args.extended else 1)):
        state = fresh()
        wide = args.cases <= case < 2 * args.cases
        acc = case >= 2 * args.cases
        state.vl = 16 if acc else 8
        state.vtype = (8 if wide else 0) | (((case // 4) % 4) << 6)
        state.vxrm, state.vxsat = (case >> 1) & 3, case & 1
        state.vcsr = (state.vxrm << 1) | state.vxsat
        vd, vs1, vs2 = (rng.randrange(32) for _ in range(3))
        if case % 4 == 0:
            vd = vs1
        elif case % 4 == 1:
            vd = vs2
        elif case % 4 == 2:
            vd = vs1 = vs2
        lane = 2 if wide else 1

        def element(reg, index):
            offset = index * lane
            return int.from_bytes(state.vr[reg][offset:offset + lane], "little", signed=True)

        result = sum(element(vs1, i) * element(vs2, i) for i in range(state.vl))
        if acc:
            result = (result + int.from_bytes(state.vr[vd][:4], "little")) & 0xFFFFFFFF
        expected = State.from_buffer_copy(state)
        value = result.to_bytes(4 * lane, "little", signed=not acc) + bytes(16 - 4 * lane)
        expected.vr[vd][:] = value
        actual = step(state, instruction(vd, vs2, vs1, wide=wide, acc=acc))
        assert actual.pc == state.pc + 4, (case, "pc", hex(actual.pc))
        assert bytes(actual.vr) == bytes(expected.vr), (case, vd, vs1, vs2)
        assert bytes(actual.gpr) == bytes(state.gpr)
        assert bytes(actual.fpr) == bytes(state.fpr)
        assert (actual.mstatus >> 9) & 3 == 3
        assert (actual.vtype, actual.vl, actual.vstart) == (state.vtype, state.vl, 0)
        assert (actual.vxrm, actual.vxsat, actual.vcsr) == (
            state.vxrm, state.vxsat, state.vcsr)

    invalid = [
        ("masked", {}, instruction(4, 2, 1) & ~(1 << 25)),
        ("funct3", {}, instruction(4, 2, 1) | (1 << 12)),
        ("funct6", {}, instruction(4, 2, 1) ^ (1 << 26)),
        ("VS-off", {"mstatus": 0, "sstatus": 0}, instruction(4, 2, 1)),
        ("vill", {"vtype": 1 << 63}, instruction(4, 2, 1)),
        ("e16", {"vtype": 8}, instruction(4, 2, 1)),
        ("m2", {"vtype": 1}, instruction(4, 2, 1)),
        ("vl7", {"vl": 7}, instruction(4, 2, 1)),
        ("vstart", {"vstart": 1}, instruction(4, 2, 1)),
    ]
    if args.extended:
        invalid += [
            ("vl0", {"vl": 0}, instruction(4, 2, 1)),
            ("vl16", {"vl": 16}, instruction(4, 2, 1)),
            ("mf2", {"vtype": 7}, instruction(4, 2, 1)),
            ("wide-e8", {}, instruction(4, 2, 1, wide=True)),
            ("wide-vl7", {"vtype": 8, "vl": 7}, instruction(4, 2, 1, wide=True)),
            ("wide-m2", {"vtype": 9}, instruction(4, 2, 6, wide=True)),
            ("acc-vl8", {}, instruction(4, 2, 1, acc=True)),
            ("acc-e16", {"vtype": 8}, instruction(4, 2, 1, acc=True)),
            ("acc-masked", {"vl": 16}, instruction(4, 2, 1, acc=True) & ~(1 << 25)),
            ("vstart-ge-vl", {"vstart": 8}, instruction(4, 2, 1)),
            ("vl15", {"vl": 15}, instruction(4, 31, 30, acc=True)),
        ]
    for name, changes, word in invalid:
        state = fresh()
        for key, value in changes.items():
            setattr(state, key, value)
        actual = step(state, word)
        assert (actual.mcause, actual.mepc) == (2, state.pc), (
            name, hex(actual.pc), actual.mcause, hex(actual.mepc),
            actual.scause, hex(actual.sepc))
        assert bytes(actual.vr) == bytes(state.vr), name
        if args.extended:
            assert actual.mtval == word, (name, hex(actual.mtval), hex(word))

    lib.store_commit_queue_push.argtypes = [U64, U64, ct.c_int, ct.c_int]
    lib.difftest_store_commit.argtypes = [
        ct.POINTER(U64), ct.POINTER(U64), ct.POINTER(ct.c_uint8)]
    lib.difftest_store_commit.restype = ct.c_int
    store_cases = 0
    for width in (1, 2, 4, 8):
        for offset in range(9 - width):
            address = PC + 0x20000 + offset
            data = 0x123456789ABCDEF0 & ((1 << (width * 8)) - 1)
            mask = (1 << width) - 1
            for canonical in (False, True):
                for corrupt in (None, "address", "data", "mask"):
                    lib.store_commit_queue_push(address, data, width, 0)
                    addr = U64(address & ~7 if canonical else address)
                    value = U64(data << (offset * 8) if canonical else data)
                    lanes = ct.c_uint8(mask << offset if canonical else mask)
                    if corrupt == "address":
                        addr.value ^= 0x100
                    elif corrupt == "data":
                        value.value ^= 1 << (offset * 8 if canonical else 0)
                    elif corrupt == "mask":
                        lanes.value ^= 1 << (offset if canonical else 0)
                    mismatch = lib.difftest_store_commit(
                        ct.byref(addr), ct.byref(value), ct.byref(lanes))
                    assert mismatch == (corrupt is not None), (
                        width, offset, canonical, corrupt, mismatch)
                    store_cases += 1
    if args.extended:
        print(f"NEMU_WIDE PASS random={args.cases}")
        print(f"NEMU_ACC PASS random={args.cases}")
    print(f"NEMU_UNIT PASS random={args.cases} illegal={len(invalid)} "
          f"store_abi={store_cases} abi_bytes={abi_size} seed=0x56444f54")


if __name__ == "__main__":
    main()
