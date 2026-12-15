// Cycle-accurate scoreboard for the Chisel-emitted DUT and mapped cell netlists.
#include "VVDotSlice.h"
#include "verilated.h"
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <random>

static int byte(uint64_t value, unsigned lane) {
    int x = (value >> (lane * 8)) & 255;
    return x < 128 ? x : x - 256;
}

static uint32_t golden(uint64_t a, uint64_t b) {
    int32_t sum = 0;
    for (unsigned lane = 0; lane < 8; ++lane)
        sum += byte(a, lane) * byte(b, lane);
    return static_cast<uint32_t>(sum);
}

int main(int argc, char **argv) {
    if (argc != 2 || (std::atoi(argv[1]) != 1 && std::atoi(argv[1]) != 2)) return 2;
    const bool pipe = std::atoi(argv[1]) == 2;
    VVDotSlice dut;
    bool pending = false, initialized = false;
    uint32_t previous = 0, expected = 0;
    unsigned cycles = 0, accepted = 0, checked = 0;
    auto tick = [&](bool fire, uint64_t a, uint64_t b, bool reset = false) {
        dut.clock = 0;
        dut.reset = reset;
        dut.io_fire = fire;
        dut.io_vs1 = a;
        dut.io_vs2 = b;
        dut.eval();
        dut.clock = 1;
        dut.eval();
        ++cycles;
        const uint32_t value = golden(a, b);
        if (fire) ++accepted;
        if (pipe ? pending : fire) {
            expected = pipe ? previous : value;
            initialized = true;
            ++checked;
        }
        if (initialized && dut.io_vd != expected) {
            std::fprintf(stderr, "Mismatch cycle=%u fire=%d expected=%08x got=%08x\n",
                         cycles, fire, expected, dut.io_vd);
            std::exit(1);
        }
        previous = value;
        pending = fire && !reset;
    };
    tick(false, 0, 0, true);
    constexpr uint64_t min8 = UINT64_C(0x8080808080808080);
    constexpr uint64_t max8 = UINT64_C(0x7f7f7f7f7f7f7f7f);
    tick(true, min8, min8);
    tick(true, min8, max8);
    tick(false, 0, ~0ULL);
    tick(true, max8, max8);
    tick(true, 0, max8);
    // Exhaust every byte pair independently in every lane. Other lanes are zero.
    for (unsigned lane = 0; lane < 8; ++lane)
        for (uint64_t a = 0; a < 256; ++a)
            for (uint64_t b = 0; b < 256; ++b)
                tick(true, a << (lane * 8), b << (lane * 8));
    std::mt19937_64 rng(0x56444f54);
    for (unsigned i = 0; i < 100000; ++i) {
        const uint64_t a = rng();
        const uint64_t b = rng();
        tick((rng() & 3) != 0, a, b);
    }
    tick(false, 0, 0);
    tick(false, ~0ULL, ~0ULL);
    dut.final();
    if (checked != accepted) return 1;
    std::printf("SLICE PASS cycles=%u pairs=524288 random_cycles=100000 checked=%u\n",
                cycles, checked);
    return 0;
}
