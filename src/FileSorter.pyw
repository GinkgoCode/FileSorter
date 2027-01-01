"""FileSorter desktop client."""
import sys
from pathlib import Path
from queue import Queue, Empty
from threading import Thread
import filesorter as core
from platforms.base import MoveUncertain
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from tkinter.font import Font, families, nametofont

IS_MAC = sys.platform == "darwin"

BLUE, INK, GRAY = "#095af5", "#162033", "#536074"
BG, LINE = "#f7f9fc", "#d4dce7"
ICONS = {
    "图片": ("#2383ef", "▴"), "文档": ("#e74445", "P"),
    "视频": ("#8057eb", "▶"), "音频": ("#10ae72", "♫"),
    "压缩包": ("#df9404", "Z"), "其他": ("#77879b", "≡"),
}
EXCLUDED = {Path(__file__).resolve(), Path(sys.executable).resolve()}
APP_DIR = Path(__file__).resolve().parent
RESOURCE_DIR = APP_DIR if getattr(sys, "frozen", False) else APP_DIR.parent / "packaging"
ICON_FILE = RESOURCE_DIR / "FileSorter.ico"


def install_icons(window):
    """Load the ICO through Windows, including PNG-compressed sizes Tk may skip."""
    if IS_MAC or sys.platform != "win32":
        return []
    import ctypes
    from ctypes import wintypes
    user = ctypes.WinDLL("user32", use_last_error=True)
    user.GetParent.argtypes = [wintypes.HWND]
    user.GetParent.restype = wintypes.HWND
    user.LoadImageW.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT,
                                ctypes.c_int, ctypes.c_int, wintypes.UINT]
    user.LoadImageW.restype = wintypes.HANDLE
    user.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    user.SendMessageW.restype = ctypes.c_ssize_t
    handles = []
    for metric in (49, 11):  # SM_CXSMICON, SM_CXICON
        side = user.GetSystemMetrics(metric)
        icon = user.LoadImageW(None, str(ICON_FILE), 1, side, side, 0x10)
        if not icon:
            break
        handles.append(icon)

    def apply(event):
        if event.widget is window:
            hwnd = user.GetParent(window.winfo_id())
            for kind, icon in enumerate(handles):
                user.SendMessageW(hwnd, 0x0080, kind, icon)  # WM_SETICON

    def release(event):
        if event.widget is window:
            for icon in handles:
                user.DestroyIcon(wintypes.HICON(icon))
            handles.clear()

    window.bind("<Map>", apply, add="+")
    window.bind("<Destroy>", release, add="+")
    return handles


def inspect_folder(folder, undo):
    core.check_directory(folder)
    initial = core.directory_id(folder)
    pairs, identities, batch = core.review(folder, undo)
    if not undo and not batch.remaining:
        pairs, identities = inspect_files(folder)
    directories = core.snapshot(folder, pairs)
    if directories[folder] != initial:
        raise ValueError("整理目录已变化，请重新预览。")
    return pairs, identities, directories, batch


def inspect_files(folder):
    pairs = list(core.preview(folder, EXCLUDED))
    identities = []
    for source, _ in pairs:
        identity = core.fingerprint(source)
        if identity is None:
            raise ValueError(f"文件已消失，请重新预览：{source}")
        identities.append(identity)
    return pairs, identities


def execute(folder, undo, plan, notify):
    with core.directory_lock(folder) as guard:
        return execute_locked(folder, undo, plan, notify, guard)


def execute_locked(folder, undo, plan, notify, guard):
    pairs, ids, directories, batch = plan
    guard.prepare(directories)
    core.check_directory(folder)
    # record() verifies every content digest before writing the batch.
    if undo:
        changed = inspect_folder(folder, True) != plan
    else:
        pending, _, current = core.review(folder, False)
        changed = pending or current != batch or list(core.preview(folder, EXCLUDED)) != pairs
    if changed:
        raise ValueError("预览后文件或目标路径发生变化，请重新预览。")
    log = core.begin_batch(batch, undo, guard)
    if not undo:
        log, entries = core.record(folder, pairs, guard, expected=ids,
                                   progress=lambda i, n: notify("校验", i, n))
        ids = [entry[2] for entry in entries]
    moved = 0
    try:
        for i, (source, target) in enumerate(pairs):
            notify("恢复" if undo else "整理", i, source.name)
            core.move_one(source, target, ids[i], guard)
            moved += 1
    except MoveUncertain:
        # The current file may have moved. Never truncate the pending plan.
        raise
    except Exception as exc:
        message = core.interruption_message(source, target, moved, undo, exc)
        if not undo:
            try:
                core.record_interruption(log, entries, moved, guard)
            except (OSError, ValueError) as log_error:
                message += f"\n中断记录写入失败，请勿重复操作。请核对实际文件位置和备份。\n{log_error}"
        raise RuntimeError(message) from exc
    core.finish_batch(log, guard)
    return moved


