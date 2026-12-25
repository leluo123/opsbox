# -*- coding: utf-8 -*-
"""opsbox · 交换机配置助手（Cisco / H3C / 华为）

能力：
  · Telnet 登录（Python 3.13 已移除 telnetlib，这里用纯 socket + IAC 协商自己实现）
  · 可选 SSH（装了 paramiko 就用；没装会提示 pip install paramiko）
  · 常用命令清单（按厂商不同：show version / display version …）
  · 一键体检（半自动）：批量跑常用命令 → 规则化摘要 + 发现的问题
  · 改配置前自动把 running-config 备份到本地 %LOCALAPPDATA%\\opsbox\\switch_backups\\
  · 备份之间 unified diff 差异对比（带 + / - 行）
  · 设备清单存 %LOCALAPPDATA%\\opsbox\\switches.json
"""
from __future__ import annotations

import difflib
import json
import os
import re
import socket
import time

from .util import decode_bytes

APP_DIR = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "opsbox")
DEVICES_JSON = os.path.join(APP_DIR, "switches.json")
BACKUP_DIR = os.path.join(APP_DIR, "switch_backups")

IAC, DONT, DO, WONT, WILL, SB, SE = 255, 254, 253, 252, 251, 250, 240

# ================================================================ 厂商命令集
VENDORS = {
    "cisco": {
        "name": "Cisco（思科 IOS）",
        "paging": "terminal length 0",
        "enable": "enable",
        "config_enter": "configure terminal",
        "config_exit": "end",
        "save": "write memory",
        "show_run": "show running-config",
        "show_ver": "show version",
        "prompt_chars": ("#", ">"),
        "cmds": [
            ("版本 / 运行时间", "show version"),
            ("运行配置", "show running-config"),
            ("接口状态", "show interfaces status"),
            ("IP 接口", "show ip interface brief"),
            ("VLAN", "show vlan brief"),
            ("MAC 地址表", "show mac address-table"),
            ("CDP 邻居", "show cdp neighbors detail"),
            ("LLDP 邻居", "show lldp neighbors detail"),
            ("路由表", "show ip route"),
            ("生成树", "show spanning-tree"),
            ("日志", "show logging"),
            ("CPU", "show processes cpu sorted"),
            ("内存", "show processes memory sorted"),
            ("电源 / 风扇 / 温度", "show environment all"),
            ("资产 / 序列号", "show inventory"),
        ],
        "check": ["show version", "show running-config", "show interfaces status",
                  "show ip interface brief", "show vlan brief", "show mac address-table",
                  "show cdp neighbors detail", "show spanning-tree"],
    },
    "h3c": {
        "name": "H3C（华三 Comware）",
        "paging": "screen-length disable",
        "enable": "",
        "config_enter": "system-view",
        "config_exit": "return",
        "save": "save force",
        "show_run": "display current-configuration",
        "show_ver": "display version",
        "prompt_chars": ("#", ">", "]"),
        "cmds": [
            ("版本 / 运行时间", "display version"),
            ("当前配置", "display current-configuration"),
            ("接口状态", "display interface brief"),
            ("IP 接口", "display ip interface brief"),
            ("VLAN", "display vlan"),
            ("MAC 地址表", "display mac-address"),
            ("LLDP 邻居", "display lldp neighbor-information list"),
            ("路由表", "display ip routing-table"),
            ("ARP 表", "display arp"),
            ("生成树", "display stp brief"),
            ("日志", "display logbuffer"),
            ("CPU", "display cpu-usage"),
            ("内存", "display memory"),
            ("设备 / 电源 / 风扇", "display device"),
            ("温度", "display environment"),
        ],
        "check": ["display version", "display current-configuration", "display interface brief",
                  "display ip interface brief", "display vlan", "display mac-address",
                  "display lldp neighbor-information list", "display stp brief"],
    },
    "huawei": {
        "name": "华为（VRP）",
        "paging": "screen-length 0 temporary",
        "enable": "",
        "config_enter": "system-view",
        "config_exit": "return",
        "save": "save",
        "show_run": "display current-configuration",
        "show_ver": "display version",
        "prompt_chars": (">", "]", "#"),
        "cmds": [
            ("版本 / 运行时间", "display version"),
            ("当前配置", "display current-configuration"),
            ("接口状态", "display interface brief"),
            ("IP 接口", "display ip interface brief"),
            ("VLAN", "display vlan"),
            ("MAC 地址表", "display mac-address"),
            ("LLDP 邻居", "display lldp neighbor"),
            ("路由表", "display ip routing-table"),
            ("ARP 表", "display arp all"),
            ("生成树", "display stp brief"),
            ("日志", "display logbuffer"),
            ("CPU", "display cpu-usage"),
            ("内存", "display memory-usage"),
            ("设备", "display device"),
            ("电源 / 风扇 / 温度", "display temperature all"),
        ],
        "check": ["display version", "display current-configuration", "display interface brief",
                  "display ip interface brief", "display vlan", "display mac-address",
                  "display lldp neighbor", "display stp brief"],
    },
}

