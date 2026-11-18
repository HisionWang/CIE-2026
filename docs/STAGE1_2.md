# 阶段一、二：环境、向量执行与指令设计

本文说明环境部署、标准向量指令执行、`vdot.vv` 设计及基础功能验证。
完整指令接入步骤见
[ADD_INSTRUCTION.md](ADD_INSTRUCTION.md)，补丁来源见
[PROVENANCE.md](PROVENANCE.md)。

## 1. 环境部署与操作日志

从公开上游获取固定版本，在新克隆中安装补丁，再编译：

```bash
make fetch
make patch
make build
make hello
```

脚本为每个子进程设置 `NOOP_HOME`、`NEMU_HOME`、`AM_HOME`、
`DRAMSIM3_HOME`，环境变量仅对该进程及其子进程生效。
依赖版本、补丁后源文件和二进制分别记录在
`.build/{dependencies,patched-sources,binaries}.json`，
详细操作与构建输出位于 `.build/logs/`。
可单独执行 `make doctor` 检查工具并生成 `.build/tools.json`。

hello 程序安装到 `.deps/xs-env/nexus-am/apps/hello_stage1/`。
团队标识和当前地址在构建时指定：

```bash
TEAM_NAME=my-team TEAM_IP=192.0.2.1 make apps
make hello
```

示例中的团队标识和 IP 需替换为实际值。未指定 IP 时通过主机名解析。
验收要求团队横幅、`HIT GOOD TRAP` 和启用的 NEMU 参考模型。
运行日志为 `results/hello.log`，环境验证记录位于
[stage1-2](../reference-results/stage1-2/)。

![环境工具版本](../reference-results/stage1-2/screenshots/01_env_versions.png)
![hello 程序构建](../reference-results/stage1-2/screenshots/03_hello_build.png)
![hello 程序运行](../reference-results/stage1-2/screenshots/04_hello_run.png)

## 2. 普通向量加法执行

阶段二测试程序先执行标准指令参照：

```asm
vsetivli zero, 8, e8, m1, ta, ma
vle8.v   v2, (a)
vle8.v   v3, (b)
vadd.vv  v5, v2, v3
vse8.v   v5, (out)
```

两源均为 `{1,2,3,4,5,6,7,8}`，低 64 位为
`0x0807060504030201`；输出为 `{2,4,6,8,10,12,14,16}`，
低 64 位为 `0x100e0c0a08060402`。

执行过程：

1. `vsetivli` 设置向量配置；两条 load 将有效八个 byte 装入源寄存器。
2. 前端识别 OP-V；`VecDecoder` 将 `VADD_VV` 译成
   `FuType.vialuF`、`VialuFixType.vadd_vv`。
3. 现有重命名、派发、发射路径提供两个向量源，进入 `VIAluFix`。
4. `VecDataSplitModule` 把 128 位操作数分成两个 64 位分块；
   原有 `VIntFixpAlu64b` 完成 byte lane 加法。
5. 输出级 `outIsVdot=0`，选择 `normalVd`；MGU 按 mask/tail/vstart
   合并，完成完整向量写回。
6. `vse8.v` 只存有效八个 byte，程序打印向量加法结果。

`ta` 下不要求高 64 位为零，不能把普通 vadd 的 tail 行为误当作
vdot 的强制零扩展。

`make stage2` 运行正常差分测试并记录向量加法结果，不采集波形。
需要手动采集阶段一波形时，先执行 `EMU_TRACE=1 make emu`，
再使用仿真器的 `--dump-wave --wave-path` 参数运行基础测试镜像，
在波形查看器中检查输入、输出和握手。VCD 时间单位不代表物理延迟。

参考记录中，vadd 在周期 1633 接收输入，1634 输出正确结果，
内部 `fuOpType=0x040`，输入和输出握手均通过检查：

![vadd 执行波形](../reference-results/stage3/vadd_waveform.png)

