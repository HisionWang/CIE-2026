#include "common.h"

typedef uint32_t vectors_t[8][4];
extern void streams_rvv(unsigned, vectors_t, const int8_t *, counters_t *, vectors_t);
extern void streams_dot(unsigned, vectors_t, const int8_t *, counters_t *, vectors_t);

static const int8_t coeff[8] ALIGNED = {63, -11, 5, -3, -128, 127, -1, 2};

static uint32_t recurrence(uint32_t value, unsigned steps) {
  for (unsigned i = 0; i < steps; ++i) {
    int32_t result = 0;
    // The input and each result have 96 zero high bits.
    for (int j = 0; j < 4; ++j)
      result += (int8_t)(value >> (8 * j)) * (int32_t)coeff[j];
    value = (uint32_t)result;
  }
  return value;
}

int main(void) {
  enable_vector();
  unsigned fail = 0;
  uint32_t rng = 0x54505554;
  vectors_t seeds ALIGNED = {{0}}, rvv ALIGNED, dot ALIGNED;
  counters_t r, d;
  for (unsigned sample = 0; sample < SAMPLES; ++sample) {
    for (int j = 0; j < 8; ++j) seeds[j][0] = next_word(&rng);
    streams_rvv(16, seeds, coeff, &r, rvv);
    streams_dot(16, seeds, coeff, &d, dot);
    for (unsigned n = 16; n <= 256; n *= 4) {
      if (sample & 1) {
        streams_dot(n, seeds, coeff, &d, dot);
        streams_rvv(n, seeds, coeff, &r, rvv);
      } else {
        streams_rvv(n, seeds, coeff, &r, rvv);
        streams_dot(n, seeds, coeff, &d, dot);
      }
      uint32_t hash = 2166136261u;
      for (int j = 0; j < 8; ++j) {
        uint32_t expect = recurrence(seeds[j][0], n / 8);
        hash = (hash ^ dot[j][0]) * 16777619u;
        for (int k = 0; k < 4; ++k)
          if (rvv[j][k] != (k ? 0 : expect) || dot[j][k] != rvv[j][k]) ++fail;
      }
      printf("STREAM,%u,%u,%lu,%lu,%lu,%lu,%u\n",
             sample, n, r.cycles, d.cycles, r.instret, d.instret, hash);
    }
  }
  printf("STREAM_CHECK windows=21 chains=8 FAIL=%u\n", fail);
  return fail != 0;
}
