# -*- coding: utf-8 -*-
"""opsbox · AI Agent 内核 —— 照着 pi agent 魔改

pi（github.com/earendil-works/pi / @earendil-works/pi-agent-core）是一个「极简 agent harness」：
系统提示 + 工具 schema + 工具调用循环（模型 → tool_calls → 执行 → 结果回填 → 再问模型），
自带 read / write / edit / bash 四件套。

这里 1:1 复刻它的循环形状，并加了 opsbox 自己的运维工具：
    read / write / edit / bash                      ← pi 原味四件套
    sysinfo / bigfiles / clean_scan / lan / dnsdiag / startup / ports   ← opsbox 魔改

用法：
    from . import agent
    final, history = agent.run_agent(cfg, [{"role": "user", "content": "..."}],
                                     on_event=lambda kind, *p: ...)
事件 kind： tool_call(name, args_raw) / tool_result(name, out) / note(text) / final(text)
"""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request

from . import ai
from .util import decode_bytes

MAX_STEPS = 12
TOOL_OUTPUT_LIMIT = 6000

AGENT_SYSTEM_PROMPT = ai.SYSTEM_PROMPT + """

【Agent 模式】你在一个工具循环里工作（pi agent 风格的 agent loop）：
- 先用工具拿事实，再下结论；不要空口编造数据。
- 工具：bash(cmd/powershell)、read、write、edit（pi 同款四件套）+ opsbox 的
  sysinfo（设备体检）/ bigfiles（剪枝扫大盘）/ clean_scan（垃圾体检）/ lan（局域网设备）/
  dnsdiag（四层网络诊断）/ startup（启动项）/ ports（端口扫描）。
- 同一个工具别反复空转；工具报错就换条路。最多 12 步必须给出最终答复。
- 要写/跑 .bat 或 .ps1 用 run_script（已授权：ps1 自动 -ExecutionPolicy Bypass 且带 BOM，bat 用 GBK 存盘）；
  脚本默认落在 %LOCALAPPDATA%\\opsbox\\scripts\\ ，长脚本别硬塞进 bash 的引号里。
- 查外设/串口/蓝牙/无线 ADB 用 devlist、adb 工具。
- 删除、写文件、改注册表、kill 进程这类动作先说明风险和回滚办法。
- 最终答复用简体中文：先结论，再依据，再给下一步操作。"""


