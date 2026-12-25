# -*- coding: utf-8 -*-
"""opsbox · 命令执行层：cmd / powershell / 直接启动进程（带超时、流式输出、编码自适应）"""
from __future__ import annotations

import base64
import os
import queue
import shutil
import subprocess
import sys
import threading
import time

from .util import decode_bytes

CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0
TIMEOUT_RC = 124


def _kill_tree(pid: int) -> None:
    """杀掉整个进程树（Windows 用 taskkill /T）。"""
    try:
        if os.name == "nt":
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(pid)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=CREATE_NO_WINDOW,
            )
        else:
            os.kill(pid, 9)
    except Exception:
        pass


def find_powershell(prefer_pwsh: bool = False):
    names = ("pwsh.exe", "powershell.exe") if prefer_pwsh else ("powershell.exe", "pwsh.exe")
    for name in names:
        path = shutil.which(name)
        if path:
            return path
    return None


# ------------------------------------------------------------------ 命令行构造
def build_cmd_argv(command: str) -> str:
    """交给 cmd.exe /d /s /c 执行。返回原始命令行字符串，避开 MSVC 反斜杠转义规则。"""
    return 'cmd.exe /d /s /c "%s"' % command


def build_ps_argv(script: str, prefer_pwsh: bool = False) -> list:
    """PowerShell：统一输出编码为 UTF-8，再用 -EncodedCommand 传脚本，彻底避开引号地狱。"""
    exe = find_powershell(prefer_pwsh)
    if not exe:
        raise FileNotFoundError("找不到 powershell.exe / pwsh.exe")
    prelude = (
        "$ErrorActionPreference='Continue';"
        "$ProgressPreference='SilentlyContinue';"
        "try{[Console]::OutputEncoding=[System.Text.Encoding]::UTF8}catch{};"
        "$OutputEncoding=[System.Text.Encoding]::UTF8;"
    )
    payload = base64.b64encode((prelude + script).encode("utf-16-le")).decode("ascii")
    return [
        exe, "-NoLogo", "-NoProfile", "-NonInteractive",
        "-ExecutionPolicy", "Bypass", "-EncodedCommand", payload,
    ]


# ------------------------------------------------------------------ 执行
def run_process(argv, timeout: float = 0.0, cwd: str = None, stream: bool = False,
                stdin_text: str = None, env: dict = None, shell: bool = False):
    """执行进程并收集输出。

    返回 (returncode, output_text, elapsed_seconds)
      - timeout<=0 表示不限时；
      - stream=True 时边跑边打印（同时返回值里也带完整输出）。
    """
    started = time.time()
    try:
        proc = subprocess.Popen(
            argv,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            stdin=subprocess.PIPE if stdin_text is not None else subprocess.DEVNULL,
            cwd=cwd or None,
            env=env,
            shell=shell,
            creationflags=CREATE_NO_WINDOW,   # 静默窗口：不弹黑框
        )
    except FileNotFoundError:
        return 127, "无法启动进程：找不到可执行文件（%s）" % (argv if isinstance(argv, str) else argv[0]), 0.0
    except OSError as exc:
        return 126, "无法启动进程：%s" % exc, 0.0

    chunks = []
    timed_out = False
    stdin_bytes = stdin_text.encode("utf-8") if isinstance(stdin_text, str) else stdin_text

    if stream:
        if stdin_bytes is not None:
            try:
                proc.stdin.write(stdin_bytes)
                proc.stdin.close()
            except Exception:
                pass
        q = queue.Queue()

        def _reader():
            try:
                for raw in iter(proc.stdout.readline, b""):
                    q.put(raw)
            except Exception:
                pass
            finally:
                q.put(None)

        threading.Thread(target=_reader, daemon=True).start()
        deadline = (started + timeout) if timeout and timeout > 0 else None
        while True:
            wait = 0.2
            if deadline is not None:
                left = deadline - time.time()
                if left <= 0:
                    timed_out = True
                    break
                wait = min(wait, left)
            try:
                raw = q.get(timeout=wait)
            except queue.Empty:
                if proc.poll() is not None and q.empty():
                    break
                continue
            if raw is None:
                break
            text = decode_bytes(raw)
            chunks.append(text)
            sys.stdout.write(text if text.endswith("\n") else text + "\n")
            sys.stdout.flush()
        if timed_out:
            _kill_tree(proc.pid)
        try:
            proc.wait(timeout=5)
        except Exception:
            pass
    else:
        try:
            out, _ = proc.communicate(input=stdin_bytes, timeout=(timeout if timeout and timeout > 0 else None))
            chunks.append(decode_bytes(out or b""))
        except subprocess.TimeoutExpired:
            timed_out = True
            _kill_tree(proc.pid)
            try:
                out, _ = proc.communicate(timeout=5)
            except Exception:
                out = b""
            chunks.append(decode_bytes(out or b""))

    rc = proc.returncode if proc.returncode is not None else -1
    if timed_out:
        rc = TIMEOUT_RC
    elapsed = time.time() - started
    text = "".join(chunks)
    if timed_out:
        text += "\n[TIMEOUT] 超过 %.1fs，已终止进程树\n" % timeout
    return rc, text, elapsed


# ------------------------------------------------------------------ 三个入口
def run_cmd(command: str, **kw):
    return run_process(build_cmd_argv(command), **kw)


def run_ps(script: str, prefer_pwsh: bool = False, **kw):
    try:
        argv = build_ps_argv(script, prefer_pwsh)
    except FileNotFoundError as exc:
        return 127, str(exc), 0.0
    return run_process(argv, **kw)


def run_program(args_list, **kw):
    """直接 CreateProcess 启动（不经 shell）。"""
    return run_process(args_list, **kw)
