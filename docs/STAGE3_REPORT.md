# 阶段三：NEMU 协同验证与延迟分析

本报告与 [METHODOLOGY.md](METHODOLOGY.md) 定义验证方法、测量口径和适用范围。
仿真器、参考模型及测试程序由锁定的公开依赖与补丁构建。
复现命令为 `make all`。

## 1. 对应交付

| 要求 | 实现与证据 |
| --- | --- |
| 3.1.1 NEMU 指令扩展 | `patches/nemu/0001-add-vdot-reference.patch` |
| 3.1.2 RTL/NEMU 协同仿真 | `scripts/run_tests.py`、正常差分验收日志 |
| 3.2 已有向量组合基线 | nexus-am 补丁中的 `vdot_stage3/kernels.S` |
| 3.3 延迟加速分析 | 串行化 RAW 链、21 条样本、CSV/JSON/统计表和本报告 |

验证记录位于 [阶段三参考结果](../reference-results/stage3/)，
包括日志、统计结果和构建元数据。复现输出写入 `results/`。

参考结果对应的 emu SHA-256 为
`e010ece8c448e3a830b9b4268709c2d25100a08cfdcef1a4c1603bd8cd9ebd74`；
参考库为
`0e106a312eb87b1f9ab68deeac5532adbaa353d20eb3b017bbfcc05a25a74a2a`。
全部镜像与启动 ROM 哈希见
[run-all.json](../reference-results/stage3/run-all.json)。
依赖以固定基线加补丁的形式管理，因此日志中的 `dirty: 1` 表示补丁工作树；
源文件完整性由补丁和最终哈希清单校验。

## 2. 指令约定

读取两源的低八个 signed int8，求乘积和到 int32，覆盖目标低 32 位，
高 96 位清零；不累加旧目标，高 64 位源数据不参与计算。
支持 `vm=1, SEW=8, LMUL=1, vl=8, vstart=0, VLEN=128`。
完整编码和 RTL 接入见
[阶段一、二说明](STAGE1_2.md) 与
[新增指令指南](ADD_INSTRUCTION.md)。

NEMU 拒绝超出约定的配置。RTL/NEMU 正向一致性验证限定于该约定；
RTL 的其他配置与异常路径不在验证覆盖范围内。

## 3. NEMU 实现

| 文件 | 修改 |
| --- | --- |
| `src/isa/riscv64/include/isa-all-instr.h` | 注册 `vdot_vv` 执行 ID |
| `src/isa/riscv64/instr/decode.c` | 精确匹配 custom-0，复用 OP_V 寄存器译码 |
| `src/isa/riscv64/instr/rvv/vcompute.h` | 状态检查、八项 signed 归约、完整目标写回 |
| `src/memory/paddr.c` | 兼容昆明湖 V2 store event 的等价字节表示 |

执行函数先读取完两个源，再写目标，因此寄存器别名不会破坏输入。
写低 64 位使用 `(uint32_t)result`，高 64 位写零，避免对负结果进行
64 位符号扩展。之后清 vstart 并调用 `vp_set_dirty()`；
不改变 vxrm/vxsat。

### 启动 ROM

锁定版本的 NEMU 与昆明湖 V2 RTL 默认 ROM 不同。
测试显式向两侧提供从 `tests/boot.S` 构建的同一个 16 字节 ROM：

```text
0010029b  # addiw t0,zero,1
01f29293  # slli t0,t0,31
00028067  # jr t0
00000000  # padding
```

脚本同时校验 ROM 字节，两侧采用一致的启动输入。

### 存储事件兼容

同一字节写入的两种等价表示如下：

```text
DUT: address=0x80001931, data=0x04,  mask=0x01
REF: address=0x80001930, data=0x400, mask=0x02
```

补丁只对仍落在同一个 8 字节字内的事件规范化地址、数据和掩码，
随后继续严格比较；跨边界事件不在此处重组。
错误地址、数据、掩码的单元测试必须被拒绝。
存储检查器与 DiffTest 均保持启用，vdot 结果参与架构状态比较。

## 4. 验证方法与覆盖

```bash
make test
```

RTL 每次运行均显式传入构建生成的 NEMU 动态库，提交时推进参考模型，
比较架构状态。程序还独立使用标量黄金模型检查数值，并完整存出目标
检查高 96 位。正向运行要求实际参考路径、`Difftest enabled.`、
`HIT GOOD TRAP` 和各程序 PASS 标志；超时、ABORT 或 BAD TRAP 均失败。

