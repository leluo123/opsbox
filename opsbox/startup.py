# -*- coding: utf-8 -*-
"""opsbox · 启动项管理：枚举 / 禁用 / 启用 / 删除（注册表 Run + 启动文件夹）

禁用不是硬删除：注册表项会被移进 `%LOCALAPPDATA%\\opsbox\\startup_backup.json`，
启动文件夹里的快捷方式会被移动到 `%LOCALAPPDATA%\\opsbox\\startup_backup\\`，随时可以恢复。
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import time

try:
    import winreg
except ImportError:  # 非 Windows 下 import 不报错，方便单元测试
    winreg = None

APP_DIR = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "opsbox")
BACKUP_JSON = os.path.join(APP_DIR, "startup_backup.json")
MOVE_DIR = os.path.join(APP_DIR, "startup_backup")

HIVES = {"HKCU": 0x80000001, "HKLM": 0x80000002} if winreg is None else {
    "HKCU": winreg.HKEY_CURRENT_USER, "HKLM": winreg.HKEY_LOCAL_MACHINE}

RUN_KEYS = [
    ("HKCU", r"Software\Microsoft\Windows\CurrentVersion\Run"),
    ("HKCU", r"Software\Microsoft\Windows\CurrentVersion\RunOnce"),
    ("HKLM", r"SOFTWARE\Microsoft\Windows\CurrentVersion\Run"),
    ("HKLM", r"SOFTWARE\Microsoft\Windows\CurrentVersion\RunOnce"),
    ("HKLM", r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Run"),
    ("HKLM", r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\RunOnce"),
    ("HKCU", r"Software\Microsoft\Windows\CurrentVersion\Policies\Explorer\Run"),
    ("HKLM", r"SOFTWARE\Microsoft\Windows\CurrentVersion\Policies\Explorer\Run"),
]

APPROVED_KEYS = {
    "run": r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run",
    "folder": r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\StartupFolder",
}


# ---------------------------------------------------------------- 备份文件
def _load_backup():
    try:
        with open(BACKUP_JSON, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        data.setdefault("disabled", [])
        data.setdefault("moved", [])
        return data
    except (OSError, ValueError):
        return {"disabled": [], "moved": []}


def _save_backup(data):
    os.makedirs(APP_DIR, exist_ok=True)
    tmp = BACKUP_JSON + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)
    os.replace(tmp, BACKUP_JSON)


# ---------------------------------------------------------------- 工具
def _startup_folders():
    out = []
    appdata = os.environ.get("APPDATA")
    prog = os.environ.get("PROGRAMDATA")
    if appdata:
        out.append(os.path.join(appdata, r"Microsoft\Windows\Start Menu\Programs\Startup"))
    if prog:
        out.append(os.path.join(prog, r"Microsoft\Windows\Start Menu\Programs\Startup"))
    return out


def _exe_from_command(cmd: str) -> str:
    cmd = (cmd or "").strip()
    if cmd.startswith('"'):
        return cmd[1:].split('"')[0]
    return cmd.split(" ")[0] if cmd else ""


def _approved_state(hive_name, kind, value_name):
    """任务管理器里的启用/禁用状态：True=被禁用，None=无记录"""
    if winreg is None:
        return None
    try:
        with winreg.OpenKey(HIVES[hive_name], APPROVED_KEYS[kind], 0, winreg.KEY_READ) as key:
            data, _t = winreg.QueryValueEx(key, value_name)
            if isinstance(data, (bytes, bytearray)) and data:
                return data[0] == 3
    except OSError:
        return None
    return None


def _set_approved(hive_name, kind, value_name, enabled):
    if winreg is None:
        return False
    try:
        with winreg.OpenKey(HIVES[hive_name], APPROVED_KEYS[kind], 0, winreg.KEY_WRITE) as key:
            data = bytearray(12)
            if not enabled:
                data[0] = 3
            else:
                data[0] = 2
            winreg.SetValueEx(key, value_name, 0, winreg.REG_BINARY, bytes(data))
        return True
    except OSError:
        return False


# ---------------------------------------------------------------- 枚举
def list_items():
    """返回所有启动项：[{id,name,command,source,kind,enabled,exists,tm_disabled,locked}]"""
    items = []
    backup = _load_backup()

    # 1) 注册表 Run / RunOnce（当前启用中的）
    if winreg is not None:
        for hive_name, key_path in RUN_KEYS:
            try:
                with winreg.OpenKey(HIVES[hive_name], key_path, 0, winreg.KEY_READ) as key:
                    idx = 0
                    while True:
                        try:
                            name, value, vtype = winreg.EnumValue(key, idx)
                        except OSError:
                            break
                        idx += 1
                        if not isinstance(value, str):
                            value = str(value)
                        exe = _exe_from_command(value)
                        items.append({
                            "id": "reg|%s|%s|%s" % (hive_name, key_path, name),
                            "name": name,
                            "command": value,
                            "source": "%s\\%s" % (hive_name, key_path),
                            "kind": "registry",
                            "enabled": True,
                            "exists": os.path.exists(exe) if exe else None,
                            "tm_disabled": bool(_approved_state(hive_name, "run", name)),
                        })
            except OSError:
                continue

        # 2) 我们禁用过的（备份里）
        for rec in backup.get("disabled", []):
            items.append({
                "id": rec["id"], "name": rec.get("name", ""), "command": rec.get("command", ""),
                "source": "%s\\%s" % (rec.get("hive", "?"), rec.get("key", "?")),
                "kind": "registry", "enabled": False, "exists": True, "tm_disabled": False,
                "disabled_at": rec.get("when", ""),
            })

    # 3) 启动文件夹
    for folder in _startup_folders():
        if not os.path.isdir(folder):
            continue
        for entry in os.listdir(folder):
            full = os.path.join(folder, entry)
            if not os.path.isfile(full):
                continue
            items.append({
                "id": "file|%s" % full,
                "name": entry,
                "command": full,
                "source": folder,
                "kind": "folder",
                "enabled": True,
                "exists": True,
                "tm_disabled": bool(_approved_state("HKCU", "folder", entry)),
            })

    # 4) 被我们移走的启动文件夹文件
    for rec in backup.get("moved", []):
        items.append({
            "id": rec["id"], "name": rec.get("name", ""), "command": rec.get("original", ""),
            "source": os.path.dirname(rec.get("original", "")),
            "kind": "folder", "enabled": False, "exists": True, "tm_disabled": False,
            "disabled_at": rec.get("when", ""),
        })
    return items


# ---------------------------------------------------------------- 启用 / 禁用 / 删除
def disable(item_id):
    """禁用：注册表值移入备份 json；启动文件夹文件移入备份目录"""
    if winreg is None:
        return False, "当前系统不支持注册表操作"
    backup = _load_backup()

    if item_id.startswith("reg|"):
        parts = item_id.split("|", 3)
        if len(parts) != 4:
            return False, "无效的 id: %s" % item_id
        _, hive_name, key_path, name = parts
        try:
            with winreg.OpenKey(HIVES[hive_name], key_path, 0, winreg.KEY_READ | winreg.KEY_WRITE) as key:
                value, vtype = winreg.QueryValueEx(key, name)
                winreg.DeleteValue(key, name)
        except OSError as exc:
            return False, "禁用失败: %s" % exc
        backup["disabled"].append({"id": item_id, "name": name, "command": value, "vtype": vtype,
                                   "hive": hive_name, "key": key_path, "when": time.strftime("%Y-%m-%d %H:%M:%S")})
        _save_backup(backup)
        return True, "已禁用（可恢复）: %s" % name

    if item_id.startswith("file|"):
        path = item_id.split("|", 1)[1]
        if not os.path.isfile(path):
            return False, "文件不存在: %s" % path
        os.makedirs(MOVE_DIR, exist_ok=True)
        target = os.path.join(MOVE_DIR, "%d_%s" % (int(time.time()), os.path.basename(path)))
        try:
            shutil.move(path, target)
        except OSError as exc:
            return False, "移动失败: %s" % exc
        backup["moved"].append({"id": item_id, "name": os.path.basename(path), "original": path,
                                "backup": target, "when": time.strftime("%Y-%m-%d %H:%M:%S")})
        _save_backup(backup)
        return True, "已禁用（可恢复）: %s" % os.path.basename(path)

    return False, "未知的启动项类型"


def enable(item_id):
    """恢复被 disable() 的启动项"""
    backup = _load_backup()

    for rec in list(backup.get("disabled", [])):
        if rec["id"] == item_id:
            if winreg is None:
                return False, "当前系统不支持注册表操作"
            try:
                with winreg.OpenKey(HIVES[rec["hive"]], rec["key"], 0, winreg.KEY_WRITE) as key:
                    winreg.SetValueEx(key, rec["name"], 0, rec.get("vtype", 1), rec["command"])
            except OSError as exc:
                return False, "恢复失败: %s" % exc
            _set_approved(rec["hive"], "run", rec["name"], True)
            backup["disabled"].remove(rec)
            _save_backup(backup)
            return True, "已恢复: %s" % rec["name"]

    for rec in list(backup.get("moved", [])):
        if rec["id"] == item_id:
            try:
                os.makedirs(os.path.dirname(rec["original"]), exist_ok=True)
                shutil.move(rec["backup"], rec["original"])
            except OSError as exc:
                return False, "恢复失败: %s" % exc
            backup["moved"].remove(rec)
            _save_backup(backup)
            return True, "已恢复: %s" % rec["name"]

    return False, "备份里找不到该启动项: %s" % item_id


def delete(item_id):
    """彻底删除启动项"""
    if item_id.startswith("reg|") and winreg is not None:
        _, hive_name, key_path, name = item_id.split("|", 3)
        try:
            with winreg.OpenKey(HIVES[hive_name], key_path, 0, winreg.KEY_WRITE) as key:
                winreg.DeleteValue(key, name)
            return True, "已删除注册表启动项: %s" % name
        except OSError as exc:
            # 可能在备份里（已禁用状态）
            backup = _load_backup()
            for rec in list(backup.get("disabled", [])):
                if rec["id"] == item_id:
                    backup["disabled"].remove(rec)
                    _save_backup(backup)
                    return True, "已从备份中丢弃: %s" % rec["name"]
            return False, "删除失败: %s" % exc

    if item_id.startswith("file|"):
        path = item_id.split("|", 1)[1]
        try:
            if os.path.isfile(path):
                os.remove(path)
            backup = _load_backup()
            for rec in list(backup.get("moved", [])):
                if rec["id"] == item_id and os.path.isfile(rec.get("backup", "")):
                    os.remove(rec["backup"])
                if rec["id"] == item_id:
                    backup["moved"].remove(rec)
            _save_backup(backup)
            return True, "已删除: %s" % os.path.basename(path)
        except OSError as exc:
            return False, "删除失败: %s" % exc
    return False, "未知的启动项类型"


def reveal(path):
    """在资源管理器中定位文件"""
    try:
        if os.path.isfile(path):
            subprocess.Popen(["explorer", "/select,", path])
        elif os.path.isdir(path):
            os.startfile(path)
        else:
            parent = os.path.dirname(path)
            if os.path.isdir(parent):
                os.startfile(parent)
        return True
    except Exception:
        return False
