#include "common.h"
.section .text
.option norvc

/* a0=x, a1=y, a2=decision bytes, a3=output, a4=iteration count.
 * Delaying a data-dependent branch allows independent dots from its
 * predicted arm to issue. Each path writes four full vector registers. */
.macro branch_stream name, operation, count, width
.globl \name
.type \name, @function
\name:
  vsetivli zero, 16, e8, m1, tu, mu
  vle8.v v1, (a0)
  vle8.v v2, (a1)
  vmv.v.i v4, 0
  vmv.v.i v5, 0
  vmv.v.i v6, 0
  vmv.v.i v7, 0
  vsetivli zero, \count, \width, m1, tu, mu
  li t0, 109
1:
  lbu t1, (a2)
  addi a2, a2, 1
  .rept 5
    mul t1, t1, t0
  .endr
  andi t1, t1, 1
  beqz t1, 2f
  \operation 4, 1, 2
  \operation 5, 2, 2
  \operation 6, 1, 1
  \operation 7, 2, 1
  j 3f
2:
  \operation 4, 1, 1
  \operation 5, 1, 2
  \operation 6, 2, 2
  \operation 7, 1, 1
3:
  vs1r.v v4, (a3)
  addi a3, a3, 16
  vs1r.v v5, (a3)
  addi a3, a3, 16
  vs1r.v v6, (a3)
  addi a3, a3, 16
  vs1r.v v7, (a3)
  addi a3, a3, 16
  addi a4, a4, -1
  bnez a4, 1b
  ret
.size \name, .-\name
.endm
branch_stream redirect_byte, dot, 8, e8
branch_stream redirect_wide, dot16, 8, e16
branch_stream redirect_acc, dotacc, 16, e8
