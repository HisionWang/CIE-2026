# vdot

香山处理器自定义向量点积指令的实现、验证与性能评估提交仓库。
依赖版本由 `deps.lock.json` 固定，RTL、NEMU 和测试程序的修改以补丁交付。

## 复现

安装编译工具后，在仓库根目录执行：

```bash
make all
```

默认流程只有以下五步，任一步失败即停止：

| 步骤 | 执行内容 | 主要输出 |
| --- | --- | --- |
| fetch | 按锁定提交拉取依赖，已有仓库校验后复用 | `.deps/xs-env/` |
| patch | 应用补丁并校验修改后的源码 | `.build/patched-sources.json` |
| build | 编译 NEMU、四个测试镜像和单核 MinimalConfig 仿真器 | `.build/`、依赖仓库内的编译产物 |
| test | 运行 NEMU 单测与正常 RTL/NEMU 差分测试 | `results/*.log` |
| analyze | 校验日志，汇总周期和指令数 | `results/latency.csv`、`metrics.json`、`metrics_table.md` |

默认不编译波形支持，不安装额外 Python 包，不运行脚本自测，不生成提交压缩包。
环境要求、参数和逐步命令见 [复现说明](docs/REPRODUCE.md)。

## 验证内容

| 测试 | 内容 |
| --- | --- |
| NEMU 单测 | 2048 个随机算例、9 个非法配置检查、168 个 store ABI 检查 |
| hello | 启动、团队信息和地址输出 |
| 基础用例 | 5 个指令功能用例及 `vadd.vv` |
| 功能回归 | 1224 个点积算例 |
| 性能测试 | 21 个采样窗口，对比标准 RVV 序列与 `vdot.vv` |

差分测试始终使用正常 NEMU 参考模型。仿真必须正常退出并报告 `HIT GOOD TRAP`，
出现 `ABORT`、差分不一致或测试失败均判为失败。

## 常用命令

```bash
make help                 # 查看命令
make doctor               # 检查工具，不安装系统软件
make build                # 仅编译
make test                 # 仅运行核心测试
make analyze              # 仅校验和汇总已有日志
make selftest             # 脚本自测，不需要 RTL 环境
make package              # 生成提交压缩包
make clean                # 删除 .deps/、.build/、results/、dist/
```

`make clean` 会删除本仓库拉取的依赖及其本地修改；源码、补丁、文档和
`reference-results/` 保留。外部原始开发仓库和只读 Git 缓存不受影响。

## 目录

| 路径 | 内容 |
| --- | --- |
| `patches/` | RTL、NEMU、测试程序及构建适配补丁 |
| `config/` | NEMU 配置和源码校验记录 |
| `scripts/` | 拉取、打补丁、编译、测试、汇总与打包脚本 |
| `tests/` | NEMU ABI 单测、脚本自测和启动代码 |
| `docs/` | 指令设计、阶段报告、复现及提交说明 |
| `reference-results/` | 实测日志、性能表和必要的阶段一证据 |

[指令集成](docs/ADD_INSTRUCTION.md) · [阶段一、二](docs/STAGE1_2.md) ·
[阶段三](docs/STAGE3_REPORT.md) · [提交说明](docs/SUBMISSION.md)
