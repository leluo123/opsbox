# -*- coding: utf-8 -*-
"""opsbox · 文件读写类命令：read / write / ls / tree / find / grep / hash / tail / copy / move / del"""
from __future__ import annotations

import fnmatch
import hashlib
import os
import re
import shutil
import sys
import time

from .util import C, decode_bytes, dwidth, fmt_time, hexdump, human_size, looks_binary, pad

TEXT_LIMIT = 4 * 1024 * 1024  # 默认最多读 4MB 文本


# ------------------------------------------------------------------ 小工具
def abspath(p) -> str:
    return os.path.abspath(os.path.expandvars(os.path.expanduser(p)))


def parse_size(text: str) -> int:
    """'10M' / '512k' / '2G' / '1024' -> 字节"""
    if text is None:
        return None
    text = str(text).strip().upper()
    if not text:
        return None
    units = {"B": 1, "K": 1024, "KB": 1024, "M": 1024 ** 2, "MB": 1024 ** 2,
             "G": 1024 ** 3, "GB": 1024 ** 3, "T": 1024 ** 4, "TB": 1024 ** 4}
    m = re.match(r"^([0-9.]+)\s*([A-Z]*)$", text)
    if not m:
        raise ValueError("无法解析大小: %s" % text)
    return int(float(m.group(1)) * units.get(m.group(2) or "B", 1))


def _isdirlike(path) -> bool:
    return os.path.isdir(path)


# ------------------------------------------------------------------ read
def cmd_read(args, ui):
    path = abspath(args.path)
    if not os.path.exists(path):
        ui.err("路径不存在: %s" % path)
        return 1
    if os.path.isdir(path):
        ui.err("这是目录不是文件: %s（想看目录用 ls / tree）" % path)
        return 1

    size = os.path.getsize(path)
    limit = parse_size(args.max_bytes) if args.max_bytes else TEXT_LIMIT
    encoding = args.encoding

    if args.tail is not None:
        start = max(0, size - max(limit, 1))
        with open(path, "rb") as fh:
            fh.seek(start)
            raw = fh.read()
        text = raw.decode(encoding, "replace") if encoding else decode_bytes(raw)
        lines = text.splitlines()[-args.tail:]
        payload = {"path": path, "size": size, "mode": "tail", "lines": len(lines), "content": "\n".join(lines)}
        if ui.as_json:
            ui.emit_json(payload)
        else:
            ui.write("\n".join(lines))
        return 0

    with open(path, "rb") as fh:
        raw = fh.read(limit)
    truncated = size > len(raw)

    binary = looks_binary(raw) and not args.text and not encoding
    if args.hex or binary:
        dump = hexdump(raw, 16, limit=min(len(raw), limit))
        payload = {"path": path, "size": size, "mode": "hex", "bytes": len(raw), "content": "\n".join(dump)}
        if ui.as_json:
            ui.emit_json(payload)
        else:
            ui.write("\n".join(dump))
        return 0

    if encoding:
        try:
            text = raw.decode(encoding)
        except (UnicodeDecodeError, LookupError):
            text = raw.decode(encoding if encoding else "utf-8", "replace")
            ui.warn("按 %s 解码时出现非法字节，已用替换字符处理" % encoding)
    else:
        text = decode_bytes(raw)

    lines = text.splitlines()
    total = len(lines)
    if args.head is not None:
        lines = lines[:args.head]

    payload = {"path": path, "size": size, "mode": "text", "lines": len(lines),
               "total_lines_read": total, "truncated": truncated, "content": "\n".join(lines)}
    if ui.as_json:
        ui.emit_json(payload)
    else:
        if not args.raw and not ui.quiet:
            ui.write("%s── %s │ %s │ %d 行%s ──%s" % (
                C.GRAY, path, human_size(size), len(lines),
                "（已截断，仅前 %s）" % human_size(limit) if truncated else "", C.RESET))
        ui.write("\n".join(lines))
    return 0


