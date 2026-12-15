#include "common.h"
.section .text
.option norvc

/* Each probe installs a private direct-mode handler. t2/t3/t4/t5 are
 * reserved for cause, EPC, trap count and tval, including on fall-through. */
.globl probe_trap
.type probe_trap, @function
probe_trap:
  csrrsi zero, 0x744, 8  /* mnstatus.NMIE in the pinned NEMU */
  li t0, 1 << 42
  csrc mstatus, t0       /* clear MDT before deliberately raising an exception */
  lla t0, .Lhandler
  csrrw a4, mtvec, t0
  li t2, -1
  li t3, 0
  li t4, 0
  li t5, 0
  vsetivli zero, 16, e8, m1, tu, mu
  vmv.v.i v1, 2
  vmv.v.i v2, -3
  vmv.v.i v4, -1
  vmv.v.i v6, 2
  vsetivli zero, 8, e8, m1, tu, mu
  .macro probe id, word
    li a3, \id
    bne a0, a3, .Lnext\@
    .if \id == 3
      li t0, 3 << 9
      csrc mstatus, t0
    .elseif \id == 4
      li t0, 8
      li t1, 32
      vsetvl zero, t0, t1
    .elseif \id == 5
      vsetivli zero, 8, e16, m1, tu, mu
    .elseif \id == 6
      vsetivli zero, 8, e8, m2, tu, mu
    .elseif \id == 7
      vsetivli zero, 7, e8, m1, tu, mu
    .elseif \id == 8
      csrwi vstart, 1
    .elseif \id == 9
      vsetivli zero, 0, e8, m1, tu, mu
    .elseif \id == 10
      vsetivli zero, 16, e8, m1, tu, mu
    .elseif \id == 11
      vsetivli zero, 8, e8, mf2, tu, mu
    .elseif \id == 13
      vsetivli zero, 7, e16, m1, tu, mu
    .elseif \id == 14
      vsetivli zero, 8, e16, m2, tu, mu
    .elseif \id == 16
      vsetivli zero, 8, e16, m1, ta, ma
    .elseif \id == 17
      vsetivli zero, 16, e8, m1, ta, ma
    .elseif \id == 18
      csrwi vstart, 8
    .elseif \id == 19
      li t0, 15
      vsetvli zero, t0, e8, m1, ta, ma
    .endif
    lla a2, .Lsite\@
.Lsite\@:
    .word \word
    j .Lresume
.Lnext\@:
  .endm
  probe  0, 0xc020820b  /* vm=0 */
  probe  1, 0xc220920b  /* unknown funct3 */
  probe  2, 0xc620820b  /* unknown funct6 */
  probe  3, 0xc220820b  /* VS off */
  probe  4, 0xc220820b  /* vill */
  probe  5, 0xc220820b  /* e16 */
  probe  6, 0xc223020b  /* m2, all registers aligned */
  probe  7, 0xc220820b  /* vl=7 */
  probe  8, 0xc220820b  /* vstart=1 */
  probe  9, 0xc220820b  /* vl=0 */
  probe 10, 0xc220820b  /* vl=16 */
  probe 11, 0xc220820b  /* mf2 */
  probe 12, 0xca20820b  /* vdot16 under e8 */
  probe 13, 0xca20820b  /* vdot16 under vl=7 */
  probe 14, 0xca23020b  /* vdot16 under m2 */
  probe 15, 0xd220820b  /* accumulate under vl=8 */
  probe 16, 0xd220820b  /* accumulate under e16 */
  probe 17, 0xd020820b  /* masked accumulate */
  probe 18, 0xc220820b  /* vstart >= vl */
  probe 19, 0xd3ff020b  /* register AVL=15, v31/v30 source indices */
