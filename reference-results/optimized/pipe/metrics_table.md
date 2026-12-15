### RAW

| Dots | RVV median (min–max) | Vdot median (min–max) | Ratio | RVV instret | Vdot instret |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 16 | 352 (352–352) | 124 (124–124) | 2.839× | 74 | 26 |
| 64 | 1168 (1168–1168) | 268 (268–268) | 4.358× | 278 | 86 |
| 256 | 4432 (4432–4432) | 844 (844–844) | 5.251× | 1094 | 326 |

Median paired slope ratio **5.667×**

### 8 independent chains

| Dots | RVV median (min–max) | Vdot median (min–max) | Ratio | RVV instret | Vdot instret |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 16 | 146 (146–147) | 91 (91–92) | 1.604× | 44 | 24 |
| 64 | 349 (348–362) | 139 (139–166) | 2.511× | 164 | 84 |
| 256 | 1157 (1156–1160) | 331 (331–332) | 3.495× | 644 | 324 |

Median paired slope ratio **4.208×**

### INT16 RAW

| Dots | RVV median (min–max) | Vdot median (min–max) | Ratio | RVV instret | Vdot instret |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 16 | 475 (475–476) | 121 (121–122) | 3.926× | 72 | 24 |
| 64 | 1675 (1675–1676) | 265 (265–266) | 6.321× | 276 | 84 |
| 256 | 6475 (6475–6476) | 841 (841–842) | 7.699× | 1092 | 324 |

Median paired slope ratio **8.333×**

### INT8 accumulate RAW

| Dots | RVV median (min–max) | Vdot median (min–max) | Ratio | RVV instret | Vdot instret |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 16 | 475 (475–475) | 121 (121–122) | 3.926× | 72 | 24 |
| 64 | 1675 (1675–1675) | 265 (265–266) | 6.321× | 276 | 84 |
| 256 | 6475 (6475–6475) | 841 (841–842) | 7.699× | 1092 | 324 |

Median paired slope ratio **8.333×**

### Dependency sweep, paired cycles per operation

Vadd is a scheduling control. The two instructions perform different work.

| Chains | Vadd median (min–max) | Vdot median (min–max) |
| ---: | ---: | ---: |
| 1 | 2.000 (1.990–2.010) | 3.000 (2.995–3.005) |
| 2 | 1.062 (0.979–1.146) | 1.500 (1.500–1.505) |
| 4 | 1.057 (0.896–1.062) | 0.995 (0.927–1.083) |
| 8 | 1.062 (1.062–1.146) | 1.000 (0.917–1.005) |
| 16 | 1.062 (0.943–1.266) | 1.005 (1.000–1.083) |

### GEMV

| M × K | reduce | dot | mac | mac4 | mul4 | dot4 | acc4 | Fastest RVV | Fastest vdot | RVV / vdot | RVV / acc4 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- | --- | ---: | ---: |
| 4 × 64 | 424 | 412 | 420 | 292 | 253 | 252 | 163 | mul4 | dot4 | 0.976× | 1.460× |
| 7 × 131 | 1192 | 1119 | 1029 | 908 | 803 | 1063 | 463 | mul4 | dot4 | 0.761× | 1.734× |
| 16 × 512 | 7804 | 7188 | 5639 | 4591 | 3433 | 4461 | 2031 | mul4 | dot4 | 0.772× | 1.690× |

Each kernel column gives the median guest cycles. Select the fastest median per family and shape, then report the median of seven paired ratios.
