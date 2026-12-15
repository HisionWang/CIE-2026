#include "common.h"
.section .text
.option norvc

/* Eight independent feedback chains. Every result feeds the next iteration
 * of its own chain. Both paths batch the two vtype switches over eight dots.
 * a0 = dot count, a1 = seeds, a2 = coefficients, a3 = counters, a4 = outputs.
 */
.macro streams name, rvv
.globl \name
.type \name, @function
\name:
  vsetivli zero, 4, e32, m1, tu, mu
  vmv.v.i v10, 0
  .irp i,1,2,3,4,5,6,7,8
    vle32.v v\i, (a1)
    addi a1, a1, 16
  .endr
  vsetivli zero, 8, e8, m1, tu, mu
  vle8.v v9, (a2)
  srli a0, a0, 3
  start_counters
1:
  .if \rvv
    vwmul.vv v12, v9, v1
    vwmul.vv v14, v9, v2
    vwmul.vv v16, v9, v3
    vwmul.vv v18, v9, v4
    vwmul.vv v20, v9, v5
    vwmul.vv v22, v9, v6
    vwmul.vv v24, v9, v7
    vwmul.vv v26, v9, v8
    vsetivli zero, 8, e16, m1, tu, mu
    vwredsum.vs v1, v12, v10
    vwredsum.vs v2, v14, v10
    vwredsum.vs v3, v16, v10
    vwredsum.vs v4, v18, v10
    vwredsum.vs v5, v20, v10
    vwredsum.vs v6, v22, v10
    vwredsum.vs v7, v24, v10
    vwredsum.vs v8, v26, v10
    vsetivli zero, 8, e8, m1, tu, mu
  .else
    .irp i,1,2,3,4,5,6,7,8
      dot \i, 9, \i
    .endr
  .endif
  addi a0, a0, -1
  bnez a0, 1b
  stop_counters a3
  vsetivli zero, 4, e32, m1, tu, mu
  .irp i,1,2,3,4,5,6,7,8
    vse32.v v\i, (a4)
    addi a4, a4, 16
  .endr
  ret
.size \name, .-\name
.endm

streams streams_rvv, 1
streams streams_dot, 0
