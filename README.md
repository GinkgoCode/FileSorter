![FileSorter · Windows 文件整理助手](assets/banner.png)

**开发版 v0.2.0-beta（未发布）** · Windows x64 · macOS（Apple 芯片 / Intel，测试中） · [MIT 许可证](LICENSE)

[English](README.en.md) · [使用说明](docs/使用说明.md) · [测试记录](docs/testing.md) · [构建说明](docs/构建说明.txt)

[更新记录](CHANGELOG.md) · [贡献指南](CONTRIBUTING.md) · [MIT 许可证](LICENSE) · [第三方声明](THIRD_PARTY_NOTICES.md)

# FileSorter

下载文件夹里混着照片、表格和压缩包？选一个文件夹，FileSorter 会列出每个文件要去哪里。核对后再确认移动，之后还能撤销最近一次整理。

程序使用中文界面，在本机运行，无需联网。只整理所选文件夹的第一层，已有子文件夹里的文件留在原处。

本文介绍 v0.2.0-beta 开发版。已发布的 [v0.1.0-beta](https://github.com/GinkgoCode/FileSorter/releases/tag/v0.1.0-beta) 不支持下文的中断检测和 v3 记录。

## macOS 桌面版（测试中）

请使用 [feature/macos-support 分支](https://github.com/GinkgoCode/FileSorter/tree/feature/macos-support)的完整源码。安装带 Tk 的标准版 Python 3.14，在项目根目录打开终端运行以下命令。

```sh
python3.14 -m venv .venv
.venv/bin/python -m pip install --only-binary=:all: --require-hashes -r .github/ci/macos-requirements.txt
.venv/bin/python src/FileSorter.pyw
```

标题显示“文件整理助手”时，可预览、整理和撤销。只读预览包不能移动文件。请先在个人主目录下新建本地文件夹，用副本测试。Mac 使用本机用户密钥和 v4 记录，无法与 Windows 互相撤销。请查看 [Mac 使用与恢复说明](docs/macos.md)。

目前没有正式发布的 Mac 安装包。下文截图来自 Windows。

## Windows 源码启动

**当前仅提供源码，不提供 EXE。** 测试 Windows 候选版本时，360 在整理文件期间发出勒索软件告警，原因尚未确认。详见[测试记录](docs/testing.md)。请保留安全防护，先用文件副本测试。

在 Windows 上安装带 Tk 的 Python 3.14。下载并解压完整源码，或克隆仓库。在包含 `README.md` 的目录打开 PowerShell，运行以下命令即可打开图形界面，无需安装打包依赖。

```powershell
py -3.14 src/FileSorter.pyw
```

## 第一次整理

建议先用几个文件的副本试一遍。**整理会移动原文件**，重要资料请另行备份。

1. 点击 **选择文件夹**，等待分类预览。点击任意一行可查看完整路径。
2. 检查 **目标路径**。例如，已有 `图片\旅行照片.jpg` 时，新照片会改名为 `图片\旅行照片 (1).jpg`，原照片保留。
3. 点击 **开始整理**，在弹窗中确认。完成后，检查状态栏中的文件数量。

![整理前，旅行照片被标记为同名改名](assets/screenshots/preview.png)

[查看整理完成截图](assets/screenshots/sorted.png) · [查看撤销完成截图](assets/screenshots/undo.png)

## 需要撤销时

重新选择同一个文件夹，点击 **撤销上次整理**，核对恢复路径，再点击 **确认恢复** 并确认。请保留目录中的 `.filesorter` 记录。撤销只针对最近一批，恢复后会保留空文件夹。

如果文件已被修改、替换、移走，或者原位置被其他文件占用，程序会停止并提示检查。记录里没有文件副本，无法用它找回已删除的内容。

### 整理或恢复突然中断

重新选择**原来的顶层文件夹**。如果出现 **待恢复** 清单，先核对每一行的目标路径，再点 **确认恢复**。取消不会移动文件。若本次整理移动了 0 个文件，撤销可能指向上一批。

如果文件被占用，请保存并关闭相关文档后重新预览。如果记录损坏或位置不明，请保留现有文件和 `.filesorter`，对照独立备份核查。[查看中断处理和记录兼容性](docs/使用说明.md)

## 范围与限制

- 按扩展名分到图片、文档、视频、音频、压缩包和其他六类。详见[完整分类表](docs/使用说明.md)。
- Windows 跳过隐藏文件、系统文件、点开头的文件、符号链接和其他重解析点。盘符根目录、当前用户主目录和受保护的系统目录不可选。
- 桌面版预览会读取文件并计算 SHA-256。大文件较多时，请等待校验完成。
- Windows 每批最多 10,000 个文件，每份记录最大 4 MiB。开发版支持撤销 v2、v3 记录，拒绝缺少文件摘要的 v1 记录。请用当前开发版恢复它生成的 v3 记录。
- 同一台电脑上的 FileSorter 实例不能同时写入同一目录。其他软件和另一台电脑仍能修改文件。操作中断时，部分文件可能已经移动。

## Windows 命令行预览

也可以使用命令行。将示例路径换成自己的文件夹。以下两条命令都只预览。

```powershell
py -3.14 src/filesorter.py "D:\示例\下载" --dry-run
py -3.14 src/filesorter.py "D:\示例\下载" --undo
```

加上 `--yes` 会直接执行，命令行会重新扫描当前目录。请先阅读[命令行示例和中断处理](docs/使用说明.md)。自行打包请参考[构建说明](docs/构建说明.txt)。