# ---------------------------------------------------------------- 工具 schema
TOOLS = [
    {"type": "function", "function": {
        "name": "bash",
        "description": "执行系统命令（cmd.exe 或 PowerShell），返回退出码和输出。",
        "parameters": {"type": "object", "properties": {
            "command": {"type": "string", "description": "要执行的命令"},
            "shell": {"type": "string", "enum": ["cmd", "ps"], "description": "cmd=cmd.exe（默认），ps=PowerShell"},
            "timeout": {"type": "number", "description": "超时秒数，默认 60"},
            "cwd": {"type": "string", "description": "工作目录，默认当前目录"},
        }, "required": ["command"]}}},
    {"type": "function", "function": {
        "name": "read",
        "description": "读文本文件的前 N 行（带行号）。",
        "parameters": {"type": "object", "properties": {
            "path": {"type": "string", "description": "文件路径（绝对路径）"},
            "offset": {"type": "integer", "description": "起始行，从 1 开始"},
            "limit": {"type": "integer", "description": "最多读多少行，默认 200"},
        }, "required": ["path"]}}},
    {"type": "function", "function": {
        "name": "write",
        "description": "把 content 写到 path（整个文件覆盖，UTF-8，目录不存在会创建）。",
        "parameters": {"type": "object", "properties": {
            "path": {"type": "string"},
            "content": {"type": "string"},
        }, "required": ["path", "content"]}}},
    {"type": "function", "function": {
        "name": "edit",
        "description": "在文件里把 oldText 精确替换为 newText；oldText 必须只出现一次。",
        "parameters": {"type": "object", "properties": {
            "path": {"type": "string"},
            "oldText": {"type": "string"},
            "newText": {"type": "string"},
        }, "required": ["path", "oldText", "newText"]}}},
    {"type": "function", "function": {
        "name": "sysinfo",
        "description": "本机体检：型号/系统版本/CPU/内存/显卡/硬盘健康/各盘剩余空间。",
        "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {
        "name": "bigfiles",
        "description": "用剪枝算法扫某个盘/目录的大文件（按大小倒序，返回路径+大小）。",
        "parameters": {"type": "object", "properties": {
            "root": {"type": "string", "description": "根目录，如 C:\\\\ 或 C:\\\\Users"},
            "min_mb": {"type": "number", "description": "最小 MB，默认 100"},
            "limit": {"type": "integer", "description": "最多返回多少条，默认 30"},
        }, "required": ["root"]}}},
    {"type": "function", "function": {
        "name": "clean_scan",
        "description": "扫描系统垃圾/可清理目录（只读，不删除）：每类体积、是否默认勾选。",
        "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {
        "name": "lan",
        "description": "扫描局域网同网段设备：ping 存活 + ARP 厂商 + 主机名 + 端口指纹。",
        "parameters": {"type": "object", "properties": {
            "cidr": {"type": "string", "description": "网段如 192.168.1.0/24；不传则用本机活动网段"},
        }}}},
    {"type": "function", "function": {
        "name": "dnsdiag",
        "description": "四层网络诊断：网关 → 公网TCP443 → DNS → HTTPS，返回结论和建议。",
        "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {
        "name": "startup",
        "description": "列出开机启动项（注册表 Run + 启动文件夹），含启用状态。",
        "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {
        "name": "ports",
        "description": "TCP 端口扫描：目标可以是 IP / 域名 / CIDR。",
        "parameters": {"type": "object", "properties": {
            "target": {"type": "string"},
            "ports": {"type": "string", "description": "端口表达式，如 80,443 或 1-1024"},
            "timeout": {"type": "number", "description": "单端口超时秒，默认 1.0"},
        }, "required": ["target"]}}},    {"type": "function", "function": {
        "name": "run_script",
        "description": "写并执行 .ps1 / .bat 脚本（已授权）。给 content 就先保存再跑；给 path 就跑已有脚本。ps1 自动 -ExecutionPolicy Bypass，bat 用 cmd。脚本默认存 %LOCALAPPDATA%\\opsbox\\scripts\\。",
        "parameters": {"type": "object", "properties": {
            "kind": {"type": "string", "enum": ["ps1", "bat"], "description": "脚本类型，默认 ps1"},
            "name": {"type": "string", "description": "脚本文件名（自动加扩展名）"},
            "content": {"type": "string", "description": "脚本内容（多行）"},
            "path": {"type": "string", "description": "已有脚本路径（和 content 二选一）"},
            "args": {"type": "string", "description": "传给脚本的参数，可写 'a b c'"},
            "timeout": {"type": "number", "description": "超时秒，默认 120"},
        }, "required": []}}},
    {"type": "function", "function": {
        "name": "devlist",
        "description": "外设一览：USB 设备、蓝牙设备、串口（COM）列表。",
        "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {
        "name": "adb",
        "description": "无线 ADB：devices（列设备）/ connect <ip:port> / disconnect / scan（局域网 5555）/ mdns。",
        "parameters": {"type": "object", "properties": {
            "action": {"type": "string", "enum": ["devices", "connect", "disconnect", "scan", "mdns"]},
            "addr": {"type": "string", "description": "ip:port（connect/disconnect 用）"},
        }, "required": ["action"]}}},
]


# ---------------------------------------------------------------- 工具实现
def _abs(path):
    return os.path.abspath(os.path.expandvars(os.path.expanduser(str(path or ""))))


