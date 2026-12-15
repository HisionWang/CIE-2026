#include "common.h"

enum { N = 64 };
typedef uint64_t vector_t[2];
typedef void kernel(const int16_t *, const int16_t *, const uint8_t *, vector_t *, unsigned);
extern kernel redirect_byte, redirect_wide, redirect_acc;
static kernel *const kernels[] = {redirect_byte, redirect_wide, redirect_acc};
static vector_t out[N * 4] ALIGNED;
static uint8_t decisions[N] ALIGNED;

static int64_t dot(const int16_t *a, const int16_t *b, unsigned op) {
  int64_t sum = 0;
  if (op == 1) {
    for (int j = 0; j < 8; ++j) sum += (int64_t)a[j] * b[j];
  } else {
    for (int j = 0; j < (op ? 16 : 8); ++j)
      sum += ((const int8_t *)a)[j] * ((const int8_t *)b)[j];
  }
  return sum;
}

int main(void) {
  enable_vector();
  unsigned fail = 0, checks = 0;
  uint32_t rng = 0x52313438;
  int16_t x[8] ALIGNED, y[8] ALIGNED;
  for (int i = 0; i < 8; ++i) {
    x[i] = next_word(&rng);
    y[i] = next_word(&rng);
  }
  for (unsigned op = 0; op < 3; ++op) {
    unsigned taken = 0;
    for (unsigned i = 0; i < N; ++i) {
      decisions[i] = next_word(&rng);
      taken += !(decisions[i] & 1);
    }
    for (int i = 0; i < 4 * N; ++i) out[i][1] = UINT64_MAX;
    kernels[op](x, y, decisions, out, N);
    int64_t xx = dot(x, x, op), xy = dot(x, y, op), yy = dot(y, y, op);
    int64_t expected[2][4] = {{xx, xy, yy, xx}, {xy, yy, xx, xy}};
    uint64_t accum[4] = {0};
    uint32_t hash = 2166136261u;
    for (unsigned i = 0; i < N; ++i) {
      for (unsigned j = 0; j < 4; ++j) {
        uint64_t v = expected[decisions[i] & 1][j];
        if (op == 2) v += accum[j];
        accum[j] = op == 1 ? v : (uint32_t)v;
        unsigned k = 4*i + j;
        if (out[k][0] != accum[j] || out[k][1]) {
          if (!fail) printf("REDIRECT_ERROR op=%u i=%u j=%u\n", op, i, j);
          ++fail;
        }
        hash = (hash ^ (uint32_t)out[k][0]) * 16777619u;
        hash = (hash ^ (uint32_t)(out[k][0] >> 32)) * 16777619u;
        ++checks;
      }
    }
    printf("BRANCH,%u,%u,%u\n", op, taken, hash);
  }
  printf("REDIRECT_CHECK vectors=%u FAIL=%u\n", checks, fail);
  return fail != 0;
}
