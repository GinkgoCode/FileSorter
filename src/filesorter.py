"""FileSorter — 在 Windows 上预览或整理指定目录的顶层文件。"""

import argparse
import sys
from functools import partial
from pathlib import Path

from core import history, integrity, organizer, recovery
from core.history import LEGACY_NOTICE, MAX_RECORD_BYTES, plan_bytes, save_plan
from core.organizer import MAX_RECORD_FILES, category
from core.recovery import finish_batch, interruption_message, record_interruption
from platforms import current_platform
from platforms.base import DirectoryBusy, FileIdentity


# Bind the shared operations once for both CLI and desktop callers.
platform = current_platform()
check_folder = platform.check_folder
check_directory = platform.check_directory
directory_id = platform.directory_id
directory_lock = platform.directory_lock
snapshot = partial(organizer.snapshot, platform)
fingerprint = partial(integrity.fingerprint, platform)
record = partial(history.record, platform)
read_record = partial(history.read_record, platform)
review = partial(recovery.review, platform)
begin_batch = partial(recovery.begin_batch, platform)


VERSION = "0.2.0-beta"
AUTHOR = "GinkgoCode"
PROJECT_URL = "https://github.com/GinkgoCode/FileSorter"
LICENSE_STATUS = "MIT（FileSorter）"
EXAMPLES = r"""示例
  python src/filesorter.py --version
  python src/filesorter.py .
  python src/filesorter.py "D:\下载" --dry-run
  python src/filesorter.py "D:\下载" --yes
  python src/filesorter.py "D:\下载" --undo
  python src/filesorter.py "D:\下载" --undo --yes"""


def preview(folder, exclude=()):
    # The CLI used to be a single script. Its imported sources must stay put too.
    entry = Path(__file__).resolve()
    scripts = {entry, entry.with_name("FileSorter.pyw"), *exclude}
    for package in ("core", "platforms"):
        if folder == entry.parent / package:
            scripts.update(folder.glob("*.py"))
    return organizer.preview(platform, folder, scripts)


def move_one(source, target, identity, guard):
    # v2/v3 records store identities as JSON arrays.
    guard.move_one(source, target, FileIdentity(*identity))


class Parser(argparse.ArgumentParser):
    def error(self, message):
        super().error(f"{message}\n{EXAMPLES}")


def main():
    parser = Parser(
        description="默认只预览顶层文件。跳过隐藏、系统、点开头文件、子目录、链接和本脚本。系统目录及盘符根目录不可选。",
        epilog=EXAMPLES,
        formatter_class=argparse.RawDescriptionHelpFormatter,
        allow_abbrev=False,
    )
    parser.add_argument("--version", action="version", version=f"FileSorter v{VERSION}",
                        help="显示版本号并退出")
    parser.add_argument("folder", metavar="目录", type=Path, help="要整理的文件夹")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="只读预览（默认行为）")
    mode.add_argument("--yes", action="store_true", help="实际执行整理或撤销。同一目录已有写入任务时退出")
    parser.add_argument("--undo", action="store_true", help="预览最近一批或中断后待恢复的文件。核对后加 --yes 才会移动。仅支持 v2、v3 记录")
    args = parser.parse_args()
    try:
        check_directory(args.folder)
        folder = args.folder.resolve(strict=True)
        if not folder.is_dir():
            parser.error(f"请选择文件夹，当前路径是文件：{folder}")
        if args.yes:
            with directory_lock(folder) as guard:
                run_cli(folder, args, guard)
        else:
            run_cli(folder, args)
    except DirectoryBusy as exc:
        parser.exit(1, f"{exc}\n")
    except (ValueError, RuntimeError) as exc:
        parser.exit(2, f"{exc}\n")
    except OSError as exc:
        parser.exit(2, f"请检查路径和访问权限，关闭占用文件的程序后重新预览。\n{exc}\n")


def run_cli(folder, args, guard=None):
    rows, identities, batch = review(folder, args.undo)
    if batch.legacy:
        print(LEGACY_NOTICE)
    if batch.recovery and rows:
        print(f"检测到未完成批次，记录 {batch.total} 个文件，待恢复 {len(rows)} 个。")
        if not args.undo:
            raise ValueError("已暂停新整理。请先使用 --undo 预览，核对文件位置后使用 --undo --yes 恢复。")
    elif batch.settled:
        print("上次中断的批次没有待恢复文件，仍可撤销之前的整理。")
    elif batch.recovery:
        print("上次恢复已全部到位，无需重复移动。")
    if not args.undo:
        rows = list(preview(folder))
    if args.yes and rows:
        guard.prepare(snapshot(folder, rows))
        log_path = begin_batch(batch, args.undo, guard)
        if not args.undo:
            log_path, entries = record(folder, rows, guard)
            identities = [entry[2] for entry in entries]

    action = "撤销" if args.undo else "整理"
    print(f"{'执行' if args.yes else '预览'}{action} | {folder}")
    if args.undo and not rows:
        print("没有需要恢复的文件。")
        return
    for moved, (source, target) in enumerate(rows):
        if args.yes:
            try:
                move_one(source, target, identities[moved], guard)
            except (OSError, ValueError) as exc:
                message = interruption_message(source, target, moved, args.undo, exc)
                if not args.undo:
                    try:
                        record_interruption(log_path, entries, moved, guard)
                    except (OSError, ValueError) as log_error:
                        sys.exit(f"{message}\n中断记录写入失败，请勿重复操作。请核对实际文件位置和备份。\n{log_error}")
                flag = " --undo" if args.undo or moved else ""
                sys.exit(f'{message}\n只读预览：py -3.14 src/filesorter.py "{folder}"{flag} --dry-run')
        print(f"{source.relative_to(folder)} -> {target.relative_to(folder)}")
    if args.yes:
        if rows:
            finish_batch(log_path, guard)
        print(f"已移动 {len(rows)} 个文件。")
    else:
        print(f"共 {len(rows)} 个文件，未做任何更改。")


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        if not stream.isatty():
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    main()
