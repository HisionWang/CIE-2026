#include "common.h"
.section .text
.option norvc

/* Use a dot as a mask producer, then as a normal source (including v0).
 * Mix both ALUs with the MAC and keep all destinations observable. */
.globl dependent
.type dependent, @function
dependent:
  vsetivli zero, 16, e8, m1, tu, mu
  vle8.v v2, (a0)
  vle8.v v1, (a1)
  vmv.v.i v0, 0
  vmul.vv v4, v1, v2
  vadd.vv v5, v1, v2
  dotacc 0, 2, 1
  vmacc.vv v4, v5, v1, v0.t
  vadd.vv v7, v0, v4
  vsub.vv v5, v4, v2, v0.t
  dotacc 7, 5, 4
  vse8.v v4, (a2)
  addi a2, a2, 16
  vse8.v v5, (a2)
  addi a2, a2, 16
  vse8.v v7, (a2)
  vsetivli zero, 8, e8, m1, tu, mu
  dot 0, 4, 5
  vadd.vv v6, v0, v1
  dot 6, 6, 0
  addi a2, a2, 16
  vsetivli zero, 4, e32, m1, ta, ma
  vse32.v v6, (a2)
  ret
.size dependent, .-dependent

/* Keep dependent VFMA, VFALU, conversion and integer operations interleaved.
 * All arguments and intermediate results are exactly representable in FP32. */
.globl vf_chain
.type vf_chain, @function
vf_chain:
  vsetivli zero, 4, e32, m1, ta, ma
  vle32.v v2, (a0)
  vle32.v v1, (a1)
  csrwi fcsr, 0
  vfcvt.f.x.v v2, v2
  vfcvt.f.x.v v1, v1
  vfmul.vv v3, v1, v2
  vfmacc.vv v3, v1, v2
  vfmacc.vv v3, v2, v1
  vfmacc.vv v3, v2, v1
  vfadd.vv v4, v3, v2
  vfcvt.x.f.v v5, v4
  vadd.vv v5, v5, v5
  vse32.v v5, (a2)
  csrr a0, fflags
  ret
.size vf_chain, .-vf_chain

/* Alternate outcomes at the same branch. The untaken path can only
 * retire legal instructions. Both sides have a separate illegal path. */
.globl recover
.type recover, @function
recover:
  vsetivli zero, 16, e8, m1, tu, mu
  vle8.v v2, (a0)
  vle8.v v1, (a1)
  vmv.v.i v4, 0
  vsetivli zero, 8, e8, m1, tu, mu
  li t0, 0
  li t1, 17
1:
  srli t2, a3, 1
  xor a3, a3, t2
  mul a3, a3, t1
  andi t2, a3, 1
  beqz t2, 3f
  dot 5, 1, 2
  vadd.vv v4, v4, v5
  j 4f
  vsetivli zero, 7, e8, m1, tu, mu
  dot 4, 1, 2
  .word 0xc020820b
3:
  dot 5, 2, 1
  vadd.vv v4, v4, v5
  beqz t2, 4f
  dotacc 4, 1, 2
  .word 0xc020820b
4:
  addi t0, t0, 1
  bltu t0, t1, 1b
  vsetivli zero, 4, e32, m1, tu, mu
  vse32.v v4, (a2)
  ret
.size recover, .-recover

/* A late illegal VL immediately followed by an illegal encoding. Both
 * traps must return to the right PC, in order, without writing the poison. */
.globl adjacent
.type adjacent, @function
adjacent:
  csrrsi zero, 0x744, 8
  li t0, 1 << 42
  csrc mstatus, t0
  lla t0, .Lhandle
  csrrw a4, mtvec, t0
  vsetivli zero, 16, e8, m1, tu, mu
  vmv.v.i v4, -1
  vmv.v.i v2, 1
  vmv.v.i v1, 2
  vsetivli zero, 7, e8, m1, tu, mu
  li t4, 0
  lla t5, .Lolder
  mv t6, a0
.Lolder:
  dot 4, 2, 1
  .word 0xc020820b
  csrw mtvec, a4
  vsetivli zero, 16, e8, m1, tu, mu
  vse8.v v4, (a1)
  mv a0, t4
  ret
.balign 4
.Lhandle:
  csrr t0, mcause
  csrr t1, mepc
  csrr t2, mtval
  sub t3, t1, t5
  sd t0, 0(t6)
  sd t3, 8(t6)
  sd t2, 16(t6)
  addi t6, t6, 24
  addi t4, t4, 1
  li t3, 2
  bgtu t4, t3, .Lbad
  addi t1, t1, 4
  csrw mepc, t1
  mret
.Lbad:
  li a0, 1
  .word 0x0000006b
.size adjacent, .-adjacent
