# -*- coding: utf-8 -*-
"""opsbox · 外设与调试：USB 设备 / 蓝牙 / 无线 ADB / 串口

- 设备枚举走 `pnputil /enum-devices /connected`（毫秒~1 秒级，比 Get-PnpDevice 快 10 倍）
- ADB 走本机 adb.exe（自动在 PATH 与常见目录里找）；支持局域网 5555 端口找无线调试设备
- 串口用 Win32 API（CreateFileW / GetCommState / SetCommState / ReadFile / WriteFile），不依赖 pyserial
"""
from __future__ import annotations

import ctypes
import os
import re
import shutil
import time
import winreg

from .shellrun import run_process

# ================================================================ pnputil 设备枚举
_FIELD_MAP = {
    # 英文
    "Instance ID": "instance",
    "Device Description": "name",
    "Class Name": "cls",
    "Manufacturer Name": "mfr",
    "Status": "status",
    "Driver Name": "driver",
    # 中文（pnputil 在中文系统直跑时输出本地化字段名）
    "实例 ID": "instance",
    "设备描述": "name",
    "类名": "cls",
    "制造商名称": "mfr",
    "制造商": "mfr",
    "状态": "status",
    "驱动程序名称": "driver",
}

# 算「USB 外设」的类别（挂在 USB 总线上的设备）
USB_CLASSES = ("USB", "HIDClass", "Camera", "Image", "USBDevice", "Ports",
               "AndroidUsbDeviceClass", "WPD", "Media", "SmartCardReader", "Biometric")


def parse_pnputil(text):
    """把 pnputil /enum-devices 的文本块解析成 [dict]"""
    items, cur = [], {}
    for line in (text or "").splitlines():
        line = line.rstrip()
        if not line.strip():
            if cur:
                items.append(cur)
                cur = {}
            continue
        if ":" in line:
            k, v = line.split(":", 1)
            key = _FIELD_MAP.get(k.strip())
            if key:
                val = v.strip()
                if key == "status":
                    val = {"已启动": "Started", "已停止": "Stopped", "有疑问": "Problem"}.get(val, val)
                cur[key] = val
    if cur:
        items.append(cur)
    return items


def devices(connected=True, cls=None, timeout=25):
    """pnputil 枚举设备。cls 例如 'USB' / 'Bluetooth' / 'Ports'；None = 全部已连接设备"""
    args = ["pnputil.exe", "/enum-devices"]
    if connected:
        args.append("/connected")
    if cls:
        args += ["/class", cls]
    rc, out, _el = run_process(args, timeout=timeout)
    return parse_pnputil(out)


def vidpid(instance):
    """从实例 ID 里抠 VIDxxxx&PIDyyyy，返回 (vid, pid) 或 ('', '')"""
    m = re.search(r"VID_([0-9A-Fa-f]{4})&PID_([0-9A-Fa-f]{4})", instance or "")
    if not m:
        m = re.search(r"VID_([0-9A-Fa-f]{4})", instance or "")
        if m:
            return m.group(1).upper(), ""
        return "", ""
    return m.group(1).upper(), m.group(2).upper()


def usb_devices(connected=True):
    """USB 外设列表：[{name, cls, vid, pid, vidpid, status, instance, kind}]"""
    all_devs = devices(connected=connected)
    out = []
    for it in all_devs:
        inst = it.get("instance", "")
        cls = it.get("cls", "")
        up = inst.upper()
        is_usb = ("USB\\VID_" in up) or up.startswith("USBSTOR\\") or up.startswith("USB4\\")
        if not (is_usb or cls in ("USB", "Camera", "Image", "USBDevice",
                                 "AndroidUsbDeviceClass", "WPD")):
            continue
        # 过滤掉「USB Root Hub / 主机控制器」这类电脑主板上固有的东西
        name = it.get("name", "")
        low = name.lower()
        if up.startswith("USB\\ROOT_HUB") or "host controller" in low or "主控制器" in name:
            continue
        vid, pid = vidpid(inst)
        kind = "USB 存储" if up.startswith("USBSTOR") else ("串口" if cls == "Ports" else cls)
        out.append({"name": name, "cls": cls, "vid": vid, "pid": pid,
                    "vidpid": ("%s:%s" % (vid, pid)) if vid else "",
                    "status": it.get("status", ""), "instance": inst,
                    "mfr": it.get("mfr", ""), "kind": kind,
                    "ext": "" if vid else "（主板内置/非 USB 外接）", "count": 1})
    # 同一个复合设备的多个接口（同名 + 同 VID:PID）合并成一条，带 count
    agg = {}
    for d in out:
        key = (d["name"], d["vidpid"], d["kind"])
        if key in agg:
            agg[key]["count"] += 1
        else:
            agg[key] = d
    return sorted(agg.values(), key=lambda d: (d["kind"], d["name"]))


