# -*- coding: utf-8 -*-
"""从 exe / lnk 提取 16x16 小图标 → tk.PhotoImage（纯 ctypes，不依赖 Pillow）

流程: SHGetFileInfoW(SHGFI_ICON|SHGFI_SMALLICON) -> HICON
      GetIconInfo -> hbmColor -> GetDIBits(32bpp) -> RGBA
      Tk PhotoImage.put + transparency_set
"""
from __future__ import annotations

import ctypes
import os
from ctypes import wintypes

SHGFI_ICON = 0x100
SHGFI_SMALLICON = 0x1
SHGFI_USEFILEATTRIBUTES = 0x10

user32 = ctypes.windll.user32
gdi32 = ctypes.windll.gdi32
shell32 = ctypes.windll.shell32


class SHFILEINFOW(ctypes.Structure):
    _fields_ = [("hIcon", wintypes.HICON), ("iIcon", ctypes.c_int), ("dwAttributes", wintypes.DWORD),
                ("szDisplayName", wintypes.WCHAR * 260), ("szTypeName", wintypes.WCHAR * 80)]


class ICONINFO(ctypes.Structure):
    _fields_ = [("fIcon", wintypes.BOOL), ("xHotspot", wintypes.DWORD), ("yHotspot", wintypes.DWORD),
                ("hbmMask", wintypes.HBITMAP), ("hbmColor", wintypes.HBITMAP)]


class BITMAP(ctypes.Structure):
    _fields_ = [("bmType", wintypes.LONG), ("bmWidth", wintypes.LONG), ("bmHeight", wintypes.LONG),
                ("bmWidthBytes", wintypes.LONG), ("bmPlanes", wintypes.WORD),
                ("bmBitsPixel", wintypes.WORD), ("bmBits", ctypes.c_void_p)]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG),
                ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD),
                ("biCompression", wintypes.DWORD), ("biSizeImage", wintypes.DWORD),
                ("biXPelsPerMeter", wintypes.LONG), ("biYPelsPerMeter", wintypes.LONG),
                ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD)]


_CACHE = {}


def _setup():
    """把所有用到的 API 原型设好（64 位下不设 argtypes 会把指针截断成 int）"""
    shell32.SHGetFileInfoW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD,
                                       ctypes.POINTER(SHFILEINFOW), wintypes.UINT, wintypes.UINT]
    shell32.SHGetFileInfoW.restype = ctypes.c_size_t

    user32.GetIconInfo.argtypes = [wintypes.HICON, ctypes.POINTER(ICONINFO)]
    user32.GetIconInfo.restype = wintypes.BOOL
    user32.DestroyIcon.argtypes = [wintypes.HICON]
    user32.DestroyIcon.restype = wintypes.BOOL
    user32.GetDC.argtypes = [wintypes.HWND]
    user32.GetDC.restype = wintypes.HDC
    user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
    user32.ReleaseDC.restype = ctypes.c_int

    gdi32.GetObjectW.argtypes = [wintypes.HGDIOBJ, ctypes.c_int, ctypes.c_void_p]
    gdi32.GetObjectW.restype = ctypes.c_int
    gdi32.GetDIBits.argtypes = [wintypes.HDC, wintypes.HBITMAP, wintypes.UINT, wintypes.UINT,
                                ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT]
    gdi32.GetDIBits.restype = ctypes.c_int
    gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
    gdi32.DeleteObject.restype = wintypes.BOOL


_setup()


def _hicon_for(path):
    info = SHFILEINFOW()
    flags = SHGFI_ICON | SHGFI_SMALLICON
    if not os.path.exists(path):
        flags |= SHGFI_USEFILEATTRIBUTES
    res = shell32.SHGetFileInfoW(path, 0, ctypes.byref(info), ctypes.sizeof(info), flags)
    if res == 0 or not info.hIcon:
        return None
    return info.hIcon


def _hicon_rgba(hicon):
    """HICON -> (w, h, bytearray RGBA)，失败返回 None"""
    ii = ICONINFO()
    if not user32.GetIconInfo(hicon, ctypes.byref(ii)):
        return None
    try:
        hbm = ii.hbmColor
        if not hbm:
            return None
        bm = BITMAP()
        if not gdi32.GetObjectW(hbm, ctypes.sizeof(bm), ctypes.byref(bm)):
            return None
        w, h = bm.bmWidth, bm.bmHeight
        if w <= 0 or h <= 0 or w > 256:
            return None

        hdc = user32.GetDC(None)
        bi = BITMAPINFOHEADER()
        bi.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        bi.biWidth = w
        bi.biHeight = -h           # 负数 = 自顶向下
        bi.biPlanes = 1
        bi.biBitCount = 32
        bi.biCompression = 0       # BI_RGB
        buf = (ctypes.c_ubyte * (w * h * 4))()
        lines = gdi32.GetDIBits(hdc, hbm, 0, h, buf, ctypes.byref(bi), 0)
        user32.ReleaseDC(None, hdc)
        if not lines:
            return None
        return w, h, bytes(buf)
    finally:
        if ii.hbmColor:
            gdi32.DeleteObject(ii.hbmColor)
        if ii.hbmMask:
            gdi32.DeleteObject(ii.hbmMask)


def icon_photo(path):
    """返回 tk.PhotoImage（16x16）或 None。同一路径有缓存。需要已有 Tk 根窗口。"""
    if not path:
        return None
    key = path.lower()
    if key in _CACHE:
        return _CACHE[key]

    img = None
    try:
        import tkinter as tk
        hicon = _hicon_for(path)
        if hicon:
            try:
                got = _hicon_rgba(hicon)
            finally:
                user32.DestroyIcon(hicon)
            if got:
                w, h, data = got
                # BGRA -> PhotoImage
                photo = tk.PhotoImage(width=w, height=h)
                rows = []
                for y in range(h):
                    cells = []
                    base = y * w * 4
                    for x in range(w):
                        b, g, r, a = data[base + x * 4: base + x * 4 + 4]
                        cells.append("#%02x%02x%02x" % (r, g, b))
                    rows.append("{" + " ".join(cells) + "}")
                photo.put(" ".join(rows))
                for y in range(h):
                    base = y * w * 4
                    for x in range(w):
                        if data[base + x * 4 + 3] == 0:
                            try:
                                photo.transparency_set(x, y, True)
                            except Exception:
                                pass
                img = photo
    except Exception:
        img = None

    _CACHE[key] = img
    return img


def clear_cache():
    _CACHE.clear()
