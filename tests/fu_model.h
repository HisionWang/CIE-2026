#pragma once

// Drive the *generated* XiangShan wrappers with their fixed-latency EXU inputs.
// The delayed control, old destination and flush-qualified valid are provided
// by ExeUnit in a core. Here an independent queue models those three signals.
#include "verilated.h"
#include "verilated_vcd_c.h"
#include <array>
#include <cstdio>
#include <cstdlib>
#include <random>

#ifdef MAC
#include "VVIMacU.h"
using DUT = VVIMacU;
#define CTRL(field) io_in_bits_ctrlPipe_2_##field
#define DATA(field) io_in_bits_dataPipe_2_##field
#define VALID io_in_bits_validPipe_2
constexpr unsigned depth = 2;
#else
#include "VVIAluFix.h"
using DUT = VVIAluFix;
#define CTRL(field) io_in_bits_ctrlPipe_1_##field
#define DATA(field) io_in_bits_dataPipe_1_##field
#define VALID io_in_bits_validPipe_1
constexpr unsigned depth = 1;
#endif

using Bits = std::array<uint32_t, 4>;
enum Op : unsigned {
    Add = 0x40, Mul = 0x60, MulHigh = 0x61, Macc = 0x72,
    AluDot = 0x78, MacDot = 0x67, Wide = 0xe7, Acc = 0x167
};
struct Input {
    unsigned id = 0;
    Op op = Add;
    bool valid = false, killed = false;
    unsigned vl = 0;
    Bits x{}, y{}, z{};
    unsigned len() const {
        return (op == AluDot || op == MacDot || op == Wide) ? 8 : 16;
    }
    bool custom() const {
        return op == AluDot || op == MacDot || op == Wide || op == Acc;
    }
};

static int lane(const Bits &r, unsigned i, unsigned width) {
    const unsigned mask = (1u << width) - 1;
    const unsigned j = width * i;
    int x = (r[j / 32] >> (j % 32)) & mask;
    return (x & (1 << (width - 1))) ? x - (1 << width) : x;
}

static Bits expected(const Input &in) {
    Bits out{};
    const unsigned width = in.op == Wide ? 16 : 8;
    int64_t total = in.op == Acc ? in.z[0] : 0;
    for (unsigned i = 0; i < in.len(); ++i) {
        int a = lane(in.x, i, width), b = lane(in.y, i, width);
        if (in.custom()) {
            total += int64_t(a) * b;
        } else {
            int product = a * b;
            int value = in.op == Add ? a + b : in.op == MulHigh ? uint16_t(product) >> 8 :
                        in.op == Macc ? product + lane(in.z, i, 8) : product;
            out[i / 4] |= (uint32_t(value) & 255) << (8 * (i % 4));
        }
    }
    if (in.custom()) out[0] = uint32_t(total);
    if (in.op == Wide) out[1] = uint64_t(total) >> 32;
    return out;
}

static void issue(DUT &dut, const Input &in) {
    dut.io_in_valid = in.valid;
    dut.io_in_bits_ctrl_fuOpType = in.op;
    dut.io_in_bits_ctrl_vpu_vsew = in.op == Wide;
    dut.io_in_bits_ctrl_vpu_vuopIdx = 0;
    dut.io_vxrm = in.id & 3;
    for (unsigned k = 0; k < 4; ++k) {
        dut.io_in_bits_data_src_0[k] = in.x[k];
        dut.io_in_bits_data_src_1[k] = in.y[k];
        dut.io_in_bits_data_src_2[k] = in.z[k];
#ifndef MAC
        dut.io_in_bits_data_src_3[k] = ~0u;
#endif
    }
#ifndef MAC
    dut.io_in_bits_ctrl_vpu_vm = 1;
    dut.io_in_bits_ctrl_vpu_vma = in.id & 1;
    dut.io_in_bits_validPipe_0 = in.valid;
    dut.io_in_bits_ctrl_vpu_isExt = 0;
    dut.io_in_bits_ctrl_vpu_isNarrow = 0;
    dut.io_in_bits_ctrl_vpu_isDstMask = 0;
#endif
}

static void response_control(DUT &dut, const Input &out) {
    // An unrelated op may use the same EXU when this particular FU is idle.
    dut.VALID = !out.killed && (out.valid || (out.id & 1));
    dut.CTRL(fuOpType) = out.op;
    dut.CTRL(robIdx_flag) = (out.id / 48) & 1;
    dut.CTRL(robIdx_value) = out.id % 48;
    dut.CTRL(pdest) = out.id & 127;
    dut.CTRL(vecWen) = (out.id & 31) != 0;
    dut.CTRL(v0Wen) = (out.id & 31) == 0;
    dut.CTRL(vpu_vma) = out.id & 1;
    dut.CTRL(vpu_vta) = (out.id >> 1) & 1;
    dut.CTRL(vpu_vm) = 1;
    dut.CTRL(vpu_vsew) = out.op == Wide;
    dut.CTRL(vpu_vstart) = 0;
    dut.CTRL(vpu_vuopIdx) = 0;
#ifndef MAC
    dut.CTRL(vpu_isExt) = dut.CTRL(vpu_isNarrow) = 0;
    dut.CTRL(vpu_isDstMask) = dut.CTRL(vpu_isOpMask) = 0;
#endif
    dut.DATA(src_4) = out.vl;
    for (unsigned i = 0; i < 4; ++i) {
        dut.DATA(src_2)[i] = out.z[i];
        dut.DATA(src_3)[i] = ~0u;
    }
}