def usb_summary(items=None):
    items = usb_devices() if items is None else items
    kinds, total = {}, 0
    for d in items:
        c = d.get("count", 1)
        total += c
        kinds[d["kind"]] = kinds.get(d["kind"], 0) + c
    return "USB 外设 %d 个（%d 项）" % (total, len(items)) + (
        "：%s" % " · ".join("%s %d" % kv for kv in kinds.items()) if kinds else "")


# ================================================================ 蓝牙
def _service_state(name):
    """sc query 读服务状态，返回 (状态文本, 是否运行)"""
    rc, out, _el = run_process(["sc.exe", "query", name], timeout=10)
    m = re.search(r"STATE\s*:\s*\d+\s+(\w+)", out or "")
    st = m.group(1) if m else ("UNKNOWN" if rc else "?")
    return st, st.upper() == "RUNNING"


def bluetooth_info():
    """蓝牙：服务 + 适配器/设备列表"""
    devs = devices(True, "Bluetooth")
    state, running = _service_state("bthserv")
    radios = [d for d in devs if "蓝牙" in d.get("name", "") or "Bluetooth" in d.get("name", "")
              or d.get("cls") == "Bluetooth"]
    return {"service": state, "running": running, "devices": devs,
            "radio_count": len([d for d in devs if "无线" in d.get("name", "") or "Wireless" in d.get("name", "")]),
            "count": len(devs)}


def bluetooth_summary(info=None):
    info = bluetooth_info() if info is None else info
    return "蓝牙服务 bthserv: %s · 蓝牙设备 %d 个（适配器/无线电 %d）" % (
        info.get("service"), info.get("count", 0), info.get("radio_count", 0))


def restart_bluetooth_service():
    """重启蓝牙服务（需管理员）"""
    rc, out, el = run_process(
        ["powershell.exe", "-NoLogo", "-NoProfile", "-Command",
         "Restart-Service bthserv -Force -ErrorAction Stop; (Get-Service bthserv).Status"],
        timeout=40)
    return rc, out.strip()


def open_bluetooth_settings():
    try:
        os.startfile("ms-settings:bluetooth")
        return True
    except Exception:
        return False


# ================================================================ 无线 ADB
ADB_CANDIDATES = (
    r"C:\platform-tools\adb.exe",
    r"D:\platform-tools\adb.exe",
    os.path.join(os.environ.get("LOCALAPPDATA", ""), "Android", "Sdk", "platform-tools", "adb.exe"),
    os.path.join(os.environ.get("USERPROFILE", ""), "platform-tools", "adb.exe"),
)


def find_adb():
    p = shutil.which("adb")
    if p:
        return p
    for c in ADB_CANDIDATES:
        if c and os.path.isfile(c):
            return c
    return None


def adb_run(*args, timeout=20):
    """执行 adb 命令，返回 (rc, 文本)"""
    exe = find_adb()
    if not exe:
        return 127, "未找到 adb.exe（请安装 Android platform-tools 并把目录加进 PATH）"
    rc, out, el = run_process([exe] + [str(a) for a in args], timeout=timeout)
    return rc, (out or "").strip()


def adb_devices():
    """adb devices -l → [{serial, state, model, product, device, transport}]"""
    rc, out = adb_run("devices", "-l")
    items = []
    if rc != 0:
        return items, out
    for line in out.splitlines():
        line = line.strip()
        if not line or line.lower().startswith("list of devices") or line.startswith("*"):
            continue
        parts = line.split()
        if len(parts) < 2:
            continue
        rec = {"serial": parts[0], "state": parts[1], "model": "", "product": "",
               "device": "", "transport": ""}
        for tok in parts[2:]:
            if ":" in tok:
                k, v = tok.split(":", 1)
                if k in rec:
                    rec[k] = v
        items.append(rec)
    return items, out