VENDOR_LABEL = {k: v["name"] for k, v in VENDORS.items()}


def vendor_of(key):
    return VENDORS.get((key or "cisco").lower(), VENDORS["cisco"])


# ================================================================ 设备清单
def load_devices():
    try:
        with open(DEVICES_JSON, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        if isinstance(data, dict):
            return data.get("devices") or []
        return data if isinstance(data, list) else []
    except (OSError, ValueError):
        return []


def save_devices(devs):
    os.makedirs(APP_DIR, exist_ok=True)
    with open(DEVICES_JSON, "w", encoding="utf-8") as fh:
        json.dump({"devices": devs}, fh, ensure_ascii=False, indent=2)
    return DEVICES_JSON


def upsert_device(dev):
    devs = load_devices()
    for i, d in enumerate(devs):
        if d.get("name") == dev.get("name"):
            devs[i] = dev
            break
    else:
        devs.append(dev)
    save_devices(devs)
    return devs


def remove_device(name):
    devs = [d for d in load_devices() if d.get("name") != name]
    save_devices(devs)
    return devs


# ================================================================ Telnet 会话
class TelnetError(Exception):
    pass


class TelnetSession:
    """极简 telnet 客户端：只做 TCP + IAC 协商（不同意任何选项），够跑交换机 CLI。"""

    def __init__(self, host, port=23, timeout=10.0):
        self.host = host
        self.port = int(port or 23)
        self.timeout = timeout
        self.sock = None

    # ---------- 连接
    def connect(self):
        try:
            self.sock = socket.create_connection((self.host, self.port), timeout=self.timeout)
        except OSError as exc:
            raise TelnetError("连接 %s:%s 失败：%s" % (self.host, self.port, exc))
        self.sock.settimeout(0.4)
        return self

    def close(self):
        try:
            if self.sock:
                self.sock.close()
        except OSError:
            pass
        self.sock = None

    def __enter__(self):
        return self.connect()

    def __exit__(self, *exc):
        self.close()

    # ---------- I/O
    def _send_raw(self, data):
        if isinstance(data, str):
            data = data.encode("utf-8", "replace")
        self.sock.sendall(data)

    def send_line(self, line=""):
        self._send_raw((line or "") + "\r\n")

    def _clean_iac(self, data: bytes) -> bytes:
        """剥掉 telnet 控制序列，并礼貌拒绝对方的选项协商。"""
        out = bytearray()
        i, n = 0, len(data)
        while i < n:
            b = data[i]
            if b != IAC:
                out.append(b)
                i += 1
                continue
            if i + 1 >= n:
                break
            c = data[i + 1]
            if c in (WILL, WONT, DO, DONT):           # 3 字节：IAC + 命令 + option
                if c == WILL and i + 2 < n:
                    self._send_raw(bytes([IAC, DONT, data[i + 2]]))
                elif c == DO and i + 2 < n:
                    self._send_raw(bytes([IAC, WONT, data[i + 2]]))
                i += 3
            elif c == SB:                              # IAC SB ... IAC SE
                j = data.find(bytes([IAC, SE]), i)
                i = (j + 2) if j != -1 else n
            else:                                       # IAC NOP 等 2 字节
                i += 2
        return bytes(out)

    def read(self, idle=0.6, maxtime=30.0):
        """一直读到「安静 idle 秒」或超过 maxtime"""
        chunks = []
        start = last = time.time()
        while True:
            now = time.time()
            if now - start > maxtime or now - last > idle:
                break
            try:
                data = self.sock.recv(65536)
            except socket.timeout:
                continue
            except OSError:
                break
            if not data:
                break
            last = time.time()
            chunks.append(self._clean_iac(data))
        return decode_bytes(b"".join(chunks))

    # ---------- 登录
    def login(self, user="", password="", idle=0.8):
        text = self.read(idle=idle)
        if re.search(r"(?i)username|login[:：]", text) and user:
            self.send_line(user)
            text += self.read(idle=idle)
        if re.search(r"(?i)password", text):
            self.send_line(password or "")
            text += self.read(idle=idle + 0.4)
        return text


# ================================================================ SSH（可选 paramiko）
def paramiko_available():
    try:
        import paramiko  # noqa: F401
        return True
    except Exception:
        return False


class SshSession:
    """paramiko shell 会话（跟 TelnetSession 同样接口：send_line / read）"""

    def __init__(self, host, port=22, timeout=10.0, user="", password=""):
        self.host, self.port, self.timeout = host, int(port or 22), timeout
        self.user, self.password = user, password
        self.chan = None
        self.client = None
        self._buf = ""

    def connect(self):
        if not paramiko_available():
            raise TelnetError("SSH 需要 paramiko：pip install paramiko （或改用 Telnet 23 端口）")
        import paramiko
        self.client = paramiko.SSHClient()
        self.client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        try:
            self.client.connect(self.host, port=self.port, username=self.user, password=self.password,
                                timeout=self.timeout, look_for_keys=False, allow_agent=False,
                                disabled_algorithms=None)
        except Exception as exc:  # noqa: BLE001
            raise TelnetError("SSH 连接 %s:%s 失败：%s" % (self.host, self.port, exc))
        self.chan = self.client.invoke_shell(width=200, height=1000)
        self.chan.settimeout(0.4)
        time.sleep(0.8)
        return self

    def close(self):
        try:
            if self.chan:
                self.chan.close()
            if self.client:
                self.client.close()
        except Exception:
            pass
        self.chan = None

    def send_line(self, line=""):
        self.chan.send((line or "") + "\n")

    def read(self, idle=0.6, maxtime=30.0):
        chunks = []
        start = last = time.time()
        while True:
            now = time.time()
            if now - start > maxtime or now - last > idle:
                break
            try:
                if self.chan.recv_ready():
                    data = self.chan.recv(65536)
                    chunks.append(data)
                    last = time.time()
                else:
                    time.sleep(0.05)
            except Exception:
                break
        return decode_bytes(b"".join(chunks))

    def login(self, *_a, **_kw):
        return ""


# ================================================================ 高层客户端
class SwitchClient:
    """一次会话：连上 → 关分页 → (cisco) enable → 之后 run(cmd) 随便跑"""

    def __init__(self, dev, timeout=10.0):
        self.dev = dict(dev or {})
        self.v = vendor_of(self.dev.get("vendor"))
        self.timeout = timeout
        self.sess = None
        self.banner = ""
        self.prompt = ""
        self.connected = False

    # ---------- 连
    def connect(self):
        host = self.dev.get("host") or ""
        if not host:
            raise TelnetError("设备没有填 IP")
        proto = (self.dev.get("proto") or "telnet").lower()
        if proto == "ssh":
            self.sess = SshSession(host, self.dev.get("port") or 22, self.timeout,
                                   self.dev.get("user") or "", self.dev.get("password") or "")
            self.sess.connect()
            self.banner = ""
        else:
            self.sess = TelnetSession(host, self.dev.get("port") or 23, self.timeout).connect()
            self.banner = self.sess.login(self.dev.get("user") or "", self.dev.get("password") or "")
        # 把不完整的一行吃干净
        try:
            self.banner += self.sess.read(idle=0.5)
        except Exception:
            pass
        self.prompt = self._guess_prompt(self.banner)
        # cisco 非特权模式（提示符以 > 结尾）→ enable
        if proto != "ssh" and self.v is VENDORS["cisco"] and self.prompt.endswith(">"):
            self.sess.send_line(self.v["enable"])
            txt = self.sess.read(idle=0.7)
            if re.search(r"(?i)password", txt):
                self.sess.send_line(self.dev.get("password") or "")
                txt += self.sess.read(idle=0.8)
            self.banner += txt
            self.prompt = self._guess_prompt(txt) or self.prompt
        # 关分页
        try:
            if self.v.get("paging"):
                self.sess.send_line(self.v["paging"])
                self.sess.read(idle=0.5, maxtime=6)
        except Exception:
            pass
        self.connected = True
        return self

    @staticmethod
    def _guess_prompt(text):
        for ln in reversed((text or "").splitlines()):
            s = ln.strip()
            if s and s[-1] in "#>" and len(s) < 60:
                return s
        return ""

    def run(self, cmd, idle=0.6, maxtime=60.0):
        """执行一条命令，返回输出文本"""
        if not self.sess:
            raise TelnetError("未连接")
        self.sess.send_line(cmd)
        return self.sess.read(idle=idle, maxtime=maxtime)

    def close(self):
        try:
            if self.sess:
                self.sess.close()
        except Exception:
            pass
        self.connected = False


# ================================================================ 备份 + 差异
def _safe(name):
    return re.sub(r"[^0-9A-Za-z_.\-\u4e00-\u9fa5]+", "_", name or "switch")[:40] or "switch"


def backup_config(client, note=""):
    """把 running-config 抓下来存到本地，返回 (路径, 文本)"""
    text = client.run(client.v["show_run"], idle=1.0, maxtime=120)
    os.makedirs(BACKUP_DIR, exist_ok=True)
    ts = time.strftime("%Y%m%d_%H%M%S")
    suffix = ("_" + note) if note else ""
    path = os.path.join(BACKUP_DIR, "%s_%s%s.cfg" % (_safe(client.dev.get("name") or client.dev.get("host")), ts, suffix))
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text or "")
    return path, text


