# 依赖基线与补丁说明

依赖由 `deps.lock.json` 锁定公开上游地址、完整提交哈希和补丁顺序。
全部 24 个基线提交已通过公开上游获取验证。主仓库分发补丁与构建脚本，
第三方源码在复现时按清单克隆。

## 1. 核心依赖基线

| 仓库 | 上游提交 |
| --- | --- |
| XiangShan | `abd0f867a86b66a92d4fc5d3c6d62944725c747f` |
| yunsuan | `955921186e34bb8915806582a238181a6dc3435c` |
| rocket-chip | `46f1efefa1ff431bffe3262e4830bc50316842f4` |
| NEMU | `a48a11f208ff81ad765591d83271d1b339fb3861` |
| nexus-am | `086a238062fdfb3281b745a537b361983d0154b5` |

xs-env、DiffTest、Chisel 模块、内存模型与 NEMU 辅助库的版本见完整清单。
子仓库按各自的锁定版本获取，不通过父仓库 gitlink 隐式更新。

## 2. XiangShan

`0001-integrate-vdot.patch` 包含四个功能文件：自定义编码、
向量算术识别、向量译码及 `VIAluFix` 执行单元接入。
`0002-quiet-performance-debug.patch` 关闭性能调试输出，与功能改动分离。

## 3. yunsuan

补丁覆盖内部 opcode、操作类型、ALU 控制表及 `VDot64b` 四个文件。
`VDot64b` 实现八项有符号乘积归约和一级寄存输出。
该补丁单独应用于 yunsuan；父仓库指针不能替代子仓库的源码补丁。

## 4. rocket-chip

在 `src/main/scala/rocket/Instructions.scala` 定义：

```scala
def VDOT_VV = BitPat("b1100001??????????000?????0001011")
```

`VecDecoder.scala` 通过 `freechips.rocketchip.rocket.Instructions._`
导入该定义，完成 `VDOT_VV` 的译码表匹配。

## 5. NEMU 与测试程序

NEMU 的两个补丁分别实现指令 ID、译码与执行语义，以及昆明湖 V2
向量存储事件的等价字节规范化。共享 DiffTest 检查器保持上游实现，
架构状态和存储事件比较均启用。

nexus-am 补丁提供 hello、五组基础测试及阶段三应用的源码与 Makefile，
不包含构建产物。默认只构建 hello、基础测试、回归和延迟四个镜像。
nanopb、LibCheckpoint、LibCheckpointAlpha 和 SoftFloat 分别锁定版本，
避免 NEMU 构建时隐式获取未固定版本。

## 6. 完整性校验

| 文件 | 校验对象 |
| --- | --- |
| `deps.lock.json` | 公开地址、依赖基线和补丁顺序 |
| `patches/checksums.json` | 每个补丁的完整字节 |
| `patches/expected-files.json` | 应用补丁后的完整源文件 |
| `.build/dependencies.json` | 获取的依赖版本 |
| `.build/patched-sources.json` | 构建前通过校验的源文件 |
| `.build/binaries.json`、`results/run-all.json` | 构建产物及实际测试输入 |

构建前检查依赖 HEAD、补丁、额外源码、暂存和未暂存改动及文件哈希。
补丁导出仅读取指定源码；补丁应用遇到冲突立即停止，保留现有文件。
