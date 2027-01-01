# FileSorter 第三方声明 / Third-party notices

**macOS v0.2.0-beta** · [Mac 组件、版本和许可文本 / Mac inventory and licenses](licenses/macos/README.md)

## Windows x64 · 0.1.0-beta

FileSorter 原创部分采用 [MIT 许可证](LICENSE)。以下第三方组件和随附许可文本保留各自的版权及条款。此清单对应 0.1.0-beta 的 Windows x64 候选发布包。

The MIT license covers original FileSorter material. Third-party components retain their own terms. This inventory covers the Windows x64 release candidate for 0.1.0-beta. Keep the accompanying `licenses/` directory with these notices.

## Python 与图形界面 / Python and GUI

| 组件 | 随附文本与说明 |
| --- | --- |
| CPython 3.14.6、标准库及 Windows 扩展 | [Python Windows 发行版许可全文](licenses/Python.txt)，含 PSF 许可、历史条款、Windows 附加条件，以及 bzip2、libffi 和 Zstandard 声明。 |
| Tcl 8.6.15 | [Tcl license.terms](licenses/Tcl.txt) |
| Tk 8.6.15 | [Tk license.terms](licenses/Tk.txt) |

## 原生依赖 / Native dependencies

| 组件 | 用途与随附文本 |
| --- | --- |
| OpenSSL 3.5.7 | Python 的哈希和 SSL 扩展使用的库。[Apache License 2.0](licenses/OpenSSL.txt) |
| libmpdec 4.0.0 | 十进制运算扩展。[版权声明及条款](licenses/mpdecimal.txt) |
| XZ Utils 5.2.5 中的 liblzma | LZMA 压缩扩展。[该版本的许可说明](licenses/xz.txt)涉及整个上游项目，本条仅对应 liblzma。 |
| zlib-ng 2.2.4 | Python 的 zlib 模块。[许可文本](licenses/zlib-ng.txt) |
| zlib 1.3.1 | 独立的 `zlib1.dll`，Copyright 1995–2024 Jean-loup Gailly and Mark Adler。[许可文本](licenses/zlib.txt) |

OpenSSL attribution

> Copyright (c) 1998-2026 The OpenSSL Project Authors  
> Copyright (c) 1995-1998 Eric A. Young, Tim J. Hudson  
> All rights reserved.

## 打包工具 / Packaging

PyInstaller 6.22.3 提供引导程序、加载器和运行时钩子。[PyInstaller 许可文本](licenses/PyInstaller.txt)列明 GPL 引导程序例外及采用 Apache 2.0 的运行时文件。[Apache 2.0 全文](licenses/OpenSSL.txt)亦适用于这些 Apache 2.0 文件。

源码根目录的 `requirements-dev.txt` 记录打包环境，包括 pyinstaller-hooks-contrib 2026.11。构建工具的安装清单与 EXE 内实际包含的模块范围不同。

## Microsoft 运行库 / Microsoft runtime

本包包含 Python Windows 发行版提供的 `VCRUNTIME140.dll`。通用 C 运行库由系统提供，包内没有 `ucrtbase.dll` 或 `api-ms-win-*.dll`。Microsoft 代码适用其自身条款。请阅读 [Python Windows 发行版许可](licenses/Python.txt) 中的 “Additional Conditions for this Windows binary build” 和 [Microsoft UCRT 部署说明](https://learn.microsoft.com/en-us/cpp/windows/universal-crt-deployment)。

This build includes VCRUNTIME140.dll from the Windows Python distribution and relies on the system Universal CRT. See the Windows-specific conditions in [Python's license file](licenses/Python.txt).

## 版本核对来源 / References

- [CPython 3.14.6 Windows 构建依赖](https://github.com/python/cpython/blob/v3.14.6/PCbuild/get_externals.bat)
- [Tcl 8.6.15](https://github.com/tcltk/tcl/blob/core-8-6-15/license.terms) 和 [OpenSSL 3.5.7](https://github.com/openssl/openssl/blob/openssl-3.5.7/README.md)
- [PyInstaller 许可说明](https://pyinstaller.org/en/stable/license.html)

Python、Tk 和 PyInstaller 的许可文本取自实际构建环境。其余文本取自相应上游版本。
