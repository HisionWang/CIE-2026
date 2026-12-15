# 复现与故障定位

[总览](../README.md) · [指令约定](ADD_INSTRUCTION.md) · [物理实验](PHYSICAL.md) · [统计口径](METHODOLOGY.md)

## 本机验证

解包后在含 Makefile 的目录操作。Linux、Python 3.11+、Bash 与 GNU Make 即可运行脚本自测和已有日志分析。

```bash
make selftest
make analyze
```

`selftest` 测试脚本、边界和证据解析行为。`analyze` 重算当前 `results/` 中同一轮整核日志的统计。完整重建需要仿真工具链，参见下一节。[归档记录](../reference-results/optimized/) 保存本次实现的日志、证明摘要和物理切片结果。

## 从源码运行一版

使用 Linux x86-64、Git、GNU Make、GCC/G++、JDK 21、Mill 0.12.3、Verilator、flex、bison、pkg-config 和含 RV64GCV 支持的 RISC-V 交叉工具链。确认可访问 [Git 锁文件](../deps.lock.json) 中的仓库和 Mill 所需的依赖。`make doctor` 检查工具并写入 `.build/tools.json`。它不会安装系统包。

```bash
make doctor
JOBS=12 SIM_JOBS=4 OMP_NUM_THREADS=1 OMP_THREAD_LIMIT=1 make all
```

已有 xs-env 目录时可加 `CACHE=/path/to/xs-env`。脚本从本地 Git 对象独立检出指定提交，缺失时尝试公开上游。本地未提交的更改不会传入。构建会修改当前工程的独立副本，勿把 `VDOT_DEPS` 设成开发中的源码树。

| 流程 | 可单独运行 | 通过条件与记录 |
|---|---|---|
| 依赖 | `make fetch` | 检出固定提交，记录 `.build/dependencies.json` |
| 安装补丁 | `make patch check` | 核对补丁和源码，记录 `.build/patched-sources.json` |
| 构建 | `make build` 或分开运行 `make nemu apps emu` | 各组件有独立的 `.build/build-*.json` 和构建日志 |
| 差分 | `make test` | NEMU 单测、内核测试、11 个整核镜像全部通过，生成 `results/run-all.json` |
| 统计 | `make analyze` | 从同一轮记录重算并生成 `results/metrics.json`、`metrics_table.md` 及 CSV |

默认是单核 MinimalConfig，`WITH_DRAMSIM3=0`、`EMU_TRACE=0`。镜像包含 `.bin`、`.elf`、`.txt`，在 `.build/images`。默认参考库为 `.deps/xs-env/NEMU/build/riscv64-nemu-interpreter-so`，RTL 仿真器为 `.deps/xs-env/XiangShan/build/verilator-compile/emu`。运行耗时以小时计，受机器负载和并行度影响。

| 单测命令 | 检查对象 |
|---|---|
| `make unit kernels` | NEMU C ABI、随机指令、非法域、store 事件、尾块、不同形状与链数 |
| `make hello stage2 regression` | 启动信息、向量加和 5 例、1,224 项原始功能回归 |
| `make contract hazards redirect` | 20 个陷阱、两种扩展、掩码与浮点相关、错误路径 |
| `make latency throughput sweep` | RAW、8 链和 1/2/4/8/16 链扫描 |
| `make extended gemv` | 扩展指令计时与七种矩阵乘向量内核 |

单独运行某一项会更新对应日志。整套统计要求 `run-all.json` 中的摘要仍匹配，局部重跑后请用 `make test analyze` 重新生成一轮。`Difftest enabled.`、参考库、镜像、成功标记和退出码均有检查。超时、差分不一致以及 `BAD TRAP` 等失败标记都会导致拒收。

## 配置与隔离

可使用 `VDOT_ARCH=fast|pipe|shared`，`VDOT_WAKEUP=1|0`。切换配置后需重新展开，脚本会核对生成的真实模块。建议并存多个独立环境，下面是两拍版示例。

```bash
(
  export VDOT_ARCH=pipe VDOT_WAKEUP=1
  export VDOT_BUILD="$PWD/.build/pipe/meta" VDOT_RESULTS="$PWD/.build/pipe/results"
  export VDOT_DEPS="$PWD/.build/pipe/xs-env"
  JOBS=12 SIM_JOBS=4 OMP_NUM_THREADS=1 OMP_THREAD_LIMIT=1 make all CACHE="$PWD/.deps/xs-env"
)
```

