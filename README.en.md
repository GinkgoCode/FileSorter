![FileSorter · Preview, sort and undo on Windows](assets/banner-en.png)

**v0.2.0-beta (unreleased)** · Windows x64 · macOS (Apple silicon and Intel, experimental) · [MIT license](LICENSE)

[简体中文](README.md) · [User guide (Chinese)](docs/使用说明.md) · [Test results (Chinese)](docs/testing.md)

[Changelog](CHANGELOG.md) · [Contributing](CONTRIBUTING.md) · [MIT license](LICENSE) · [Third-party notices](THIRD_PARTY_NOTICES.md)

# FileSorter

FileSorter organizes loose files in a local folder by extension. Preview each destination before moving anything, then undo the most recent batch if needed. Files already inside subfolders stay where they are.

FileSorter runs locally and works offline. The interface, command output and category folder names are in Chinese.

This guide covers the v0.2.0-beta development build. The published [v0.1.0-beta](https://github.com/GinkgoCode/FileSorter/releases/tag/v0.1.0-beta) predates the interruption checks and v3 records described below.

## macOS desktop testing

Use the complete [feature/macos-support branch](https://github.com/GinkgoCode/FileSorter/tree/feature/macos-support) and a standard Python 3.14 installation with Tk. Run these commands from the repository root.

```sh
python3.14 -m venv .venv
.venv/bin/python -m pip install --only-binary=:all: --require-hashes -r .github/ci/macos-requirements.txt
.venv/bin/python src/FileSorter.pyw
```

The desktop edition (文件整理助手) supports preview, sorting and undo. The separate preview build (只读预览) cannot move files. No Mac binary has been released. Test with copies in a local subfolder of your home directory. Avoid synced folders, network shares and external drives.

Undo needs both the folder’s `.filesorter` records (v4) and your private `~/Library/Application Support/FileSorter/history.key`. Keep both in place and never share the key. Windows and Mac histories are incompatible. See the [Mac guide in Chinese](docs/macos.md). Screenshots below show Windows.

## Windows setup

**Source only. No EXE is distributed.** During a test of the packaged Windows build, 360 displayed a ransomware alert while files were being moved. The cause remains unresolved. Keep security protections enabled. See the [test record](docs/testing.md).

Install Python 3.14 with Tk on Windows. Clone the repository or extract the complete source archive. Open PowerShell in the folder containing `README.md` and run the following command to launch the GUI. No packaging dependencies are needed.

```powershell
py -3.14 src/FileSorter.pyw
```

## Try it with copies

Try a folder with copies of a few files first. **Sorting moves the originals.** Keep a separate backup of important files.

1. Click **选择文件夹** (Choose folder). Click any preview row to inspect both full paths.
2. Check **目标路径** (Destination). If `图片\旅行照片.jpg` already exists, the incoming photo becomes `图片\旅行照片 (1).jpg`. The existing photo stays intact.
3. Click **开始整理** (Sort) and confirm. Check the number of moved files in the status line.

![Preview showing a filename collision in the second row](assets/screenshots/preview.png)

[After sorting](assets/screenshots/sorted.png) · [After undo](assets/screenshots/undo.png)

## Undo a batch

Select the same folder, click **撤销上次整理** (Preview undo), check the paths, then click **确认恢复** (Restore) and confirm. Keep the `.filesorter` directory. Its records contain filenames, relative destinations and file fingerprints, but no backup copies. Undo covers only the latest batch and leaves empty folders in place.

If a file changed, disappeared, was replaced or has another file occupying its original location, check the reported path before retrying. An interrupted operation can leave some files already moved.

### After an interruption

Select the **original top-level folder** again. If you see **待恢复** (Pending restore), review each destination before clicking **确认恢复** (Restore). Canceling leaves all files in place. If the interrupted sort moved zero files, Undo may refer to the previous batch.

If a file is in use, save your work, close the document and preview again. If a record is damaged or the locations are unclear, keep all files and the `.filesorter` directory intact. Compare both locations with a separate backup before making changes.

## Scope and limits

- Only top-level files are sorted. Destinations are 图片 (images), 文档 (documents), 视频 (videos), 音频 (audio), 压缩包 (archives) and 其他 (other).
- On Windows, FileSorter skips hidden files, system files, dotfiles, symbolic links and other reparse points. It rejects drive roots, the current user's home directory and protected system locations.
- Desktop previews read file contents to compute SHA-256 hashes. Large folders can take time.
- On Windows, a batch can contain up to 10,000 files. Each record must fit within 4 MiB. This build supports v2 and v3 records and rejects v1 records because they lack file hashes. Use this development build to undo a batch it saved in v3 format.
- FileSorter prevents simultaneous writes to the same folder by its own instances on one PC. Other applications or computers can still change files.

## Windows command-line previews

For the CLI, replace the sample path with your own. Both commands below are read-only previews.

```powershell
py -3.14 src/filesorter.py "D:\Example\Downloads" --dry-run
py -3.14 src/filesorter.py "D:\Example\Downloads" --undo
```

Adding `--yes` executes immediately using a fresh scan. A previous preview does not freeze the file list. When recovery is pending, preview with `--undo` first. Use `--undo --yes` only after checking the paths. See the [build instructions](docs/构建说明.txt) for the Windows packaging commands.
