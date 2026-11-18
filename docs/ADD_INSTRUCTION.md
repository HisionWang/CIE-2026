# vdot.vv 指令接入说明

本文说明 `vdot.vv` 的编码、译码、执行通路及参考模型实现，
对应 `patches/` 中的功能补丁。

## 1. 固定语义和编码

读取两源低 64 位中的八个 signed int8，乘积按 signed int32 累加，
结果只写低 32 位，高 96 位清零；不读取或累加旧目标。

```text
31:26   25   24:20  19:15  14:12  11:7  6:0
110000   1    vs2    vs1     000     vd   0001011
```

匹配掩码 `0xfe00707f`，值 `0xc200000b`。
范围为 `[-130048,131072]`，32 位累加安全。
负结果只在低 32 位保留补码，不能符号扩展到高 96 位。

支持配置为 `vm=1, SEW=8, LMUL=1, vl=8, vstart=0, VLEN=128`。
RTL、NEMU、汇编测试与标量黄金模型采用同一指令语义。

## 2. 前后端译码

在 XiangShan：

| 文件 | 改动 |
| --- | --- |
| `backend/decode/Instructions.scala` | 记录自定义 `BitPat` |
| `backend/decode/isa/bitfield/RiscvInst.scala` | custom-0、funct6、vm、funct3 的 `isVdot`；纳入向量算术识别 |
| `backend/decode/VecDecoder.scala` | `VDOT_VV -> OPIVV(FuType.vialuF, VialuFixType.vdot_vv, ...)` |

另在 rocket-chip 的 `rocket/Instructions.scala` 定义实际被
`VecDecoder` 导入的 `VDOT_VV`，译码表通过
`freechips.rocketchip.rocket.Instructions._` 引用该编码。

复用 `FuType.vialuF` 和现有 `VEC_VVV` 切分，所以不增加 issue queue、
dispatch 端口或写回端口。`VEC_VVV` 对 LMUL 有既有切分规则，
本实现的 uop 切分与写回规则限定于 LMUL=1。

## 3. 在 yunsuan 定义内部运算和数据通路

| 文件 | 改动 |
| --- | --- |
| `encoding/Opcode/VialuOpcode.scala` | 分配未使用的 6 位 opcode 56 |
| `package.scala` | `VialuFixType.vdot_vv`，两个向量源、有符号运算 |
| `vector/VectorALU/VAluDecode.scala` | 新 opcode 不误入 misc/compare 路径 |
| `vector/VectorALU/VDot64b.scala` | 八个 int8 乘积的有符号归约 |

数据通路是：

```text
2 x 64-bit sources
    -> 8 x signed 8-bit multiplication
    -> signed widened sum
    -> one enabled output register
    -> 32-bit result
```

只有一个 `VDot64b`，不是对两个 64 位半部各实例化一个。
VLEN=128 不表示本指令应计算 16 个 byte。

## 4. 在 VIAluFix 接入

新增运算源类型为 e8，目标结果类型为 e32。
从 `VecDataSplitModule` 的第 0 个 64 位分块连接点积单元输入。
将单个 32 位结果拼成完整 `Cat(0.U((dataWidth-32).W), result)`。

普通 ALU 路径继续使用原有两个 64 位子单元；自定义路径在输出阶段由
延迟对齐后的 `outCtrl.fuOpType` 选择，不直接用输入阶段控制选输出。
输出 EEW 在 vdot 时改为 e32，并交给现有 MGU。

MGU 保持上游实现。高位清零由结果布局及受支持配置下的完整向量写回
保证，并通过完整 128 位结果检查验证。

执行单元输入到输出为一周期；完整 RAW 反馈链还包含寄存器读写、
调度和旁路，因此不能直接用一周期代替整条依赖链延迟。
增加流水级时必须一起更新单元配置、valid、控制、结果和 MGU 对齐。

## 5. 在 NEMU 添加参考模型

在 `isa-all-instr.h` 注册执行 ID；在 `decode.c` 用精确编码和 `OP_V`
解码源/目标；在 `rvv/vcompute.h` 实现同样的八项有符号归约。

实现必须先读完两源，再写目标，否则 `vd=vs1`、`vd=vs2` 会破坏输入。
写回低 64 位时使用 `(uint32_t)sum`，再把目标高 64 位写 0。
复用向量状态检查，写回后标记 VS dirty，不改变 vxrm/vxsat。

NEMU 对不支持的配置返回非法指令。RTL/NEMU 正向一致性验证限定于
支持配置；其他配置的 RTL 异常行为不在验证覆盖范围内。

## 6. 验证流程

```bash
make patch
make check
make build
make test
make analyze
```

两个检查面：

1. 标量黄金模型、标准 RVV 基线和自定义 RTL 结果一致。
2. NEMU 在指令提交路径与 RTL 比较架构状态和存储事件。

覆盖有符号边界、随机输入、两源高半部、目标高位、寄存器别名、
v0/v31、连续 RAW、WAW、混合向量操作和精确退休计数。
一致性差异的诊断项包括启动 ROM、参考模型版本、向量配置及存储事件
ABI 表示。验收全程启用 DiffTest。
