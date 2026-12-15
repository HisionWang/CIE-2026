#include "common.h"
.section .text
.option norvc

/* Eight independent sums per 64-byte tile, with matching pointer updates
 * and reduction topology for the RVV dot decomposition and custom paths. */
.macro tile8 custom
  vsetivli zero, 8, e8, m1, ta, ma
  .irp v,4,6,8,10,12,14,16,18
    vle8.v v20, (t4)
    vle8.v v21, (t5)
    .if \custom
      dot \v, 20, 21
    .else
      vwmul.vv v\v, v20, v21
    .endif
    addi t4, t4, 8
    addi t5, t5, 8
  .endr
  .if \custom
    vsetivli zero, 1, e32, m1, ta, ma
    vadd.vv v24, v4, v24
    vadd.vv v25, v6, v25
    vadd.vv v26, v8, v26
    vadd.vv v27, v10, v27
    vadd.vv v28, v12, v28
    vadd.vv v29, v14, v29
    vadd.vv v30, v16, v30
    vadd.vv v31, v18, v31
  .else
    vsetivli zero, 8, e16, m1, ta, ma
    vwredsum.vs v24, v4, v24
    vwredsum.vs v25, v6, v25
    vwredsum.vs v26, v8, v26
    vwredsum.vs v27, v10, v27
    vwredsum.vs v28, v12, v28
    vwredsum.vs v29, v14, v29
    vwredsum.vs v30, v16, v30
    vwredsum.vs v31, v18, v31
  .endif
.endm

/* Stronger RVV comparison: sign-extend 16 bytes per operand, accumulate into
 * four independent groups of 16 int32 lanes, reduce only once per row. */
.macro tile16
  .irp v,8,12,16,20
    vle8.v v1, (t4)
    vle8.v v2, (t5)
    vsext.vf2 v4, v1
    vsext.vf2 v6, v2
    vwmacc.vv v\v, v4, v6
    addi t4, t4, 16
    addi t5, t5, 16
  .endr
.endm

/* a0=weights (row stride rounded to 16), a1=x, a2=y, a3=M, a4=K,
 * a5=counters. The window covers initialization, loads, math, tail and stores.
 * M and K are positive. No loads from padded bytes. */
.macro gemv name, mode
.globl \name
.type \name, @function
\name:
  start_counters
  mv t4, a0
  neg a6, a4
  andi a6, a6, 15
.Lrow\@:
  mv t5, a1
  srli t6, a4, 6
  .if \mode == 2
    vsetivli zero, 16, e32, m4, ta, ma
    .irp v,8,12,16,20,24
      vmv.v.i v\v, 0
    .endr
    vsetivli zero, 16, e16, m2, ta, ma
  .else
    vsetivli zero, 1, e32, m1, ta, ma
    .irp v,24,25,26,27,28,29,30,31
      vmv.v.i v\v, 0
    .endr
  .endif
  beqz t6, .Lreduce\@
.Ltile\@:
  .if \mode == 2
    tile16
  .else
    tile8 \mode
  .endif
  addi t6, t6, -1
  bnez t6, .Ltile\@
.Lreduce\@:
  .if \mode == 2
    vsetivli zero, 16, e32, m4, ta, ma
    vadd.vv v8, v8, v12
    vadd.vv v16, v16, v20
    vadd.vv v8, v8, v16
    vredsum.vs v24, v8, v24
  .else
    .if \mode == 0
      vsetivli zero, 1, e32, m1, ta, ma
    .endif
    vadd.vv v24, v24, v25
    vadd.vv v26, v26, v27
    vadd.vv v28, v28, v29
    vadd.vv v30, v30, v31
    vadd.vv v24, v24, v26
    vadd.vv v28, v28, v30
    vadd.vv v24, v24, v28
  .endif
  vmv.x.s a7, v24
  andi t6, a4, 63
  beqz t6, .Lstore\@
.Ltail\@:
  lb t2, (t4)
  lb t3, (t5)
  mulw t2, t2, t3
  addw a7, a7, t2
  addi t4, t4, 1
  addi t5, t5, 1
  addi t6, t6, -1
  bnez t6, .Ltail\@
.Lstore\@:
  sw a7, (a2)
  addi a2, a2, 4
  add t4, t4, a6
  addi a3, a3, -1
  bnez a3, .Lrow\@
  stop_counters a5
  ret
.size \name, .-\name
.endm
gemv gemv_reduce, 0
gemv gemv_dot, 1
gemv gemv_mac, 2

/* Identical row blocking for four instruction choices. v1 = x; v2..v5 =
 * weights; v8,v12,v16,v20 = row accumulators; v6,v24,v26,v28 = temporaries.
 * mac4 uses explicit sign extension, mul4 widens products and adds to int32.
 * dot4 uses the original 8-byte dot, acc4 consumes all 16 bytes and old vd. */
.set MAC4, 0
.set ACC4, 1
.set MUL4, 2
.set DOT4, 3

.macro block_load height
  vle8.v v1, (t4)
  vle8.v v2, (t6)
  .if \height == 4
    vle8.v v3, (a6)
    vle8.v v4, (a7)
    vle8.v v5, (t3)
  .endif
.endm

