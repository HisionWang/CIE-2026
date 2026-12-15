#include "../../tests/target/common.h"
.section .text
.option norvc

/* Window includes the call, both layers, activation, bias and classification.
 * The order rotation, output checking and UART are outside the window. */
.globl measure
measure:
  addi sp, sp, -32
  sd ra, 0(sp)
  sd s0, 8(sp)
  sd s1, 16(sp)
  sd s2, 24(sp)
  mv s2, a3
  fence rw, rw
  rdcycle s0
  rdinstret s1
  fence rw, rw
  call classify
  fence rw, rw
  rdcycle t2
  rdinstret t3
  fence rw, rw
  sub t2, t2, s0
  sub t3, t3, s1
  sd t2, 0(s2)
  sd t3, 8(s2)
  ld ra, 0(sp)
  ld s0, 8(sp)
  ld s1, 16(sp)
  ld s2, 24(sp)
  addi sp, sp, 32
  ret

/* Common activation round(ReLU(dot + bias) / 64), clipped to signed int8.
 * 32 elements in one register group on VLEN=128, LMUL=8. */
.globl activate
activate:
  vsetvli t0, zero, e32, m8, ta, ma
  vle32.v v8, (a0)
  vle32.v v16, (a1)
  vadd.vv v8, v8, v16
  li t0, 32
  vadd.vx v8, v8, t0
  vmax.vx v8, v8, zero
  vsrl.vi v8, v8, 6
  li t0, 127
  vmin.vx v8, v8, t0
  vsetvli zero, zero, e16, m4, ta, ma
  vnsrl.wi v16, v8, 0
  vsetvli zero, zero, e8, m2, ta, ma
  vnsrl.wi v8, v16, 0
  vse8.v v8, (a2)
  ret

/* a0=weights, a1=input, a2=output. The first layer has 32 outputs,
 * the second has 10. The checked first-layer bound permits 16-bit sums.
 * Second-layer accumulators are always widened to 32 bits. */
.macro store v, offset
  vmv.x.s t1, v\v
  sw t1, \offset(a2)
.endm

/* Row-major RVV. Keep x resident. Do one horizontal reduction per first-
 * layer row and two widening reductions per second-layer row. */
.macro row_pair first
  vsetivli zero, 16, e8, m1, ta, ma
  .if \first
    vl8re8.v v24, (a0)
    addi a0, a0, 128
    vwmul.vv  v8, v20, v24
    vwmul.vv  v12, v20, v28
    vwmacc.vv v8, v21, v25
    vwmacc.vv v12, v21, v29
    vwmacc.vv v8, v22, v26
    vwmacc.vv v12, v22, v30
    vwmacc.vv v8, v23, v27
    vwmacc.vv v12, v23, v31
  .else
    vl4re8.v v24, (a0)
    addi a0, a0, 64
    vwmul.vv v8, v20, v24
    vwmul.vv v10, v21, v25
    vwmul.vv v12, v20, v26
    vwmul.vv v14, v21, v27
  .endif
  vsetivli zero, 16, e16, m2, ta, ma
  vwredsum.vs v16, v8, v7
  vwredsum.vs v17, v12, v7
  .if !\first
    vwredsum.vs v16, v10, v16
    vwredsum.vs v17, v14, v17
  .endif
  vsetivli zero, 1, e32, m1, ta, ma
  store 16, 0
  store 17, 4
  addi a2, a2, 8
.endm

.macro row_layer name, first, count
.globl \name
\name:
  vsetivli zero, 16, e8, m1, ta, ma
  vmv.v.i v7, 0
  .if \first
    vl4re8.v v20, (a1)
  .else
    vl2re8.v v20, (a1)
  .endif
  li t0, \count
.Lpair\@:
  row_pair \first
  addi t0, t0, -1
  bnez t0, .Lpair\@
  ret
.endm
row_layer row_1, 1, 16
row_layer row_2, 0, 5

/* Transpose at build time to vectorize across output rows. Interleave four
 * chains. The second layer's 320 weights are pre-expanded to int16. */
.macro column_layer name, first, count
.globl \name
\name:
  .if \first
    li t2, 32
    vsetvli zero, t2, e16, m4, ta, ma
  .else
    vsetivli zero, 10, e32, m4, ta, ma
  .endif
  .irp acc,8,12,16,20
    vmv.v.i v\acc, 0
  .endr
  .if \first
    vsetvli zero, t2, e8, m2, ta, ma
  .else
    vsetivli zero, 10, e16, m2, ta, ma
  .endif
  li t0, \count
