# 验证分层

| 入口 | 激励和判据 |
|---|---|
| `make selftest` | 在临时目录测试脚本、补丁、统计、拒绝错误证据的逻辑和归档 |
| `make unit` | [NEMU ABI](test_nemu.py) 用标量整数模型核对原始与扩展指令、非法状态和 store 事件 |
| `make kernels` | [目标函数直调](test_gemv.py) 运行真实 RISC-V ELF 内的内核，覆盖小矩阵、尾块、链数和扩展 |
| `make test` | 上述两类 ABI 测试与 11 个启用 DiffTest 的整核镜像。前四个由 [nexus-am 补丁](../patches/nexus-am/) 提供，七个新增镜像在 [target](target/) |
| `make slice` | [切片记分板](vdot_slice.cpp) 对照标量求和，检查深度、保持和连续发射 |
| `make fu-test` | [执行单元记分板](fu_scoreboard.cpp) 结合 [指令模型](fu_model.h) 检查完整封装，可复用在两种门级网表 |
| `make parent-test` | [父级驱动](parent_driver.cpp) 对照 ROB 和端口，覆盖混合请求、相邻重定向、非法输入和写回副本 |
| `make events` | [只读探针](observe.sv) 采集原始记录，在主机重建生产者、退休与取消，生成 VADD 逐拍波形 |
| `make digits` | [应用](../examples/digits/) 对全测试集做五种实现的逐值比较，再对计时子集运行整核 |
| `make steady` | [长窗口](steady/main.c) 复用同一段轮转汇编，独立标量模型核对 434 组完整结果 |

[boot.S](boot.S) 提供启动代码。[公共宏](target/common.h) 统一编码和计数边界。新增镜像分别为 contract（非法和合法边界）、hazards（掩码、浮点、分支与异常关联）、redirect（错误路径）、throughput（独立链）、sweep（链数）、extended（扩展递推）和 gemv（矩阵乘向量）。

[切片活动](activity.cpp) 和[执行单元活动](fu_activity.cpp) 用于布线后功耗实验，不能替代功能回归。计时方法与独立模型见[测量口径](../docs/METHODOLOGY.md)，重建步骤见[复现说明](../docs/REPRODUCE.md)。