def list_backups(name=None):
    """按时间倒序列出备份文件"""
    if not os.path.isdir(BACKUP_DIR):
        return []
    files = [os.path.join(BACKUP_DIR, f) for f in os.listdir(BACKUP_DIR) if f.endswith(".cfg")]
    if name:
        files = [f for f in files if os.path.basename(f).startswith(_safe(name) + "_")]
    files.sort(key=os.path.getmtime, reverse=True)
    return files


def diff_texts(old_text, new_text, old_name="before", new_name="after", context=2):
    """unified diff 文本"""
    a = (old_text or "").splitlines()
    b = (new_text or "").splitlines()
    return "\n".join(difflib.unified_diff(a, b, fromfile=old_name, tofile=new_name, lineterm="", n=context))


def diff_files(path_a, path_b, context=2):
    try:
        a = open(path_a, "r", encoding="utf-8", errors="replace").read()
        b = open(path_b, "r", encoding="utf-8", errors="replace").read()
    except OSError as exc:
        return "读取失败: %s" % exc
    return diff_texts(a, b, os.path.basename(path_a), os.path.basename(path_b), context=context)


def diff_stats(diff_text):
    plus = sum(1 for ln in (diff_text or "").splitlines() if ln.startswith("+") and not ln.startswith("+++"))
    minus = sum(1 for ln in (diff_text or "").splitlines() if ln.startswith("-") and not ln.startswith("---"))
    return {"added": plus, "removed": minus}