| 测试 | 数量/条件 | 重点 |
| --- | --- | --- |
| NEMU ABI 随机执行 | 2048 | 任意架构寄存器、别名、完整向量与 CSR |
| NEMU 非法配置/编码 | 9 | vm、funct3、funct6、VS、vill、SEW、LMUL、vl、vstart |
| store ABI 正负测试 | 168 | 两种等价表示与地址/数据/掩码错误 |
| 基础功能测试 | 5 | 正数、负数、最小和、最大和、零 |
| RTL/NEMU 扩展回归 | 1224 | 136 组输入，每组 1 个基线、8 个自定义变体 |
| 测量窗口 | 21 | 7 个样本，N=16/64/256，结果和 instret 公式 |

扩展回归包括 8 组定向、128 组固定种子输入。
变体覆盖独立目标、`vd=vs1`、`vd=vs2`、目标 v0/v31、
三个寄存器完全重叠、连续 vdot 后接 vadd、同目标覆盖写。
两源高半部有非零数据，每次检查完整四个 int32。
基础五组程序使用 ta/ma，扩展回归使用 tu/mu。

随机种子为 `0x56444f54`；NEMU 状态 ABI 为 1400 字节。
单元测试通过 NEMU 的导出 ABI 装载并执行机器指令，
再由独立标量模型检查架构状态。

## 5. 功能等价基线

功能基线先把完整目标及归约种子清零，然后：

```asm
vsetivli    zero, 8, e8, m1, tu, mu
vle8.v     v2, (a)
vle8.v     v1, (b)
vwmul.vv   v8, v2, v1
vsetivli   zero, 8, e16, m1, tu, mu
vwredsum.vs v4, v8, v6
```

乘积扩为 int16，归约再扩为 int32，避免 16 位累加溢出。
TU 保持目标高位零。完整结果与自定义指令逐位相同。
性能比较针对上述标准 RVV 序列，不涉及其他等价算法的全局最优性。

## 6. 延迟测量

两条路径均将上轮完整结果作为下轮源寄存器，形成 RAW 依赖。
加载、相同种子归约、初始化、暖机和打印均在窗口外。
标准路径每轮为：

```asm
vwmul.vv    v8, v2, v1
vsetivli    zero, 8, e16, m1, tu, mu
vwredsum.vs v1, v8, v6
vsetivli    zero, 8, e8, m1, tu, mu
```

自定义路径每轮为 `.word 0xc220808b`，即 `vdot.vv v1,v2,v1`。
基线不每轮多做清零或复制，TU 保持零高位。
两者每八次展开一次，含两条循环控制指令。

计数使用 FENCE 串行化的 `cycle/instret` 边界，固定 N=16/64/256，
每个长度七组样本，交替路径先后。接受记录前验证：

```text
baseline instret = 4*N + N/4 + 6
vdot     instret =   N + N/4 + 6
```

所有最终数值必须与相同 recurrence 黄金模型一致，为 36。
脚本拒绝缺样本、重复样本、计数漂移和数值错误，不选最快一次。

### 测量结果

以下统计基于参考结果中的 21 条实测记录。
原始记录、取值范围和配对斜率保存在 `reference-results/stage3/`；
复现输出写入 `results/metrics.json`。

| N | RVV 周期中位数 | vdot 周期中位数 | 原始窗口加速比 | RVV instret | vdot instret |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 16 | 413 | 173 | 2.387 倍 | 74 | 26 |
| 64 | 1421 | 461 | 3.082 倍 | 278 | 86 |
| 256 | 5453 | 1613 | 3.381 倍 | 1094 | 326 |

七个样本的相同长度周期完全一致，空计数窗口为 65 周期、4 条退休指令。
对每个样本独立计算 `(cycles[256]-cycles[64])/192`，
得到 RVV 21、vdot 6 周期/次；七个配对加速比均为 **3.50 倍**。
观测窗口符合 `21*N+77` 与 `6*N+77`。
含固定开销的原始窗口加速比与斜率加速比必须分开报告。

![依赖链性能](../reference-results/stage3/latency.png)

执行单元的一级流水与完整 RAW 链六周期不是同一个指标；
后者包含寄存器、调度、旁路和循环相关成本。
测量使用 guest cycles，不使用宿主运行时间。

## 7. 复现与结果检查

```bash
make test
make analyze
```

分析输出逐条 `latency.csv`、中位数和范围 `metrics.json`、
`metrics_table.md`，不自动生成图表或波形。
`run-all.json` 记录实际仿真器、参考库、启动 ROM 和镜像哈希；
依赖基线与源哈希记录在 `.build/`，参考结果同时收录这些元数据。

## 8. 限制与结论

实现复用现有香山向量通路，完成标准 RVV 等价检查、NEMU 协同验证、
可重复延迟测量。
测量结论限定于单核 `MinimalConfig` 和所述向量配置，
不涵盖面积、功耗、Fmax、硅后性能或端到端 LLM 推理。
大 LMUL、掩码执行和非零 vstart 的 RTL 一致性不在验证范围内。
交付材料对应关系见 [提交清单](SUBMISSION.md)。
