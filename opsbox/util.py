# -*- coding: utf-8 -*-
"""opsbox · 通用工具：编码解码、终端配色、格式化、输出(UI)"""
from __future__ import annotations

import ctypes
import datetime
import json
import os
import sys
import unicodedata

VERSION = "2.6.0"
APP_NAME = "opsbox"
BANNER = (
    "opsbox %s - Windows 运维工具箱 | 图形界面 + cmd/powershell 执行 · 文件读写 · 扫描 · C盘清理 · DNS排查 · 启动项 · AI 助手" % VERSION
)


# ------------------------------------------------------------------ 控制台
def setup_stdio() -> None:
    """把标准输出/错误统一成 UTF-8，避免中文在管道里乱码。"""
    for name in ("stdout", "stderr"):
        stream = getattr(sys, name, None)
        if stream is None:
            continue
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


def enable_ansi() -> bool:
    """在 Windows 控制台打开 ANSI 转义序列（VT）支持。"""
    if os.name != "nt":
        return True
    try:
        if not (sys.stdout and sys.stdout.isatty()):
            return False
        k32 = ctypes.windll.kernel32
        for handle_id in (-11, -12):  # STDOUT, STDERR
            handle = k32.GetStdHandle(handle_id)
            mode = ctypes.c_uint32()
            if k32.GetConsoleMode(handle, ctypes.byref(mode)):
                k32.SetConsoleMode(handle, mode.value | 0x0004)
        return True
    except Exception:
        return False


class C:
    """ANSI 颜色常量（未启用时全部是空字符串）。"""

    RESET = ""
    BOLD = ""
    RED = ""
    GREEN = ""
    YELLOW = ""
    CYAN = ""
    BLUE = ""
    GRAY = ""
    MAGENTA = ""
    enabled = False


def init_color(enabled: bool) -> None:
    if not enabled:
        C.RESET = C.BOLD = C.RED = C.GREEN = C.YELLOW = ""
        C.CYAN = C.BLUE = C.GRAY = C.MAGENTA = ""
        C.enabled = False
        return
    C.RESET = "\033[0m"
    C.BOLD = "\033[1m"
    C.RED = "\033[31m"
    C.GREEN = "\033[32m"
    C.YELLOW = "\033[33m"
    C.BLUE = "\033[34m"
    C.MAGENTA = "\033[35m"
    C.CYAN = "\033[36m"
    C.GRAY = "\033[90m"
    C.enabled = True


