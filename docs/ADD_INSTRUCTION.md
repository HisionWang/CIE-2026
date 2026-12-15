# 三条指令如何接入香山

主任务是八项有符号字节点积。两条扩展各有独立编码、黄金模型和计时窗口。三种处理器配置使用相同的指令集与程序，微架构选择只发生在 Chisel 展开时。

## 程序员可见的约定

VLEN 为 128，向量状态已开启且 vtype 合法。三条指令都要求 vm=1、LMUL=1、vstart=0。下表中的 A 和 B 分别取 vs2、vs1，元素 0 位于最低位。乘法先有符号扩宽，所有输入在写目标前读取，支持寄存器重叠。

| 指令 | 匹配值 | SEW / vl | 结果 | 目标其余位 |
|---|---|---|---|---|
| `vdot.vv` | `0xc200000b` | 8 / 8 | 低 32 位为 Σ AᵢBᵢ | 高 96 位清零 |
| `vdot16.vv` | `0xca00000b` | 16 / 8 | 低 64 位为 Σ AᵢBᵢ | 高 64 位清零 |
| `vdotacc.vv` | `0xd200000b` | 8 / 16 | 低 32 位为 (旧 vd 的低 32 位 + Σ AᵢBᵢ) mod 2³² | 高 96 位清零 |

统一掩码为 `0xfe00707f`。位域从高到低如下。

```text
31:26      25     24:20     19:15     14:12     11:7     6:0
funct6      1      vs2       vs1       000       vd       0001011
110000  vdot.vv
110010  vdot16.vv
110100  vdotacc.vv
```

例如下列代码依次得到八项点积、十六项累加和八项半字点积。执行前由调用方准备好输入寄存器。汇编宏见 [common.h](../tests/target/common.h)，使用自定义编码无需修改工具链。

```asm
vsetivli zero, 8, e8, m1, tu, mu
.word 0xc220820b       # vdot.vv v4,v2,v1
vsetivli zero, 16, e8, m1, tu, mu
vmv.v.i v4, 0
.word 0xd220820b       # vdotacc.vv v4,v2,v1
vsetivli zero, 8, e16, m1, tu, mu
.word 0xca20820b       # vdot16.vv v4,v2,v1
```

八项字节结果范围为 [−130048, 131072]。极值 131072 刚好超出 18 位补码正上界，需要 **19 位**。半字极值为 8 × (−32768)² = 2³³，需要 **35 位**。负数只在规定字长内符号扩展。三条指令均覆盖完整目标，忽略 ta/tu、ma/mu 对普通向量尾部的策略，不饱和，保持 vxrm 与 vxsat，成功后 vstart=0。

## 从指令字到提交

1. [rocket-chip](../patches/rocket-chip/0001-define-vdot-encoding.patch) 的 `rocket/Instructions.scala` 是三条 BitPat 的来源。XiangShan 的 `RiscvInst.scala` 用同一组模式识别向量算术，避免维护第二套掩码。
2. [XiangShan](../patches/xiangshan/0001-integrate-vdot.patch) 的 `DecodeUnit` 把配置匹配的 m1 点积送单微操作路径。`VecDecoder` 对覆盖写的两条指令取消旧 vd 依赖，累加版本保留真实第三源。vl 来自重命名后的向量配置，不能拿前端推测值提前决定是否合法。
3. [YunSuan](../patches/yunsuan/0001-add-eight-element-dot-unit.patch) 为向量 ALU 分配内部操作号 56。fast 的八项字节操作为 0x078，走两个 `VIAluFix` 中任一个。pipe 和 shared 的字节操作为 0x067，走 `VIMacU`。各配置的半字及累加分别为 0x0e7 和 0x167，走同一个 MAC。
4. 指令按已有固定延迟通路走到输出级，ALU 用 `outCtrl` 选择结果，MAC 用入口预译码后延迟两拍的格式选择结果。点积的高位直接清零，普通指令继续使用原有 MGU。保持原写回端口与冲刷协议。计算细节见[微架构](ARCHITECTURE.md)。
5. [NEMU](../patches/nemu/0001-add-vdot-reference.patch) 独立以标量循环实现，不依赖 RTL 的 Booth 或分块方式。先验证状态、读完源寄存器，再用 64 位临时值计算并写回两个 64 位半部，标记向量状态 dirty。

## 精确异常为什么需要两处检查

非法编码、向量状态关闭、vill、错误 SEW 或 LMUL、非零 vstart 由原有检查与新增译码条件处理。匹配编码但 vl 错误的指令到执行级才能确认。此时在相应 FU 的输出设置非法指令异常。为了让软件读回引起异常的原指令，发射队列把 2 位模式、两个 5 位源和 5 位目标打包成 17 位，另带有效位。其余位由固定编码重构。该信息经过执行单元、异常仲裁和 ROB，最终供 CSR 写入 mtval，不依赖仿真调试指令副本。

每个候选载荷都用 `out.valid && illegal && meta.valid` 限定，其他周期强制为零。只有一个候选时，直接使用 Chisel 单输入 Mux1H 会留下未选中的载荷。父级测试会逐拍检查这个条件。晚发现的旧指令异常优先于年轻的译码异常，[hazards](../tests/target/hazards_asm.S) 构造连续两条非法指令，检查两次陷入的顺序、PC 距离和各自的 mtval。

[contract](../tests/target/contract_asm.S) 覆盖 vm=0、保留位、VS 关闭、vill、m2/mf2、vl=0/7/16、两种非零 vstart、扩展格式错配和高寄存器编号等 20 个场景。每次验证恰好陷入一次、mcause=2、mepc 指向出错现场、mtval 与指令一致、128 位目的寄存器保留原值。这是定向回归，未穷举所有 CSR、异步中断及特权组合。

## 源码入口

```bash
make fetch patch check
# 已展开的源码位于 .deps/xs-env
grep -n 'VDot' .deps/xs-env/XiangShan/yunsuan/src/main/scala/yunsuan/vector/VectorALU/VDot64b.scala
make all
make prove fu-test parent-test events
```

如需再次开发，在单独的已打补丁源码树中修改，再用 `python3 scripts/export_patches.py --source /path/to/xs-env` 导出。新增源文件需要在导出清单中登记。导出会更新当前补丁与哈希。用新的构建目录重新生成 RTL，历史证据需与对应版本分开保存。
