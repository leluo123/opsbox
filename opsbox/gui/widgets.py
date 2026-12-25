# -*- coding: utf-8 -*-
"""opsbox GUI · 通用组件与主题"""
from __future__ import annotations

import queue
import threading
import tkinter as tk
from tkinter import ttk

from ..util import human_size

# ---------------------------------------------------------------- 调色板
BG = "#0d1117"
PANEL = "#161b22"
PANEL2 = "#1c2430"
FG = "#e6edf3"
MUTED = "#8b949e"
ACCENT = "#3fb950"
ACCENT2 = "#58a6ff"
WARN = "#d29922"
DANGER = "#f85149"
FONT_UI = ("Microsoft YaHei UI", 10)
FONT_MONO = ("Consolas", 10)


def apply_theme(root: tk.Tk):
    style = ttk.Style(root)
    try:
        style.theme_use("clam")
    except tk.TclError:
        pass

    root.configure(bg=BG)
    style.configure(".", background=BG, foreground=FG, fieldbackground=PANEL2,
                    bordercolor="#30363d", lightcolor=PANEL2, darkcolor=PANEL2, font=FONT_UI)
    style.configure("TFrame", background=BG)
    style.configure("Card.TFrame", background=PANEL, relief="flat")
    style.configure("TLabel", background=BG, foreground=FG, font=FONT_UI)
    style.configure("Muted.TLabel", background=BG, foreground=MUTED, font=("Microsoft YaHei UI", 9))
    style.configure("CardTitle.TLabel", background=PANEL, foreground=MUTED, font=("Microsoft YaHei UI", 9))
    style.configure("CardValue.TLabel", background=PANEL, foreground=FG, font=("Microsoft YaHei UI", 11, "bold"))
    style.configure("H1.TLabel", background=BG, foreground=FG, font=("Microsoft YaHei UI", 16, "bold"))
    style.configure("TButton", background=PANEL2, foreground=FG, padding=(10, 5), borderwidth=0, focuscolor=PANEL2)
    style.map("TButton",
              background=[("active", "#2d3a4d"), ("disabled", "#1a212b")],
              foreground=[("disabled", "#5b6673")])
    style.configure("Accent.TButton", background=ACCENT, foreground="#04130a", font=("Microsoft YaHei UI", 10, "bold"))
    style.map("Accent.TButton", background=[("active", "#56d364"), ("disabled", "#1f4d2c")])
    style.configure("Danger.TButton", background="#8b2c25", foreground=FG)
    style.map("Danger.TButton", background=[("active", "#b3392f")])
    style.configure("TCheckbutton", background=BG, foreground=FG, font=FONT_UI)
    style.map("TCheckbutton", background=[("active", BG)])
    style.configure("TRadiobutton", background=BG, foreground=FG, font=FONT_UI)
    style.map("TRadiobutton", background=[("active", BG)])
    style.configure("TEntry", fieldbackground=PANEL2, foreground=FG, insertcolor=FG, padding=5)
    style.configure("TCombobox", fieldbackground=PANEL2, foreground=FG, arrowcolor=FG, padding=4)
    style.map("TCombobox", fieldbackground=[("readonly", PANEL2)], foreground=[("readonly", FG)])
    style.configure("Treeview", background=PANEL, fieldbackground=PANEL, foreground=FG,
                    rowheight=26, borderwidth=0, font=("Microsoft YaHei UI", 9))
    style.configure("Treeview.Heading", background=PANEL2, foreground=MUTED,
                    font=("Microsoft YaHei UI", 9, "bold"), relief="flat")
    style.map("Treeview", background=[("selected", "#1f6feb")], foreground=[("selected", "#ffffff")])
    style.configure("TNotebook", background=BG, borderwidth=0)
    style.configure("TNotebook.Tab", background=PANEL2, foreground=MUTED, padding=(14, 6), font=FONT_UI)
    style.map("TNotebook.Tab", background=[("selected", PANEL)], foreground=[("selected", FG)])
    style.configure("Horizontal.TProgressbar", background=ACCENT, troughcolor=PANEL2, borderwidth=0)
    style.configure("TSeparator", background="#30363d")

    root.option_add("*TCombobox*Listbox.background", PANEL2)
    root.option_add("*TCombobox*Listbox.foreground", FG)
    root.option_add("*TCombobox*Listbox.selectBackground", "#1f6feb")
    root.option_add("*TCombobox*Listbox.font", FONT_UI)
    root.option_add("*Menu.background", PANEL2)
    root.option_add("*Menu.foreground", FG)


