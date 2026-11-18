# 固定仿真配置

`nemu.config` 与锁定 NEMU 的 `configs/riscv64-xs-ref_defconfig` 完全相同。
构建脚本先核对二者，再执行该 defconfig 目标，不使用不受支持的
`olddefconfig`，也不把主程序 `BUILD_DIR` 传进 Kconfig 的递归 make。

关键项：RV64、RVV、共享参考库、向量 CSR 检查、store commit 检查、
确定性计数、禁用宿主 alarm。NEMU 的参考状态 ABI 为 1400 字节。

RTL 使用：

```text
CONFIG=MinimalConfig
NUM_CORES=1
EMU_TRACE=0
WITH_DRAMSIM3=0
```

运行时 RAM 为 128MB，随机种子为 emu 默认值 0。`DRAMsim3` 固定并获取，
但本实验不启用它；不用不同的内存模型混合对比结果。
两边显式加载同一个 `tests/boot.S` 生成的 16 字节启动 ROM。
