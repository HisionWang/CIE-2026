#include <stdint.h>
#include <klib.h>
#include "../../tests/target/common.h"
#include "fixture.h"

/* Same integer model on all paths. The only difference is how two matrix
 * products use RVV, vdot or vdotacc, and how their fixed weights are stored. */
typedef struct {
  int32_t logits[10];
  int32_t prediction;
  uint32_t reserved;
  int8_t hidden[32];
} result_t;
_Static_assert(sizeof(result_t) == 80, "host ABI");
typedef void layer(const void *weights, const int8_t *x, int32_t *y);
extern layer row_1, row_2, column_1, column_2, short_1, short_2, acc_1, acc_2;
extern void activate(const int32_t *, const int32_t *, int8_t *);
extern int measure(unsigned, const int8_t *, result_t *, counters_t *);

#define SCALAR_LAYER(name, rows, cols) \
  static void name(const void *ptr, const int8_t *x, int32_t *y) { \
    const int8_t *w = ptr; \
    for (unsigned r = 0; r < rows; ++r) { \
      int32_t v = 0; \
      for (unsigned k = 0; k < cols; ++k) v += w[r*cols+k] * x[k]; \
      y[r] = v; \
    } \
  }
SCALAR_LAYER(scalar_1, 32, 64)
SCALAR_LAYER(scalar_2, 10, 32)
static const struct {
  layer *first, *second;
  const void *weights1, *weights2;
} paths[] = {
  {scalar_1, scalar_2, w1, w2}, {row_1, row_2, w1, w2},
  {column_1, column_2, col1, col2}, {short_1, short_2, short1, short2},
  {acc_1, acc_2, acc1, acc2},
};
enum { NPATHS = sizeof(paths) / sizeof(paths[0]) };

__attribute__((noinline))
int classify(unsigned id, const int8_t *x, result_t *out) {
  int32_t tmp[32] ALIGNED;
  paths[id].first(paths[id].weights1, x, tmp);
  activate(tmp, b1, out->hidden);
  paths[id].second(paths[id].weights2, out->hidden, out->logits);
  int best = 0;
  for (int j = 0; j < 10; ++j) {
    out->logits[j] += b2[j];
    if (out->logits[j] > out->logits[best]) best = j;
  }
  out->prediction = best;
  return best;
}

int main(void) {
  enable_vector();
  unsigned fail = 0;
  result_t y ALIGNED;
  counters_t timing;
  for (unsigned id = 0; id < NPATHS; ++id)
    measure(id, input_data[0], &y, &timing);
  for (unsigned sample = 0; sample < NTEST; ++sample) {
    for (unsigned n = 0; n < NPATHS; ++n) {
      unsigned id = (n + sample) % NPATHS;
      for (int j = 0; j < 10; ++j) y.logits[j] = ~gold[sample][j];
      for (int j = 0; j < 32; ++j) y.hidden[j] = -1;
      int best = measure(id, input_data[sample], &y, &timing);
      uint32_t hash = 2166136261u;
      fail += best != prediction[sample] || y.prediction != best;
      for (int j = 0; j < 32; ++j) {
        fail += y.hidden[j] != hidden[sample][j];
        hash = (hash ^ (uint32_t)y.hidden[j]) * 16777619u;
      }
      for (int j = 0; j < 10; ++j) {
        fail += y.logits[j] != gold[sample][j];
        hash = (hash ^ (uint32_t)y.logits[j]) * 16777619u;
      }
      printf("DIGIT,%u,%u,%lu,%lu,%d,%d,%u\n", sample, id, timing.cycles, timing.instret,
             labels[sample], best, hash);
    }
  }
  printf("DIGITS samples=%u paths=%u FAIL=%u\n", NTEST, NPATHS, fail);
  return fail != 0;
}
