# 依赖基线与补丁说明

依赖由 `deps.lock.json` 锁定公开上游地址、完整提交哈希和补丁顺序。
全部 24 个基线提交已通过公开上游获取验证。主仓库分发补丁与构建脚本，
第三方源码在复现时按清单克隆。

## 1. 核心依赖基线

| 仓库 | 上游提交 |
| --- | --- |
| XiangShan | `abd0f867a86b66a92d4fc5d3c6d62944725c747f` |
| yunsuan | `955921186e34bb8915806582a238181a6dc3435c` |
| rocket-chip | `46f1efefa1ff431bffe3262e4830bc50316842f4` |
| NEMU | `a48a11f208ff81ad765591d83271d1b339fb3861` |
| nexus-am | `086a238062fdfb3281b745a537b361983d0154b5` |

xs-env、DiffTest、Chisel 模块、内存模型与 NEMU 辅助库的版本见完整清单。
子仓库按各自的锁定版本获取，不通过父仓库 gitlink 隐式更新。

## 2. 本次修改

[补丁目录](../patches/README.md) 按依赖仓库拆分。各文件的完整路径与结果 SHA-256 见 [expected-files.json](../patches/expected-files.json)。

| 仓库 | 涉及文件数 | 责任范围 |
|---|---:|---|
| XiangShan | 16 | VDotConfig 选择资源，译码与异常，执行单元，ROB 与 CSR 的异常指令字，发射唤醒、源选择、旁路及调试输出 |
| yunsuan | 7 | Opcode、控制表、点积和归约、MAC 切分与分段加法、物理实验的 Chisel 入口 |
| rocket-chip | 1 | `Instructions.scala` 定义三个编码，原字节点积匹配值不变 |
| NEMU | 4 | 指令 ID、解码、独立标量语义及向量存储事件的字节规范化 |
| nexus-am | 10 | 沿用 hello、五例测试、回归、计时与历史程序，不在补丁中分发镜像 |

新增整核程序在 [tests/target](../tests/target/)，独立应用在 [examples/digits](../examples/digits/)。参考仓库用于了解竞赛验收和本作品原有不足。本次不混入其他团队的 RTL、测试数据或排名推断。

## 3. 原提交的重建

以本工程提交 `73a06ac2efbdbb873dfa9d5b33f08ad5b7941dd7` 为原版。[归档](../patches/original/) 保留该版本的硬件和 NEMU 补丁、校验清单。nexus-am 补丁内容相同，共用一份，仍按原清单核对。原版和优化版共用依赖锁与 NEMU 配置。`make baseline` 在独立路径构建。新旧源码树分别检查，原始 RTL 的模块集合及摘要还要匹配 [原执行单元](../physical/original.json) 和[调度旁路](../physical/original-network.json) 的锁文件。

旧版仅支持八项字节指令。`make original` 使用新版构建的启动代码、latency、throughput、sweep 镜像在旧仿真器与旧参考库上重新测试。`reference-results/stage3` 是历史交付记录，和本次同镜像重测分开保存。两者不能互换。

## 4. 证据链

| 阶段 | 复核对象 |
|---|---|
| 获取 | `deps.lock.json` 与 `.build/dependencies.json` 的基线提交 |
| 安装 | `patches/checksums.json` 的补丁字节，`expected-files.json` 与 `.build/patched-sources.json` 的文件摘要 |
| 构建 | `.build/build-*.json` 的输入和产物、配置、实际 RTL 实例及摘要 |
| 仿真 | `results/run-all.json` 的参考库、镜像、测试代码与日志，额外实验各自的 manifest |
| 物理 | 工艺与工具锁、控制脚本、算术切片布线结果、执行单元映射时序及证明日志 |
| 交付 | 补丁及构建产物由锁文件、源码 SHA-256、测试日志与实验 manifest 记录 |

[源码检查](../scripts/apply_patches.py) 检查各依赖 HEAD、跟踪改动、非忽略的新增文件和预期源文件。构建前后检查组件身份。DiffTest 比较器保留上游实现。比较时按实际执行的平坦二进制判定程序一致性，带本地路径的 ELF 或反汇编文本另行留摘要。

[分析脚本](../scripts/analyze.py) 从本机整核运行日志重算统计。归档中的摘要用于追溯构建输入和局部实验。需要重新构建时，参见[复现步骤](REPRODUCE.md)。依赖缓存只节省下载，不能替代锁文件。