.Lresume:
  csrw mtvec, a4
  li t0, 3 << 9
  csrs mstatus, t0
  csrwi vstart, 0
  sd t2, 0(a1)
  sd t3, 8(a1)
  sd a2, 16(a1)
  sd t4, 24(a1)
  sd t5, 32(a1)
  lwu t6, (a2)
  sd t6, 40(a1)
  addi a1, a1, 48
  vsetivli zero, 2, e64, m1, tu, mu
  vse64.v v4, (a1)
  ret
.balign 4
.Lhandler:
  csrr t2, mcause
  csrr t3, mepc
  addi t4, t4, 1
  csrr t5, mtval
  addi t6, t3, 4
  csrw mepc, t6
  mret
.size probe_trap, .-probe_trap

.globl dot_wide
.type dot_wide, @function
dot_wide:
  vsetivli zero, 8, e16, m1, tu, mu
  vle16.v v2, (a0)
  vle16.v v1, (a1)
  vmv.v.i v4, -1
  csrw vcsr, a4
  .macro wide_case id, vd, vs2, vs1
    li t0, \id
    bne a3, t0, .Lnext\@
    dot16 \vd, \vs2, \vs1
    vsetivli zero, 2, e64, m1, tu, mu
    vse64.v v\vd, (a2)
    csrr a0, vcsr
    ret
.Lnext\@:
  .endm
  wide_case 0, 4, 2, 1
  wide_case 1, 1, 2, 1
  wide_case 2, 2, 2, 1
  wide_case 3, 0, 2, 1
  wide_case 4, 31, 2, 1
  wide_case 5, 1, 1, 1
  unimp
.size dot_wide, .-dot_wide

/* Keep ordinary MAC and ALU results live on both sides of back-to-back dots. */
.globl mixed
.type mixed, @function
mixed:
  vsetivli zero, 16, e8, m1, ta, ma
  vle8.v v2, (a0)
  vle8.v v1, (a1)
  vsetivli zero, 8, e8, m1, tu, mu
  csrw vcsr, a3
  vmul.vv v6, v2, v1
  dot 4, 2, 1
  dot 5, 1, 1
  vmulh.vv v7, v2, v1
  vadd.vv v8, v1, v2
  dot 9, 2, 2
  vmacc.vv v6, v2, v1
  vsetivli zero, 4, e32, m1, tu, mu
  vadd.vv v4, v4, v5
  vadd.vv v4, v4, v9
  vse32.v v4, (a2)
  vsetivli zero, 8, e8, m1, tu, mu
  addi a2, a2, 16
  vse8.v v6, (a2)
  addi a2, a2, 8
  vse8.v v7, (a2)
  addi a2, a2, 8
  vse8.v v8, (a2)
  csrr a0, vcsr
  ret
.size mixed, .-mixed

.globl accumulate
.type accumulate, @function
accumulate:
  vsetivli zero, 16, e8, m1, tu, mu
  vle8.v v2, (a0)
  vle8.v v1, (a1)
  vle8.v v4, (a2)
  vmv.v.v v0, v4
  vmv.v.v v31, v4
  csrw vcsr, a4
  .macro acc_case id, vd, vs2, vs1, tail, mask
    li t0, \id
    bne a3, t0, .Lnext\@
    vsetivli zero, 16, e8, m1, \tail, \mask
    dotacc \vd, \vs2, \vs1
    .if \id == 6
      .rept 3
        dotacc \vd, \vs2, \vs1
      .endr
    .endif
    vse8.v v\vd, (a2)
    csrr a0, vcsr
    ret
.Lnext\@:
  .endm
  acc_case 0, 4, 2, 1, ta, ma
  acc_case 1, 1, 2, 1, tu, mu
  acc_case 2, 2, 2, 1, ta, mu
  acc_case 3, 0, 2, 1, tu, ma
  acc_case 4, 31, 2, 1, ta, ma
  acc_case 5, 1, 1, 1, ta, ma
  acc_case 6, 4, 2, 1, ta, ma
  unimp
.size accumulate, .-accumulate
