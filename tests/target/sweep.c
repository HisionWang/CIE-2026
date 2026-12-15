#include "common.h"

typedef uint32_t vec[4];
typedef void kernel(unsigned, vec *, const uint32_t *, counters_t *, vec *);
extern kernel sweep_add_1, sweep_add_2, sweep_add_4, sweep_add_8, sweep_add_16;
extern kernel sweep_dot_1, sweep_dot_2, sweep_dot_4, sweep_dot_8, sweep_dot_16;
static kernel *const add[] = {sweep_add_1, sweep_add_2, sweep_add_4, sweep_add_8, sweep_add_16};
static kernel *const dot[] = {sweep_dot_1, sweep_dot_2, sweep_dot_4, sweep_dot_8, sweep_dot_16};

static const vec coeff ALIGNED = {0xfd05f53f, 0x02ff7f80, 0x57934513, 0x2d18714d};
static vec seeds[16] ALIGNED, sum[16] ALIGNED, prod[16] ALIGNED;
static uint32_t iterate(uint32_t x, unsigned count) {
  while (count--) {
    int32_t y = 0;
    for (int i = 0; i < 4; ++i)
      y += (int8_t)(x >> (8 * i)) * (int8_t)(coeff[0] >> (8 * i));
    x = y;
  }
  return x;
}

int main(void) {
  enable_vector();
  unsigned fail = 0, windows = 0, checks = 0;
  uint32_t rng = 0x53574550;
  counters_t a, d;
  for (unsigned s = 0; s < SAMPLES; ++s) {
    for (int j = 0; j < 16; ++j) seeds[j][0] = next_word(&rng);
    for (unsigned b = 0; b < 5; ++b) {
      unsigned id = (s + b) % 5, chains = 1u << id;
      add[id](16, seeds, coeff, &a, sum);
      dot[id](16, seeds, coeff, &d, prod);
      for (unsigned n = 64; n <= 256; n *= 4) {
        if ((s + b) & 1) {
          dot[id](n, seeds, coeff, &d, prod);
          add[id](n, seeds, coeff, &a, sum);
        } else {
          add[id](n, seeds, coeff, &a, sum);
          dot[id](n, seeds, coeff, &d, prod);
        }
        uint32_t hash = 2166136261u;
        for (unsigned j = 0; j < chains; ++j) {
          uint32_t y = iterate(seeds[j][0], n / chains);
          for (unsigned k = 0; k < 4; ++k) {
            uint32_t x = seeds[j][k] + (n / chains) * coeff[k];
            hash = (hash ^ sum[j][k]) * 16777619u;
            hash = (hash ^ prod[j][k]) * 16777619u;
            if (sum[j][k] != x || prod[j][k] != (k ? 0 : y)) ++fail;
          }
          checks += 2;
        }
        ++windows;
        printf("SWEEP,%u,%u,%u,%lu,%lu,%lu,%lu,%u\n",
               s, chains, n, a.cycles, d.cycles, a.instret, d.instret, hash);
      }
    }
  }
  printf("SWEEP_CHECK windows=%u vectors=%u FAIL=%u\n", windows, checks, fail);
  return fail != 0;
}