def _hs(n):
    num = float(n or 0)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if num < 1024 or unit == "TB":
            return ("%d B" % num) if unit == "B" else ("%.1f %s" % (num, unit))
        num /= 1024.0
    return str(num)


def _t_bash(a):
    from . import shellrun
    cmd = str(a.get("command") or "").strip()
    if not cmd:
        return "错误：command 为空"
    shell = str(a.get("shell") or "cmd").lower()
    timeout = float(a.get("timeout") or 60)
    cwd = a.get("cwd") or None
    if shell in ("ps", "powershell", "pwsh"):
        rc, out, el = shellrun.run_ps(cmd, timeout=timeout, cwd=cwd)
    else:
        rc, out, el = shellrun.run_cmd(cmd, timeout=timeout, cwd=cwd)
    return "exit=%s (%.1fs)\n%s" % (rc, el, (out or "").strip()[:TOOL_OUTPUT_LIMIT])


def _t_read(a):
    path = _abs(a.get("path"))
    if not os.path.isfile(path):
        return "错误：文件不存在 %s" % path
    try:
        with open(path, "rb") as fh:
            raw = fh.read(1024 * 1024)
    except OSError as exc:
        return "错误：读文件失败 %s" % exc
    text = decode_bytes(raw)
    lines = text.splitlines()
    off = max(1, int(a.get("offset") or 1))
    lim = max(1, min(int(a.get("limit") or 200), 800))
    sel = lines[off - 1: off - 1 + lim]
    if not sel:
        return "(空文件或 offset 超出范围，共 %d 行)" % len(lines)
    body = "\n".join("%5d| %s" % (off + i, ln[:500]) for i, ln in enumerate(sel))
    tail = off - 1 + len(sel)
    if tail < len(lines):
        body += "\n…(共 %d 行，已读到第 %d 行)" % (len(lines), tail)
    return body


def _t_write(a):
    path = _abs(a.get("path"))
    content = str(a.get("content") or "")
    try:
        parent = os.path.dirname(path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="") as fh:
            fh.write(content)
    except OSError as exc:
        return "错误：写文件失败 %s" % exc
    return "已写入 %d 字符 → %s" % (len(content), path)


def _t_edit(a):
    path = _abs(a.get("path"))
    old = str(a.get("oldText") or "")
    new = str(a.get("newText") or "")
    if not old:
        return "错误：oldText 不能为空"
    if not os.path.isfile(path):
        return "错误：文件不存在 %s" % path
    with open(path, "rb") as fh:
        text = decode_bytes(fh.read())
    cnt = text.count(old)
    if cnt == 0:
        return "错误：文件里找不到 oldText（可能换行/空格不一致）"
    if cnt > 1:
        return "错误：oldText 出现 %d 次不唯一，请带上更多上下文" % cnt
    with open(path, "w", encoding="utf-8", newline="") as fh:
        fh.write(text.replace(old, new, 1))
    return "已替换 1 处 → %s" % path


def _t_sysinfo(_a):
    from . import hardware
    info = hardware.collect()
    return hardware.summary_text(info)


def _t_bigfiles(a):
    from . import cleanup
    root = str(a.get("root") or "C:\\")
    min_mb = float(a.get("min_mb") or 100)
    limit = int(a.get("limit") or 30)
    items = cleanup.find_large_files(root, min_size=int(min_mb * 1024 * 1024), limit=limit)
    if not items:
        return "%s 下没有 ≥ %s MB 的文件" % (root, min_mb)
    lines = ["%s 下 ≥ %s MB 的大文件（共 %d 条）:" % (root, min_mb, len(items))]
    for it in items:
        lines.append("%10s  %s" % (_hs(it["size"]), it["path"]))
    return "\n".join(lines)


