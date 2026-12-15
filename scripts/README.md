# 脚本指南

[复现说明](../docs/REPRODUCE.md) 列出了可直接运行的命令。`run.sh` 和 Makefile 共用 `run.py`。脚本自测和整核日志统计只依赖 Python 3.11+ 标准库。编译与物理实验调用外部工具。

| 入口 | 实现 | 责任范围 |
|---|---|---|
| `make all` | fetch_deps、apply_patches、build、run_tests、analyze | 固定依赖、安装补丁、构建整核及 11 个镜像、差分和统计 |
| `make check doctor` | apply_patches、doctor | 独立检查源码与宿主工具 |
| `make baseline original` | baseline、benchmark_original | 独立重建原提交，复跑同一批计时程序 |
| `make prove mac-proof` | prove、mac_proof、mac_sta | 位级代数、通用 MAC 的两拍 SAT 和可选分段 STA |
| `make fu-test parent-test` | fu_check、parent_check | 完整 ALU、MAC、父执行单元的验证 |
| `make events` | events、trace_model、waveform | 真实发射、操作数选择、冲刷、退休及 VADD 采样 VCD |
| `make digits` | digits | 量化模型逐值验证与性能 |
| `make route fu-route` | ppa、sta_report、ppa_tools | Chisel 实验、综合、布局、布线、提取与时序 |
| `make power equivalence layout` | power、equivalence、layout | 功耗分量、网表等价、DEF 与最差路径 |
| `make network-sta feedback network-route` | network_sta、feedback、network_route | 调度、旁路、反馈时序与独立块实现 |
| `make steady` | steady | 以 1,024 和 4,096 次为一对，复查五种链数下的长期吞吐 |
| `make package` | package | 固定顺序、时间戳和权限，压缩后回读校验 |

`acceptance.py` 定义验收标记，`workloads.py` 提供独立递推与计数模型，`artifacts.py` 核对组件输入、实例与产物，`common.py` 统一设置路径和进程环境。`matrix.py` 可以查看可选实验的重建计划，默认只打印命令。`export_patches.py` 用于从指定的补丁后源码树更新当前提交材料。
