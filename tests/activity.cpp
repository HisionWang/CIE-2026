// Activity on the extracted design's gate netlist. Run the same random bus
// traffic even when fire=0 to measure input switching on non-dot operations.
#include "VVDotSlice.h"
#include "verilated.h"
#include "verilated_vcd_c.h"
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <random>

static uint32_t gold(uint64_t a, uint64_t b) {
    int32_t sum = 0;
    for (int i = 0; i < 8; ++i) {
        int x = a & 255, y = b & 255;
        sum += (x >= 128 ? x - 256 : x) * (y >= 128 ? y - 256 : y);
        a >>= 8;
        b >>= 8;
    }
    return uint32_t(sum);
}

int main(int argc, char **argv) {
    if (argc != 3) return 2;
    const int every = std::atoi(argv[1]), depth = std::atoi(argv[2]);
    if ((every != 0 && every != 1 && every != 4) || (depth != 1 && depth != 2)) return 2;
    Verilated::traceEverOn(true);
    VVDotSlice dut;
    VerilatedVcdC trace;
    dut.trace(&trace, 2);
    std::mt19937_64 rng(0x56444f54);
    constexpr unsigned cycles = 2048, period_ps = 2500;
    uint32_t expected = 0, pending = 0;
    bool pending_valid = false;
    unsigned launches = 0;
    for (int t = -3; t < int(cycles); ++t) {
        if (!t) trace.open("activity.vcd");
        dut.reset = t == -3;
        dut.io_fire = t == -2 || (t >= 0 && every && t % every == 0);
        dut.io_vs1 = t < 0 ? 0 : rng();
        dut.io_vs2 = t < 0 ? 0 : rng();
        dut.clock = 0;
        dut.eval();
        if (t >= 0) trace.dump(period_ps * t);
        dut.clock = 1;
        dut.eval();
        if (t >= 0) {
            trace.dump(period_ps * t + period_ps / 2);
            const uint32_t value = gold(dut.io_vs1, dut.io_vs2);
            if (depth == 1 && dut.io_fire) expected = value;
            if (depth == 2 && pending_valid) expected = pending;
            if (dut.io_vd != expected) return 1;
            pending = value;
            pending_valid = dut.io_fire;
            launches += dut.io_fire;
        }
    }
    dut.clock = 0;
    dut.eval();
    trace.dump(period_ps * cycles);
    trace.close();
    dut.final();
    std::printf("ACTIVITY PASS cycles=%u period_ps=%u launches=%u\n", cycles, period_ps, launches);
}
