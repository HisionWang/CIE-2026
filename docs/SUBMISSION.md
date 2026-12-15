# 提交与答辩

## 建议演示顺序

1. 解压后阅读 [阶段三报告](STAGE3_REPORT.md)、[架构说明](ARCHITECTURE.md) 与 [物理实验](PHYSICAL.md)。原始运行日志保留在 `reference-results/optimized/`。
2. 从 [VADD 采样](../reference-results/optimized/fast/events/existing/vadd.vcd) 说明向量取数、发射与写回。再看 [contract.log](../reference-results/optimized/fast/contract.log) 中原始指令字和精确异常。
3. 在整核配置中从 `nowake` 切到 `fast`，查看发射间隔、跨端口前递和八链吞吐。同时列出新增旁路与调度器的映射面积。
4. 切换 `pipe`、`shared`，比较两种两拍结构。选择切片版图中的 `quiet-1` 和 `gated-2`，沿最差建立路径查看局部延迟，再切到 ASAP7 慢角检查约束是否满足。
5. 用 7×131 说明尾块和逐行检查。用 16×512 与手写数字分类说明八项指令和十六项累加的应用差异。展示最佳 RVV 对照和不占优的情况。
6. 演示 `make selftest` 和 `make all`。如要重新运行整核，请按[复现说明](REPRODUCE.md) 准备工具、缓存与构建时间。

## 交付清单

| 阶段 | 内容 | 入口 |
|---|---|---|
| 一 | 依赖环境、hello、VADD 历史记录和实际采样 | [环境与基础测试](STAGE1_2.md) |
| 二 | 指令语义、RTL/NEMU 接入、执行、异常处理 | [指令开发](ADD_INSTRUCTION.md)、[补丁清单](../patches/README.md) |
| 三 | 同程序新旧复测、整核功能、性能、矩阵与应用 | [实测报告](STAGE3_REPORT.md)、[测量方法](METHODOLOGY.md) |
| 设计优化 | 乘法、归约、流水、唤醒、旁路与时序 | [数据通路](ARCHITECTURE.md)、[标准单元实验](PHYSICAL.md) |
| 验证 | 真实日志、证明摘要、工具版本和输入身份 | [证据索引](../reference-results/README.md)、[来源](PROVENANCE.md) |

## 发布检查

```bash
make selftest
make selftest
make all CACHE=/path/to/xs-env
make package
```

`dist/vdot-submission.tar.gz` 内含源码补丁、锁文件、验证工具、应用数据、文档和参考结果。`vdot/manifest.json` 逐项记录归档成员的 SHA-256。同目录的 `vdot-submission.tar.gz.sha256.json` 记录整包摘要。默认不收纳 Git 仓库、第三方依赖树、编译产物、工具二进制、完整网表、工艺库或本机额外的 `results/`。打包程序会检查路径、凭据格式及归档回读，并统一文件顺序、时间戳和权限。

完成本机 `make all` 后可另运行 `./run.sh package --with-results` 生成 `dist/vdot-with-results.tar.gz`，仅额外包含已通过校验的本机核心测试记录。提交前应知悉，原始日志保留运行环境的文件路径和 hello 团队信息。打包命令不会自动上传材料。
