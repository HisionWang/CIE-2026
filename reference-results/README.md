# 数据索引

[优化版记录](optimized/) 对应当前补丁，包含整核测试、证明摘要、应用测量与物理切片结果。整核日志可用 `make analyze` 重新计算统计量。物理路径和限制见[实验说明](../docs/PHYSICAL.md)。

| 目录 | 包含内容 |
|---|---|
| [fast](optimized/fast/) | 双端口单拍，另含 MAC 对照证明、调度旁路映射与事件记录 |
| [pipe](optimized/pipe/) | 两拍流水、单端口 |
| [shared](optimized/shared/) | 通用乘加器复用、单端口 |
| [nowake](optimized/nowake/) | 关闭新增提前唤醒及旁路的对照组，未重复执行单元布线 |
| [original](optimized/original/) | 原提交的重建身份、三项同镜像计时、长窗口复测及网络映射 |
| [physical](optimized/physical/) | 14 款切片的多库映射、布线、SAT、功耗和选定版图，以及新版执行单元映射时序 |

各新版目录内，`metrics_table.md` 是主要统计，`metrics.json` 包含逐样本斜率。`steady` 是五套核心上的独立长窗口复测，`events` 是独立探针运行，`digits` 是独立应用，`proof`、`parents`、`fu`、`network`、`feedback` 是父级连接的映射级时序记录。原始日志保留上机时的路径，复核不需要访问这些绝对路径。请保持交付记录只读，本机默认实验写入 `results/`。

## 历史资料

[stage1-2](stage1-2/) 保留早期截图与部署记录。[stage3](stage3/) 保留原始四镜像、统计、波形、工具记录和 `origin.json` 校验清单。历史数据用于追溯提交过程，与优化版对照实验分开。
