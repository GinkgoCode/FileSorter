# 在 Mac 上使用 FileSorter

[返回主页](../README.md) · [测试范围](testing.md)

## 下载与打开

[下载 Mac 通用版 ZIP](https://github.com/GinkgoCode/FileSorter/releases/download/v0.2.0-beta/FileSorter-v0.2.0-beta-macOS-universal2.zip) · [下载 SHA-256 校验文件](https://github.com/GinkgoCode/FileSorter/releases/download/v0.2.0-beta/FileSorter-v0.2.0-beta-macOS-universal2.zip.sha256) · [查看发布说明](https://github.com/GinkgoCode/FileSorter/releases/tag/v0.2.0-beta)

Apple 芯片和 Intel 共用同一个应用。Mac 版仅提供图形界面，已包含 Python。

> 应用仅使用临时签名（ad hoc），没有 Developer ID 分发签名，也未经 Apple 公证。若 macOS 阻止打开，请保留系统防护。也可下载[源码 ZIP](https://github.com/GinkgoCode/FileSorter/archive/refs/tags/v0.2.0-beta.zip)，按[源码启动步骤](../README.md#macos)运行。

1. 将 ZIP 和校验文件放在同一文件夹，保留原文件名。若两者都在“下载”中，可在终端运行以下命令。

   ```sh
   cd ~/Downloads && shasum -a 256 -c FileSorter-v0.2.0-beta-macOS-universal2.zip.sha256
   ```

2. 确认输出中对应的 ZIP 显示 `OK`。校验失败时请勿打开，先核对文件名和下载来源。
3. 在访达中双击 ZIP 解压，再双击 `FileSorter.app`。访达可能将应用名显示为 `FileSorter`。

## 先看窗口标题

- **文件整理助手** 支持预览、整理和撤销。通用版 ZIP 和直接运行桌面源码都使用这一模式。
- **只读预览** 只显示分类结果。“开始整理”不可用，修改文件夹权限也不会启用它。

## 第一次整理

1. 在访达按 `⇧⌘H` 打开个人主目录，再按 `⇧⌘N` 新建一个本地测试文件夹。复制几份样本进去，重要文件另行备份。
2. 在 FileSorter 点“选择文件夹”，选中测试文件夹。仅整理第一层文件。若“文档”中已有同名 PDF，预览会为新文件加上 ` (1)` 等编号。
3. 核对目标路径，点“开始整理”并确认。完成后在访达核对文件。
4. 要撤销最近一批，请选回原文件夹，点“撤销上次整理”。核对恢复路径，再点“确认恢复”并确认。恢复后会保留空的分类文件夹。

请选择当前账户在 `/Users` 下的主目录中的普通子文件夹。避开 iCloud、其他同步目录、外接盘、网络共享和应用程序包。程序会检查路径和卷属性，跳过隐藏文件、符号链接等项目。请勿依赖程序识别所有同步服务。

## 无法撤销时

如果提示“文件已发生变化”，先保留修改后的文件，核对原位置和备份。不要为了通过检查而反复改写文件。整理或恢复中断时，重新选择原文件夹，检查待恢复清单后再决定是否确认。

撤销需要同时保留以下两项。

- 整理目录中的隐藏文件夹 `.filesorter` 保存 v4 批次记录，不包含文件备份。
- `~/Library/Application Support/FileSorter/history.key` 是当前用户的本地校验密钥。不要删除、替换或上传，也不要将它附在问题报告中。缺少密钥时，旧记录可能无法恢复。

请在原 Mac 的原账户中恢复。Windows 与 macOS 不能互相撤销。此版本无需钥匙串授权或付费开发者账户。

## 在 Mac 上构建测试包

在干净的源码目录中使用带 Tk 的标准版 Universal 2 Python 3.14。以下命令从仓库根目录运行。

```sh
python3.14 -m venv .venv
.venv/bin/python -m pip install -r packaging/requirements-macos.txt
.venv/bin/python -I -m PyInstaller --clean packaging/FileSorter-macOS.spec -- --full
```

以上命令构建完整桌面版。省略末尾的 `-- --full` 会构建只读预览版。这个选项只在打包时生效。测试包使用本地签名（ad hoc），尚未使用 Developer ID 分发签名，也未经过 Apple 公证。请保留系统安全设置。