# ================================================================ 改配置（改前自动备份）
def apply_commands(client, commands, save=False):
    """改配置：先备份 → 进配置模式 → 逐条下发 → 退出 → 再抓一次 → 返回 diff"""
    cmds = [c.strip() for c in (commands or []) if c and c.strip() and not c.strip().startswith("#")]
    before_path, before_text = backup_config(client, note="before")
    outs = []
    try:
        outs.append(client.run(client.v["config_enter"], idle=0.4))
        for c in cmds:
            outs.append(client.run(c, idle=0.4))
        outs.append(client.run(client.v["config_exit"], idle=0.4))
        if save:
            outs.append(client.run(client.v["save"], idle=1.0, maxtime=60))
    finally:
        after_path, after_text = backup_config(client, note="after")
    d = diff_texts(before_text, after_text, "改动前", "改动后")
    return {"before": before_path, "after": after_path, "diff": d,
            "stats": diff_stats(d), "outputs": outs, "commands": cmds}


# ================================================================ 半自动体检 + 解读
def _pick(text, regexes, default=""):
    for rg in regexes:
        m = re.search(rg, text or "", re.I | re.M)
        if m:
            return m.group(1).strip() if m.groups() else m.group(0).strip()
    return default


def summarize(vendor_key, outputs):
    """规则化解读：从体检输出里提取 型号/版本/主机名/运行时长/接口/VLAN/MAC/邻居 + 发现问题"""
    v = (vendor_key or "cisco").lower()
    ver = outputs.get(VENDORS[v]["show_ver"], "") or ""
    cfg = outputs.get(VENDORS[v]["show_run"], "") or ""
    alltxt = "\n".join(outputs.values())

    info = {}
    if v == "cisco":
        info["型号"] = _pick(ver, [r"cisco\s+([A-Za-z0-9\-]+)\s+\(", r"Model [Nn]umber\s*:\s*(\S+)"])
        info["版本"] = _pick(ver, [r"Cisco IOS.*?Version ([^,\s]+)"])
        info["运行时长"] = _pick(ver, [r"uptime is (.+)"])
    elif v == "h3c":
        info["型号"] = _pick(ver, [r"(H3C\s+\S+\s+\S+)", r"H3C (\S+)"])
        info["版本"] = _pick(ver, [r"Comware Software, Version ([^,\s]+)"])
        info["运行时长"] = _pick(ver, [r"uptime is (.+)"])
    else:
        info["型号"] = _pick(ver, [r"Huawei\s+(\S+)"])
        info["版本"] = _pick(ver, [r"VRP \(R\) software, Version ([^,\s]+)", r"Version ([^,\s]+)"])
        info["运行时长"] = _pick(ver, [r"uptime is (.+)"])
    info["主机名"] = _pick(cfg, [r"^hostname\s+(\S+)", r"^sysname\s+(\S+)"]) or _pick(ver, [r"^(\S+)#?\s+uptime"])

    # 接口：统计 up/down 行
    iface_txt = ""
    for k in outputs:
        if "interface brief" in k.lower() or "interfaces status" in k.lower():
            iface_txt = outputs[k]
            break
    if iface_txt:
        lines = [ln.strip() for ln in iface_txt.splitlines()
                 if ln.strip() and len(ln.split()) >= 4
                 and not ln.lstrip().startswith(("Port", "Interface", "-----", "----"))]
        up = sum(1 for ln in lines if re.search(r"\bup\b|\bconnected\b", ln, re.I))
        down = sum(1 for ln in lines if re.search(r"\bdown\b|\bnotconnect\b|\bdisabled\b", ln, re.I))
        info["接口"] = "UP %d / DOWN %d（共 %d 个）" % (up, down, len(lines))
    vlan_txt = next((t for k, t in outputs.items() if "vlan" in k.lower()), "")
    if vlan_txt:
        vl = len([ln for ln in vlan_txt.splitlines() if re.match(r"^\s*\d+\s+\S+", ln)])
        info["VLAN"] = "%d 个" % vl
    mac_txt = next((t for k, t in outputs.items() if "mac" in k.lower()), "")
    if mac_txt:
        ml = len([ln for ln in mac_txt.splitlines() if re.search(r"[0-9a-f]{4}[-\.:][0-9a-f]{4}", ln, re.I)])
        info["MAC 表"] = "%d 条" % ml
    nei_txt = next((t for k, t in outputs.items() if "neighbor" in k.lower()), "")
    if nei_txt:
        n = len(re.findall(r"(?im)^\s*(?:Device ID|System name|系统名)\s*[:：]", nei_txt))
        if not n:
            n = len(re.findall(r"(?i)Device ID|System name|系统名", nei_txt))
        info["邻居"] = "%d 个" % max(n, 0)

    # ---------- 发现问题
    findings = []
    if re.search(r"(?i)err[- ]disabled", alltxt):
        findings.append({"level": "warn", "title": "有 err-disabled 端口",
                         "detail": "接口被保护性关闭：看 show interfaces status 里 err-disabled 的行"})
    down_m = re.search(r"DOWN (\d+)（共", info.get("接口", ""))
    if down_m and int(down_m.group(1)) > 0:
        findings.append({"level": "info", "title": "有 %s 个接口 DOWN" % down_m.group(1),
                         "detail": "确认是没接线 / 对端关机 / 被 shutdown 了"})
    for m in re.finditer(r"(?i)(CRC|input errors|output errors|runts|giants)\s*[:=]?\s*(\d+)", alltxt):
        try:
            if int(m.group(2)) > 100:
                findings.append({"level": "warn", "title": "接口有错误计数：%s=%s" % (m.group(1), m.group(2)),
                                 "detail": "常见是网线/水晶头/光模块问题，或双工不匹配"})
                break
        except ValueError:
            pass
    m = re.search(r"(?i)cpu.*?(\d+)\s*%", alltxt)
    if m and int(m.group(1)) >= 80:
        findings.append({"level": "warn", "title": "CPU 使用率 %s%%" % m.group(1), "detail": "偏高，查 show processes cpu sorted"})
    if v == "cisco" and re.search(r"(?i)(spanning-tree.*root|This bridge is the root)", alltxt):
        findings.append({"level": "info", "title": "本机是生成树根桥", "detail": "show spanning-tree 显示 This bridge is the root"})
    if not findings:
        findings.append({"level": "ok", "title": "未发现明显异常（规则检查）", "detail": ""})

    return {"info": info, "findings": findings}


def health_check(client, progress=None):
    """一键体检：按厂商 check 清单跑命令 → 返回 {outputs, summary}"""
    cmds = client.v.get("check") or []
    outputs = {}
    for i, c in enumerate(cmds):
        if progress:
            try:
                progress(i, len(cmds), c)
            except Exception:
                pass
        try:
            outputs[c] = client.run(c, idle=0.7, maxtime=90)
        except Exception as exc:  # noqa: BLE001
            outputs[c] = "(命令失败: %s)" % exc
    return {"outputs": outputs, "summary": summarize(client.dev.get("vendor"), outputs)}


def test_device(dev):
    """连通性测试（连上就返回卡号/提示符信息）"""
    c = SwitchClient(dev, timeout=6)
    try:
        c.connect()
        return True, "连接成功：%s | 提示符 %r | 厂商 %s" % (dev.get("host"), c.prompt, c.v["name"])
    except Exception as exc:  # noqa: BLE001
        return False, str(exc)
    finally:
        c.close()