def _t_clean_scan(_a):
    from . import cleanup
    cats = cleanup.scan()
    lines = ["%d 类可清理目录（只读结果）:" % len(cats)]
    total = 0
    for c in cats:
        total += c.get("bytes", 0)
        lines.append("%-24s %10s  %5d 文件  安全=%s 默认勾=%s  %s" % (
            c["name"], _hs(c["bytes"]), c.get("files", 0), c.get("safe"), c.get("default"),
            "" if c.get("exists") else "(不存在)"))
    lines.append("合计 %s" % _hs(total))
    return "\n".join(lines)


def _t_lan(a):
    from . import netinfo
    cidr = a.get("cidr")
    snap = None
    if not cidr:
        snap = netinfo.snapshot()
        cidr = netinfo.local_subnet(snap)
    if not cidr:
        return "错误：取不到本机网段，请直接传 cidr"
    res = netinfo.scan_lan(cidr)
    alive = res.get("alive") or []
    lines = ["网段 %s：扫描 %s 台，存活 %d 台（网关 %s）" % (cidr, res.get("scanned"), len(alive), res.get("gateway") or "?")]
    for d in alive[:60]:
        lines.append("%-15s %-17s %-10s %s %s %s" % (
            d.get("ip"), d.get("mac") or "-", (d.get("vendor") or "-")[:10],
            d.get("kind") or "", ("网关" if d.get("is_gateway") else ""),
            d.get("hostname") or ""))
    return "\n".join(lines)


def _t_dnsdiag(_a):
    from . import netdiag
    res = netdiag.chain_diagnose()
    lines = []
    for s in res.get("steps", []):
        lines.append("[%s] %s — %s" % (s.get("status"), s.get("name"), s.get("detail")))
    lines.append("结论: " + (res.get("conclusion") or ""))
    for adv in res.get("advice") or []:
        lines.append("  - " + adv)
    return "\n".join(lines)


def _t_startup(_a):
    from . import startup as st
    items = st.list_items()
    on = [i for i in items if i.get("enabled")]
    lines = ["启动项 %d 条（启用 %d）：" % (len(items), len(on))]
    for i in items[:60]:
        lines.append("[%s] %-28s %-8s %s" % ("开" if i.get("enabled") else "禁", (i.get("name") or "")[:28],
                                             i.get("kind") or "", (i.get("command") or "")[:90]))
    return "\n".join(lines)


def _t_ports(a):
    from . import scanners
    res = scanners.scan_hosts(str(a.get("target") or ""), ports_spec=str(a.get("ports") or "80,443,3389,445"),
                              timeout=float(a.get("timeout") or 1.0))
    opens = res.get("open") or []
    lines = ["%s：扫 %d 端口 × %d 主机，开放 %d 个（%.1fs）" % (
        res.get("target"), res.get("ports_scanned"), len(res.get("hosts") or {}), len(opens), res.get("elapsed", 0))]
    for o in opens[:80]:
        lines.append("%-16s %5d  %-10s %s" % (o.get("host"), o.get("port"), o.get("service") or "", (o.get("banner") or "")[:60]))
    return "\n".join(lines)