# ------------------------------------------------------------------ write
def cmd_write(args, ui):
    path = abspath(args.path)
    if args.from_file:
        src = abspath(args.from_file)
        if not os.path.isfile(src):
            ui.err("源文件不存在: %s" % src)
            return 1
        with open(src, "rb") as fh:
            data = fh.read()
        encoding = None
    elif args.stdin:
        data = sys.stdin.buffer.read()
        encoding = None
    elif args.content is not None:
        encoding = args.encoding or "utf-8"
        content = args.content
        if args.newline and not content.endswith(("\n", "\r")):
            content += "\r\n" if os.name == "nt" and args.crlf else "\n"
        try:
            data = content.encode(encoding)
        except LookupError:
            ui.err("未知编码: %s" % encoding)
            return 1
    else:
        ui.err("没有内容：请用 -c \"文本\"、--from-file 文件 或 --stdin")
        return 1

    if args.mkdir:
        parent = os.path.dirname(path)
        if parent:
            os.makedirs(parent, exist_ok=True)

    mode = "ab" if args.append else "wb"
    existed = os.path.exists(path)
    try:
        with open(path, mode) as fh:
            fh.write(data)
    except OSError as exc:
        ui.err("写入失败: %s" % exc)
        return 1

    payload = {"path": path, "bytes": len(data), "append": bool(args.append),
               "created": not existed, "size": os.path.getsize(path), "encoding": encoding}
    if ui.as_json:
        ui.emit_json(payload)
    else:
        ui.ok("%s %s（%s，当前大小 %s）" % ("追加到" if args.append else "写入", path,
                                          human_size(len(data)), human_size(payload["size"])))
    return 0


# ------------------------------------------------------------------ ls
def cmd_ls(args, ui):
    path = abspath(args.path or ".")
    if not os.path.isdir(path):
        ui.err("目录不存在: %s" % path)
        return 1

    entries = []
    try:
        with os.scandir(path) as it:
            for entry in it:
                if not args.all and entry.name.startswith("."):
                    continue
                try:
                    st = entry.stat(follow_symlinks=False)
                except OSError:
                    continue
                entries.append({
                    "name": entry.name,
                    "type": "dir" if entry.is_dir(follow_symlinks=False) else "file",
                    "size": st.st_size,
                    "mtime": st.st_mtime,
                })
    except OSError as exc:
        ui.err("无法列出目录: %s" % exc)
        return 1

    key = {"name": lambda e: e["name"].lower(), "size": lambda e: e["size"], "time": lambda e: e["mtime"]}
    entries.sort(key=key.get(args.sort, key["name"]), reverse=args.reverse or args.sort in ("size", "time"))

    if ui.as_json:
        for e in entries:
            e["mtime"] = fmt_time(e["mtime"])
        ui.emit_json({"path": path, "count": len(entries), "entries": entries})
        return 0

    rows = []
    total = 0
    for e in entries:
        if e["type"] == "file":
            total += e["size"]
        mark = (C.BLUE + "[D]" + C.RESET) if (e["type"] == "dir" and C.enabled) else ("[D]" if e["type"] == "dir" else "   ")
        size_txt = "<DIR>" if e["type"] == "dir" else human_size(e["size"])
        rows.append([mark, size_txt, fmt_time(e["mtime"]), e["name"]])
    ui.write("%s%s%s（%d 项，文件合计 %s）" % (C.BOLD, path, C.RESET, len(entries), human_size(total)))
    ui.table(["类型", "大小", "修改时间", "名称"], rows, aligns=["left", "right", "left", "left"])
    return 0


# ------------------------------------------------------------------ tree
def cmd_tree(args, ui):
    root = abspath(args.path or ".")
    if not os.path.isdir(root):
        ui.err("目录不存在: %s" % root)
        return 1
    max_depth = args.depth if args.depth is not None else 2
    stats = {"dirs": 0, "files": 0, "bytes": 0}
    lines = [root]

    def walk(cur, prefix, depth):
        if depth > max_depth:
            return
        try:
            items = sorted(os.scandir(cur), key=lambda e: (not e.is_dir(follow_symlinks=False), e.name.lower()))
        except OSError:
            return
        for idx, entry in enumerate(items):
            last = idx == len(items) - 1
            branch = "`-- " if last else "|-- "
            if entry.is_dir(follow_symlinks=False):
                stats["dirs"] += 1
                lines.append(prefix + branch + entry.name + os.sep)
                walk(entry.path, prefix + ("    " if last else "|   "), depth + 1)
            else:
                stats["files"] += 1
                try:
                    stats["bytes"] += entry.stat(follow_symlinks=False).st_size
                except OSError:
                    pass
                lines.append(prefix + branch + entry.name)

    walk(root, "", 1)
    if ui.as_json:
        ui.emit_json({"path": root, "depth": max_depth, "stats": stats, "tree": lines})
    else:
        for line in lines:
            ui.write(line)
        ui.write("")
        ui.write("%d 个目录, %d 个文件, 合计 %s" % (stats["dirs"], stats["files"], human_size(stats["bytes"])))
    return 0