# ------------------------------------------------------------------ 编码
def decode_bytes(data: bytes) -> str:
    """尽力解码子进程/文件的字节流：UTF-8 → GB18030 → latin-1(替换)。"""
    if not data:
        return ""
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        try:
            return data.decode("utf-16")
        except UnicodeDecodeError:
            pass
    if data[:3] == b"\xef\xbb\xbf":
        try:
            return data.decode("utf-8-sig")
        except UnicodeDecodeError:
            pass
    for enc in ("utf-8", "gb18030"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", "replace")


def looks_binary(data: bytes) -> bool:
    return b"\x00" in data[:4096]


# ------------------------------------------------------------------ 格式化
def human_size(num) -> str:
    try:
        num = float(num)
    except Exception:
        return str(num)
    neg = num < 0
    num = abs(num)
    for unit in ("B", "KB", "MB", "GB", "TB", "PB"):
        if num < 1024.0 or unit == "PB":
            body = ("%d %s" % (num, unit)) if unit == "B" else ("%.1f %s" % (num, unit))
            return ("-" + body) if neg else body
        num /= 1024.0
    return str(num)


def human_seconds(sec) -> str:
    try:
        sec = int(sec)
    except Exception:
        return str(sec)
    days, sec = divmod(sec, 86400)
    hours, sec = divmod(sec, 3600)
    minutes, sec = divmod(sec, 60)
    parts = []
    if days:
        parts.append("%d天" % days)
    if hours:
        parts.append("%d小时" % hours)
    if minutes:
        parts.append("%d分" % minutes)
    parts.append("%d秒" % sec)
    return "".join(parts)


def fmt_time(ts) -> str:
    try:
        return datetime.datetime.fromtimestamp(float(ts)).strftime("%Y-%m-%d %H:%M:%S")
    except Exception:
        return "-"


def dwidth(text: str) -> int:
    """终端显示宽度（中文=2）。"""
    width = 0
    for ch in str(text):
        width += 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1
    return width


def pad(text: str, width: int) -> str:
    text = str(text)
    return text + " " * max(0, width - dwidth(text))


def pad_left(text: str, width: int) -> str:
    text = str(text)
    return " " * max(0, width - dwidth(text)) + text


def hexdump(data: bytes, width: int = 16, limit: int = 0) -> list:
    lines = []
    total = len(data) if not limit else min(len(data), limit)
    for off in range(0, total, width):
        chunk = data[off:off + width]
        hexpart = " ".join("%02x" % b for b in chunk)
        asc = "".join(chr(b) if 32 <= b < 127 else "." for b in chunk)
        lines.append("%08x  %s  |%s|" % (off, pad(hexpart, width * 3), asc))
    return lines


# ------------------------------------------------------------------ 输出
class UI:
    """统一输出：pretty 文本 or --json，并可选择同时落盘到 --out 文件。"""

    def __init__(self, as_json=False, quiet=False, color=False):
        self.as_json = as_json
        self.quiet = quiet
        self.color = color
        self.buffer = []

    # ---- 基础写入
    def write(self, text=""):
        text = str(text)
        self.buffer.append(text)
        if not self.quiet:
            sys.stdout.write(text + "\n")

    def blank(self):
        self.write("")

    def title(self, text):
        self.write("%s== %s ==%s" % (C.CYAN, text, C.RESET) if C.enabled else "== %s ==" % text)

    def ok(self, text):
        self.write("%s[OK]%s %s" % (C.GREEN, C.RESET, text) if C.enabled else "[OK] " + text)

    def warn(self, text):
        self.write("%s[!]%s %s" % (C.YELLOW, C.RESET, text) if C.enabled else "[!] " + text)

    def err(self, text):
        # 错误始终打印，即使 --quiet
        line = "%s[ERROR]%s %s" % (C.RED, C.RESET, text) if C.enabled else "[ERROR] " + text
        self.buffer.append(line)
        sys.stderr.write(line + "\n")

    # ---- JSON
    def emit_json(self, obj):
        self.write(json.dumps(obj, ensure_ascii=False, indent=2, default=str))

    def emit(self, data, pretty):
        """pretty 是一个 callable(ui, data)。"""
        if self.as_json:
            self.emit_json(data)
        else:
            pretty(self, data)

    # ---- 表格
    def table(self, headers, rows, aligns=None):
        headers = [str(h) for h in headers]
        rows = [["" if c is None else str(c) for c in r] for r in rows]
        ncol = len(headers)
        widths = [dwidth(h) for h in headers]
        for r in rows:
            for i in range(min(ncol, len(r))):
                widths[i] = max(widths[i], dwidth(r[i]))
        aligns = aligns or ["left"] * ncol

        def fmt(cells):
            out = []
            for i in range(ncol):
                cell = cells[i] if i < len(cells) else ""
                out.append(pad_left(cell, widths[i]) if aligns[i] == "right" else pad(cell, widths[i]))
            return "  ".join(out).rstrip()

        self.write(fmt(headers))
        self.write("  ".join("-" * w for w in widths))
        for r in rows:
            self.write(fmt(r))

    # ---- 落盘
    def flush_out(self, path):
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8", errors="replace") as fh:
                fh.write("\n".join(self.buffer) + "\n")
            sys.stdout.write("[out] 结果已写入 %s\n" % os.path.abspath(path))
        except OSError as exc:
            sys.stderr.write("[ERROR] 写入 --out 失败: %s\n" % exc)
