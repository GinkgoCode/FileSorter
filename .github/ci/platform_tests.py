"""Run each suite in its own interpreter. A missing GUI is not a passing test."""
import os
from pathlib import Path
import platform
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
PYTHON = [sys.executable, "-I", "-B", "-X", "utf8"]
# Minimum counts from the local regression suites, including macOS-only cases.
SUITES = {
    "Windows": [("test_locks.py", 17), ("test_core.py", 47), ("windows", 34)],
    "macOS": [("macos", 84)],
}
GUI = {"Windows": ("test_gui.py", 32), "macOS": ("test_macos_gui.py", 31)}
PROBE = """
import sys
import tkinter as tk
root = tk.Tk()
root.withdraw()
try:
    system = root.tk.call("tk", "windowingsystem")
    print("Tk:", root.tk.call("info", "patchlevel"), system)
    if system != sys.argv[1]:
        raise SystemExit("Unexpected Tk window system")
finally:
    root.destroy()
"""


def report(line):
    print(line, flush=True)
    if path := os.getenv("GITHUB_STEP_SUMMARY"):
        with open(path, "a", encoding="utf-8") as stream:
            print(line, file=stream)


def run_suite(name, minimum):
    args = [f"tests/{name}"] if name.endswith(".py") else [
        "-m", "unittest", "discover", "-v", "-s", f"tests/{name}"
    ]
    print(f"::group::{name}", flush=True)
    try:
        result = subprocess.run(PYTHON + args, cwd=ROOT, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, encoding="utf-8",
                                errors="replace", timeout=150)
        print(result.stdout, end="", flush=True)
        print(result.stderr, end="", flush=True)
    except subprocess.TimeoutExpired:
        report(f"- {name} — 超时，未完成")
        return False
    finally:
        print("::endgroup::", flush=True)

    # unittest writes its summary to stderr. Buffered application logs use stdout.
    # A skipped test or expected failure changes the final line from plain OK.
    counts = re.findall(r"^Ran (\d+) tests? in ", result.stderr, re.MULTILINE)
    count = int(counts[0]) if len(counts) == 1 else 0
    passed = (result.returncode == 0 and count >= minimum
              and result.stderr.strip().splitlines()[-1:] == ["OK"])
    status = "通过" if passed else "未通过，请检查失败、跳过或缺失的用例"
    report(f"- {name} — {status}（运行 {count}，至少需要 {minimum}）")
    return passed


def main(system, arch):
    machine = platform.machine().lower()
    actual = {"amd64": "x64", "x86_64": "x64", "arm64": "arm64"}.get(machine)
    report(f"### {system} · {machine} · Python {platform.python_version()}")
    if (sys.platform != {"Windows": "win32", "macOS": "darwin"}[system]
            or actual != arch or sys.version_info[:2] != (3, 14)):
        report("- 环境不匹配，未执行测试")
        return 1

    results = [run_suite(name, minimum)
               for name, minimum in [("common", 56), *SUITES[system]]]
    backend = "aqua" if system == "macOS" else "win32"
    try:
        subprocess.run(PYTHON + ["-c", PROBE, backend], cwd=ROOT, check=True, timeout=30)
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
        report(f"- 界面未验证，{backend} 窗口初始化失败或超时，需要人工复核")
        return 1
    results.append(run_suite(*GUI[system]))
    return 0 if all(results) else 1


if __name__ == "__main__":
    raise SystemExit(main(*sys.argv[1:]))
