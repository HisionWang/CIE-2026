#include "common.h"

typedef uint64_t vec[2];
typedef void kernel(unsigned, const uint64_t *, const uint64_t *, counters_t *, uint64_t *);
extern kernel extended_wide_rvv, extended_wide_dot, extended_acc_rvv, extended_acc_dot;
static const vec coeff ALIGNED = {0x8305c97f112ff53fUL, 0x178307ff8000c000UL};

static uint64_t step(uint64_t x, unsigned wide) {
  int64_t sum = wide ? 0 : (uint32_t)x;
  if (wide) {
    for (int j = 0; j < 4; ++j)
      sum += (int32_t)(int16_t)(x >> (16*j)) * (int16_t)(coeff[0] >> (16*j));
    return sum;
  }
  for (int j = 0; j < 4; ++j)
    sum += (int8_t)(x >> (8*j)) * (int8_t)(coeff[0] >> (8*j));
  return (uint32_t)sum;
}

int main(void) {
  enable_vector();
  uint32_t rng = 0x4a16accc;
  unsigned windows = 0, fail = 0;
  for (unsigned s = 0; s < SAMPLES; ++s) {
    uint64_t x = next_word(&rng);
    x |= (uint64_t)next_word(&rng) << 32;
    for (unsigned i = 0; i < 2; ++i) {
      unsigned wide = i ^ (s & 1);
      vec seed ALIGNED = {wide ? x : (uint32_t)x, 0};
      kernel *rvv = wide ? extended_wide_rvv : extended_acc_rvv;
      kernel *dot = wide ? extended_wide_dot : extended_acc_dot;
      vec a ALIGNED, b ALIGNED;
      counters_t r, d;
      rvv(8, seed, coeff, &r, a);
      dot(8, seed, coeff, &d, b);
      uint64_t value = seed[0];
      unsigned iter = 0;
      for (unsigned n = 16; n <= 256; n *= 4) {
        while (iter < n) { value = step(value, wide); ++iter; }
        a[0] = b[0] = ~value;
        a[1] = b[1] = UINT64_MAX;
        if ((s + wide) & 1) {
          dot(n, seed, coeff, &d, b);
          rvv(n, seed, coeff, &r, a);
        } else {
          rvv(n, seed, coeff, &r, a);
          dot(n, seed, coeff, &d, b);
        }
        if (a[0] != value || a[1] || b[0] != value || b[1]) {
          if (!fail) printf("EXT_ERROR s=%u mode=%u n=%u a=%lx b=%lx expected=%lx\n",
                            s, wide, n, a[0], b[0], value);
          ++fail;
        }
        printf("EXT,%u,%u,%u,%lu,%lu,%lu,%lu,%u,%u\n", s, wide, n, r.cycles, d.cycles,
               r.instret, d.instret, (uint32_t)b[0], (uint32_t)(b[0] >> 32));
        ++windows;
      }
    }
  }
  printf("EXT_CHECK windows=%u FAIL=%u\n", windows, fail);
  return fail != 0;
}
