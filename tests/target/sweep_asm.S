#include "common.h"
.section .text
.option norvc

/* Keep the loop body at exactly 16 operations and two loop instructions.
 * Only register reuse distance changes between bodies. Each chain feeds
 * back the entire result and every final value is consumed by the caller.
 * a0=count, a1=seeds, a2=constant operand, a3=counters, a4=output. */
.macro kernel count, custom
  .if \custom
    .globl sweep_dot_\count
    sweep_dot_\count:
    .type sweep_dot_\count, @function
  .else
    .globl sweep_add_\count
    sweep_add_\count:
    .type sweep_add_\count, @function
  .endif
  vsetivli zero, 4, e32, m1, tu, mu
  .irp reg,1,2,3,4,5,6,7,8,9,10,11,12,13,14,15,16
    .if \reg <= \count
      vle32.v v\reg, (a1)
      addi a1, a1, 16
    .endif
  .endr
  vle32.v v20, (a2)
  .if \custom
    vsetivli zero, 8, e8, m1, tu, mu
  .endif
  srli a0, a0, 4
  start_counters
.Lbody\@:
  .rept 16 / \count
    .irp reg,1,2,3,4,5,6,7,8,9,10,11,12,13,14,15,16
      .if \reg <= \count
        .if \custom
          dot \reg, 20, \reg
        .else
          vadd.vv v\reg, v\reg, v20
        .endif
      .endif
    .endr
  .endr
  addi a0, a0, -1
  bnez a0, .Lbody\@
  stop_counters a3
  vsetivli zero, 4, e32, m1, tu, mu
  .irp reg,1,2,3,4,5,6,7,8,9,10,11,12,13,14,15,16
    .if \reg <= \count
      vse32.v v\reg, (a4)
      addi a4, a4, 16
    .endif
  .endr
  ret
  .if \custom
    .size sweep_dot_\count, .-sweep_dot_\count
  .else
    .size sweep_add_\count, .-sweep_add_\count
  .endif
.endm

.irp c,1,2,4,8,16
  kernel \c, 0
  kernel \c, 1
.endr
