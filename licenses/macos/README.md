# FileSorter for macOS · 第三方声明 / Third-party notices

FileSorter 原创代码采用 [MIT 许可证](../../LICENSE)。下表对应 v0.2.0-beta 的 Universal 2 完整测试包，覆盖 Apple 芯片和 Intel。许可文本随应用放在 `Contents/Resources/Notices`，可在访达右键应用并选择“显示包内容”查看。

Original FileSorter code uses the [MIT license](../../LICENSE). The components below retain their own terms. In Finder, choose **Show Package Contents** and open `Contents/Resources/Notices`. Keep the entire directory with the app.

## 随包组件 / Bundled components

| 组件和版本 / Component | 许可和来源 / Terms and source |
| --- | --- |
| CPython 3.14.11 · Python.framework、标准库及扩展 | [Python 许可](Python.txt) · [标准库第三方声明](Python-acknowledgements.txt) · [上游版本](https://github.com/python/cpython/tree/v3.14.11) |
| Expat · pyexpat | [MIT](expat.txt) · [CPython 随附文本](https://github.com/python/cpython/blob/v3.14.11/Modules/expat/COPYING) |
| Tcl 9.0.5 / Tk 9.0.5 | [Tcl 条款](Tcl.txt) · [Tk 条款](Tk.txt) · [Tcl 来源](https://github.com/tcltk/tcl/blob/core-9-0-5/license.terms) · [Tk 来源](https://github.com/tcltk/tk/blob/core-9-0-5/license.terms) |
| PyObjC 13.1 · pyobjc-core、pyobjc-framework-Cocoa、pyobjc-framework-Security、pyobjc-framework-LocalAuthentication | [四个包共用的 MIT 文本](PyObjC.txt) · [PyObjC](https://pypi.org/project/pyobjc-core/13.1/) |
| OpenSSL 3.5.10 · libcrypto、libssl | [Apache 2.0](../OpenSSL.txt) · [OpenSSL 来源](https://github.com/openssl/openssl/tree/openssl-3.5.10) |
| Zstandard 1.6.0 · libzstd | [BSD](zstd.txt) · [Zstandard 来源](https://github.com/facebook/zstd/blob/v1.6.0/LICENSE) |
| libmpdec 4.0.1 · _decimal | [版权及许可](mpdecimal.txt) · [mpdecimal 源码包](https://www.bytereef.org/software/mpdecimal/releases/mpdecimal-4.0.1.tar.gz) |
| XZ Utils 5.2.3 · 仅 liblzma / liblzma only | [上游许可说明](xz.txt) · [XZ 来源](https://github.com/tukaani-project/xz/blob/v5.2.3/COPYING) |
| PyInstaller 6.22.3 · 引导程序和运行时 / bootloader and runtime | [许可及引导程序例外](../PyInstaller.txt) · [Apache 2.0](../OpenSSL.txt) · [PyInstaller 来源](https://github.com/pyinstaller/pyinstaller/blob/v6.22.3/COPYING.txt) |

### OpenSSL attribution

> Copyright (c) 1998-2026 The OpenSSL Project Authors
>
> Copyright (c) 1995-1998 Eric A. Young, Tim J. Hudson
>
> All rights reserved.

## 核对范围 / Scope

基准为[完整包构建记录](https://github.com/GinkgoCode/FileSorter/actions/runs/53131194356)中的 `FileSorter-macOS-universal2-full-ae64786.zip`。该归档早于本声明。重新构建后需复核实际组件和随附文本，校验值也会改变。

The reference build predates this notice. Its ZIP SHA-256 is `1d0c66719f5bcf8c8bda6c5760b752fbb2b54fbc9b3b7a31d4de80b46255bdfc`. Recheck the inventory for each distribution build.

macOS 提供系统框架以及此包引用的 libz、libbz2、libffi。构建环境的依赖清单还包括仅在打包时使用的工具。

The referenced system frameworks, libz, libbz2 and libffi are supplied by macOS. Build dependencies alone do not establish which libraries ship with the application.
