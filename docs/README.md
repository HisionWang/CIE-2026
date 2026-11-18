# 文档导航

| 文档 | 用途 |
| --- | --- |
| [REPRODUCE.md](REPRODUCE.md) | 环境、五步默认流程、参数、输出与清理范围 |
| [PROVENANCE.md](PROVENANCE.md) | 公开依赖基线、补丁范围与完整性校验 |
| [ADD_INSTRUCTION.md](ADD_INSTRUCTION.md) | 如何在香山、yunsuan、rocket-chip 和 NEMU 中添加指令 |
| [STAGE1_2.md](STAGE1_2.md) | 环境部署、向量加法过程、RTL 设计与基础测试 |
| [STAGE3_REPORT.md](STAGE3_REPORT.md) | NEMU 协同验证、等价基线、延迟分析 |
| [METHODOLOGY.md](METHODOLOGY.md) | 计数口径、基线可比性、正确性校验与适用范围 |
| [SUBMISSION.md](SUBMISSION.md) | 仓库打包与技术材料对应关系 |

源码入口为根目录的 `deps.lock.json` 和 `patches/`。
参考证据保存在 `reference-results/`；复现输出写入 `results/`，
两者分别管理。