# ------------------------------------------------------------------ find
def cmd_find(args, ui):
    root = abspath(args.path or ".")
    if not os.path.exists(root):
        ui.err("路径不存在: %s" % root)
        return 1
    pattern = args.name or "*"
    min_size = parse_size(args.min_size) if args.min_size else None
    max_size = parse_size(args.max_size) if args.max_size else None
    now = time.time()
    older = args.older_days * 86400 if args.older_days is not None else None
    newer = args.newer_days * 86400 if args.newer_days is not None else None
    limit = args.limit or 200

    # —— 有 fd（45.6k★）且没加体积/时间过滤时走 fd ——
    _fd = shutil.which("fd")
    if _fd and min_size is None and max_size is None and older is None and newer is None:
        from .shellrun import run_process as _rp
        _argv = [_fd, "--glob", "--color=never", "--hidden", "--no-ignore",
                 pattern, root, "--max-results", str(limit)]
        if args.type in ("f", "file"):
            _argv += ["--type", "f"]
        elif args.type in ("d", "dir"):
            _argv += ["--type", "d"]
        _rc, _out, _el = _rp(_argv, timeout=120)
        _res = []
        for _ln in (_out or "").splitlines():
            try:
                _st = os.stat(_ln)
            except OSError:
                continue
            _res.append({"path": _ln, "size": _st.st_size, "mtime": _st.st_mtime})
        if ui.as_json:
            for r in _res:
                r["mtime"] = fmt_time(r["mtime"])
            ui.emit_json({"root": root, "pattern": pattern, "count": len(_res), "results": _res, "engine": "fd"})
            return 0
        if not _res:
            ui.write("没有匹配 %s 的条目" % pattern)
            return 0
        ui.table(["大小", "修改时间", "路径"],
                 [[human_size(r["size"]), fmt_time(r["mtime"]), r["path"]] for r in _res],
                 aligns=["right", "left", "left"])
        ui.write("共 %d 条（上限 %d · fd）" % (len(_res), limit))
        return 0

    results = []
    for cur, dirs, files in os.walk(root):
        if args.type in ("f", "file"):
            candidates = files
        elif args.type in ("d", "dir"):
            candidates = dirs
        else:
            candidates = files + dirs
        for name in candidates:
            if not fnmatch.fnmatch(name.lower(), pattern.lower()):
                continue
            full = os.path.join(cur, name)
            try:
                st = os.stat(full)
            except OSError:
                continue
            if min_size is not None and st.st_size < min_size:
                continue
            if max_size is not None and st.st_size > max_size:
                continue
            if older is not None and (now - st.st_mtime) < older:
                continue
            if newer is not None and (now - st.st_mtime) > newer:
                continue
            results.append({"path": full, "size": st.st_size, "mtime": st.st_mtime})
            if len(results) >= limit:
                break
        if len(results) >= limit:
            break

    if ui.as_json:
        for r in results:
            r["mtime"] = fmt_time(r["mtime"])
        ui.emit_json({"root": root, "pattern": pattern, "count": len(results), "results": results})
        return 0

    if not results:
        ui.write("没有匹配 %s 的条目" % pattern)
        return 0
    rows = [[human_size(r["size"]), fmt_time(r["mtime"]), r["path"]] for r in results]
    ui.table(["大小", "修改时间", "路径"], rows, aligns=["right", "left", "left"])
    ui.write("共 %d 条（上限 %d）" % (len(results), limit))
    return 0