## 3. vdot.vv 语义、编码和范围

```c
int32_t sum = 0;
for (int i = 0; i < 8; ++i)
    sum += (int32_t)(int8_t)vs1[i] * (int32_t)(int8_t)vs2[i];
vd[31:0] = (uint32_t)sum;
vd[127:32] = 0;
```

只读两源低 64 位，不读取旧目标，不是四组分组点积。
有效调用约定为 `vm=1, SEW=8, LMUL=1, vl=8, vstart=0, VLEN=128`。
八项和位于 `[-130048,131072]`，使用 int32 不会溢出。

```text
31:26   25   24:20  19:15  14:12  11:7  6:0
110000   1    vs2    vs1     000     vd   0001011
```

`vdot.vv v4,v2,v1 = 0xc220820b`。测试用 `.word`，无需改动汇编器。
匹配掩码为 `0xfe00707f`，固定值为 `0xc200000b`。

## 4. 微架构与 RTL

```text
custom-0 + isVdot
    -> VecDecoder: vialuF / vdot_vv / VEC_VVV
    -> existing rename / dispatch / issue
    -> VIAluFix source split, low 64 bits
    -> VDot64b: 8 signed multipliers + widened sum + output register
    -> Cat(96'b0, result32), aligned output control
    -> existing MGU, e32 output element width
    -> existing 128-bit vector writeback
```

内部 opcode 为 56，signed VVV 格式下 `fuOpType=0x078`。
点积运算在 yunsuan 的独立 `VDot64b` 中完成：

```scala
val products = Seq.tabulate(8) { i =>
  val a = io.vs1(8 * i + 7, 8 * i).asSInt
  val b = io.vs2(8 * i + 7, 8 * i).asSInt
  (a * b).pad(32)
}
val sum = products.reduce(_ +& _)
io.vd := RegEnable(sum.asUInt, io.fire)
```

只实例化一个点积单元。普通 ALU 仍使用原路径；
输出选择依赖延迟对齐的 `outCtrl`，不使用输入级指令控制写回。
一级寄存器与现有 `CertainLatency(1)` 一致。
没有新增 FuType、issue queue、dispatch 端口或写回端口。

具体交付为 XiangShan、yunsuan、rocket-chip 的三个功能补丁。
应用后可直接审阅 `.deps/xs-env/XiangShan` 中实际 Chisel 源码，
RTL 构建生成 `build/rtl/SimTop.sv`。

MGU 保持上游实现。高位清零由上述调用约定下的数据布局和完整写回
保证。验证范围限定于所述 vl、mask、LMUL 和 vstart 配置；
阶段三非法配置测试覆盖 NEMU 的拒绝行为，不覆盖 RTL 的全部异常路径。

## 5. 基础功能测试

```bash
make stage2
```

基础功能测试启用 RTL/NEMU DiffTest，参考库由构建脚本生成。
阶段一、二截图记录部署与基础运行；协同验收以 `results/` 日志及
[阶段三参考记录](../reference-results/stage3/) 为准。

| 用例 | 输入摘要 | 期望低 32 位 |
| --- | --- | ---: |
| 正数 | `[1..8]` 与 `[1..8]` | 204 |
| 混合符号 | `[-1,-2,-3,-4,5,6,7,8]` 与全 1 | 16 |
| 最小和 | 全 -128 与全 127 | -130048 |
| 最大和 | 全 -128 与全 -128 | 131072 |
| 零 | 非零 byte 位置互不重叠 | 0 |

所有用例完整存出四个 int32，检查高 96 位为零。
通过条件是 `PASS=5 FAIL=0`、正常 trap 和启用的 NEMU 参考模型。
结果位于 `results/existing_five_cases.log`。
更多随机、别名、覆盖写和混合向量回归见
[阶段三报告](STAGE3_REPORT.md)。

![基础功能测试](../reference-results/stage1-2/screenshots/10_vdot_test_pass.png)

