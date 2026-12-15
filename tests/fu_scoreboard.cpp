#include "fu_model.h"

int main() {
#ifdef MAC
#ifdef FAST
    const Op ops[] = {Wide, Acc, Mul, MulHigh, Macc};
#else
    const Op ops[] = {MacDot, Wide, Acc, Mul, MulHigh, Macc};
#endif
#else
#ifdef FAST
    const Op ops[] = {Add, AluDot};
#else
    const Op ops[] = {Add};
#endif
#endif
    constexpr unsigned n = sizeof(ops) / sizeof(ops[0]);
    constexpr unsigned count = 65536;
    Verilated::traceEverOn(true);
    DUT dut;
    VerilatedVcdC trace;
    dut.trace(&trace, 1);
    trace.open("fu.vcd");
    std::mt19937 rng(0x56444f54);
    unsigned issued = 0, checked = 0, dropped = 0, faults = 0;
    unsigned kinds[n] = {};
    Input prior;
    for (unsigned t = 0; t <= count + depth; ++t) {
        Input in;
        in.id = t;
        in.valid = t && t <= count && (t <= 64 || (rng() & 7) != 0);
        if (t == 21 || t == 22) in.valid = false;
        in.killed = t == 18 || (t > 64 && (rng() & 15) == 0);
        in.op = ops[t <= 64 ? (t + n - 1) % n : rng() % n];
        in.vl = in.len();
        if (in.custom() && t > 16 && (rng() & 7) == 0) in.vl = rng() % 17;
        for (unsigned i = 0; i < 4; ++i) {
            in.x[i] = rng();
            in.y[i] = rng();
            in.z[i] = rng();
        }
        if (t >= 11 && t <= 16 && in.custom()) in.vl = in.len() - 1;
        if (t <= n) {
            if (in.op == Add) {
                in.x = in.y = {0x04030201, 0x08070605, 0, 0};
            } else {
                in.x.fill(in.op == Wide ? 0x80008000 : 0x80808080);
                in.y = in.x;
                in.z.fill(0x7fffffff);
            }
        }
        const Input out = depth == 1 ? in : prior;
        prior = in;
        dut.reset = t == 0;
        dut.io_out_ready = 1;
        dut.clock = 0;
        issue(dut, in);
        dut.eval();
        if (t && !dut.io_in_ready) return 2;
        if (t < 32) trace.dump(1000 * t);
        dut.clock = 1;
        dut.eval();
        response_control(dut, out);
        dut.eval();
        if (t < 32) trace.dump(1000 * t + 500);
        if (t == 32) trace.close();
        if (in.valid) ++issued;
        if (out.valid && out.killed) ++dropped;
        if (dut.io_out_valid != (out.valid && !out.killed)) {
            std::fprintf(stderr, "Unexpected valid t=%u id=%u\n", t, out.id);
            return 3;
        }
        if (!dut.io_out_valid) continue;
        if (dut.io_out_bits_ctrl_robIdx_value != out.id % 48 ||
            dut.io_out_bits_ctrl_robIdx_flag != ((out.id / 48) & 1) ||
            dut.io_out_bits_ctrl_pdest != (out.id & 127) ||
            dut.io_out_bits_ctrl_vecWen != ((out.id & 31) != 0) ||
            dut.io_out_bits_ctrl_v0Wen != ((out.id & 31) == 0) ||
            dut.io_out_bits_res_vxsat) return 4;
        const bool fault = out.vl != out.len();
#if defined(MAC) || defined(FAST)
        if (dut.io_out_bits_ctrl_exceptionVec_2 != fault) return 5;
#endif
        if (fault) { ++faults; continue; }
        Bits gold = expected(out);
        for (unsigned i = 0; i < 4; ++i) {
            if (dut.io_out_bits_res_data[i] != gold[i]) {
                std::fprintf(stderr, "Mismatch t=%u id=%u op=%x word=%u expected=%08x got=%08x\n",
                             t, out.id, unsigned(out.op), i, gold[i], dut.io_out_bits_res_data[i]);
                return 6;
            }
        }
        ++checked;
        for (unsigned j = 0; j < n; ++j) if (ops[j] == out.op) ++kinds[j];
    }
    dut.final();
    if (checked + dropped + faults != issued || !dropped || issued >= count) return 7;
    for (unsigned j = 0; j < n; ++j) {
        if (!kinds[j]) return 8;
        std::printf("OP 0x%03x checked=%u\n", unsigned(ops[j]), kinds[j]);
    }
    std::printf("FU PASS depth=%u cycles=%u issued=%u checked=%u bubbles=%u killed=%u faults=%u\n",
                depth, count, issued, checked, count - issued, dropped, faults);
    return 0;
}
