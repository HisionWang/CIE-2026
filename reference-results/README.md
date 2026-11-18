# 参考结果

`stage3/` 保存已完成的 RTL/NEMU 协同仿真日志、性能数据和构建校验信息。
这些文件用于复核报告，不替代本机运行 `make all`。

| 文件 | 内容 |
| --- | --- |
| `hello.log` | 启动、团队信息及正常结束标记 |
| `existing_five_cases.log` | 基础功能和向量加法结果 |
| `stage3_regression.log` | 1224 个功能算例 |
| `latency_serialized.log` | 标准 RVV 与点积指令的周期、指令数采样 |
| `nemu_unit.log` | NEMU ABI 单测结果 |
| `latency.csv`、`metrics.json`、`metrics_table.md` | 性能统计 |
| `latency.png` | 已归档性能对比图 |
| `vadd_waveform.png`、`vadd_wave_evidence.json` | 阶段一向量加法执行证据 |
| `run-all.json`、`binaries.json` | 原始测试产物哈希 |
| `dependencies.json`、`patched-sources.json`、`tools.json` | 依赖、源码及工具记录 |
| `origin.json` | 归档文件哈希清单 |

归档中的路径和构建信息保留实测环境的原始记录，不是复现时需要访问的目录。
本机运行结果写入 `results/`，不会覆盖本目录。

复核归档日志并重新计算统计：

```bash
python3 scripts/analyze.py --results reference-results/stage3
```

该命令会重写目录内的三个统计文件；`origin.json` 用于核对归档原件。