`JOBS` 控制编译，默认 32。`SIM_JOBS` 控制同时运行的普通镜像数，默认 1。`MAX_CYCLES` 默认每个普通镜像 3,000,000 拍。交叉工具链前缀 `CROSS_COMPILE` 默认为 `riscv64-unknown-linux-gnu-`。`TEAM_NAME` 和 `TEAM_IP` 在 `make apps` 时生效。`EMU_TRACE=1 make emu` 用于额外调试，正式对比统一关闭该选项。

## 额外验证与工艺实验

需要 Yosys（含 ABC）、OpenSTA、OpenROAD、sv2v。使用过的版本有 Yosys 0.33、OpenSTA 2.6.0、OpenROAD v2.0-17598-ga008522d8、sv2v 0.0.13、Verilator 5.052。完整版本见各实验 manifest。可自行配置 PATH。Ubuntu 24.04 x86-64 也可以用以下命令在项目内下载经过 SHA-256 检查的后三类工具及其依赖，Yosys 和 Verilator 需另备。

```bash
make ppa-tools
source .build/eda/env.sh
```

首次工艺实验按 [platforms.lock.json](../physical/platforms.lock.json) 获取 OpenROAD-flow-scripts 的固定版本。已有检出可以指定 `ORFS_ROOT` 为含 `flow/platforms` 的根目录，脚本仍检查库文件。先完成 `make all`，再按兴趣选择以下命令。耗时最大的部分是重新展开整核、运行带事件的仿真、详细布线和门级活动仿真。

```bash
make prove fu-test parent-test
make events digits
make network-sta feedback network-route
make baseline original original-network
make mac-proof PPA_ARGS=--sta
```

- `prove` 检查生成的算术 RTL，`fu-test` 覆盖实际 ALU 和 MAC，`parent-test` 向两个父级执行单元发送混合操作、冲刷和错误请求。
- `events` 在单独的编译目录加入只读观察点并重跑相关镜像。`digits` 运行[手写数字识别](../examples/digits/README.md)。两者都保留独立日志。
- `network-sta` 分别映射调度与旁路，`feedback` 还依赖 `parent-test` 的记录，需要启用提前唤醒。`network-route` 实现向量调度器和抽取的向量操作数子网。
- `baseline` 在 `.build/original/` 重建原始实现。`original` 给它提供新版完全相同的三个计时镜像。`mac-proof` 对比原始和新乘加器，`--sta` 同时生成分段时序。

快速比较可运行 `make slice` 或 `make sta PPA_ARGS="--designs tree-1 quiet-1 gated-2 --platform nangate45"`。完整布线可用 `make route`、`make fu-route`、`make original-route`。每次记录开头输出的 `Physical work directory`，后续命令明确指定同一目录。`route` 的工作目录可用于如下操作。

```bash
# 赋值为这次运行输出的实际路径
physical=/path/to/physical/route-xxxxxxxx
make equivalence power layout PPA_ARGS="--physical $physical"
```

`fu-route` 的目录用于 `make equivalence power` 和两次 `make fu-test`，后者在 `PPA_ARGS` 中额外传入 `--stage mapped` 或 `--stage routed`。原始单元只运行等价与功耗。`PPA_JOBS` 控制并发设计数，`PPA_THREADS` 控制每个 OpenROAD 进程的线程数，参考配置分别为 2 和 4。重跑时保持线程数一致。



`make steady` 在当前整核上独立编译长窗口程序。原提交完成 `make original` 后，可用 `make steady PPA_ARGS="--original-deps /path/to/original/xs-env"` 对旧版运行同一程序。原始运行和复测必须引用相同的 NEMU 路径。矩阵脚本自动检查五份新程序的平坦二进制完全相同。

## 可选实验矩阵

`python3 scripts/matrix.py` 只打印依赖、架构和物理实验的运行计划。默认 `make all`、三种架构的完整功能验证及已发布日志位于本项目的 `reference-results/optimized/`。要增加新的完整物理记录，先单独生成并审核所有输入，再选择一个新的输出目录保存。

遇到版本冲突，先查看各组件日志与源摘要。在已检出且有本地修改的依赖目录里，不要强制覆盖。换一组独立路径检出，可保留原目录并验证是否由旧产物引起。
