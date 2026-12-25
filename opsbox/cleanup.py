# -*- coding: utf-8 -*-
"""opsbox · C 盘清理扫描：临时文件 / 缓存 / 更新残留 / 大文件

设计原则：
  1. 只扫描「约定俗成」的垃圾位置，不做全盘删除；
  2. 每个分类都有 safe 标记，safe=False 的默认不勾选（如 Windows.old、回收站）；
  3. 正在运行的 exe 解压目录（PyInstaller _MEIPASS）永远跳过，避免自己删自己。
"""
from __future__ import annotations

import ctypes
import glob
import json
import os
import shutil
import sys
import time

# ---------------------------------------------------------------- 分类定义
def _cats():
    la = os.environ.get("LOCALAPPDATA", r"%LOCALAPPDATA%")
    win = os.environ.get("SystemRoot", r"C:\Windows")
    prog = os.environ.get("PROGRAMDATA", r"C:\ProgramData")
    return [
        {
            "id": "user_temp", "name": "用户临时文件 %TEMP%",
            "paths": [os.path.join(la, "Temp")],
            "desc": "程序运行产生的临时文件，可以随时清理", "safe": True, "default": True,
        },
        {
            "id": "win_temp", "name": "系统临时文件 Windows\\Temp",
            "paths": [os.path.join(win, "Temp")],
            "desc": "系统级临时文件，部分被占用会跳过", "safe": True, "default": True,
        },
        {
            "id": "inetcache", "name": "IE/系统网络缓存 INetCache",
            "paths": [os.path.join(la, "Microsoft", "Windows", "INetCache")],
            "desc": "WinINet 网络缓存（部分程序共用）", "safe": True, "default": True,
        },
        {
            "id": "thumbcache", "name": "缩略图 / 图标缓存",
            "paths": [os.path.join(la, "Microsoft", "Windows", "Explorer", "thumbcache_*.db"),
                      os.path.join(la, "Microsoft", "Windows", "Explorer", "iconcache_*.db")],
            "desc": "资源管理器缩略图数据库，删除后会自动重建", "safe": True, "default": True,
        },
        {
            "id": "crash_dumps", "name": "程序崩溃转储 CrashDumps",
            "paths": [os.path.join(la, "CrashDumps")],
            "desc": "应用程序崩溃时生成的 dmp 文件", "safe": True, "default": True,
        },
        {
            "id": "wer", "name": "Windows 错误报告 WER",
            "paths": [os.path.join(prog, "Microsoft", "Windows", "WER", "ReportQueue"),
                      os.path.join(prog, "Microsoft", "Windows", "WER", "ReportArchive"),
                      os.path.join(la, "Microsoft", "Windows", "WER")],
            "desc": "Windows 错误报告缓存", "safe": True, "default": True,
        },
        {
            "id": "minidump", "name": "系统蓝屏小转储 Minidump",
            "paths": [os.path.join(win, "Minidump")],
            "desc": "蓝屏时生成的 minidump", "safe": True, "default": False,
        },
        {
            "id": "prefetch", "name": "预读取文件 Prefetch",
            "paths": [os.path.join(win, "Prefetch")],
            "desc": "加速启动的预读缓存，删除后程序首次启动会稍慢", "safe": True, "default": False,
        },
        {
            "id": "win_update", "name": "Windows 更新下载缓存",
            "paths": [os.path.join(win, "SoftwareDistribution", "Download")],
            "desc": "已下载的系统更新包，清理后不影响已安装更新", "safe": True, "default": False,
        },
        {
            "id": "delivery_opt", "name": "传递优化缓存",
            "paths": [os.path.join(win, "ServiceProfiles", "NetworkService", "AppData", "Local",
                                   "Microsoft", "Windows", "DeliveryOptimization", "Cache")],
            "desc": "Windows 更新 P2P 分发的缓存", "safe": True, "default": False,
        },
        {
            "id": "win_logs", "name": "Windows 日志 Logs",
            "paths": [os.path.join(win, "Logs"), os.path.join(win, "Panther")],
            "desc": "CBS / DISM / 安装日志（排查问题时会用到）", "safe": True, "default": False,
        },
        {
            "id": "chrome_cache", "name": "Chrome 缓存",
            "paths": [os.path.join(la, "Google", "Chrome", "User Data", "*", "Cache"),
                      os.path.join(la, "Google", "Chrome", "User Data", "*", "Code Cache"),
                      os.path.join(la, "Google", "Chrome", "User Data", "*", "Service Worker", "CacheStorage")],
            "desc": "清理后网页首次加载会重新下载静态资源", "safe": True, "default": True,
        },
        {
            "id": "edge_cache", "name": "Edge 缓存",
            "paths": [os.path.join(la, "Microsoft", "Edge", "User Data", "*", "Cache"),
                      os.path.join(la, "Microsoft", "Edge", "User Data", "*", "Code Cache")],
            "desc": "同 Chrome", "safe": True, "default": True,
        },
        {
            "id": "firefox_cache", "name": "Firefox 缓存",
            "paths": [os.path.join(la, "Mozilla", "Firefox", "Profiles", "*", "cache2")],
            "desc": "Firefox 网页缓存", "safe": True, "default": True,
        },
        {
            "id": "recycle_bin", "name": "回收站",
            "paths": [r"C:\$Recycle.Bin"],
            "desc": "回收站内文件（清空后不可恢复）", "safe": False, "default": False,
            "shell": "recycle",
        },
        {
            "id": "windows_old", "name": "旧系统备份 Windows.old",
            "paths": [os.path.join("C:\\", "Windows.old")],
            "desc": "升级前的旧系统备份，删除后无法回退到旧版本", "safe": False, "default": False,
        },
        {
            "id": "downloads", "name": "下载文件夹（仅参考）",
            "paths": [os.path.join(os.environ.get("USERPROFILE", r"C:\Users\Default"), "Downloads")],
            "desc": "用户下载目录，通常含重要文件，默认不勾选", "safe": False, "default": False,
        },
    ]


