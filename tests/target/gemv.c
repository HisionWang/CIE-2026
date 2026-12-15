#include "common.h"

typedef void kernel(const int8_t *, const int8_t *, int32_t *, unsigned, unsigned, counters_t *);
extern kernel gemv_reduce, gemv_dot, gemv_mac, gemv_mac4, gemv_mul4, gemv_dot4, gemv_acc4;
enum { KERNELS = 7 };

static int8_t weights[16 * 512] ALIGNED, x[512] ALIGNED;
static int32_t y[KERNELS][16] ALIGNED, gold[16];
static kernel *const kernels[KERNELS] = {
  gemv_reduce, gemv_dot, gemv_mac, gemv_mac4, gemv_mul4, gemv_dot4, gemv_acc4
};

int main(void) {
  enable_vector();
  unsigned fail = 0, checks = 0;
  const unsigned sizes[][2] = {{4, 64}, {7, 131}, {16, 512}};
  for (unsigned shape = 0; shape < 3; ++shape) {
    const unsigned rows = sizes[shape][0], cols = sizes[shape][1];
    const unsigned stride = (cols + 15) & ~15u;
    counters_t m[KERNELS];
    uint32_t rng = 0x47454d56 ^ cols;
    for (unsigned sample = 0; sample < SAMPLES; ++sample) {
      for (unsigned j = 0; j < stride; ++j)
        x[j] = j >= cols ? 127 : (int8_t)next_word(&rng);
      for (unsigned i = 0; i < rows; ++i) {
        int32_t sum = 0;
        for (unsigned j = 0; j < stride; ++j) {
          int8_t w = j >= cols ? -128 : (int8_t)next_word(&rng);
          weights[i * stride + j] = w;
          if (j < cols) sum += (int32_t)w * x[j];
        }
        gold[i] = sum;
      }
      if (sample == 0)
        for (unsigned k = 0; k < KERNELS; ++k)
          kernels[k](weights, x, y[k], rows, cols, &m[k]);
      for (unsigned n = 0; n < KERNELS; ++n) {
        unsigned k = (sample + n) % KERNELS;
        for (unsigned i = 0; i < rows; ++i) y[k][i] = ~gold[i];
        kernels[k](weights, x, y[k], rows, cols, &m[k]);
        for (unsigned i = 0; i < rows; ++i) {
          ++checks;
          if (y[k][i] != gold[i]) {
            if (!fail) printf("ROW_ERROR k=%u row=%u got=%d expected=%d\n",
                              k, i, y[k][i], gold[i]);
            ++fail;
          }
        }
      }
      uint32_t hash = 2166136261u;
      for (unsigned i = 0; i < rows; ++i)
        hash = (hash ^ (uint32_t)y[1][i]) * 16777619u;
      printf("GEMV,%u,%u,%u,%lu,%lu,%lu,%lu,%lu,%lu,%lu,%lu,%lu,%lu,%lu,%lu,%lu,%lu,%u\n",
             sample, rows, cols, m[0].cycles, m[1].cycles, m[2].cycles, m[3].cycles, m[4].cycles, m[5].cycles, m[6].cycles,
             m[0].instret, m[1].instret, m[2].instret, m[3].instret, m[4].instret, m[5].instret, m[6].instret, hash);
    }
  }
  printf("GEMV_CHECK windows=21 row_checks=%u FAIL=%u\n", checks, fail);
  return fail != 0;
}
