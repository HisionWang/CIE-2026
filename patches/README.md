# 分仓库补丁

补丁顺序由根目录 `deps.lock.json` 定义。先固定上游 commit，再使用
`git apply --check` 和 `git apply`。脚本支持重复执行；补丁已应用时先通过
反向检查，再校验最终源文件哈希。遇到冲突会停止并保留现有内容。

| 补丁 | 修改目的 |
| --- | --- |
| `xiangshan/0001-integrate-vdot.patch` | 自定义编码、向量识别、译码、源/目标类型和执行单元接入 |
| `xiangshan/0002-quiet-performance-debug.patch` | 关闭性能调试输出，独立于指令功能 |
| `yunsuan/0001-add-eight-element-dot-unit.patch` | opcode、内部类型、ALU 控制表、一级寄存的八项有符号点积 |
| `rocket-chip/0001-define-vdot-encoding.patch` | 译码器引用的 `Instructions.VDOT_VV` 定义 |
| `nemu/0001-add-vdot-reference.patch` | NEMU 指令 ID、译码与执行语义 |
| `nemu/0002-normalize-vector-store-events.patch` | 昆明湖 V2 向量 store event 的无损字内规范化，保留严格比较 |
| `nexus-am/0001-add-vdot-applications.patch` | hello、五组基础测试、阶段三回归与延迟程序 |

`checksums.json` 校验补丁自身；`expected-files.json` 校验打补丁后的完整文件。
两者均用于构建前完整性检查；更新补丁时须同步更新校验清单。
补丁保留上游代码上下文和许可证声明。

依赖版本、补丁范围与校验对象见
[PROVENANCE.md](../docs/PROVENANCE.md)。

导出补丁：

```bash
python3 scripts/export_patches.py --source /path/to/patched-xs-env
```

该命令仅读取指定源码树，按固定基线和文件清单导出补丁，不修改源仓库。
常规复现使用已分发的补丁，无需执行导出命令。
