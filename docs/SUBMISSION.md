# 提交说明

本仓库交付固定版本的依赖锁文件、完整补丁、测试脚本、阶段文档和参考结果。

| 阶段 | 提交内容 |
| --- | --- |
| 一 | hello 运行、团队信息、`vadd.vv` 结果与参考波形证据 |
| 二 | `vdot.vv` 编码、语义、香山 RTL 接入、NEMU 支持及基础测试 |
| 三 | RTL/NEMU 正常差分回归、标准 RVV 对照、延迟测量和性能统计 |

## 复现与打包

```bash
make all
make package
```

`make all` 只执行拉取、打补丁、编译、核心测试和性能汇总。
`make package` 单独生成 `dist/vdot-submission.tar.gz`，含参考结果但不含依赖源码及编译产物。
需要包含本机完整测试的核心日志和统计时执行：

```bash
./run.sh package --with-results
```

打包脚本检查补丁哈希、归档成员和凭据格式，并生成压缩包哈希文件。
提交压缩包应按比赛平台要求上传；上述命令不执行上传。

## 文档索引

- [复现说明](REPRODUCE.md)：环境、默认流程、参数和清理范围。
- [阶段一、二](STAGE1_2.md)：基础运行与指令功能。
- [指令集成](ADD_INSTRUCTION.md)：译码、执行和参考模型。
- [阶段三报告](STAGE3_REPORT.md)：功能覆盖和性能结果。
- [测量方法](METHODOLOGY.md)：计时与统计口径。
- [参考结果](../reference-results/README.md)：实测日志和必要证据。
