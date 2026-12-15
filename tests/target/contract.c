#include "common.h"

typedef struct {
  uint64_t cause, epc, site, count, tval, word, dest[2];
} trap_t;
typedef struct {
  int32_t sum[4];
  uint8_t madd[8], hi[8], add[8];
} mixed_t;
extern void probe_trap(unsigned, trap_t *);
extern unsigned dot_wide(const int16_t *, const int16_t *, uint64_t *,
                         unsigned, unsigned);
extern unsigned accumulate(const int8_t *, const int8_t *, uint64_t *,
                           unsigned, unsigned);
extern unsigned mixed(const int8_t *, const int8_t *, mixed_t *, unsigned);

static int64_t gold16(const int16_t *a, const int16_t *b) {
  int64_t sum = 0;
  for (int i = 0; i < 8; ++i) sum += (int64_t)a[i] * b[i];
  return sum;
}

int main(void) {
  enable_vector();
  unsigned fail = 0, wide = 0, mixed_pass = 0, acc_pass = 0;
  for (unsigned i = 0; i < 20; ++i) {
    trap_t tr ALIGNED = {0};
    probe_trap(i, &tr);
    unsigned pc_ok = tr.site != 0 && tr.site == tr.epc;
    unsigned dest_ok = tr.dest[0] == UINT64_MAX && tr.dest[1] == UINT64_MAX;
    printf("TRAP,%u,%lu,%u,%lu,%u,%lu\n",
           i, tr.cause, pc_ok, tr.count, dest_ok, tr.tval);
    if (tr.cause != 2 || !pc_ok || !dest_ok || tr.count != 1 || tr.tval != tr.word) {
      printf("TRAP_ERROR pc=%lx site=%lx tval=%lx\n", tr.epc, tr.site, tr.tval);
      ++fail;
    }
  }

  uint32_t rng = 0x1680d07;
  for (unsigned k = 0; k < 132; k++) {
    int16_t a[8] ALIGNED, b[8] ALIGNED;
    int8_t x[16] ALIGNED, y[16] ALIGNED;
    for (unsigned i = 0; i < 8; ++i) {
      a[i] = next_word(&rng);
      b[i] = next_word(&rng);
      if (k == 0) a[i] = b[i] = INT16_MIN;
      if (k == 1) { a[i] = INT16_MIN; b[i] = INT16_MAX; }
      if (k == 2) a[i] = (i == 7) ? INT16_MIN : 0;
      if (k == 3) a[i] = 0;
    }
    for (unsigned i = 0; i < 16; ++i) {
      x[i] = next_word(&rng);
      y[i] = next_word(&rng);
    }
    for (unsigned v = 0; v < 6; v++) {
      uint64_t result[2] ALIGNED = {~0UL, ~0UL};
      unsigned csr = (k + v) & 7;
      unsigned after = dot_wide(a, b, result, v, csr);
      int64_t expected = gold16(v == 5 ? b : a, b);
      if (after == csr && result[0] == (uint64_t)expected && !result[1]) ++wide;
      else {
        if (!fail) printf("WIDE_ERROR k=%u variant=%u got=%lx want=%lx\n",
                          k, v, result[0], (uint64_t)expected);
        ++fail;
      }
    }
    if (k < 2) {
      for (int i = 0; i < 16; ++i) {
        x[i] = INT8_MIN;
        y[i] = k ? INT8_MAX : INT8_MIN;
      }
    }
    for (unsigned v = 0; v < 7; ++v) {
      uint32_t initial = k == 0 ? 0x7fffffffu : k == 1 ? 0x80000000u : next_word(&rng);
      uint64_t result[2] ALIGNED = {0xa5a5a5a500000000UL | initial, ~0UL};
      uint32_t expected = initial;
      if (v == 1 || v == 2 || v == 5) {
        const int8_t *src = v == 2 ? x : y;
        expected = 0;
        for (int i = 0; i < 4; ++i)
          expected |= (uint32_t)(uint8_t)src[i] << (8 * i);
      }
      for (int i = 0; i < 16; ++i)
        expected += (v == 6 ? 4 : 1) * (v == 5 ? y[i] : x[i]) * y[i];
      unsigned csr = (k + v) & 7;
      unsigned after = accumulate(x, y, result, v, csr);
      if (after == csr && result[0] == expected && !result[1]) ++acc_pass;
      else {
        if (!fail) printf("ACC_ERROR k=%u variant=%u got=%lx want=%x\n",
                          k, v, result[0], expected);
        ++fail;
      }
    }
    mixed_t mix ALIGNED = {0};
    int ok = mixed(x, y, &mix, k & 7) == (k & 7);
    int sum = 0;
    for (int i = 0; i < 8; ++i) {
      int p = x[i] * y[i];
      sum += p + x[i] * x[i] + y[i] * y[i];
      ok &= mix.madd[i] == (uint8_t)(2 * p) &&
            mix.hi[i] == (uint8_t)((uint16_t)p >> 8) &&
            mix.add[i] == (uint8_t)(x[i] + y[i]);
    }
    if (ok && mix.sum[0] == sum && !mix.sum[1] && !mix.sum[2] && !mix.sum[3])
      ++mixed_pass;
    else ++fail;
  }
  printf("CONTRACT traps=20 wide=%u acc=%u mixed=%u FAIL=%u\n",
         wide, acc_pass, mixed_pass, fail);
  return fail != 0;
}