def _t_run_script(a):
    """写 .ps1 / .bat 并执行（opsbox agent 有授权：ps1 用 Bypass + UTF-8 BOM；bat 用 GBK 存盘）"""
    from . import shellrun
    kind = str(a.get("kind") or "ps1").lower()
    content = a.get("content")
    path = str(a.get("path") or "").strip()
    if content is not None and str(content).strip() != "":
        name = str(a.get("name") or ("agent_" + time.strftime("%Y%m%d_%H%M%S"))).strip()
        if not name.lower().endswith((".ps1", ".bat", ".cmd")):
            ext = ".ps1" if kind in ("ps1", "ps", "powershell") else ".bat"
            name += ext
        d = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "opsbox", "scripts")
        os.makedirs(d, exist_ok=True)
        path = os.path.join(d, name)
        text = str(content).replace("\r\n", "\n").replace("\n", "\r\n")
        if name.lower().endswith(".ps1"):
            with open(path, "w", encoding="utf-8-sig", newline="") as fh:
                fh.write(text)
        else:
            with open(path, "w", encoding="gbk", errors="replace", newline="") as fh:
                fh.write(text)
    if not path:
        return "错误：需要 path 或 content"
    path = os.path.abspath(os.path.expandvars(path))
    if not os.path.isfile(path):
        return "错误：脚本不存在 %s" % path
    ext = os.path.splitext(path)[1].lower()
    args_txt = str(a.get("args") or "").strip()
    timeout = float(a.get("timeout") or 120)
    if ext == ".ps1":
        cmd = 'powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%s"' % path
        if args_txt:
            cmd += " " + args_txt
        rc, out, el = shellrun.run_cmd(cmd, timeout=timeout)
    else:
        cmd = '"%s"' % path + ((" " + args_txt) if args_txt else "")
        rc, out, el = shellrun.run_cmd(cmd, timeout=timeout)
    return "script: %s\nexit=%s (%.1fs)\n%s" % (path, rc, el, (out or "").strip()[:TOOL_OUTPUT_LIMIT])


def _t_devlist(_a):
    from . import netdev
    u = netdev.usb_devices()
    b = netdev.bluetooth_info()
    coms = netdev.serial_ports()
    lines = [netdev.usb_summary(u)]
    for d in u[:20]:
        lines.append("  %-10s %-40s %-10s x%d %s" % (d["kind"], d["name"][:40], d["vidpid"] or "-",
                                                   d.get("count", 1), d["status"]))
    lines.append(netdev.bluetooth_summary(b))
    for d in b.get("devices", [])[:15]:
        lines.append("  bt: %-42s %s" % (d.get("name", "")[:42], d.get("status", "")))
    lines.append("串口 %d 个：%s" % (len(coms), ", ".join(
        "%s %s" % (c["port"], c["friendly"][:24]) for c in coms) or "无"))
    return "\n".join(lines)


def _t_adb(a):
    from . import netdev
    act = str(a.get("action") or "devices").lower()
    addr = str(a.get("addr") or "").strip()
    if act == "devices":
        items, raw = netdev.adb_devices()
        lines = ["adb: %s" % (netdev.find_adb() or "未找到"), raw or ""]
        for d in items:
            lines.append("  %s  %s  model=%s product=%s" % (d["serial"], d["state"], d["model"], d["product"]))
        return "\n".join(lines)
    if act == "connect":
        if not addr:
            return "错误：connect 需要 addr（ip:port）"
        rc, out, addr = netdev.adb_connect(addr)
        return "adb connect %s → exit %s\n%s" % (addr, rc, out)
    if act == "disconnect":
        rc, out = netdev.adb_disconnect(addr)
        return "adb disconnect → exit %s\n%s" % (rc, out)
    if act == "scan":
        res = netdev.lan_adb_scan()
        return "%s 扫 %d 台，5555 开放 %d 台：%s" % (res["cidr"], res["scanned"], len(res["found"]),
                                                 ", ".join(res["found"]) or "无")
    if act == "mdns":
        rows, raw = netdev.adb_mdns_services()
        return raw or "(无输出)"
    return "未知 action: %s" % act


TOOL_IMPL = {
    "bash": _t_bash, "read": _t_read, "write": _t_write, "edit": _t_edit,
    "sysinfo": _t_sysinfo, "bigfiles": _t_bigfiles, "clean_scan": _t_clean_scan,
    "lan": _t_lan, "dnsdiag": _t_dnsdiag, "startup": _t_startup, "ports": _t_ports,
}
TOOL_IMPL["run_script"] = _t_run_script
TOOL_IMPL["devlist"] = _t_devlist
TOOL_IMPL["adb"] = _t_adb


