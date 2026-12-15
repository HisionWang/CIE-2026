// Technology binding for the emitted low-phase latch and AND clock gate.
// Keep the test enable connected. The Nangate45 clock-gate state table
// explicitly latches E || SE when CK is low and holds it while CK is high.
module ClockGate(input wire TE, E, CK, output wire Q);
  CLKGATETST_X8 integrated (.CK(CK), .E(E), .SE(TE), .GCK(Q));
endmodule
