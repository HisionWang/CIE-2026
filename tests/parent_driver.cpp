// Pin-level driver for the actual VF execution units, including their
// Dispatcher, local clock gates, pipeline registers and flush logic.
// The independent generator and scoreboard live in scripts/parent_check.py.
#include "verilated.h"
#include "VParent.h"
#include "verilated_vcd_c.h"
#include <cstdio>
#include <cstdint>
#include <iostream>

int main(int argc, char **argv) {
    Verilated::commandArgs(argc, argv);
    Verilated::traceEverOn(true);
    VParent d;
    VerilatedVcdC trace;
    d.trace(&trace, 1);
    trace.open("parent.vcd");
    d.io_out_ready = 1;  // XiangShan reserves the single fixed-latency WB slot before issue.
    d.io_frm = 0;
    d.io_in_bits_vpu_vlmul = 0;
    d.io_in_bits_vpu_vstart = 0;
    d.io_in_bits_vpu_vm = 1;
    d.io_in_bits_vpu_vuopIdx = 0;
    d.io_in_bits_vpu_isExt = d.io_in_bits_vpu_isNarrow = 0;
    d.io_in_bits_vpu_isDstMask = d.io_in_bits_vpu_isOpMask = 0;
    d.io_in_bits_fpu_wflags = 0;

    unsigned cycle = 0;
    unsigned valid, op, tag, pdest, vl, fields, redir, target, self;
    while (std::cin >> valid >> op >> tag >> pdest >> vl >> fields >> redir >> target >> self) {
        d.reset = !cycle;
        d.cg_bore_cgen = d.cg_bore_1_cgen = d.reset;
#ifdef HAS_MAC
        d.cg_bore_2_cgen = d.cg_bore_3_cgen = d.reset;
#endif
        d.io_flush_valid = redir;
        d.io_flush_bits_robIdx_flag = target / 48;
        d.io_flush_bits_robIdx_value = target % 48;
        d.io_flush_bits_level = self;
        d.io_in_valid = valid;
        d.io_in_bits_fuType = (op == 0x40 || op == 0x78) ? 0x80000 : 0x200000;
        d.io_in_bits_fuOpType = op;
        d.io_in_bits_vpu_vsew = op == 0xe7;
        d.io_in_bits_vpu_vta = tag & 1;
        d.io_in_bits_vpu_vma = (tag >> 1) & 1;
        d.io_vxrm = tag & 3;
        d.io_in_bits_robIdx_flag = tag / 48;
        d.io_in_bits_robIdx_value = tag % 48;
        d.io_in_bits_pdest = pdest;
        d.io_in_bits_vecWen = (fields & 31) != 0;
        d.io_in_bits_v0Wen = (fields & 31) == 0;
#ifdef HAS_DOT
        d.io_in_bits_dotTrap_valid = op == 0xe7 || op == 0x167 || op == 0x67 || op == 0x78;
        d.io_in_bits_dotTrap_fields = fields;
#endif
        for (auto v : {&d.io_in_bits_src_0, &d.io_in_bits_src_1, &d.io_in_bits_src_2})
            for (unsigned i = 0; i < 4; ++i) if (!(std::cin >> (*v)[i])) return 1;
        for (unsigned i = 0; i < 4; ++i) {
            d.io_in_bits_src_3[i] = ~0u;
            d.io_in_bits_src_4[i] = i ? 0 : vl;
        }
        d.clock = 0;
        d.eval();
        const unsigned ready = d.io_in_ready;
        if (cycle < 64) trace.dump(cycle * 1000);
        d.clock = 1;
        d.eval();
        if (cycle < 64) trace.dump(cycle * 1000 + 500);
        if (cycle == 64) trace.close();
        unsigned exc = 0, fault = 0, record = 0;
#ifdef HAS_DOT
        exc = d.io_out_bits_exceptionVec_2;
        fault = d.io_out_bits_dotTrap_valid;
        record = d.io_out_bits_dotTrap_fields;
#endif
        std::printf("%u,%u,%u,%u,%u,%u,%u,%u,%u,%u,%u,%u", cycle, ready, d.io_out_valid,
                    d.io_out_bits_robIdx_flag * 48 + d.io_out_bits_robIdx_value,
                    d.io_out_bits_pdest, d.io_out_bits_vecWen, d.io_out_bits_v0Wen,
                    exc, fault, record, d.io_out_bits_vxsat, d.io_out_bits_wflags);
        for (auto v : {&d.io_out_bits_data_0, &d.io_out_bits_data_1, &d.io_out_bits_data_2}) {
            std::putchar(',');
            for (int i = 3; i >= 0; --i) std::printf("%08x", (*v)[i]);
        }
        std::putchar('\n');
        ++cycle;
    }
    d.final();
    return std::cin.eof() && cycle > 64 ? 0 : 2;
}