.Lcol\@:
  .irp acc,8,12,16,20
    lb t1, 0(a1)
    .if \first
      vle8.v v2, (a0)
      addi a0, a0, 32
    .else
      vle16.v v2, (a0)
      addi a0, a0, 20
    .endif
    vwmacc.vx v\acc, t1, v2
    addi a1, a1, 1
  .endr
  addi t0, t0, -1
  bnez t0, .Lcol\@
  .if \first
    vsetvli zero, t2, e16, m4, ta, ma
  .else
    vsetivli zero, 10, e32, m4, ta, ma
  .endif
  vadd.vv v8, v8, v12
  vadd.vv v16, v16, v20
  vadd.vv v8, v8, v16
  .if \first
    vsetvli zero, t2, e32, m8, ta, ma
    vsext.vf2 v24, v8
    vse32.v v24, (a2)
  .else
    vse32.v v8, (a2)
  .endif
  ret
.endm
column_layer column_1, 1, 16
column_layer column_2, 0, 8

/* Original eight-byte instruction. Keep eight x strips resident. Four
 * outputs share each e8/e32 switch. The weight pack is [row block,
 * 32-byte strip, row, byte], with no zero padding. */
.macro short_row first, dst
  .irp i,0,1,2,3
    vle8.v v9, (a0)
    dot (\dst + \i), 9, (\first + \i)
    addi a0, a0, 8
  .endr
.endm
.macro short_sum a, b, c, d, dst, add
  vadd.vv v\a, v\a, v\b
  vadd.vv v\c, v\c, v\d
  .if \add
    vadd.vv v\a, v\a, v\c
    vadd.vv v\dst, v\a, v\dst
  .else
    vadd.vv v\dst, v\a, v\c
  .endif
.endm
.macro short_block height, start, add
  vsetivli zero, 8, e8, m1, ta, ma
  short_row \start, 10
  short_row \start, 14
  .if \height == 4
    short_row \start, 18
    short_row \start, 22
  .endif
  vsetivli zero, 1, e32, m1, ta, ma
  short_sum 10, 11, 12, 13, 26, \add
  short_sum 14, 15, 16, 17, 27, \add
  .if \height == 4
    short_sum 18, 19, 20, 21, 28, \add
    short_sum 22, 23, 24, 25, 29, \add
  .endif
.endm
.macro short_layer name, first, blocks
.globl \name
\name:
  vsetivli zero, 8, e8, m1, ta, ma
  .irp r,1,2,3,4
    vle8.v v\r, (a1)
    addi a1, a1, 8
  .endr
  .if \first
    .irp r,5,6,7,8
      vle8.v v\r, (a1)
      addi a1, a1, 8
    .endr
  .endif
  li t0, \blocks
.Lshort\@:
  short_block 4, 1, 0
  .if \first
    short_block 4, 5, 1
  .endif
  store 26, 0
  store 27, 4
  store 28, 8
  store 29, 12
  addi a2, a2, 16
  addi t0, t0, -1
  bnez t0, .Lshort\@
  .if !\first
    short_block 2, 1, 0
    store 26, 0
    store 27, 4
  .endif
  ret
.endm
short_layer short_1, 1, 8
short_layer short_2, 0, 2

/* Full-width accumulate. The weight pack is [row block, 16-byte strip,
 * row, byte]. vl8re8 loads eight complete weight vectors per block. */
.macro acc_tile height, x
  .if \height == 8
    vl8re8.v v16, (a0)
    addi a0, a0, 128
    .irp i,0,1,2,3,4,5,6,7
      dotacc (8 + \i), (16 + \i), \x
    .endr
  .else
    vl2re8.v v16, (a0)
    addi a0, a0, 32
    dotacc 8, 16, \x
    dotacc 9, 17, \x
  .endif
.endm
.macro acc_layer name, first, blocks
.globl \name
\name:
  vsetivli zero, 16, e8, m1, ta, ma
  .if \first
    vl4re8.v v4, (a1)
  .else
    vl2re8.v v4, (a1)
  .endif
  li t0, \blocks
.Lacc\@:
  vsetivli zero, 16, e8, m1, ta, ma
  .irp r,8,9,10,11,12,13,14,15
    vmv.v.i v\r, 0
  .endr
  acc_tile 8, 4
  acc_tile 8, 5
  .if \first
    acc_tile 8, 6
    acc_tile 8, 7
  .endif
  vsetivli zero, 1, e32, m1, ta, ma
  store 8, 0
  store 9, 4
  store 10, 8
  store 11, 12
  store 12, 16
  store 13, 20
  store 14, 24
  store 15, 28
  addi a2, a2, 32
  addi t0, t0, -1
  bnez t0, .Lacc\@
  .if !\first
    vsetivli zero, 16, e8, m1, ta, ma
    vmv.v.i v8, 0
    vmv.v.i v9, 0
    acc_tile 2, 4
    acc_tile 2, 5
    vsetivli zero, 1, e32, m1, ta, ma
    store 8, 0
    store 9, 4
  .endif
  ret
.endm
acc_layer acc_1, 1, 4
acc_layer acc_2, 0, 1
