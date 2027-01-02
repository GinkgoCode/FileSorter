![FileSorter 文件整理助手，适用于 Windows 和 macOS](assets/banner.png)

[![预发布版 v0.2.0-beta](https://img.shields.io/badge/release-v0.2.0--beta-6554C0)](https://github.com/GinkgoCode/FileSorter/releases/tag/v0.2.0-beta)
[![Windows x64](https://img.shields.io/badge/Windows-x64-1267C4)](docs/使用说明.md)
[![macOS Apple 芯片与 Intel](https://img.shields.io/badge/macOS-Apple%20Silicon%20%2F%20Intel-343C50)](docs/macos.md)
[![主分支跨平台测试](https://github.com/GinkgoCode/FileSorter/actions/workflows/platform-tests.yml/badge.svg?branch=main)](https://github.com/GinkgoCode/FileSorter/actions/workflows/platform-tests.yml?query=branch%3Amain)
[![MIT 许可证](https://img.shields.io/badge/license-MIT-117864)](LICENSE)

**简体中文** · [English](README.en.md)<br/>
[下载与安装](#下载与安装) · [快速上手](#快速上手) · [撤销与恢复](#撤销与恢复)

# FileSorter

下载文件夹里混着照片、表格和压缩包？用 FileSorter 选中这个文件夹，先看每个文件将移到哪里，确认后再整理。已有子文件夹里的内容保持原位。

- **按类型归类**　根据扩展名，把顶层文件分到图片、文档、视频、音频、压缩包和其他六类。
- **保留同名文件**　如果目标位置已有 `旅行照片.jpg`，新照片会自动改名为 `旅行照片 (1).jpg`。预览时就能看到新名字。
- **撤销最近一批**　重启后也能查看恢复清单。文件内容发生变化或原位置被占用时，程序会停止并提示检查。

界面为中文。整理和撤销都在本机完成，无需联网。

## 下载与安装

**[下载 Mac 应用 ZIP](https://github.com/GinkgoCode/FileSorter/releases/download/v0.2.0-beta/FileSorter-v0.2.0-beta-macOS-universal2.zip)** · [SHA-256 校验文件](https://github.com/GinkgoCode/FileSorter/releases/download/v0.2.0-beta/FileSorter-v0.2.0-beta-macOS-universal2.zip.sha256) · **[下载 Windows / macOS 源码 ZIP](https://github.com/GinkgoCode/FileSorter/archive/refs/tags/v0.2.0-beta.zip)**

[v0.2.0-beta 发布说明](https://github.com/GinkgoCode/FileSorter/releases/tag/v0.2.0-beta) · [跨平台测试结果](https://github.com/GinkgoCode/FileSorter/actions/runs/53161397013)

| 平台 | 可用功能 | 使用指南 |
| --- | --- | --- |
| Windows x64 | 桌面版与命令行，支持预览、整理和撤销 | [Windows 使用说明](docs/使用说明.md) |
| macOS · Apple 芯片 / Intel | 通用桌面版，支持预览、整理和撤销 | [Mac 使用说明](docs/macos.md) |

**Mac 用户**可直接解压 Mac 应用 ZIP，双击 `FileSorter.app`，无需另装 Python。**Windows 用户**请下载源码 ZIP，本版不提供 EXE。

> [!WARNING]
> **Mac** 应用仅使用临时签名（ad hoc），没有 Developer ID 分发签名，也未经 Apple 公证。macOS 可能阻止启动。请保留系统防护，也可[从源码运行](#macos)。
>
> **Windows** 候选 EXE 曾在移动文件时触发 360 勒索软件告警，原因尚未确认。请保留安全防护。[查看测试记录](docs/testing.md)
>
> **整理会移动原文件。** 请先备份重要资料，用副本试一次。

## 从源码运行

### Windows

安装带 Tk 的 Python 3.14，解压源码 ZIP。在包含 `README.md` 的文件夹中打开 PowerShell，运行以下命令。

```powershell
py -3.14 src/FileSorter.pyw
```

### macOS

安装带 Tk 的 Python 3.14，解压源码 ZIP。在包含 `README.md` 的文件夹中打开终端，依次运行以下命令。首次安装依赖需要联网，之后只需运行最后一行。

```sh
python3.14 -m venv .venv
.venv/bin/python -m pip install --only-binary=:all: --require-hashes -r .github/ci/macos-requirements.txt
.venv/bin/python src/FileSorter.pyw
```

请在个人主目录下选择普通本地子文件夹，避开 iCloud、其他同步目录、网络共享和外接盘。窗口标题为“文件整理助手”时可以整理和撤销。“只读预览”版只能查看分类结果。

Mac 通用版已在 macOS 15.8.3 和 26.7.3 的 Apple 芯片及 Intel 环境中[验证启动](https://github.com/GinkgoCode/FileSorter/actions/runs/53155768908)。更早系统的兼容性尚未确认。

## 快速上手

1. 在空文件夹里放几份文件副本。点击 **选择文件夹**，等分类预览完成。
2. 核对 **目标路径** 和 **状态**。点击任意一行可查看完整路径，留意标有“同名改名”的文件。
3. 点击 **开始整理**，在弹窗中确认。完成后检查已移动的数量和分类文件夹。

![Windows 桌面版预览，旅行照片因目标位置已有同名文件而自动编号](assets/screenshots/preview.png)

[查看整理结果](assets/screenshots/sorted.png) · [查看撤销结果](assets/screenshots/undo.png) · 截图来自 Windows 桌面版

## 撤销与恢复

重新选择**原来的顶层文件夹**，点击 **撤销上次整理**。核对每条恢复路径，再点击 **确认恢复** 并确认。恢复后会保留空的分类文件夹。

请保留整理目录中的 `.filesorter`。它保存操作记录和文件摘要，不含文件备份，无法找回已删除的内容。

| 遇到的情况 | 建议操作 |
| --- | --- |
| 提示文件已变化、被替换或移走 | 保留现有文件，对照备份检查。不要为通过校验而反复修改文件。 |
| 原位置已被占用 | 先核对两份文件，妥善保存占用原位置的文件，再重新预览。 |
| 整理或恢复中断 | 重新选择原目录。若出现“待恢复”清单，逐项核对后再确认。取消不会移动文件。若本次移动了 0 个文件，撤销可能指向上一批。 |
| 文件被占用或记录损坏 | 保存并关闭占用文件的程序后重试。若记录损坏，请保留文件和记录，对照备份核查。 |

**Mac 用户**还需保留 `~/Library/Application Support/FileSorter/history.key`。请勿删除、替换或分享此密钥。Mac 使用 v4 记录，请在原 Mac 的原账户中恢复。Windows 和 macOS 不能互相撤销。

<details>
<summary>查看目录限制与记录兼容性</summary>

- 桌面版预览会读取文件并计算 SHA-256。大文件较多时，请等待校验完成。
- 同一台电脑的多个 FileSorter 实例不能同时写入同一目录。其他软件或其他电脑仍可能修改文件。
- Windows 会跳过隐藏文件、系统文件、点开头的文件、符号链接和其他重解析点。不能选择盘符根目录、用户主目录或受保护的系统目录。
- Windows 每批最多 10,000 个文件，单份记录最大 4 MiB。v0.2.0-beta 支持撤销 v2、v3 记录，拒绝缺少文件摘要的 v1 记录。请用生成 v3 记录的版本恢复该批文件。
- 更多细节见 [Windows 分类与恢复说明](docs/使用说明.md)和 [Mac 目录与恢复说明](docs/macos.md)。

</details>

<details>
<summary>使用 Windows 命令行预览</summary>

将示例路径换成自己的文件夹。第一条命令预览分类，第二条预览撤销。

```powershell
py -3.14 src/filesorter.py "D:\示例\下载" --dry-run
py -3.14 src/filesorter.py "D:\示例\下载" --undo
```

加上 `--yes` 会直接执行。命令行会重新扫描当前目录，预览后文件列表仍可能变化。请先阅读[命令行示例和中断处理](docs/使用说明.md)。

</details>

## 项目资料

[更新记录](CHANGELOG.md) · [测试记录](docs/testing.md) · [构建说明](docs/构建说明.txt) · [贡献指南](CONTRIBUTING.md) · [MIT 许可证](LICENSE) · [第三方声明](THIRD_PARTY_NOTICES.md)