def adb_connect(addr):
    addr = (addr or "").strip()
    if addr and ":" not in addr:
        addr += ":5555"
    rc, out = adb_run("connect", addr, timeout=25)
    return rc, out, addr


def adb_disconnect(addr=""):
    args = ["disconnect"] + ([addr.strip()] if (addr or "").strip() else [])
    rc, out = adb_run(*args, timeout=20)
    return rc, out


def adb_mdns_services():
    """Android 11+ 无线调试的 mDNS 服务（adb mdns services）"""
    rc, out = adb_run("mdns", "services", timeout=8)
    rows = []
    for line in (out or "").splitlines():
        line = line.strip()
        if "_adb" in line or "adb-" in line:
            rows.append(line)
    return rows, out


def lan_adb_scan(cidr=None, timeout=0.5):
    """在局域网里找开了 TCP 5555（传统 adb tcpip 模式）的设备"""
    from . import netinfo, scanners
    if not cidr:
        snap = netinfo.snapshot()
        cidr = netinfo.local_subnet(snap)
    if not cidr:
        raise ValueError("取不到本机网段，请手动指定 cidr（如 192.168.1.0/24）")
    res = scanners.scan_hosts(cidr, "5555", timeout=timeout)
    return {"cidr": cidr, "found": [o["host"] for o in res.get("open", [])],
            "scanned": len(res.get("hosts") or {}), "elapsed": res.get("elapsed", 0)}


# ================================================================ 串口
def serial_ports():
    """串口列表：[{"port": "COM3", "friendly": "..."}]（注册表 SERIALCOMM，毫秒级）"""
    ports = []
    try:
        k = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DEVICEMAP\SERIALCOMM")
        i = 0
        while True:
            try:
                _name, val, _typ = winreg.EnumValue(k, i)
            except OSError:
                break
            ports.append(str(val))
            i += 1
        winreg.CloseKey(k)
    except OSError:
        pass

    names = {}
    try:
        for it in devices(True, "Ports"):
            m = re.search(r"\((COM\d+)\)", it.get("name", ""), re.I)
            if m:
                names[m.group(1).upper()] = it["name"]
    except Exception:
        pass

    def _num(p):
        m = re.search(r"(\d+)", p)
        return int(m.group(1)) if m else 999

    seen = sorted(set(ports), key=_num)
    return [{"port": p, "friendly": names.get(p.upper(), "")} for p in seen]


# ---------------------------------------------------------------- 串口读写（Win32）
GENERIC_READ = 0x80000000
GENERIC_WRITE = 0x40000000
OPEN_EXISTING = 3
INVALID_HANDLE = ctypes.c_void_p(-1).value


class DCB(ctypes.Structure):
    _fields_ = [
        ("DCBlength", ctypes.c_uint32), ("BaudRate", ctypes.c_uint32),
        ("flags", ctypes.c_uint32), ("wReserved", ctypes.c_uint16),
        ("XonLim", ctypes.c_uint16), ("XoffLim", ctypes.c_uint16),
        ("ByteSize", ctypes.c_uint8), ("Parity", ctypes.c_uint8), ("StopBits", ctypes.c_uint8),
        ("XonChar", ctypes.c_char), ("XoffChar", ctypes.c_char), ("ErrorChar", ctypes.c_char),
        ("EofChar", ctypes.c_char), ("EvtChar", ctypes.c_char), ("wReserved1", ctypes.c_uint16),
    ]


class COMMTIMEOUTS(ctypes.Structure):
    _fields_ = [
        ("ReadIntervalTimeout", ctypes.c_uint32), ("ReadTotalTimeoutMultiplier", ctypes.c_uint32),
        ("ReadTotalTimeoutConstant", ctypes.c_uint32), ("WriteTotalTimeoutMultiplier", ctypes.c_uint32),
        ("WriteTotalTimeoutConstant", ctypes.c_uint32),
    ]


_K32 = ctypes.WinDLL("kernel32", use_last_error=True)
_K32.CreateFileW.argtypes = [ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p,
                             ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p]