# ------------------------------------------------------------------ grep
def cmd_grep(args, ui):
    target = abspath(args.path or ".")
    try:
        regex = re.compile(args.pattern, re.IGNORECASE if args.ignore_case else 0)
    except re.error as exc:
        ui.err("正则表达式有误: %s" % exc)
        return 1
    include = args.include or "*"
    max_hits = args.max or 200
    hits = []

    # —— 有 ripgrep 就先用它（GitHub 71k★，通常快 5~20 倍）——
    _rg = shutil.which("rg")
    if _rg:
        from .shellrun import run_process as _rp
        _argv = [_rg, "--line-number", "--no-heading", "--color=never", "--with-filename"]
        if getattr(args, "ignore_case", False):
            _argv.append("-i")
        if include and include != "*":
            _argv += ["--glob", include]
        _argv += ["--max-count", str(max_hits), args.pattern, target]
        _rc, _out, _el = _rp(_argv, timeout=120)
        for _ln in (_out or "").splitlines():
            if len(hits) >= max_hits:
                break
            _m = re.match(r"^(.*?):(\d+):(.*)$", _ln)
            if not _m:
                continue
            hits.append({"path": _m.group(1), "line": int(_m.group(2)), "text": _m.group(3).strip()[:500]})
        if ui.as_json:
            ui.emit_json({"pattern": args.pattern, "target": target, "count": len(hits), "hits": hits,
                          "engine": "ripgrep"})
            return 0
        for h in hits:
            ui.write("%s:%d: %s" % (h["path"], h["line"], h["text"]))
        ui.write("命中 %d 条（上限 %d · ripgrep）" % (len(hits), max_hits))
        return 0

    def scan_file(fpath):
        if len(hits) >= max_hits:
            return
        try:
            with open(fpath, "rb") as fh:
                raw = fh.read(args.max_bytes or 2 * 1024 * 1024)
        except OSError:
            return
        if looks_binary(raw):
            return
        text = decode_bytes(raw)
        for lineno, line in enumerate(text.splitlines(), 1):
            if regex.search(line):
                hits.append({"path": fpath, "line": lineno, "text": line.strip()[:500]})
                if len(hits) >= max_hits:
                    return

    if os.path.isfile(target):
        scan_file(target)
    else:
        for cur, _dirs, files in os.walk(target):
            for name in files:
                if fnmatch.fnmatch(name.lower(), include.lower()):
                    scan_file(os.path.join(cur, name))
                    if len(hits) >= max_hits:
                        break
            if len(hits) >= max_hits:
                break

    if ui.as_json:
        ui.emit_json({"pattern": args.pattern, "target": target, "count": len(hits), "hits": hits})
        return 0
    for h in hits:
        if C.enabled:
            ui.write("%s:%d%s: %s" % (C.GREEN, h["line"], C.RESET, h["text"]))
        else:
            ui.write("%s:%d: %s" % (h["path"], h["line"], h["text"]))
    ui.write("命中 %d 条（上限 %d）" % (len(hits), max_hits))
    return 0


# ------------------------------------------------------------------ hash
def _hash_file(path, algo):
    h = hashlib.new(algo)
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def cmd_hash(args, ui):
    target = abspath(args.path)
    algo = (args.algo or "sha256").lower()
    if algo not in ("md5", "sha1", "sha256", "sha512"):
        ui.err("不支持的算法: %s" % algo)
        return 1
    if not os.path.exists(target):
        ui.err("路径不存在: %s" % target)
        return 1

    if os.path.isfile(target):
        digest = _hash_file(target, algo)
        if ui.as_json:
            ui.emit_json({"path": target, "algo": algo, "size": os.path.getsize(target), "hash": digest})
        else:
            ui.write("%s  %s" % (digest, target))
        return 0

    rows = []
    for cur, _dirs, files in os.walk(target):
        for name in files:
            full = os.path.join(cur, name)
            try:
                rows.append([algo.upper(), _hash_file(full, algo), human_size(os.path.getsize(full)), full])
            except OSError:
                continue
            if len(rows) >= (args.limit or 200):
                break
    if ui.as_json:
        ui.emit_json({"root": target, "algo": algo,
                      "files": [{"path": r[3], "size": r[2], "hash": r[1]} for r in rows]})
    else:
        ui.table(["算法", "摘要", "大小", "路径"], rows)
    return 0


