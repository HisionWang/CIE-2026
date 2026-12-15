// Steady-state traffic on the complete execution-unit port interface. A case
// occupies one FU. It does not assume a given utilization elsewhere in the core.
#include "fu_model.h"
#include <cstring>

int main(int argc, char **argv) {
    if (argc != 2) return 2;
    Op op;
#ifdef MAC
    if (!std::strcmp(argv[1], "mul")) op = Mul;
    else if (!std::strcmp(argv[1], "dot")) op = MacDot;
    else if (!std::strcmp(argv[1], "wide")) op = Wide;
    else if (!std::strcmp(argv[1], "acc")) op = Acc;
#else
    if (!std::strcmp(argv[1], "add")) op = Add;
    else if (!std::strcmp(argv[1], "dot")) op = AluDot;
#endif
    else return 2;

    constexpr unsigned cycles = 1024, period_ps = 4000, warm = 8;
    Verilated::traceEverOn(true);
    DUT dut;
    VerilatedVcdC trace;
    dut.trace(&trace, 2);
    std::mt19937 rng(0x56444f54);
    Input prior;
    unsigned checked = 0;
    for (unsigned t = 0; t < warm + cycles; ++t) {
        Input in;
        in.id = t;
        in.op = op;
        in.valid = t != 0;
        in.vl = in.len();
        for (unsigned i = 0; i < 4; ++i) {
            in.x[i] = rng();
            in.y[i] = rng();
            in.z[i] = rng();
        }
        if (t == warm) trace.open("activity.vcd");
        dut.reset = t == 0;
        dut.io_out_ready = 1;
        dut.clock = 0;
        issue(dut, in);
        dut.eval();
        if (t >= warm) {
            if (!dut.io_in_ready) return 3;
            trace.dump(period_ps * (t - warm));
        }
        dut.clock = 1;
        dut.eval();
        const Input &out = depth == 1 ? in : prior;
        response_control(dut, out);
        dut.eval();
        if (t >= warm) {
            trace.dump(period_ps * (t - warm) + period_ps / 2);
            if (!dut.io_out_valid || dut.io_out_bits_ctrl_pdest != (out.id & 127) ||
                dut.io_out_bits_res_vxsat) return 4;
            Bits gold = expected(out);
            for (unsigned i = 0; i < 4; ++i) {
                if (dut.io_out_bits_res_data[i] != gold[i]) {
                    std::fprintf(stderr, "%s t=%u word=%u got %08x want %08x\n",
                                 argv[1], t, i, dut.io_out_bits_res_data[i], gold[i]);
                    return 5;
                }
            }
            ++checked;
        }
        prior = in;
    }
    dut.clock = 0;
    dut.eval();
    trace.dump(period_ps * cycles);
    trace.close();
    dut.final();
    std::printf("ACTIVITY PASS cycles=%u period_ps=%u launches=%u op=%s\n",
                cycles, period_ps, checked, argv[1]);
    return 0;
}