_K32.CreateFileW.restype = ctypes.c_void_p
_K32.GetCommState.argtypes = [ctypes.c_void_p, ctypes.POINTER(DCB)]
_K32.SetCommState.argtypes = [ctypes.c_void_p, ctypes.POINTER(DCB)]
_K32.SetCommTimeouts.argtypes = [ctypes.c_void_p, ctypes.POINTER(COMMTIMEOUTS)]
_K32.ReadFile.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32,
                          ctypes.POINTER(ctypes.c_uint32), ctypes.c_void_p]
_K32.WriteFile.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32,
                           ctypes.POINTER(ctypes.c_uint32), ctypes.c_void_p]
_K32.CloseHandle.argtypes = [ctypes.c_void_p]


class SerialPort:
    """极简串口：open / write / read / close（8N1，无流控，非阻塞读）"""

    def __init__(self, port, baud=115200):
        self.port = port if port.startswith("\\\\.\\") else "\\\\.\\" + str(port).strip()
        self.baud = int(baud)
        self.handle = None

    @property
    def is_open(self):
        return bool(self.handle)

    def open(self):
        self.close()
        h = _K32.CreateFileW(self.port, GENERIC_READ | GENERIC_WRITE, 0, None, OPEN_EXISTING, 0, None)
        if not h or h == INVALID_HANDLE:
            err = ctypes.get_last_error()
            raise OSError("打开 %s 失败: %s" % (self.port, ctypes.FormatError(err).strip()))
        self.handle = h
        try:
            dcb = DCB()
            dcb.DCBlength = ctypes.sizeof(DCB)
            if not _K32.GetCommState(h, ctypes.byref(dcb)):
                raise OSError("GetCommState 失败: %s" % ctypes.FormatError(ctypes.get_last_error()).strip())
            dcb.BaudRate = self.baud
            dcb.ByteSize = 8
            dcb.Parity = 0        # NOPARITY
            dcb.StopBits = 0      # ONESTOPBIT
            # 关流控（fOutxCtsFlow=bit2, fOutxDsrFlow=bit3, fDtrControl=bit4..5, fRtsControl=bit12..13, fOutX=bit8, fInX=bit9）
            flags = dcb.flags & ~((1 << 2) | (1 << 3) | (1 << 8) | (1 << 9))
            flags = (flags & ~(0x3 << 4)) | (1 << 4)      # DTR_CONTROL_ENABLE
            flags = (flags & ~(0x3 << 12)) | (1 << 12)    # RTS_CONTROL_ENABLE
            dcb.flags = flags & 0xFFFFFFFF
            if not _K32.SetCommState(h, ctypes.byref(dcb)):
                raise OSError("SetCommState 失败: %s" % ctypes.FormatError(ctypes.get_last_error()).strip())
            to = COMMTIMEOUTS(0xFFFFFFFF, 0, 0, 0, 500)   # 非阻塞读：有就返回
            _K32.SetCommTimeouts(h, ctypes.byref(to))
            return True
        except Exception:
            self.close()
            raise

    def write(self, data):
        if self.handle is None:
            raise OSError("串口未打开")
        if isinstance(data, str):
            data = data.encode("utf-8")
        n = ctypes.c_uint32(0)
        ok = _K32.WriteFile(self.handle, data, len(data), ctypes.byref(n), None)
        if not ok:
            raise OSError("WriteFile 失败: %s" % ctypes.FormatError(ctypes.get_last_error()).strip())
        return n.value

    def read(self, max_bytes=4096):
        if self.handle is None:
            return b""
        buf = ctypes.create_string_buffer(max_bytes)
        n = ctypes.c_uint32(0)
        ok = _K32.ReadFile(self.handle, buf, max_bytes, ctypes.byref(n), None)
        if not ok or n.value == 0:
            return b""
        return buf.raw[:n.value]

    def close(self):
        if self.handle:
            try:
                _K32.CloseHandle(self.handle)
            except Exception:
                pass
        self.handle = None


def serial_echo(port, baud=115200, text="AT\r\n", wait=0.5):
    """打开串口 → 发一条 → 等一下读回来 → 关闭。CLI 用"""
    sp = SerialPort(port, baud)
    sp.open()
    try:
        payload = text.encode("utf-8") if isinstance(text, str) else text
        sp.write(payload)
        time.sleep(wait)
        return sp.read(8192)
    finally:
        sp.close()
