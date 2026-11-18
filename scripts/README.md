# 脚本

脚本只依赖 Python 标准库。统一入口为仓库根目录的 `run.sh`。

| 文件 | 职责 |
| --- | --- |
| `run.py` | 调度命令；`all` 只执行 fetch、patch、build、test、analyze |
| `fetch_deps.py` | 按锁文件拉取和校验依赖 |
| `apply_patches.py` | 应用补丁，校验补丁及源码哈希 |
| `build.py` | 编译 NEMU、四个测试镜像和单核 RTL 仿真器 |
| `run_tests.py` | 运行 NEMU ABI 单测和正常 RTL/NEMU 差分测试 |
| `analyze.py` | 校验核心日志，生成 CSV、JSON 和 Markdown 统计表 |
| `common.py` | 路径、命令执行、日志及哈希公共函数 |
| `doctor.py` | 手动检查工具和配置 |
| `package.py` | 手动生成并校验提交压缩包 |
| `export_patches.py` | 从指定工作区导出补丁的维护工具 |

常用入口：

```bash
./run.sh all
./run.sh test --suite regression
./run.sh analyze
./run.sh package
```

命令参数和输出位置见 [复现说明](../docs/REPRODUCE.md)。