def _protected_prefixes():
    """永远不能动的路径：exe 解压目录、exe 所在目录、源码工程目录、opsbox 自己的配置目录"""
    out = []

    def add(p):
        if not p:
            return
        p = os.path.abspath(p).lower().rstrip("\\/")
        # 盘符根目录（C:\）不能作为保护前缀，否则整个盘都扫不到
        if len(p) <= 3 or p.endswith(":\\"):
            return
        out.append(p)

    add(getattr(sys, "_MEIPASS", None))
    try:
        add(os.path.dirname(os.path.abspath(sys.executable)))
    except Exception:
        pass
    try:
        add(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    except Exception:
        pass
    add(os.path.join(os.environ.get("LOCALAPPDATA", ""), "opsbox"))
    try:
        cwd = os.getcwd()
        if os.path.dirname(cwd) != cwd:  # 当前目录不是盘符根时也保护它（源码运行场景）
            add(cwd)
    except Exception:
        pass
    return out


_PROTECTED_CACHE = None


def _is_protected(path: str) -> bool:
    global _PROTECTED_CACHE
    if _PROTECTED_CACHE is None:
        _PROTECTED_CACHE = _protected_prefixes()
    low = os.path.abspath(path).lower()
    return any(low == p or low.startswith(p + os.sep) for p in _PROTECTED_CACHE)


def _expand(p: str) -> str:
    return os.path.expandvars(os.path.expanduser(p))


def _iter_targets(paths):
    """把分类里的 paths 展开成真实存在的文件/目录列表（支持 * 通配）"""
    for raw in paths:
        p = _expand(raw)
        if any(ch in p for ch in "*?"):
            for match in glob.glob(p):
                if not _is_protected(match):
                    yield match
        elif os.path.exists(p) and not _is_protected(p):
            yield p


# ---------------------------------------------------------------- 扫描
def _measure(path):
    """返回 (bytes, file_count)"""
    if os.path.isfile(path):
        try:
            return os.path.getsize(path), 1
        except OSError:
            return 0, 0
    total = files = 0
    for cur, dirs, names in os.walk(path, onerror=lambda e: None):
        dirs[:] = [d for d in dirs if not _is_protected(os.path.join(cur, d))]
        if _is_protected(cur):
            continue
        for name in names:
            fp = os.path.join(cur, name)
            try:
                total += os.path.getsize(fp)
                files += 1
            except OSError:
                pass
    return total, files


def scan(progress=None):
    """扫描所有分类，返回 [{id,name,desc,safe,default,bytes,files,paths:[存在的路径]}]"""
    result = []
    cats = _cats()
    for idx, cat in enumerate(cats):
        if progress:
            progress(idx, len(cats), cat["name"])
        total = files = 0
        found_paths = []
        for target in _iter_targets(cat["paths"]):
            found_paths.append(target)
            b, f = _measure(target)
            total += b
            files += f
        result.append({
            "id": cat["id"], "name": cat["name"], "desc": cat["desc"],
            "safe": cat["safe"], "default": cat["default"],
            "bytes": total, "files": files, "paths": found_paths,
            "exists": bool(found_paths),
        })
    return result


# ---------------------------------------------------------------- 清理
def _empty_recycle_bin():
    try:
        # SHERASE_NO_CONFIRMATION(1) | NOPROGRESSUI(2) | NOSOUND(4)
        res = ctypes.windll.shell32.SHEmptyRecycleBinW(None, None, 0x7)
        return res == 0
    except Exception:
        return False


def _remove_tree_contents(root):
    """删除 root 下的所有内容，保留 root 本身；返回 (freed, deleted, skipped, errors)"""
    freed = deleted = skipped = 0
    errors = []
    for cur, dirs, names in os.walk(root, topdown=False, onerror=lambda e: None):
        if _is_protected(cur):
            continue
        for name in names:
            fp = os.path.join(cur, name)
            try:
                size = os.path.getsize(fp)
            except OSError:
                size = 0
            try:
                os.remove(fp)
                freed += size
                deleted += 1
            except OSError as exc:
                skipped += 1
                if len(errors) < 20:
                    errors.append("%s: %s" % (fp, exc))
        for d in dirs:
            dp = os.path.join(cur, d)
            if _is_protected(dp):
                continue
            try:
                os.rmdir(dp)  # 只删空目录
            except OSError:
                pass
    return freed, deleted, skipped, errors


def clean(ids, dry_run=False, progress=None):
    """按分类 id 清理；返回 {freed, deleted, skipped, errors, cats}"""
    cats = {c["id"]: c for c in _cats()}
    freed = deleted = skipped = 0
    errors = []
    done = []
    for i, cid in enumerate(ids):
        cat = cats.get(cid)
        if not cat:
            continue
        if progress:
            progress(i, len(ids), cat["name"])
        before = 0
        for target in _iter_targets(cat["paths"]):
            if dry_run:
                b, f = _measure(target)
                before += b
                deleted += f
                continue
            if cat.get("shell") == "recycle":
                _empty_recycle_bin()
                continue
            if os.path.isfile(target):
                try:
                    size = os.path.getsize(target)
                    os.remove(target)
                    before += size
                    deleted += 1
                except OSError as exc:
                    skipped += 1
                    errors.append("%s: %s" % (target, exc))
            elif os.path.isdir(target):
                f, d, s, e = _remove_tree_contents(target)
                before += f
                deleted += d
                skipped += s
                errors.extend(e)
        freed += before
        done.append({"id": cid, "name": cat["name"], "bytes": before})
    return {"freed": freed, "deleted": deleted, "skipped": skipped,
            "errors": errors[:30], "cats": done, "dry_run": dry_run}


# ---------------------------------------------------------------- 回收站删除
class _SHFILEOPSTRUCTW(ctypes.Structure):
    _fields_ = [
        ("hwnd", ctypes.c_void_p),
        ("wFunc", ctypes.c_uint),
        ("pFrom", ctypes.c_wchar_p),
        ("pTo", ctypes.c_wchar_p),
        ("fFlags", ctypes.c_ushort),
        ("fAnyOperationsAborted", ctypes.c_int),
        ("hNameMappings", ctypes.c_void_p),
        ("lpszProgressTitle", ctypes.c_wchar_p),
    ]


def recycle_paths(paths):
    """把文件/目录移入回收站（可撤销）。返回 (成功数, 失败路径列表)"""
    FO_DELETE = 3
    FOF_ALLOWUNDO = 0x40
    FOF_NOCONFIRMATION = 0x10
    FOF_NOERRORUI = 0x400
    FOF_SILENT = 0x4
    ok, failed = 0, []
    try:
        shell32 = ctypes.windll.shell32
    except Exception:
        return 0, list(paths)

    for path in paths:
        try:
            text = path + "\0\0"
            buf = ctypes.create_unicode_buffer(text, len(text) + 1)
            op = _SHFILEOPSTRUCTW()
            op.wFunc = FO_DELETE
            op.pFrom = ctypes.cast(buf, ctypes.c_wchar_p)
            op.fFlags = FOF_ALLOWUNDO | FOF_NOCONFIRMATION | FOF_NOERRORUI | FOF_SILENT
            res = shell32.SHFileOperationW(ctypes.byref(op))
            if res == 0:
                ok += 1
            else:
                failed.append(path)
        except Exception:
            failed.append(path)
    return ok, failed


# ---------------------------------------------------------------- 大文件
def classify_bigfile(path: str) -> str:
    """给大文件一个清理建议标签"""
    low = path.lower()
    ext = os.path.splitext(low)[1]
    if "\\temp\\" in low or "\\tmp\\" in low or "\\windows\\temp\\" in low:
        return "临时文件 · 可清理"
    if ext in (".tmp", ".part", ".crdownload"):
        return "下载残留 · 可清理"
    if ext in (".log", ".dmp", ".old", ".bak"):
        return "日志/转储 · 可清理"
    if "\\cache" in low or "cache_" in low or "\\cache\\" in low:
        return "缓存 · 可清理"
    if ext in (".exe", ".msi", ".iso", ".img"):
        return "安装包/镜像 · 看是否需要"
    if ext in (".zip", ".rar", ".7z", ".tar", ".gz"):
        return "压缩包 · 看是否需要"
    if ext in (".mp4", ".mkv", ".avi", ".mov", ".flv", ".wmv"):
        return "视频 · 看是否需要"
    if ext in (".vhdx", ".vhd", ".vmdk", ".iso"):
        return "虚拟磁盘 · 看是否需要"
    if ext in (".dll", ".sys"):
        return "系统文件 · 不建议删"
    return "其他 · 看是否需要"


# ---------------------------------------------------------------- 目录大小缓存（剪枝用）
CACHE_PATH = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")),
                          "opsbox", "dirsize_cache.json")
