#include "../target/common.h"
#include "fixture.h"

typedef uint32_t vec[4];
typedef void kernel(unsigned, const vec *, const uint32_t *, counters_t *, vec *);
extern kernel sweep_dot_1, sweep_dot_2, sweep_dot_4, sweep_dot_8, sweep_dot_16;
static kernel *const dot[] = {sweep_dot_1, sweep_dot_2, sweep_dot_4, sweep_dot_8, sweep_dot_16};
static vec out[16] ALIGNED;

int main(void) {
  enable_vector();
  unsigned fail = 0, checks = 0;
  counters_t m;
  for (unsigned s = 0; s < SAMPLES; ++s) {
    for (unsigned step = 0; step < 5; ++step) {
      unsigned k = (s + step) % 5, chains = 1u << k;
      dot[k](256, seeds[s], coeff, &m, out);
      for (unsigned b = 0; b < 2; ++b) {
        unsigned i = b ^ ((s + k) & 1), n = i ? 4096 : 1024;
        dot[k](n, seeds[s], coeff, &m, out);
        uint32_t hash = 2166136261u;
        for (unsigned j = 0; j < chains; ++j) {
          for (unsigned w = 0; w < 4; ++w) {
            if (out[j][w] != (w ? 0 : expected[s][k][i][j])) ++fail;
            hash = (hash ^ out[j][w]) * 16777619u;
            out[j][w] = 0x55555555;
          }
          ++checks;
        }
        printf("LONG,%u,%u,%u,%lu,%lu,%u\n", s, chains, n, m.cycles, m.instret, hash);
      }
    }
  }
  printf("LONG_CHECK vectors=%u FAIL=%u\n", checks, fail);
  return fail != 0;
}