# ------------------------------------------------------------------ tail
def cmd_tail(args, ui):
    path = abspath(args.path)
    if not os.path.isfile(path):
        ui.err("文件不存在: %s" % path)
        return 1
    nlines = args.lines or 20

    with open(path, "rb") as fh:
        fh.seek(0, os.SEEK_END)
        size = fh.tell()
        start = max(0, size - 128 * 1024)
        fh.seek(start)
        chunk = fh.read()
        pos = size
    lines = decode_bytes(chunk).splitlines()[-nlines:]
    for line in lines:
        ui.write(line)

    if not args.follow:
        return 0

    ui.write("%s-- 正在跟踪 %s（Ctrl+C 退出）--%s" % (C.GRAY, path, C.RESET))
    try:
        while True:
            time.sleep(args.interval or 0.5)
            try:
                cur_size = os.path.getsize(path)
            except OSError:
                continue
            if cur_size < pos:  # 文件被截断/轮转
                pos = 0
                with open(path, "rb") as fh:
                    data = fh.read()
                ui.write(decode_bytes(data), )
                pos = len(data)
                continue
            if cur_size > pos:
                with open(path, "rb") as fh:
                    fh.seek(pos)
                    data = fh.read()
                pos += len(data)
                for line in decode_bytes(data).splitlines():
                    ui.write(line)
    except KeyboardInterrupt:
        ui.write("\n-- 已停止跟踪 --")
    return 0


# ------------------------------------------------------------------ copy / move / del / mkdir
def cmd_copy(args, ui):
    src, dst = abspath(args.src), abspath(args.dst)
    if not os.path.exists(src):
        ui.err("源路径不存在: %s" % src)
        return 1
    try:
        if os.path.isdir(src):
            if not args.recursive:
                ui.err("源是目录，请加 -r/--recursive")
                return 1
            if os.path.isdir(dst) and os.path.basename(src.rstrip("\\/")) not in dst:
                dst = os.path.join(dst, os.path.basename(src.rstrip("\\/")))
            shutil.copytree(src, dst, dirs_exist_ok=True)
        else:
            parent = os.path.dirname(dst)
            if parent:
                os.makedirs(parent, exist_ok=True)
            shutil.copy2(src, dst)
    except OSError as exc:
        ui.err("复制失败: %s" % exc)
        return 1
    ui.ok("已复制 %s -> %s" % (src, dst))
    if ui.as_json:
        ui.emit_json({"op": "copy", "src": src, "dst": dst})
    return 0


def cmd_move(args, ui):
    src, dst = abspath(args.src), abspath(args.dst)
    if not os.path.exists(src):
        ui.err("源路径不存在: %s" % src)
        return 1
    try:
        shutil.move(src, dst)
    except OSError as exc:
        ui.err("移动失败: %s" % exc)
        return 1
    ui.ok("已移动 %s -> %s" % (src, dst))
    return 0


def cmd_del(args, ui):
    target = abspath(args.path)
    if not os.path.exists(target):
        if args.force:
            ui.warn("不存在（忽略）: %s" % target)
            return 0
        ui.err("路径不存在: %s" % target)
        return 1
    try:
        if os.path.isdir(target):
            if not args.recursive:
                ui.err("目标是目录，请加 -r/--recursive")
                return 1
            if args.dry_run:
                ui.write("[dry-run] 将删除目录 %s" % target)
            else:
                shutil.rmtree(target)
        else:
            if args.dry_run:
                ui.write("[dry-run] 将删除文件 %s" % target)
            else:
                os.remove(target)
    except OSError as exc:
        ui.err("删除失败: %s" % exc)
        return 1
    if not args.dry_run:
        ui.ok("已删除 %s" % target)
    if ui.as_json:
        ui.emit_json({"op": "delete", "path": target, "dry_run": bool(args.dry_run)})
    return 0


def cmd_mkdir(args, ui):
    path = abspath(args.path)
    os.makedirs(path, exist_ok=True)
    ui.ok("目录已就绪: %s" % path)
    return 0
