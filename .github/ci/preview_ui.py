"""Exercise the original preview entry with real Aqua and disposable local files."""
from pathlib import Path
import runpy
import sys
import tempfile
import time
from unittest.mock import patch

src = Path(__file__).resolve().parents[2] / "src"
sys.path.insert(0, str(src))
ui = runpy.run_path(str(src / "FileSorter.pyw"))
with patch.object(sys, "frozen", True, create=True):
    app = ui["create_desktop"]()


def snapshot(root):
    return {p.name: (p.stat().st_ino, p.stat().st_mtime_ns, p.read_bytes())
            for p in root.iterdir()}


try:
    app.deiconify()
    app.update()
    assert app.aqua and app.mac_flow is None and app.mac_preview_ready()
    with tempfile.TemporaryDirectory(prefix="FileSorter smoke ", dir=Path.home()) as tmp:
        root = Path(tmp)
        (root / "音乐 01.mp3").write_bytes(b"sample")
        (root / "notes.txt").write_bytes(b"notes")
        before = snapshot(root)
        errors = []
        app.report_callback_exception = lambda *args: errors.append(args)
        with patch.object(ui["filedialog"], "askdirectory", return_value=tmp), \
                patch.object(ui["messagebox"], "showerror") as error, \
                patch.object(ui["messagebox"], "askokcancel", return_value=False) as ask:
            for button in (app.choose, app.refresh):
                assert not button.instate(["disabled"])
                button.invoke()
                deadline = time.monotonic() + 15
                while app.busy and time.monotonic() < deadline:
                    app.update()
                    time.sleep(.01)
                app.update()
                assert not app.busy and not errors, errors
                error.assert_not_called()
                assert {row[1] for row in app.rows} == {"音频/音乐 01.mp3", "文档/notes.txt"}, app.rows
                assert app.start.instate(["disabled"]) and app.undo.instate(["disabled"])
                app.confirm()
                app.preview_undo()
                ask.assert_not_called()
                assert not app.busy and snapshot(root) == before
        print("PASS Aqua preview + refresh, organize/undo disabled, folder and files unchanged")
finally:
    app.destroy()
