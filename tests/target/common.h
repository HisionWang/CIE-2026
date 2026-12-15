#pragma once

#ifdef __ASSEMBLER__
/* Register numbers, not ABI names. Keep vm=1 and funct3=000. */
.macro dot vd, vs2, vs1
  .word 0xc200000b | (\vs2 << 20) | (\vs1 << 15) | (\vd << 7)
.endm
.macro dot16 vd, vs2, vs1
  .word 0xca00000b | (\vs2 << 20) | (\vs1 << 15) | (\vd << 7)
.endm
.macro dotacc vd, vs2, vs1
  .word 0xd200000b | (\vs2 << 20) | (\vs1 << 15) | (\vd << 7)
.endm
.macro start_counters
  fence rw, rw
  rdcycle t0
  rdinstret t1
  fence rw, rw
.endm
.macro stop_counters ptr
  fence rw, rw
  rdcycle t2
  rdinstret t3
  fence rw, rw
  sub t2, t2, t0
  sub t3, t3, t1
  sd t2, 0(\ptr)
  sd t3, 8(\ptr)
.endm
#else
#include <klib.h>
#include <stdint.h>
#define ALIGNED __attribute__((aligned(16)))
#define SAMPLES 7

typedef struct {
  uint64_t cycles, instret;
} counters_t;

static inline void enable_vector(void) {
  __asm__ volatile("csrs mstatus, %0" :: "r"(3UL << 9) : "memory");
}

static inline uint32_t next_word(uint32_t *state) {
  uint32_t x = *state;
  x ^= x << 13;
  x ^= x >> 17;
  x ^= x << 5;
  return *state = x;
}
#endif
