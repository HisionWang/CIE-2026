### RAW

| Dots | RVV median (min–max) | Vdot median (min–max) | Ratio | RVV instret | Vdot instret |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 16 | 352 (352–352) | 108 (108–108) | 3.259× | 74 | 26 |
| 64 | 1168 (1168–1168) | 204 (204–212) | 5.725× | 278 | 86 |
| 256 | 4432 (4432–4432) | 588 (588–588) | 7.537× | 1094 | 326 |

Median paired slope ratio **8.500×**

### 8 independent chains

| Dots | RVV median (min–max) | Vdot median (min–max) | Ratio | RVV instret | Vdot instret |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 16 | 146 (146–147) | 88 (82–89) | 1.659× | 44 | 24 |
| 64 | 349 (348–362) | 118 (112–150) | 2.958× | 164 | 84 |
| 256 | 1156 (1156–1157) | 250 (244–276) | 4.624× | 644 | 324 |

Median paired slope ratio **6.114×**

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
| 1 | 2.000 (1.990–2.005) | 2.000 (1.995–2.005) |
| 2 | 1.062 (0.979–1.062) | 1.000 (0.995–1.036) |
| 4 | 1.062 (0.896–1.146) | 0.536 (0.516–0.604) |
| 8 | 1.062 (0.896–1.146) | 0.521 (0.370–0.552) |
| 16 | 1.062 (0.859–1.062) | 0.521 (0.323–0.672) |

### GEMV

| M × K | reduce | dot | mac | mac4 | mul4 | dot4 | acc4 | Fastest RVV | Fastest vdot | RVV / vdot | RVV / acc4 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- | --- | ---: | ---: |
| 4 × 64 | 424 | 395 | 420 | 279 | 239 | 250 | 164 | mul4 | dot4 | 0.984× | 1.451× |
| 7 × 131 | 1186 | 1125 | 1029 | 908 | 815 | 1046 | 444 | mul4 | dot4 | 0.782× | 1.791× |
| 16 × 512 | 7794 | 7166 | 5639 | 4591 | 3432 | 4349 | 2031 | mul4 | dot4 | 0.789× | 1.690× |

Each kernel column gives the median guest cycles. Select the fastest median per family and shape, then report the median of seven paired ratios.
