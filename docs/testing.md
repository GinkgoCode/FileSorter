# FileSorter 测试记录

[返回主页](../README.md) · [使用说明](使用说明.md) · [构建说明](构建说明.txt)

## v0.2.0-beta 预发布验证

### 跨平台自动化测试

[主分支 84bf089 自动化测试](https://github.com/GinkgoCode/FileSorter/actions/runs/53161397013)在三个环境中合计通过 528 次测试，包含各平台重复运行的公共用例。[早期开发分支测试记录](https://github.com/GinkgoCode/FileSorter/actions/runs/53128928302)

| 环境 | 通过次数 |
| --- | ---: |
| Windows 2025 x64 | 186 |
| macOS 26 Apple 芯片 | 171 |
| macOS 26 Intel | 171 |

### Mac 通用版

[启动测试](https://github.com/GinkgoCode/FileSorter/actions/runs/53155768908)在 macOS 15.8.3 和 26.7.3 上分别覆盖 Apple 芯片与 Intel。四个环境使用同一份 ZIP，验证了应用启动和窗口显示。更早系统尚未验证。

[发布包](https://github.com/GinkgoCode/FileSorter/releases/download/v0.2.0-beta/FileSorter-v0.2.0-beta-macOS-universal2.zip)沿用 `d362411` 的应用代码。通过 GitHub 草稿重新下载的 ZIP 与验收包逐字节一致。其 SHA-256 为 `922817d434ba2fbc171d5b0062ac424d8f8b3a1bfd79743dc5ed83bc4ffe2b90`。

[早期版本](https://github.com/GinkgoCode/FileSorter/actions/runs/53131194356)另在 Apple 芯片实机上用文件副本验证了整理、重启后撤销、重名保留和修改后拒绝撤销。这些手动操作使用的是较早的包。Intel 尚未做同等人工验收。

### 早期 Windows 源码回归

更新版本号前，本机源码回归通过 85 项测试（核心 40、桌面 28、并发与异常中断 17）。独立测试中，300 个虚构文件整理后全部恢复原位，14 个对照文件保持原样。此结果只覆盖开发源码。新版 EXE 尚未验收，旧候选包的 360 告警原因仍未查明。

## v0.1.0-beta 本地验证

<img src="../assets/status.png" width="340" alt="0.1.0-beta · Windows x64 · MIT 许可证">

以下结果来自 Windows x64 上的源码测试。测试环境为 Python 3.14.6、Tcl/Tk 8.6.15。三组脚本分别运行，共通过 **56 项**。

| 脚本 | 通过 | 覆盖场景 |
| --- | ---: | --- |
| [test_core.py](../tests/test_core.py) | 28/28 | 命令行参数、分类、重名编号、保护路径、批次记录、内容校验、部分失败和撤销 |
| [test_gui.py](../tests/test_gui.py) | 23/23 | 窗口图标、长路径、确认与取消、预览后变化、占用冲突、恢复重试 |
| [test_locks.py](../tests/test_locks.py) | 5/5 | 桌面与命令行互斥、只读预览、其他目录并行、异常及进程终止后释放锁 |

### 重点回归场景

- **失败批次没有移动文件**。已有成功记录时，下一次整理在首个文件移动前失败，上一批仍可撤销。
- **文件大小和修改时间都未变化**。改变文件内容并恢复原修改时间，验证新版摘要能识别变化。测试包含仅修改 3 MiB 文件最后一个字节的情形。
- **批量往返**。整理 120 个测试文件再撤销，逐个核对文件内容。
- **部分中断**。检查已移动部分的撤销行为，以及恢复中断后重试时对已恢复文件的处理。

## 如何复测

在带 Tk 的 Windows 桌面环境中，从项目根目录打开 PowerShell。使用[构建说明](构建说明.txt)中的虚拟环境，或将下面的解释器替换为 `py -3.14`。源码测试只需标准库和 Tk。

```powershell
.\.venv\Scripts\python.exe -X utf8 -B tests/test_core.py
.\.venv\Scripts\python.exe -X utf8 -B tests/test_gui.py
.\.venv\Scripts\python.exe -X utf8 -B tests/test_locks.py
```

测试会在 `tests` 下创建临时目录，需要当前用户有写入权限。不要把项目放在程序禁止整理的系统目录中。界面测试会创建透明窗口，并模拟文件夹选择和确认操作。并发测试会启动子进程。

逐组检查 `Ran … tests`、`OK` 和退出码。若出现 `FAILED` 或异常，请记录失败用例和错误信息。公开日志前请遮盖用户名、真实路径和文件名。

## v0.1.0-beta 构建与界面检查

- 使用 PyInstaller 6.22.3 和 hooks-contrib 2026.11，按新目录结构打包成功。生成的 Windows EXE 产品版本为 `0.1.0-beta`。
- 用源码桌面版操作 6 个示例文件，保留目标目录中已有的同名照片。整理后核对顶层源文件已移走，撤销后核对 6 个文件内容及原有照片内容。
- 截图记录了[预览](../assets/screenshots/preview.png)、[整理完成](../assets/screenshots/sorted.png)和[撤销完成](../assets/screenshots/undo.png)。目录栏使用示例路径。

## v0.1.0-beta Windows x64 候选包验收

隔离构建路径后重新打包并复跑 56 项源码测试，全部通过。解压后启动 EXE，确认 6 个示例文件按预览移动并成功撤销，恢复后的内容与原始样本一致。已有同名照片、点文件和子目录中的文件均保持不变。

**暂缓分发 EXE 及包含它的压缩包。** 整理第 6 个样本时，360 发出勒索软件告警。操作随后完成，告警原因尚未确定。功能测试结果不能排除安全风险。本次只在本机验证，未覆盖跨机器共享目录、其他 Windows 环境、突然断电或公开下载后的校验。