CACHE_TTL = 3600          # 1 小时内有效
CACHE_MIN_SIZE = 1024 * 1024   # 只记 >= 1MB 的目录，避免缓存过大


def _load_dir_cache():
    try:
        with open(CACHE_PATH, "r", encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:
        return {}


def _save_dir_cache(cache):
    try:
        os.makedirs(os.path.dirname(CACHE_PATH), exist_ok=True)
        tmp = CACHE_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(cache, fh, ensure_ascii=False)
        os.replace(tmp, CACHE_PATH)
    except Exception:
        pass


# ---------------------------------------------------------------- 剪枝扫描
# 思路（用户提的剪枝算法）：
#   先看最外层目录的大小 —— 小于阈值的整棵剪掉（里面不可能有 >= 阈值 的大文件），
#   只往够大的目录里钻，钻进去之后对子目录重复同样的判断。
# 目录大小用「上次扫描时顺手量到的结果」做缓存（dirsize_cache.json，1 小时有效），
# 所以第一次扫是凉的（和普通扫描一样快），之后每次都直接按缓存剪枝，只走大目录。
_SKIP_DIRS = {"$recycle.bin", "system volume information", "winsxs", "windows.old",
              "$windows.~bt", "$windows.~ws", "recovery", "perflogs"}


def find_large_files(root="C:\\", min_size=100 * 1024 * 1024, limit=50, progress=None,
                     workers=None, use_cache=True):
    """扫描 >= min_size 的大文件（剪枝版）。

    算法：
      1) 并行 scandir 遍历（多线程 + 工作队列，和之前一样快）；
      2) 每进一个子目录前先查「目录大小缓存」——上次量过且 < 阈值 → 整棵剪掉不再进；
      3) 遍历时顺手累计「每个目录里文件的大小之和」，扫完自底向上汇总出每个目录的总大小，写回缓存；
      4) 第二次扫描开始，绝大多数小目录直接被剪掉，只往大目录里钻 → 快很多。
    """
    import heapq
    import queue
    import threading
    import time as _time

    cache = _load_dir_cache() if use_cache else {}
    now = _time.time()
    own = {}
    heap = []
    heap_lock = threading.Lock()
    q = queue.Queue()
    q.put(root)
    state = {"active": 0}
    cond = threading.Condition()
    scanned = {"dirs": 0, "files": 0, "pruned": 0}

    def worker():
        while True:
            with cond:
                while q.empty() and state["active"] > 0:
                    cond.wait(0.2)
                if q.empty() and state["active"] == 0:
                    return
                cur = q.get()
                state["active"] += 1
            total = 0
            try:
                with os.scandir(cur) as it:
                    for e in it:
                        try:
                            if e.is_dir(follow_symlinks=False):
                                low = e.name.lower()
                                if low in _SKIP_DIRS:
                                    continue
                                if hasattr(e, "is_junction") and e.is_junction():
                                    continue
                                if _is_protected(e.path):
                                    continue
                                # —— 剪枝：缓存里这个目录 < 阈值，里面不可能有大文件，整棵跳过 ——
                                c = cache.get(e.path) if use_cache else None
                                if c and now - c[1] < CACHE_TTL and c[0] < min_size:
                                    scanned["pruned"] += 1
                                    continue
                                q.put(e.path)
                            else:
                                scanned["files"] += 1
                                size = e.stat(follow_symlinks=False).st_size
                                total += size
                                if size >= min_size:
                                    with heap_lock:
                                        if len(heap) < limit:
                                            heapq.heappush(heap, (size, e.path))
                                        elif size > heap[0][0]:
                                            heapq.heapreplace(heap, (size, e.path))
                        except OSError:
                            continue
            except OSError:
                pass
            finally:
                own[cur] = total
                with cond:
                    state["active"] -= 1
                    scanned["dirs"] += 1
                    if progress and scanned["dirs"] % 300 == 0:
                        try:
                            progress(scanned["dirs"])
                        except Exception:
                            pass
                    cond.notify_all()

    n = workers or max(4, min(12, (os.cpu_count() or 4)))
    threads = [threading.Thread(target=worker, daemon=True) for _ in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    # 自底向上汇总：目录总大小 = 自己的文件 + 所有子目录
    sub = dict(own)
    for path in sorted(own, key=len, reverse=True):
        parent = os.path.dirname(path)
        if parent in sub:
            sub[parent] += sub[path]

    if use_cache and sub:
        upd = {p: [v, now] for p, v in sub.items() if v >= CACHE_MIN_SIZE}
        cache.update(upd)
        cache = {k: v for k, v in cache.items() if now - v[1] < CACHE_TTL * 6}
        _save_dir_cache(cache)

    if progress:
        try:
            progress(scanned["dirs"], scanned["pruned"])
        except Exception:
            pass

    return [{"path": p, "size": s} for s, p in sorted(heap, reverse=True)]


# ---------------------------------------------------------------- 磁盘概况
def disk_overview(drive="C:\\"):
    try:
        usage = shutil.disk_usage(drive)
        return {"drive": drive, "total": usage.total, "used": usage.used,
                "free": usage.free, "percent": round(usage.used * 100.0 / usage.total, 1)}
    except OSError:
        return {"drive": drive, "total": 0, "used": 0, "free": 0, "percent": 0}