# ---------------------------------------------------------------- 组件
def scrolled_text(parent, height=10, mono=True, readonly=True):
    frame = ttk.Frame(parent)
    txt = tk.Text(frame, height=height, wrap="word", bg=PANEL, fg=FG, insertbackground=FG,
                  relief="flat", padx=8, pady=6, font=FONT_MONO if mono else FONT_UI,
                  selectbackground="#1f6feb", highlightthickness=0)
    sb = ttk.Scrollbar(frame, orient="vertical", command=txt.yview)
    txt.configure(yscrollcommand=sb.set)
    txt.grid(row=0, column=0, sticky="nsew")
    sb.grid(row=0, column=1, sticky="ns")
    frame.rowconfigure(0, weight=1)
    frame.columnconfigure(0, weight=1)
    if readonly:
        txt.configure(state="disabled")
    return frame, txt


def set_text(txt: tk.Text, content: str, readonly=True):
    state = txt.cget("state")
    txt.configure(state="normal")
    txt.delete("1.0", "end")
    txt.insert("1.0", content)
    txt.configure(state=state if readonly else "normal")


def append_text(txt: tk.Text, content: str):
    state = txt.cget("state")
    txt.configure(state="normal")
    txt.insert("end", content)
    txt.see("end")
    txt.configure(state=state)


def make_tree(parent, cols, height=12, selectmode="browse", show="headings"):
    """cols: [(key, 标题, 宽度, anchor)]"""
    frame = ttk.Frame(parent)
    tree = ttk.Treeview(frame, columns=[c[0] for c in cols], show=show,
                        height=height, selectmode=selectmode)
    for key, title, width, anchor in cols:
        tree.heading(key, text=title)
        tree.column(key, width=width, anchor=anchor, stretch=(width >= 200))
    sb = ttk.Scrollbar(frame, orient="vertical", command=tree.yview)
    tree.configure(yscrollcommand=sb.set)
    tree.grid(row=0, column=0, sticky="nsew")
    sb.grid(row=0, column=1, sticky="ns")
    frame.rowconfigure(0, weight=1)
    frame.columnconfigure(0, weight=1)
    return frame, tree


def card(parent, title, value="—"):
    frame = ttk.Frame(parent, style="Card.TFrame", padding=(14, 10))
    ttk.Label(frame, text=title, style="CardTitle.TLabel").pack(anchor="w")
    val = ttk.Label(frame, text=value, style="CardValue.TLabel")
    val.pack(anchor="w", pady=(2, 0))
    return frame, val


def run_bg(widget, func, on_ok=None, on_err=None):
    """在后台线程跑 func，回到主线程回调 on_ok / on_err

    线程安全做法：worker 只往 queue 里放结果，主线程用 after() 轮询队列再执行回调。
    （直接在工作线程里调 widget.after 在 Tk 里不安全，会报 "main thread is not in main loop"）
    """
    q = getattr(widget, "_bg_queue", None)
    if q is None:
        q = queue.Queue()
        widget._bg_queue = q
        _start_poller(widget)

    def worker():
        try:
            result = func()
        except Exception as exc:  # noqa: BLE001
            q.put(("err", on_err, exc))
        else:
            q.put(("ok", on_ok, result))

    threading.Thread(target=worker, daemon=True).start()


def _start_poller(widget):
    q = widget._bg_queue

    def poll():
        try:
            while True:
                _kind, callback, payload = q.get_nowait()
                if callback is not None:
                    try:
                        callback(payload)
                    except Exception:  # noqa: BLE001
                        pass
        except queue.Empty:
            pass
        try:
            widget.after(50, poll)
        except Exception:  # noqa: BLE001
            pass

    widget.after(50, poll)


def level_tag(level: str) -> str:
    return {"ok": "· OK", "warn": "! 警告", "fail": "× 失败"}.get(level, level)


def fmt_bytes(n) -> str:
    return human_size(n)
