![FileSorter for Windows and macOS](assets/banner-en.png)

[![Pre-release v0.2.0-beta](https://img.shields.io/badge/release-v0.2.0--beta-6554C0)](https://github.com/GinkgoCode/FileSorter/releases/tag/v0.2.0-beta)
[![Windows x64](https://img.shields.io/badge/Windows-x64-1267C4)](docs/使用说明.md)
[![macOS on Apple silicon and Intel](https://img.shields.io/badge/macOS-Apple%20Silicon%20%2F%20Intel-343C50)](docs/macos.md)
[![Main branch platform tests](https://github.com/GinkgoCode/FileSorter/actions/workflows/platform-tests.yml/badge.svg?branch=main)](https://github.com/GinkgoCode/FileSorter/actions/workflows/platform-tests.yml?query=branch%3Amain)
[![MIT license](https://img.shields.io/badge/license-MIT-117864)](LICENSE)

[简体中文](README.md) · **English**<br/>
[Setup](#download-and-setup) · [Quick start](#quick-start) · [Undo](#undo-and-recovery)

# FileSorter

Got photos, spreadsheets and ZIP files mixed together in Downloads? Choose a folder to see where each file will go before you move anything. FileSorter leaves the contents of existing subfolders in place.

- **Sort by type.** FileSorter groups top-level files by extension into 图片 (images), 文档 (documents), 视频 (videos), 音频 (audio), 压缩包 (archives) and 其他 (other).
- **Keep both files.** If the destination already contains `Beach.jpg`, the preview shows the incoming file as `Beach (1).jpg`. The original stays intact.
- **Undo the latest batch.** You can preview a restore even after restarting the app. If a file has changed or its original path is occupied, FileSorter stops and tells you what to check.

Sorting and undo work offline. The interface, command output and category names are in Chinese. The steps below pair the on-screen labels with English translations.

## Download and setup

**[Download the Mac app ZIP](https://github.com/GinkgoCode/FileSorter/releases/download/v0.2.0-beta/FileSorter-v0.2.0-beta-macOS-universal2.zip)** · [SHA-256 checksum](https://github.com/GinkgoCode/FileSorter/releases/download/v0.2.0-beta/FileSorter-v0.2.0-beta-macOS-universal2.zip.sha256) · **[Download source ZIP for Windows / macOS](https://github.com/GinkgoCode/FileSorter/archive/refs/tags/v0.2.0-beta.zip)**

[v0.2.0-beta release notes](https://github.com/GinkgoCode/FileSorter/releases/tag/v0.2.0-beta) · [Cross-platform test results](https://github.com/GinkgoCode/FileSorter/actions/runs/53161397013)

| Platform | Preview, sort and undo | Guides in Chinese |
| --- | --- | --- |
| Windows x64 | Desktop and command line | [Windows guide](docs/使用说明.md) |
| macOS on Apple silicon or Intel | Universal 2 desktop app | [Mac guide](docs/macos.md) |

**Mac users** can unzip the Mac app and double-click `FileSorter.app`. Python is bundled. **Windows users** should download the source ZIP. This release does not include a Windows EXE.

> [!WARNING]
> **Mac** — The app has an ad hoc signature only. It lacks Developer ID signing and Apple notarization, so macOS may block it. Keep system protections enabled. You can also [run from source](#macos).
>
> **Windows** — During a test of a Windows EXE, 360 displayed a ransomware alert while FileSorter was moving files. The cause remains unresolved. Keep security protections enabled. [Read the test record in Chinese](docs/testing.md).
>
> **Sorting moves the original files.** Back up important data and try the app with copies first.

## Run from source

### Windows

Install Python 3.14 with Tk and extract the entire source ZIP. Open PowerShell in the folder containing `README.md` and run the following command.

```powershell
py -3.14 src/FileSorter.pyw
```

### macOS

Install Python 3.14 with Tk and extract the entire source ZIP. Open Terminal in the folder containing `README.md` and run these commands. Installing the dependencies requires internet access. For subsequent launches, run only the last command from the same folder.

```sh
python3.14 -m venv .venv
.venv/bin/python -m pip install --only-binary=:all: --require-hashes -r .github/ci/macos-requirements.txt
.venv/bin/python src/FileSorter.pyw
```

Choose a local subfolder of your home directory. Avoid iCloud, other synced folders, network shares and external drives. Look for **文件整理助手** (File Organizer) in the window title. The separate **只读预览** (Read-only Preview) build cannot move files.

The Universal 2 app [launched successfully](https://github.com/GinkgoCode/FileSorter/actions/runs/53155768908) on both Apple silicon and Intel running macOS 15.8.3 and 26.7.3. Earlier versions remain unverified.

## Quick start

1. Copy a few sample files into an empty folder. Click **选择文件夹** (Choose Folder), select that folder and wait for the preview.
2. Review **目标路径** (Destination) and **状态** (Status). Click a row to see the full paths. Look for **同名改名** (Renamed to avoid a conflict).
3. Click **开始整理** (Start Sorting) and confirm. Check the number of files moved and the contents of each category folder.

![Windows preview showing a numbered filename for a photo whose name is already taken](assets/screenshots/preview.png)

[After sorting](assets/screenshots/sorted.png) · [After undo](assets/screenshots/undo.png) · Screenshots from Windows

## Undo and recovery

Select the **original top-level folder** again. Click **撤销上次整理** (Undo Last Sort), check the restore paths, then click **确认恢复** (Confirm Restore) and confirm. Empty category folders remain in place.

Keep the hidden `.filesorter` directory in the folder you sorted. It contains operation records and file fingerprints. It holds no backup copies and cannot recover deleted files.

| What happened | What to do |
| --- | --- |
| A file changed, was replaced or moved | Keep the current files and compare them with a backup. Avoid editing a file just to pass the check. |
| The original path is occupied | Inspect both files. Keep the occupying file somewhere safe before previewing again. |
| Sorting or recovery stopped midway | Reselect the original folder. Review **待恢复** (Pending Restore) entries before confirming. Canceling moves nothing. If the interrupted sort moved zero files, Undo may refer to the previous batch. |
| A file is in use or a record is damaged | Save your work and close the app using the file before retrying. If a record is damaged, keep all files and records intact and check your backup. |

**On Mac**, also keep `~/Library/Application Support/FileSorter/history.key` in place. Never delete, replace or share this key. Mac uses v4 records. Restore files on the original Mac under the same account. Windows and Mac cannot undo each other’s batches.

<details>
<summary>Folder restrictions and record compatibility</summary>

- Desktop previews read files to calculate SHA-256 hashes. Large files can take time.
- FileSorter prevents multiple instances on one computer from writing to the same folder at once. Other apps and computers can still change files.
- Windows skips hidden files, system files, dotfiles, symbolic links and other reparse points. Drive roots, your home directory and protected system folders are off limits.
- On Windows, a batch can contain up to 10,000 files. Each record must fit within 4 MiB. Version 0.2.0-beta supports v2 and v3 records and rejects v1 records because they lack file hashes. Use the build that created a v3 record to restore its files.
- See the [Windows guide](docs/使用说明.md) and [Mac guide](docs/macos.md) for details in Chinese.

</details>

<details>
<summary>Windows command-line previews</summary>

Replace the sample path with your own. The first command previews sorting and the second previews undo. Neither moves files.

```powershell
py -3.14 src/filesorter.py "D:\Example\Downloads" --dry-run
py -3.14 src/filesorter.py "D:\Example\Downloads" --undo
```

Adding `--yes` executes immediately. The CLI scans the folder again, so the file list may have changed since your preview. Review the [CLI and recovery guide in Chinese](docs/使用说明.md) first.

</details>

## Project resources

[Changelog](CHANGELOG.md) · [Test records](docs/testing.md) · [Build instructions](docs/构建说明.txt) · [Contributing](CONTRIBUTING.md) · [MIT license](LICENSE) · [Third-party notices](THIRD_PARTY_NOTICES.md)
