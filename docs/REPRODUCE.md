# 复现说明

## 环境要求

- Linux x86-64，Python 3.11 或更新版本，仅使用标准库。
- Git、GNU Make、C/C++ 编译器及常规 Linux 开发工具。
- JDK 21、Mill 0.12.3、Verilator。
- 支持 RV64GCV 的 RISC-V 交叉工具链。
- 可访问 `deps.lock.json` 中的公开 Git 仓库。

参考结果使用 Python 3.12、GCC 13.3、RISC-V GCC 15.1 和 Verilator 5.052。
完整工具记录见 `reference-results/stage3/tools.json`。

可先检查本机工具：

```bash
make doctor
```

该命令只检查，不安装系统包，也不属于默认流程。

## 默认流程

```bash
make all
```

该命令依次执行以下五步，任一步非零退出即停止：

| 步骤 | 脚本 | 行为 |
| --- | --- | --- |
| fetch | `scripts/fetch_deps.py` | 按锁文件创建或复用依赖仓库，校验提交 |
| patch | `scripts/apply_patches.py` | 应用补丁，校验补丁与源码哈希 |
| build | `scripts/build.py` | 检查源码，编译 NEMU、启动代码、测试镜像和 RTL 仿真器 |
| test | `scripts/run_tests.py` | 运行 NEMU 单测和四个正常仿真镜像 |
| analyze | `scripts/analyze.py` | 校验日志，输出周期、指令数和加速比统计 |

默认不生成波形或图表，不安装 Python 依赖，不执行 `doctor`、`selftest` 或 `package`。
全部依赖放在本仓库的 `.deps/xs-env/`，不会修改原始开发环境。

已有本地 xs-env 仓库时，可以只读复用 Git 对象以减少网络传输：

```bash
make all CACHE=/path/to/xs-env
```

依赖仍在 `.deps/` 中独立检出，版本仍由锁文件决定。

## 编译

```bash
make fetch
make patch
make build
```

编译顺序为 NEMU、启动代码及测试镜像、RTL 仿真器，最后记录产物哈希。
配置为单核 `MinimalConfig`、`WITH_DRAMSIM3=0`、`EMU_TRACE=0`。

| 产物 | 位置 |
| --- | --- |
| NEMU 参考库 | `.deps/xs-env/NEMU/build/riscv64-nemu-interpreter-so` |
| RTL 仿真器 | `.deps/xs-env/XiangShan/build/verilator-compile/emu` |
| 启动代码 | `.build/boot.bin` |
| 测试镜像 | `.build/images/{hello,existing,regression,latency}.{bin,elf,txt}` |
| 编译日志与哈希 | `.build/logs/`、`.build/binaries.json` |

`make nemu`、`make emu`、`make apps` 可分别编译对应组件。
需要手动采集阶段一波形时，可用 `EMU_TRACE=1 make emu` 构建支持波形的仿真器。

## 测试与统计

```bash
make test
make analyze
```

`make test` 按以下顺序执行：

| 单独命令 | 测试内容 | 日志 |
| --- | --- | --- |
| `make unit` | NEMU 指令语义、非法配置和 store ABI | `nemu_unit.log` |
| `make hello` | 启动和团队信息 | `hello.log` |
| `make stage2` | 5 个基础用例及向量加法 | `existing_five_cases.log` |
| `make regression` | 1224 个功能算例 | `stage3_regression.log` |
| `make latency` | 标准 RVV 与自定义指令的延迟对比 | `latency_serialized.log` |

日志写入 `results/`。RTL 仿真始终连接正常 NEMU 参考库，要求进程成功退出、
DiffTest 启用、`HIT GOOD TRAP` 以及各用例的通过标记。
任何 `ABORT`、差分错误或失败标记都会使测试失败。
`results/run-all.json` 记录本次完整测试使用的仿真器、参考库和镜像哈希。

`make analyze` 校验核心日志后，仅输出：

- `results/latency.csv`：各窗口的周期和退休指令数。
- `results/metrics.json`：统计值与测试计数。
- `results/metrics_table.md`：性能对比表。

周期采用匹配窗口差分斜率，区分标量循环开销与点积相关依赖链。
口径见 [测量方法](METHODOLOGY.md)。

## 参数

| 环境变量 | 默认值或行为 |
| --- | --- |
| `PYTHON` | `python3` |
| `JOBS` | `32` |
| `CROSS_COMPILE` | `riscv64-unknown-linux-gnu-` |
| `EMU_TRACE` | `0`，仅 `1` 开启波形编译 |
| `MAX_CYCLES` | 每次 RTL 仿真 `2000000` 周期 |
| `TEAM_NAME` | `wanghao` |
| `TEAM_IP` | 本机主机名解析得到的地址 |
| `VDOT_DEPS` | `.deps/xs-env` |
| `VDOT_BUILD` | `.build` |
| `VDOT_RESULTS` | `results` |

例如：

```bash
TEAM_NAME=my-team TEAM_IP=192.0.2.1 make apps
JOBS=16 make build
```

## 手动检查与打包

```bash
make check
make selftest
make package
```

`check` 校验已打补丁的源码；`selftest` 检查脚本行为，不需要克隆依赖或编译 RTL。
`package` 生成 `dist/vdot-submission.tar.gz`，包含源码、补丁、文档和参考结果，
不包含 `.deps/` 或编译产物。

完整测试后可额外打包本次核心日志和统计：

```bash
./run.sh package --with-results
```

输出为 `dist/vdot-with-results.tar.gz`。不会自动打包其他日志或原始波形。
打包只生成本地文件，不上传比赛平台。

## 清理

```bash
make clean
```

删除本仓库的 `.deps/`、`.build/`、`results/`、`dist/`，包括依赖仓库中的本地修改。
源码、补丁、文档、参考结果和已有 Python 虚拟环境保留。
通过环境变量指定的外部目录以及 `CACHE` 指定的只读缓存不会被删除。