def run_tool(name, args):
    fn = TOOL_IMPL.get(name)
    if not fn:
        return "错误：未知工具 %s（可用：%s）" % (name, ", ".join(sorted(TOOL_IMPL)))
    try:
        out = fn(args or {})
    except Exception as exc:  # noqa: BLE001
        out = "工具执行出错: %s: %s" % (type(exc).__name__, exc)
    out = out if isinstance(out, str) else str(out)
    return (out[:TOOL_OUTPUT_LIMIT] or "(无输出)")


# ---------------------------------------------------------------- 一次 LLM 调用
def _chat_step(cfg, messages, model=None, tools=None, timeout=150):
    url = cfg.get("base_url", "").rstrip("/") + "/chat/completions"
    payload = {"model": model or cfg.get("model"), "messages": messages,
               "temperature": 0.3, "stream": False}
    if tools:
        payload["tools"] = tools
        payload["tool_choice"] = "auto"
    req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"),
                                 headers=ai._headers(cfg), method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as exc:
        raise ai._http_error(exc)
    except Exception as exc:  # noqa: BLE001
        raise ai.AIError("请求失败: %s" % exc)

    try:
        msg = data["choices"][0]["message"]
    except Exception:  # noqa: BLE001
        raise ai.AIError("响应解析失败: %s" % str(data)[:300])

    out = {"role": "assistant", "content": msg.get("content") or ""}
    tcs = []
    for tc in (msg.get("tool_calls") or []):
        fn = tc.get("function") or {}
        args = fn.get("arguments")
        if not isinstance(args, str):
            args = json.dumps(args or {}, ensure_ascii=False)
        tcs.append({"id": tc.get("id") or ("call_%d" % (len(tcs) + 1)), "type": "function",
                    "function": {"name": fn.get("name") or "", "arguments": args}})
    if tcs:
        out["tool_calls"] = tcs
    return out


# ---------------------------------------------------------------- agent loop
def run_agent(cfg, history, on_event=None, model=None, max_steps=MAX_STEPS, abort=None):
    """pi agent 式循环。

    history: 之前的消息（user/assistant/tool）；本函数会自己拼 system，再复制一份来改。
    返回 (final_text, 新的 history（不含 system）)。
    """
    emit = on_event or (lambda *a, **k: None)
    msgs = [{"role": "system", "content": AGENT_SYSTEM_PROMPT}]
    for m in list(history or [])[-16:]:
        mm = {"role": m.get("role"), "content": m.get("content") or ""}
        for k in ("tool_calls", "tool_call_id", "name"):
            if m.get(k):
                mm[k] = m[k]
        msgs.append(mm)

    final = ""
    for step in range(max(1, int(max_steps))):
        if abort is not None and abort.is_set():
            emit("note", "（已停止）")
            break
        msg = _chat_step(cfg, msgs, model, TOOLS)
        msgs.append(msg)
        tcs = msg.get("tool_calls") or []
        content = (msg.get("content") or "").strip()
        if content and tcs:
            emit("note", content[:1500])
        if not tcs:
            final = content
            break
        for tc in tcs:
            name = tc["function"].get("name") or ""
            raw_args = tc["function"].get("arguments") or "{}"
            emit("tool_call", name, raw_args[:400])
            try:
                args = json.loads(raw_args) if raw_args.strip() else {}
                if not isinstance(args, dict):
                    raise ValueError("not an object")
            except ValueError:
                out = "错误：工具参数不是合法 JSON 对象: %s" % raw_args[:200]
            else:
                out = run_tool(name, args)
            emit("tool_result", name, out)
            msgs.append({"role": "tool", "tool_call_id": tc["id"], "name": name, "content": out})
    else:
        # 步数用完：让模型强制收尾
        msgs.append({"role": "user", "content": "（工具调用步数已用完，请直接基于已有信息给出最终结论）"})
        msg = _chat_step(cfg, msgs, model, None)
        msgs.append(msg)
        final = msg.get("content") or ""
        emit("note", "（已达最大步数 %d，强制收尾）" % max_steps)

    emit("final", final)
    return final, msgs[1:]
