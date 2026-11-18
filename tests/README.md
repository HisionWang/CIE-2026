# 测试

| 文件 | 内容 |
| --- | --- |
| `test_nemu.py` | 通过 DiffTest ABI 检查 NEMU 点积语义、非法配置和访存行为 |
| `test_scripts.py` | 检查流程顺序、依赖及补丁校验、仿真判定、统计、清理和打包 |
| `boot.S` | RTL 仿真启动代码 |

运行核心测试：

```bash
make test
```

需要已编译的 NEMU、RTL 仿真器和四个测试镜像。测试应用源码由
`patches/nexus-am/` 中的补丁提供，输出日志位于 `results/`。

仅检查脚本：

```bash
make selftest
```

脚本自测使用临时目录和已归档日志，不需要 RTL 环境，不清理真实依赖目录。
