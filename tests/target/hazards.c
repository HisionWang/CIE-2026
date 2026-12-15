#include "common.h"

typedef struct {
  int8_t prod[16], sum[16];
  uint32_t acc[4], dot[4];
} result_t;

extern void dependent(const int8_t *, const int8_t *, result_t *);
extern unsigned vf_chain(const int32_t *, const int32_t *, int32_t *);
extern void recover(const int8_t *, const int8_t *, int8_t *, uint32_t);
extern unsigned adjacent(uint64_t [][3], uint64_t *);

static uint32_t model(const int8_t *x, const int8_t *y, int n) {
  uint32_t z = 0;
  for (int i = 0; i < n; ++i) z += x[i] * y[i];
  return z;
}

static unsigned check(const int8_t *x, const int8_t *y, result_t *out) {
  int8_t prod[16], sum[16];
  uint32_t mask = model(x, y, 16), bias = 0;
  for (int i = 0; i < 16; ++i) {
    int active = (mask >> i) & 1;
    prod[i] = x[i] * y[i] + (active ? (x[i] + y[i]) * y[i] : 0);
    sum[i] = active ? prod[i] - x[i] : x[i] + y[i];
    if (i < 4) bias |= (uint32_t)(uint8_t)((mask >> (8*i)) + prod[i]) << (8*i);
    if (out->prod[i] != prod[i] || out->sum[i] != sum[i]) return 0;
  }
  uint32_t word = model(prod, sum, 8), final = 0;
  for (int i = 0; i < 4; ++i) {
    int8_t byte = word >> (8*i);
    final += (int8_t)(byte + y[i]) * byte;
    if (i && (out->acc[i] || out->dot[i])) return 0;
  }
  return out->acc[0] == bias + model(sum, prod, 16) && out->dot[0] == final;
}

int main(void) {
  enable_vector();
  __asm__ volatile("csrs mstatus, %0" :: "r"(3UL << 13) : "memory");
  uint64_t trace[3][3] = {0}, poison[2] ALIGNED = {0};
  unsigned count = adjacent(trace, poison);
  unsigned fail = count != 2 || poison[0] != UINT64_MAX || poison[1] != UINT64_MAX;
  for (unsigned i = 0; i < 2; ++i) {
    printf("ORDER,%u,%lu,%lu,%lu\n", i, trace[i][0], trace[i][1], trace[i][2]);
    if (trace[i][0] != 2 || trace[i][1] != 4*i ||
        trace[i][2] != (i ? 0xc020820bu : 0xc220820bu)) ++fail;
  }
  uint32_t rng = 0x179b3a5d;
  unsigned masks = 0, floats = 0, branches = 0;
  for (int n = 0; n < 128; ++n) {
    int8_t x[16] ALIGNED, y[16] ALIGNED, z[16] ALIGNED;
    int32_t a[4] ALIGNED, b[4] ALIGNED, c[4] ALIGNED;
    result_t out ALIGNED;
    for (int i = 0; i < 16; ++i) {
      x[i] = next_word(&rng);
      y[i] = next_word(&rng);
      if (i < 4) { a[i] = x[i]; b[i] = y[i]; }
    }
    dependent(x, y, &out);
    if (check(x, y, &out)) ++masks;
    else if (fail++ == 0) printf("MASK_ERROR n=%d\n", n);

    int ok = vf_chain(a, b, c) == 0;
    for (int i = 0; i < 4; ++i) ok &= c[i] == 2 * (4*a[i]*b[i] + a[i]);
    if (ok) ++floats;
    else if (fail++ == 0) printf("VF_ERROR n=%d\n", n);

    recover(x, y, z, next_word(&rng));
    uint32_t word = model(x, y, 8);
    ok = 1;
    for (int i = 0; i < 16; ++i)
      ok &= z[i] == (i < 4 ? (int8_t)(17 * (word >> (8*i))) : 0);
    if (ok) ++branches;
    else if (fail++ == 0) printf("RECOVERY_ERROR n=%d\n", n);
  }
  printf("HAZARDS traps=%u mask=%u fp=%u branches=%u FAIL=%u\n",
         count, masks, floats, branches, fail);
  return fail != 0;
}
