### RAW

| Dots | RVV median (min–max) | Vdot median (min–max) | Ratio | RVV instret | Vdot instret |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 16 | 413 (413–413) | 172 (172–172) | 2.401× | 74 | 26 |
| 64 | 1421 (1421–1421) | 460 (460–460) | 3.089× | 278 | 86 |
| 256 | 5453 (5453–5453) | 1612 (1612–1612) | 3.383× | 1094 | 326 |

Median paired slope ratio **3.500×**

### 8 independent chains

| Dots | RVV median (min–max) | Vdot median (min–max) | Ratio | RVV instret | Vdot instret |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 16 | 150 (149–150) | 88 (84–89) | 1.705× | 44 | 24 |
| 64 | 347 (346–366) | 125 (121–152) | 2.776× | 164 | 84 |
| 256 | 1150 (1150–1151) | 268 (268–279) | 4.291× | 644 | 324 |

Median paired slope ratio **5.615×**

### INT16 RAW

| Dots | RVV median (min–max) | Vdot median (min–max) | Ratio | RVV instret | Vdot instret |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 16 | 539 (539–540) | 181 (181–182) | 2.978× | 72 | 24 |
| 64 | 1931 (1931–1932) | 517 (517–518) | 3.735× | 276 | 84 |
| 256 | 7499 (7499–7500) | 1861 (1861–1862) | 4.030× | 1092 | 324 |

Median paired slope ratio **4.143×**

### INT8 accumulate RAW

| Dots | RVV median (min–max) | Vdot median (min–max) | Ratio | RVV instret | Vdot instret |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 16 | 539 (539–540) | 181 (181–182) | 2.978× | 72 | 24 |
| 64 | 1931 (1931–1931) | 517 (517–518) | 3.735× | 276 | 84 |
| 256 | 7499 (7499–7499) | 1861 (1861–1862) | 4.030× | 1092 | 324 |

Median paired slope ratio **4.143×**

### Dependency sweep, paired cycles per operation

Vadd is a scheduling control. The two instructions perform different work.

| Chains | Vadd median (min–max) | Vdot median (min–max) |
| ---: | ---: | ---: |
| 1 | 6.000 (5.995–6.005) | 6.000 (5.995–6.000) |
| 2 | 3.000 (3.000–3.005) | 3.000 (2.995–3.005) |
| 4 | 1.495 (1.401–1.500) | 1.495 (1.495–1.505) |
| 8 | 1.062 (0.979–1.146) | 0.750 (0.745–0.755) |
| 16 | 1.062 (0.891–1.062) | 0.521 (0.406–0.661) |

### GEMV

| M × K | reduce | dot | mac | mac4 | mul4 | dot4 | acc4 | Fastest RVV | Fastest vdot | RVV / vdot | RVV / acc4 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- | --- | ---: | ---: |
| 4 × 64 | 460 | 430 | 464 | 305 | 254 | 257 | 165 | mul4 | dot4 | 0.975× | 1.451× |
| 7 × 131 | 1225 | 1075 | 1199 | 957 | 853 | 1084 | 478 | mul4 | dot | 0.793× | 1.778× |
| 16 × 512 | 7903 | 7183 | 6091 | 4978 | 3439 | 4586 | 2030 | mul4 | dot4 | 0.749× | 1.694× |

Each kernel column gives the median guest cycles. Select the fastest median per family and shape, then report the median of seven paired ratios.
