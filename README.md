# 香山向量点积 · VDOT

**[实测结果](docs/STAGE3_REPORT.md)　[源码补丁](patches/README.md)　[复现步骤](docs/REPRODUCE.md)**

在香山昆明湖 V2 单核 MinimalConfig 上实现自定义点积指令。保留原比赛的八项有符号字节点积与编码，增加半字点积、十六项字节累加，以及三种可在 Chisel 展开时选择的硬件实现。NEMU 用独立标量循环作参考，整核性能由带 DiffTest 的处理器仿真测量。

## 主要发现

使用**同一份八项点积程序**，默认版将单链成本从原提交的 6.00 降至 2.00 周期/次，八链从 1.042 降至 0.688 周期/次。单链收益为 3.00 倍。若把默认版与它自身的标准 RVV 宽乘加归约序列比较，则为 17.00 对 2.00 周期/次，即 8.50 倍。两种比较回答不同的问题。

| 硬件 | 八项点积实现 | 单链周期/次 | 八链周期/次 |
|---|---|---:|---:|
| [原提交](reference-results/optimized/original/metrics.json) | 原始向量 ALU | 6.000 | 1.042 |
| [fast](reference-results/optimized/fast/metrics_table.md) · 默认 | 双端口、单拍 radix-4 Booth、并行前缀、输入隔离 | 2.000 | 0.688 |
| [pipe](reference-results/optimized/pipe/metrics_table.md) | 单端口、两拍 Booth、66 位中间寄存器 | 3.000 | 1.000 |
| [shared](reference-results/optimized/shared/metrics_table.md) | 单端口、两拍，复用通用乘加器 | 3.000 | 1.000 |
| [nowake](reference-results/optimized/nowake/metrics_table.md) | fast 关闭新增的提前唤醒及旁路 | 6.000 | 0.745 |

表中为七组配对差分斜率的中位数，越小越好。单拍算术只规定功能单元的寄存边界。关闭提前唤醒后，同一套算术的单链成本回到 6 拍。新增调度和旁路也有面积代价，详见[架构分析](docs/ARCHITECTURE.md)。

**应用中的瓶颈不同。** 矩阵乘向量需要加载数据和合并局部和，原八项指令在长行上仍落后于优化过的 RVV。扩展的 `vdotacc.vv` 利用全部 128 位输入并复用累加器。这里同时给出七种矩阵内核和[五种手写数字分类实现](examples/digits/README.md)，按同机最快的标准向量实现对照。

**物理结果有明确边界。** 14 种算术切片在 Nangate45 下完成布线、提取寄生与网表等价检查。1.25 ns 目标下，默认单拍切片最差建立余量仅 +10.991 ps，两拍切片为 +242.928 ps。ASAP7 用同一映射网表重测三个工艺角，625 ps 的慢角全部未达标。[物理报告](docs/PHYSICAL.md) 分开展示切片布线和执行单元映射时序。整核主频没有从局部时序外推。

## 快速使用

在解压目录或仓库根目录中运行。复核交付记录只需 Python 3.11+ 标准库、Bash 与 Make。

```bash
make selftest
make analyze
```

从源码重新构建默认版需要 JDK、Mill、Verilator、RV64GCV 交叉工具链及其余[依赖](docs/REPRODUCE.md)。首次运行含编译与整核仿真，可能需要数小时。

```bash
make doctor
JOBS=12 SIM_JOBS=4 OMP_NUM_THREADS=1 OMP_THREAD_LIMIT=1 make all
```

`make all` 独立获取 24 个固定版本依赖，应用补丁，编译 NEMU、香山仿真器和 11 个镜像，运行 ABI 与整核测试，最后写入 `results/metrics_table.md`。可加 `CACHE=/path/to/xs-env` 使用本地 Git 对象。其余实验由独立目标触发，`python3 scripts/matrix.py` 可查看可选实验的命令计划。

## 阅读与开发

| 要查看的内容 | 入口 |
|---|---|
| 阶段一与二，运行、波形、编码和精确异常 | [环境与 VADD](docs/STAGE1_2.md) · [三条指令](docs/ADD_INSTRUCTION.md) |
| 乘法器、压缩树、流水线与乘加器重排 | [硬件设计](docs/ARCHITECTURE.md) · [YunSuan 补丁](patches/yunsuan/0001-add-eight-element-dot-unit.patch) |
| 调度、旁路、异常仲裁和写回 | [香山补丁](patches/xiangshan/0001-integrate-vdot.patch) · [NEMU 语义](patches/nemu/0001-add-vdot-reference.patch) |
| 性能对照与应用测量 | [阶段三](docs/STAGE3_REPORT.md) · [计时方法](docs/METHODOLOGY.md) · [测试源码](tests/README.md) |
| 算术切片布线、映射时序、证明和原始记录 | [工艺实验](docs/PHYSICAL.md) · [证据索引](reference-results/README.md) |
| 复现、补丁维护和打包 | [脚本说明](scripts/README.md) · [来源](docs/PROVENANCE.md) · [提交指南](docs/SUBMISSION.md) |

本仓库分发补丁、脚本与测量证据。第三方依赖在本地单独检出。许可信息见 [LICENSE](LICENSE) 与 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。
