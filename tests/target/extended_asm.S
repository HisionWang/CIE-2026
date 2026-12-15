#include "common.h"
.section .text
.option norvc

/* One real feedback dependence per operation. The unused bits of the
 * initial state are zero. RVV reductions keep those bits under tu. */
.macro recurrence name, wide, rvv
.globl \name
.type \name, @function
\name:
  vsetivli zero, 4, e32, m1, tu, mu
  vmv.v.i v3, 0
  vle32.v v2, (a1)
  vle32.v v1, (a2)
  .if \wide
    vsetivli zero, 8, e16, m1, tu, mu
  .else
    vsetivli zero, 16, e8, m1, tu, mu
  .endif
  start_counters
1:
  .rept 8
    .if \rvv
      .if \wide
        vsetivli zero, 8, e16, m1, tu, mu
        vwmul.vv v8, v2, v1
        vsetivli zero, 8, e32, m2, tu, mu
        vwredsum.vs v2, v8, v3
      .else
        vsetivli zero, 16, e8, m1, tu, mu
        vwmul.vv v8, v2, v1
        vsetivli zero, 16, e16, m2, tu, mu
        vwredsum.vs v2, v8, v2
      .endif
    .elseif \wide
      dot16 2, 2, 1
    .else
      dotacc 2, 2, 1
    .endif
  .endr
  addi a0, a0, -8
  bnez a0, 1b
  stop_counters a3
  vsetivli zero, 4, e32, m1, tu, mu
  vse32.v v2, (a4)
  ret
.size \name, .-\name
.endm
recurrence extended_wide_rvv, 1, 1
recurrence extended_wide_dot, 1, 0
recurrence extended_acc_rvv, 0, 1
recurrence extended_acc_dot, 0, 0