.macro block_math kind, height, tail
  .if \kind == MAC4
    vsext.vf2 v6, v1
  .endif
  .macro row_math dest, vec, tmp
    .if \kind == ACC4
      dotacc \dest, 1, \vec
    .elseif \kind == MAC4
      vsext.vf2 v24, v\vec
      vwmacc.vv v\dest, v6, v24
    .elseif \kind == MUL4
      vwmul.vv v\tmp, v1, v\vec
    .else
      dot \tmp, 1, \vec
    .endif
  .endm
  row_math 8, 2, 6
  .if \height == 4
    row_math 12, 3, 24
    row_math 16, 4, 26
    row_math 20, 5, 28
  .endif
  .purgem row_math
  .if \kind == MUL4
    .if \tail
      vsetvli zero, t5, e16, m2, tu, ma
    .else
      vsetivli zero, 16, e16, m2, ta, ma
    .endif
    vwadd.wv v8, v8, v6
    .if \height == 4
      vwadd.wv v12, v12, v24
      vwadd.wv v16, v16, v26
      vwadd.wv v20, v20, v28
    .endif
  .elseif \kind == DOT4
    vsetivli zero, 1, e32, m1, ta, ma
    vadd.vv v8, v8, v6
    .if \height == 4
      vadd.vv v12, v12, v24
      vadd.vv v16, v16, v26
      vadd.vv v20, v20, v28
    .endif
  .endif
.endm

.macro block_store kind, src, off
  .if \kind == ACC4 || \kind == DOT4
    vmv.x.s t3, v\src
  .else
    vredsum.vs v2, v\src, v28
    vmv.x.s t3, v2
  .endif
  sw t3, \off(a2)
.endm

.macro block kind, height, shift
  mv t4, a1
  mv t6, a0
  .if \height == 4
    add a6, t6, t2
    add a7, a6, t2
    add t3, a7, t2
  .endif
  .if \kind == ACC4 || \kind == DOT4
    vsetivli zero, 16, e8, m1, ta, ma
  .else
    vsetivli zero, 16, e32, m4, ta, ma
  .endif
  vmv.v.i v8, 0
  .if \height == 4
    vmv.v.i v12, 0
    vmv.v.i v16, 0
    vmv.v.i v20, 0
  .endif
  .if \kind == MAC4
    vsetivli zero, 16, e16, m2, ta, ma
  .endif
  srli t5, a4, \shift
  beqz t5, .Lpartial\@
.Lvector\@:
  .if \kind == DOT4 || \kind == MUL4
    vsetivli zero, (1 << \shift), e8, m1, ta, ma
  .endif
  block_load \height
  block_math \kind, \height, 0
  addi t4, t4, (1 << \shift)
  addi t6, t6, (1 << \shift)
  .if \height == 4
    addi a6, a6, (1 << \shift)
    addi a7, a7, (1 << \shift)
    addi t3, t3, (1 << \shift)
  .endif
  addi t5, t5, -1
  bnez t5, .Lvector\@
.Lpartial\@:
  andi t5, a4, (1 << \shift) - 1
  beqz t5, .Lout\@
  .if \kind == ACC4 || \kind == DOT4
    /* Zero inactive lanes before short loads. Never read the padding. */
    .if \kind == DOT4
      vsetivli zero, 8, e8, m1, ta, ma
    .endif
    vmv.v.i v1, 0
    vmv.v.i v2, 0
    .if \height == 4
      vmv.v.i v3, 0
      vmv.v.i v4, 0
      vmv.v.i v5, 0
    .endif
    vsetvli zero, t5, e8, m1, tu, ma
    block_load \height
    vsetivli zero, (1 << \shift), e8, m1, ta, ma
  .else
    /* Keep accumulated int32 values beyond the short operand. */
    .if \kind == MUL4
      vsetvli zero, t5, e8, m1, ta, ma
    .else
      vsetvli zero, t5, e16, m2, tu, ma
    .endif
    block_load \height
  .endif
  block_math \kind, \height, 1
.Lout\@:
  .if \kind == ACC4
    vsetivli zero, 1, e32, m1, ta, ma
  .elseif \kind != DOT4
    vsetivli zero, 16, e32, m4, ta, ma
    vmv.v.i v28, 0
  .endif
  block_store \kind, 8, 0
  .if \height == 4
    block_store \kind, 12, 4
    block_store \kind, 16, 8
    block_store \kind, 20, 12
    slli t5, t2, 2
    add a0, a0, t5
  .else
    add a0, a0, t2
  .endif
  addi a2, a2, 4 * \height
  addi a3, a3, -\height
.endm

.macro gemv_block name, kind, shift=4
.globl \name
.type \name, @function
\name:
  start_counters
  addi t2, a4, 15
  andi t2, t2, -16
.Lagain\@:
  sltiu t5, a3, 4
  bnez t5, .Lsingle\@
  block \kind, 4, \shift
  bnez a3, .Lagain\@
  j .Ldone\@
.Lsingle\@:
  block \kind, 1, \shift
  bnez a3, .Lsingle\@
.Ldone\@:
  stop_counters a5
  ret
.size \name, .-\name
.endm
gemv_block gemv_mac4, MAC4
gemv_block gemv_mul4, MUL4
gemv_block gemv_dot4, DOT4, 3
gemv_block gemv_acc4, ACC4