def mac_preview(platform, folder):
    """Internal read-only preview, separate from the Windows history and write paths."""
    from core import organizer
    from core.recovery import Batch
    platform.check_folder(folder)
    initial = platform.directory_id(folder)
    pairs = list(organizer.preview(platform, folder, EXCLUDED))
    if initial is None or platform.directory_id(folder) != initial:
        raise ValueError("预览期间目录发生变化，请重新选择。")
    return pairs, [], {}, Batch()


class Desktop(tk.Tk):
    def __init__(self, *, mac_flow=None, preview_platform=None):
        super().__init__()
        self.withdraw()
        self.mac = IS_MAC
        self.mac_flow = mac_flow if self.mac else None
        self.preview_platform = preview_platform
        self.aqua = self.mac and self.tk.call("tk", "windowingsystem") == "aqua"
        preview_only = self.mac and self.mac_flow is None
        edition = "只读预览" if preview_only else "文件整理助手"
        self.title(f"FileSorter   {edition}   v{core.VERSION}")
        self.about_window = None
        self.scale_ui = min(1.0 if self.mac else self.winfo_fpixels("1i") / 96,
                            self.winfo_screenheight() / 710,
                            self.winfo_screenwidth() / 940)
        px = self.px
        self.geometry(f"{px(920)}x{px(620)}")
        self.minsize(px(710), px(500))
        self.configure(bg=BG)
        self.fonts = {}
        self.family = "Microsoft YaHei UI"
        if self.mac:
            self.family = ("PingFang SC" if "PingFang SC" in families(self)
                           else nametofont("TkDefaultFont", root=self).actual("family"))
        self.icon = tk.PhotoImage(width=32, height=32)
        self.icon.put("#0b51ca", to=(1, 5, 15, 11))
        self.icon.put("#0b51ca", to=(1, 9, 31, 27))
        self.icon.put("#288aff", to=(1, 13, 31, 27))
        if not self.mac:
            self.iconphoto(True, self.icon)
        self.native_icons = install_icons(self)
        self.tip = self.tip_timer = self.tip_key = None
        self.path = tk.StringVar(value="尚未开放预览" if self.mac and not self.mac_preview_ready()
                                 else "请选择文件夹")
        self.folder = None
        self.plan = None
        self.protocol("WM_DELETE_WINDOW", self.close_window)
        self.busy = False
        self.buttons = []
        self.rows = []
        self.offset = 0

        footer = tk.Frame(self, bg="white", highlightthickness=1, highlightbackground=LINE)
        footer.pack(side="bottom", fill="x")
        self.undo = self.button(footer, "↶  撤销上次整理", self.preview_undo)
        self.undo.pack(side="left", padx=px(24), pady=px(16))
        self.start = self.button(footer, "开始整理", self.confirm, primary=True)
        self.start.pack(side="right", padx=px(24), pady=px(16))

        body = tk.Frame(self, bg=BG)
        body.pack(fill="both", expand=True, padx=px(25), pady=px(15))
        top = tk.Frame(body, bg=BG)
        top.pack(fill="x")
        self.label(top, "预览目录" if preview_only else "整理目录", 20, True).pack(side="left")
        self.about_button = self.button(top, "关于", self.show_about, link=True)
        self.about_button.pack(side="right")
        bar = tk.Frame(body, bg=BG)
        bar.pack(fill="x", pady=(px(9), px(14)))
        self.choose = self.button(bar, "选择文件夹", self.select)
        self.choose.pack(side="right", fill="y", padx=(px(10), 0))
        field = tk.Frame(bar, bg="white", highlightbackground="#aab6c7", highlightthickness=1)
        field.pack(fill="both", expand=True)
        folder = tk.Canvas(field, width=px(38), height=px(32), bg="white", highlightthickness=0)
        folder.pack(side="left")
        folder.create_rectangle(px(10), px(6), px(20), px(12), fill="#ed9900", outline="")
        folder.create_rectangle(px(10), px(9), px(30), px(24), fill="#ffbd19", outline="")
        entry = tk.Label(field, textvariable=self.path, bg="white", anchor="w", width=1,
                         fg=INK, font=self.font(16), cursor="hand2", takefocus=True)
        self.path_label = entry
        entry.pack(fill="both", expand=True, padx=(0, px(8)))
        entry.bind("<Configure>", self.update_path)
        entry.bind("<Enter>", lambda e: self.schedule_tip(e, None))
        entry.bind("<Leave>", self.hide_tip)
        for key in ("<Button-1>", "<Return>"):
            entry.bind(key, lambda e: self.details(None))
        heading = tk.Frame(body, bg=BG)
        heading.pack(fill="x", pady=(0, px(7)))
        self.label(heading, "分类预览", 20, True).pack(side="left")
        self.count = self.label(heading, "", 14)
        self.count.pack(side="left", padx=px(12))
        self.label(heading, "点击行查看完整路径", 13).pack(side="left")
        self.refresh = self.button(heading, "↻  重新预览", self.reset, link=True)
        self.refresh.pack(side="right")

        self.status = self.label(body, "", 14)
        self.status.pack(side="bottom", anchor="w", pady=(px(12), 0))
        self.progress = ttk.Progressbar(body, maximum=100)
        box = tk.Frame(body, bg="white", highlightbackground=LINE, highlightthickness=1)
        self.table_box = box
        box.pack(fill="both", expand=True)
        self.scroll = ttk.Scrollbar(box, command=self.scroll_rows)
        self.table = tk.Canvas(box, bg="white", highlightthickness=0, takefocus=True)
        self.table.pack(side="left", fill="both", expand=True)
        self.table.bind("<Configure>", self.draw)
        self.table.bind("<Motion>", self.row_hover)
        self.table.bind("<Leave>", self.hide_tip)
        self.table.bind("<Button-1>", self.row_click)
        self.bind("<Escape>", self.hide_tip)
        self.table.bind("<MouseWheel>", self.wheel)
        for key, direction in [("Up", -1), ("Down", 1)]:
            self.table.bind("<"+key+">", lambda e, d=direction: self.scroll_rows("scroll", d, "units"))
        if self.mac:
            self.status.configure(wraplength=px(640), justify="left")
            self.install_mac_actions()
        self.reset()

    def wheel(self, event):
        if event.delta:
            amount = min(6, abs(event.delta)) if self.mac else 1
            self.scroll_rows("scroll", -amount if event.delta > 0 else amount, "units")
        return "break"

    def install_mac_actions(self):
        bar = tk.Menu(self)
        app = tk.Menu(bar, name="apple", tearoff=False)
        app.add_command(label="关于 FileSorter", command=lambda: self.shortcut(self.about_button))
        bar.add_cascade(label="FileSorter", menu=app)
        self.file_menu = tk.Menu(bar, tearoff=False)
        bar.add_cascade(label="文件", menu=self.file_menu)
        self.mac_actions = (("o", "选择文件夹…", self.choose), ("r", "重新预览", self.refresh))
        if self.mac_flow is not None:
            self.mac_actions += (("z", "预览撤销上次整理…", self.undo),)
        for key, label, button in self.mac_actions:
            def invoke(event=None, target=button):
                return self.shortcut(target)
            self.file_menu.add_command(label=label, accelerator="Command+" + key.upper(), command=invoke)
            if self.aqua:
                self.bind("<Command-" + key + ">", invoke)
        self.configure(menu=bar)
        if self.aqua:
            self.bind("<Command-w>", lambda event: self.close_window())
            self.createcommand("::tk::mac::Quit", self.close_window)

    def shortcut(self, button):
        if not self.busy and self.grab_current() is None and not button.instate(["disabled"]):
            button.invoke()
        return "break"

    def preview_adapter(self):
        return self.preview_platform if self.preview_platform is not None else core.platform

    def mac_preview_ready(self):
        return self.mac_flow is not None or getattr(self.preview_adapter(), "policy", None) is not None

    def px(self, value):
        return round(value * self.scale_ui)

    def font(self, size, bold=False):
        key = size, bold
        if key not in self.fonts:
            self.fonts[key] = Font(self, family=self.family, size=-self.px(size),
                                   weight="bold" if bold else "normal")
        return self.fonts[key]

    def label(self, parent, text, size, bold=False):
        return tk.Label(parent, text=text, bg=BG, fg=INK if bold else GRAY,
                        font=self.font(size, bold), padx=0, pady=0)

    def button(self, parent, text, command, primary=False, link=False):
        if self.mac:
            b = ttk.Button(parent, text=text, command=command, takefocus=True,
                           padding=(self.px(12 if primary else 6), self.px(4)))
            b.bind("<Return>", lambda event: self.shortcut(b))
            self.buttons.append(b)
            return b
        color = BLUE if primary else BG if link else "white"
        hover = "#0049ce" if primary else "#eaf2ff"
        b = tk.Button(parent, text=text, command=command, font=self.font(16, primary),
                      bg=color, fg="white" if primary else BLUE if link else INK,
                      activebackground=hover, activeforeground="white" if primary else BLUE,
                      cursor="hand2", relief="flat", borderwidth=0, highlightthickness=1,
                      highlightbackground=color if primary or link else "#abb7c9",
                      highlightcolor=BLUE, padx=self.px(34 if primary else 6 if link else 15),
                      pady=self.px(5 if link else 9))
        b.bind("<Enter>", lambda e: b.configure(bg=hover if not self.busy else color))
        b.bind("<Leave>", lambda e: b.configure(bg=color))
        b.bind("<Return>", lambda e: b.invoke())
        self.buttons.append(b)
        return b

    def show_about(self):
        if self.busy:
            return
        if self.about_window is not None and self.about_window.winfo_exists():
            self.about_window.lift()
            return self.about_window
        self.hide_tip()
        px = self.px
        dialog = self.about_window = tk.Toplevel(self)
        dialog.withdraw()
        dialog.title("关于 FileSorter")
        dialog.transient(self)
        dialog.resizable(False, False)
        dialog.configure(bg=BG, padx=px(24), pady=px(20))
        install_icons(dialog)
        header = tk.Frame(dialog, bg=BG)
        header.pack(fill="x")
        self.label(header, "FileSorter", 24, True).pack(side="left")
        tk.Label(header, text=f"v{core.VERSION}", font=self.font(14, True),
                 bg="#e5efff", fg=BLUE, padx=px(9), pady=px(3)).pack(side="right")
        subtitle = "Windows 文件整理助手"
        if self.mac:
            subtitle = ("macOS 文件整理助手 · 只读预览" if self.mac_flow is None
                        else "macOS 文件整理助手 · 测试版")
        self.label(dialog, subtitle, 15).pack(anchor="w", pady=(0, px(12)))
        info = tk.Frame(dialog, bg="white", padx=px(14), pady=px(10),
                        highlightthickness=1, highlightbackground=LINE)
        info.pack(fill="x")
        for i, (key, value) in enumerate([("作者", core.AUTHOR), ("许可", core.LICENSE_STATUS),
                                          ("GitHub", f"{core.AUTHOR}/FileSorter")]):
            for col, text in enumerate((key, value)):
                tk.Label(info, text=text, font=self.font(14), bg="white",
                         fg=GRAY if col == 0 else INK).grid(
                             row=i, column=col, sticky="w", pady=px(4), padx=(0, px(12)))
        note = "文件在本机整理。撤销仅适用于最近一批操作。"
        if self.mac and self.mac_flow is None:
            note = "此版本仅预览分类，不能整理或撤销。"
        self.label(dialog, note, 13).pack(
            anchor="w", pady=px(14))
        actions = tk.Frame(dialog, bg=BG)
        actions.pack(fill="x")

        def open_project():
            if core.PROJECT_URL:
                import webbrowser
                if not webbrowser.open(core.PROJECT_URL):
                    messagebox.showinfo("项目地址", core.PROJECT_URL, parent=dialog)

        dialog.project_button = ttk.Button(
            actions, text="查看 GitHub 项目" if core.PROJECT_URL else "GitHub 项目尚未发布",
            state="normal" if core.PROJECT_URL else "disabled", command=open_project)
        dialog.project_button.pack(side="left")
        close = ttk.Button(actions, text="关闭", command=dialog.destroy)
        close.pack(side="right")
        dialog.bind("<Escape>", lambda e: dialog.destroy())
        if self.aqua:
            dialog.bind("<Command-w>", lambda e: dialog.destroy())
        dialog.update_idletasks()
        x = self.winfo_rootx() + (self.winfo_width() - dialog.winfo_reqwidth()) // 2
        y = self.winfo_rooty() + (self.winfo_height() - dialog.winfo_reqheight()) // 2
        dialog.geometry(f"+{x}+{y}")
        dialog.deiconify()
        dialog.grab_set()
        close.focus_set()
        return dialog

    def close_window(self):
        if self.busy:
            messagebox.showinfo("任务进行中", "请等待当前任务结束后关闭窗口。", parent=self)
        else:
            self.destroy()

    def select(self):
        if self.busy or (self.mac and not self.mac_preview_ready()):
            return
        self.hide_tip()
        options = dict(parent=self, mustexist=True, title="选择整理目录")
        if self.mac:
            title = "选择要整理的本地文件夹" if self.mac_flow is not None else "选择要预览的本地文件夹"
            options.update(title=title, initialdir=str(self.folder or Path.home()))
        try:
            selected = filedialog.askdirectory(**options)
        except (OSError, tk.TclError) as exc:
            messagebox.showerror("无法选择文件夹", str(exc), parent=self)
            return
        if selected:
            self.folder = Path(selected)
            self.update_path()
            self.reset()

    def update_path(self, event=None):
        if self.folder:
            width = self.path_label.winfo_width() - self.px(10)
            self.path.set(self.fit(str(self.folder), width, 16))

    def full_paths(self, index):
        if index is None:
            return str(self.folder)
        source, target = self.rows[index][:2]
        return f"原路径　{self.folder / source}\n目标路径　{self.folder / target}"

    def row_at(self, y):
        if not self.rows or y < self.px(40):
            return None
        row = (y - self.px(40)) // self.row_height
        if row < self.visible and self.offset + row < len(self.rows):
            return self.offset + row

    def row_hover(self, event):
        index = self.row_at(event.y)
        self.table.configure(cursor="hand2" if index is not None else "")
        if index is None:
            self.hide_tip()
        else:
            self.schedule_tip(event, index)

    def row_click(self, event):
        index = self.row_at(event.y)
        if index is not None:
            self.details(index)

    def hide_tip(self, event=None):
        if self.tip_timer:
            self.after_cancel(self.tip_timer)
        if self.tip:
            self.tip.destroy()
        self.tip = self.tip_timer = self.tip_key = None

    def schedule_tip(self, event, index):
        key = (event.widget, index)
        if not self.folder or self.busy or self.tip_key == key:
            return
        self.hide_tip()
        self.tip_key = key
        text = self.full_paths(index)

        def show():
            self.tip_timer = None
            tip = self.tip = tk.Toplevel(self)
            tip.withdraw()
            tip.overrideredirect(True)
            tk.Label(tip, text=text, font=self.font(14), bg=INK, fg="white", justify="left",
                     wraplength=self.px(540), padx=self.px(12), pady=self.px(8)).pack()
            tip.update_idletasks()
            x, y = self.winfo_pointerxy()
            x = min(x, self.winfo_screenwidth() - tip.winfo_reqwidth() - 8)
            if y + self.px(24) + tip.winfo_reqheight() > self.winfo_screenheight():
                y -= tip.winfo_reqheight() + self.px(30)
            tip.geometry(f"+{max(0,x)}+{max(0,y+self.px(24))}")
            tip.deiconify()
        self.tip_timer = self.after(400, show)

    def details(self, index):
        self.hide_tip()
        if self.busy or not self.folder:
            return
        dialog = tk.Toplevel(self)
        dialog.title("完整路径")
        dialog.transient(self)
        dialog.geometry(f"{self.px(640)}x{self.px(265)}")
        dialog.bind("<Escape>", lambda e: dialog.destroy())
        if self.aqua:
            dialog.bind("<Command-w>", lambda e: dialog.destroy())
        ttk.Button(dialog, text="关闭", command=dialog.destroy).pack(side="bottom", pady=10)
        scroll = ttk.Scrollbar(dialog)
        scroll.pack(side="right", fill="y")
        view = tk.Text(dialog, font=self.font(15), wrap="char", padx=12, pady=12,
                       yscrollcommand=scroll.set, spacing3=8, relief="flat")
        scroll.configure(command=view.yview)
        view.pack(fill="both", expand=True)
        view.insert("1.0", self.full_paths(index))
        view.configure(state="disabled")
        view.focus_set()
        dialog.grab_set()
        return dialog

    def finalize_only(self):
        return self.mac and self.mac_flow is not None and bool(self.plan and self.plan.finalize_only)

    def controls(self):
        for button, enabled in [(self.choose, True), (self.about_button, True), (self.refresh, self.folder),
                                (self.start, self.plan and (self.plan[0] or self.finalize_only())),
                                (self.undo, self.folder)]:
            if self.mac and button is not self.about_button:
                enabled = enabled and self.mac_preview_ready() and (
                    self.mac_flow is not None or button in (self.choose, self.refresh))
            button.configure(state="normal" if enabled and not self.busy else "disabled")
        if self.mac:
            for index, (_, _, button) in enumerate(self.mac_actions):
                self.file_menu.entryconfigure(index, state=str(button.cget("state")))

    def reset(self):
        if self.busy:
            return
        self.rows = []
        self.plan = None
        self.offset = 0
        if self.mac and not self.folder:
            self.path.set("请选择文件夹" if self.mac_preview_ready() else "尚未开放预览")
        self.draw()
        self.controls()
        if self.folder:
            self.scan(False)
        elif self.mac:
            note = ("只读预览 · 请选择主目录下的本地普通文件夹。" if self.mac_preview_ready()
                    else "macOS 实机验证尚未完成，暂未开放文件夹预览、整理和撤销。")
            if self.mac_flow is not None:
                note = "请选择主目录下的本地文件夹。仅整理顶层文件，确认后才会移动。"
            self.status.configure(text=note, fg=GRAY)
        else:
            self.status.configure(text="仅整理顶层文件，跳过隐藏、系统和点开头的文件。", fg=GRAY)

    def preview_undo(self):
        if not self.busy and self.folder:
            self.scan(True)

    def scan(self, undo):
        if self.mac and self.mac_flow is None and (undo or not self.mac_preview_ready()):
            return
        self.plan = None
        self.rows = []
        self.offset = 0
        self.start.configure(text="确认恢复" if undo else "开始整理")
        self.draw()
        label = "正在校验撤销记录…" if undo else "正在扫描目录并校验文件内容…"
        if self.mac:
            folder = self.folder
            if self.mac_flow is not None:
                self.run_job(label, lambda notify: self.mac_flow.inspect(folder, undo),
                             lambda plan: self.show_plan(plan.undo, plan))
                return
            adapter = self.preview_adapter()
            self.run_job("正在读取本地文件列表…", lambda notify: mac_preview(adapter, folder),
                         lambda plan: self.show_plan(False, plan))
            return
        self.run_job(label, lambda notify: inspect_folder(self.folder, undo),
                     lambda plan: self.show_plan(undo, plan))

    def show_plan(self, undo, plan):
        batch = plan[3]
        recovering = bool(batch.remaining)
        if recovering:
            undo = True
            self.start.configure(text="确认恢复")
        self.restoring = undo
        self.plan = plan
        for src, dst in plan[0]:
            state = "待恢复" if undo else "同名改名" if src.name != dst.name else "待整理"
            if self.mac and self.mac_flow is None:
                state = "仅预览"
            self.rows.append((str(src.relative_to(self.folder)), str(dst.relative_to(self.folder)),
                              state, *ICONS[core.category(src)]))
        if self.rows:
            note = "撤销预览 · 请核对恢复路径，确认后才会移动文件。" if undo else "当前仅预览。已跳过隐藏、系统和点开头的文件。"
        else:
            note = "没有需要恢复的文件。" if undo else "没有可整理的顶层文件。隐藏、系统和点开头的文件会跳过。"
        if recovering:
            note = f"检测到未完成批次 · 记录 {batch.total} 个，待恢复 {len(self.rows)} 个。核对后点击确认恢复。"
        elif batch.settled:
            note = "上次中断时没有移动文件。撤销可能指向上一批，请核对清单。"
        elif batch.recovery:
            note = "上次恢复已全部到位。" + note
        if batch.legacy:
            note += " · 仅恢复可信目录"
        if self.finalize_only():
            self.start.configure(text="完成记录")
            note = "文件已在原位。确认后仅更新中断记录，不移动文件。"
        elif self.mac and self.mac_flow is None:
            note = "只读预览版，未移动文件。此版本不支持整理和撤销。"
        elif self.mac and not undo:
            note = ("已跳过隐藏和受保护的文件。核对目标路径后，点击“开始整理”确认。" if self.rows
                    else "没有可整理的顶层文件。已跳过隐藏和受保护的文件。")
        elif self.mac and not self.rows:
            note = "没有可撤销的整理记录。点击“重新预览”返回分类预览。"
        self.status.configure(text=note, fg="#b45309" if recovering else GRAY)
        self.draw()

    def run_job(self, label, task, success, *, writing=False):
        self.hide_tip()
        self.busy = True
        self.controls()
        self.status.configure(text=label, fg=BLUE)
        self.progress.configure(mode="indeterminate")
        self.progress.pack(side="bottom", fill="x", before=self.table_box, pady=(self.px(6), 0))
        self.progress.start(15)
        events = Queue()

        def worker():
            try:
                result = task(lambda *data: events.put(("progress", data)))
            except Exception as exc:
                text = str(exc)
                if self.mac:
                    from platforms.macos_keys import KeyStoreError
                    from core.auth_v4 import AuthenticationError
                    if isinstance(exc, (KeyStoreError, AuthenticationError)):
                        text += "\n请勿删除或替换历史记录。核对文件位置和原密钥后再重新预览。"
                        if writing:
                            text += "\n操作可能已部分完成，请勿手动重复移动文件。"
                    elif isinstance(exc, PermissionError):
                        text += "\n请在“系统设置”中检查文件与文件夹访问权限，或改选可读取的本地目录。"
                events.put(("error", text))
            else:
                events.put(("done", result))

        def poll():
            try:
                kind, value = events.get_nowait()
                while kind == "progress" and not events.empty():
                    kind, value = events.get_nowait()
            except Empty:
                self.after(40, poll)
                return
            self.progress.stop()
            if kind == "progress":
                stage, index, name = value
                total = len(self.rows)
                self.progress.configure(mode="determinate", value=100*index/total)
                self.status.configure(text=f"{stage}中  {index+1}/{total}    {self.fit(name, self.px(410))}")
                self.after(50, poll)
                return
            self.progress.pack_forget()
            self.busy = False
            if kind == "error":
                self.plan = None
                self.rows = []
                self.draw()
                note = "操作已停止。请保留文件和整理记录，按提示核查。"
                if self.mac:
                    note = ("操作中断。请保留文件及记录，重新预览以核对位置。" if writing
                            else "预览已停止，未移动文件。")
                self.status.configure(text=note, fg="#b42318")
                messagebox.showerror("无法完成操作", value, parent=self)
            else:
                success(value)
            self.controls()

        Thread(target=worker, daemon=False).start()
        self.after(35, poll)

    def scroll_rows(self, action, value, unit=None):
        if action == "moveto":
            self.offset = round(float(value) * len(self.rows))
        else:
            self.offset += int(value) * (self.visible if unit == "pages" else 1)
        self.draw()

    def fit(self, text, width, size=15):
        font = self.font(size)
        if font.measure(text) <= width:
            return text
        n, upper = 0, len(text) // 2
        while n < upper:
            mid = (n + upper + 1) // 2
            if font.measure(text[:mid] + "…" + text[-mid:]) <= width:
                n = mid
            else:
                upper = mid - 1
        return text[:n] + "…" + text[-n:] if n else "…"

    def draw(self, event=None):
        self.hide_tip()
        c, px = self.table, self.px
        w, h = c.winfo_width(), c.winfo_height()
        self.count.configure(text=f"共 {len(self.rows)} 个文件" if self.folder else "未扫描")
        if w < 50 or h < 50:
            return
        c.delete("all")
        header = px(40)
        height = max(px(40), min(px(52), (h-header)//6))
        self.row_height = height
        self.visible = max(1, (h-header)//height)
        total = len(self.rows)
        self.offset = min(max(0, self.offset), max(0, total-self.visible))
        if total > self.visible:
            self.scroll.pack(side="right", fill="y")
            self.scroll.set(self.offset/total, (self.offset+self.visible)/total)
        else:
            self.scroll.pack_forget()
        left, middle, right = px(17), int(w*.39), w-px(133)
        c.create_rectangle(0, 0, w, header, fill="#eff3f8", outline="")
        for x, title in zip((left, middle, right), ("文件名", "目标路径", "状态")):
            c.create_text(x, header//2, text=title, font=self.font(15, True), fill=INK, anchor="w")
        if not total:
            empty = "暂无预览内容" if self.folder else "请选择要整理的文件夹"
            if self.mac and not self.folder and self.mac_flow is None:
                empty = "请选择要预览的本地文件夹" if self.mac_preview_ready() else "Mac 版正在验证中"
            c.create_text(w//2, (h+header)//2, text=empty, font=self.font(16), fill=GRAY)
        colors = {"同名改名": ("#fff1d6","#965200"), "已整理": ("#def6ea","#08704a"),
                  "已恢复": ("#def6ea","#08704a"), "异常": ("#fee4e2","#b42318")}
        for i, (name, path, state, color, symbol) in enumerate(self.rows[self.offset:self.offset+self.visible]):
            top = header + i*height
            y = top + height//2
            c.create_line(0, top, w, top, fill=LINE)
            c.create_rectangle(left, y-px(11), left+px(22), y+px(11), fill=color, outline="")
            c.create_text(left+px(11), y, text=symbol, font=self.font(14, True), fill="white")
            for x, text, end in [(left+px(32), name, middle), (middle, path, right)]:
                c.create_text(x, y, text=self.fit(text, end-x-px(12)), anchor="w", fill=INK, font=self.font(15))
            bg, fg = colors.get(state, ("#eef1f5", GRAY))
            size = self.font(14).measure(state)+px(20)
            c.create_rectangle(right, y-px(13), right+size, y+px(13), fill=bg, outline="")
            c.create_text(right+size//2, y, text=state, fill=fg, font=self.font(14))

    def confirm(self):
        if self.mac and self.mac_flow is None:
            return
        if self.busy or not self.plan or not (self.rows or self.finalize_only()):
            return
        finalize = self.finalize_only()
        undo = self.restoring
        action = "恢复" if undo else "整理"
        msg = f"{self.folder}\n\n将按预览路径移动 {len(self.rows)} 个文件。"
        if finalize:
            action = "完成记录"
            msg = f"{self.folder}\n\n没有待恢复的文件。仅更新当前批次的记录状态，不移动文件。"
        elif undo:
            if self.plan[3].remaining:
                msg += "\n检测到未完成批次。本次只恢复清单中仍待恢复的文件。"
            msg += "\n请核对原位置。取消不会移动文件。"
            if self.plan[3].legacy:
                msg += "\n" + core.LEGACY_NOTICE
        else:
            msg += "\n整理会移动原文件。请先单独备份重要资料。\n本次将成为最近一次可撤销的整理。"
            if self.mac:
                msg += "\n首次整理会在当前 Mac 用户账户下创建本地密钥。撤销时需要这把密钥。"
        if not messagebox.askokcancel("确认"+action, msg, parent=self, default="cancel"):
            return
        plan = self.plan
        self.plan = None

        def completed(count):
            state = "已恢复" if undo else "已整理"
            self.rows = [(a, b, state, color, icon) for a, b, _, color, icon in self.rows]
            note = ("中断记录已更新，未移动文件。请重新预览。" if finalize else
                    f"{state} {count} 个文件。点击重新预览可查看当前目录。")
            self.status.configure(text=note, fg="#08704a")
            self.draw()

        if self.mac:
            self.run_job("正在复核文件与批次…", lambda notify: self.mac_flow.execute(plan, notify=notify),
                         completed, writing=True)
            return
        self.run_job("正在复核文件和目标路径…",
                     lambda notify: execute(self.folder, undo, plan, notify), completed)


def create_desktop():
    if not IS_MAC:
        return Desktop()
    from platforms.macos import MacOSPlatform, MacOSPreviewPlatform
    from platforms.macos_policy import MacOSPolicy
    try:
        policy = MacOSPolicy.native()
    except (KeyError, OSError, ValueError, RuntimeError) as exc:
        messagebox.showerror("FileSorter", f"无法安全初始化本地文件夹检查，已停止启动。\n{exc}")
        raise SystemExit(1) from exc
    # Only the full bundle includes the build-time hook. Launch arguments and
    # the selected folder cannot switch a preview bundle into write mode.
    if getattr(sys, "frozen", False) and getattr(sys, "_filesorter_mac_full", False) is not True:
        return Desktop(preview_platform=MacOSPreviewPlatform(policy=policy))
    from core.desktop_v4 import DesktopWorkflow
    from platforms.macos_local_keys import MacOSLocalKeyStore
    flow = DesktopWorkflow(MacOSPlatform(policy=policy), MacOSLocalKeyStore(), EXCLUDED)
    return Desktop(mac_flow=flow)


if __name__ == "__main__":
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("FileSorter.Desktop")
        ctypes.windll.user32.SetProcessDPIAware()
    app = create_desktop()
    app.deiconify()
    app.mainloop()
