# -*- coding: utf-8 -*-
"""opsbox · AI 接入层

配置来源优先级：
  1. `%LOCALAPPDATA%\\opsbox\\ai.json`（GUI 设置里保存的）
  2. 环境变量 OPSBOX_AI_BASE / OPSBOX_AI_KEY / OPSBOX_AI_MODEL
  3. 本机 Hermes 配置 `%LOCALAPPDATA%\\hermes\\config.yaml` 里的 providers
  4. 环境变量 OPENAI_API_KEY / DEEPSEEK_API_KEY ...

对接口的要求：OpenAI 兼容的 /chat/completions（绝大多数国产模型网关都是这个形状）。
"""
from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request

APP_DIR = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "opsbox")
AI_JSON = os.path.join(APP_DIR, "ai.json")
HERMES_CONFIG = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "hermes", "config.yaml")

SYSTEM_PROMPT = (
    "你是 opsbox 运维工具箱内置的 AI 助手，运行在用户的 Windows 电脑上。\n"
    "要求：\n"
    "1. 用简体中文回答，简洁、直接、可执行。\n"
    "2. 给命令建议时，优先给出 opsbox 子命令（如 opsbox sysinfo / opsbox scan / opsbox clean / "
    "opsbox dnsdiag / opsbox startup）或可直接执行的 PowerShell。\n"
    "3. 涉及删除文件、结束进程、改注册表、停服务等危险操作时，先说明风险和回滚办法。\n"
    "4. 不确定的就说不知道，不要编造。"
)


class AIError(Exception):
    pass


# ---------------------------------------------------------------- 接口配置（不内置任何地址/Key）
# 自己配置 AI，三种方式（优先级从高到低）：
#   1) GUI「AI 设置」保存到 %LOCALAPPDATA%\opsbox\ai.json
#   2) 环境变量：OPSBOX_AI_BASE / OPSBOX_AI_KEY / OPSBOX_AI_MODEL
#   3) 本机 Hermes 配置 %LOCALAPPDATA%\hermes\config.yaml 的 providers
# 或者用下面的免费模型预设（设对应的 *_API_KEY 环境变量）


# ---------------------------------------------------------------- 免费模型预设
# key 从环境变量读；填了哪个就用哪个（也可以在 GUI 的「AI 设置」里手填）
FREE_PRESETS = [
    {"name": "混元 Hunyuan（hy）· hunyuan-lite 免费",
     "base_url": "https://api.hunyuan.cloud.tencent.com/v1",
     "model": "hunyuan-lite",
     "models": ["hunyuan-lite", "hunyuan-turbos-latest", "hunyuan-t1-latest", "hunyuan-standard"],
     "key_env": "HUNYUAN_API_KEY", "note": "腾讯云混元 OpenAI 兼容接口，hunyuan-lite 有免费额度"},
    {"name": "智谱 GLM · glm-4-flash 免费",
     "base_url": "https://open.bigmodel.cn/api/paas/v4",
     "model": "glm-4-flash",
     "models": ["glm-4-flash", "glm-4-flashx", "glm-4-plus"],
     "key_env": "ZHIPUAI_API_KEY", "note": "智谱开放平台，glm-4-flash 免费"},
    {"name": "硅基流动 SiliconFlow",
     "base_url": "https://api.siliconflow.cn/v1",
     "model": "Qwen/Qwen2.5-7B-Instruct",
     "models": ["Qwen/Qwen2.5-7B-Instruct", "deepseek-ai/DeepSeek-V3"],
     "key_env": "SILICONFLOW_API_KEY", "note": "注册送额度，有免费小模型"},
    {"name": "阿里百炼 DashScope",
     "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
     "model": "qwen-flash",
     "models": ["qwen-flash", "qwen-plus", "qwen-turbo"],
     "key_env": "DASHSCOPE_API_KEY", "note": "阿里云百炼，qwen-flash 有免费额度"},
    {"name": "OpenRouter · :free 模型",
     "base_url": "https://openrouter.ai/api/v1",
     "model": "deepseek/deepseek-chat-v3-0324:free",
     "models": ["deepseek/deepseek-chat-v3-0324:free"],
     "key_env": "OPENROUTER_API_KEY", "note": "OpenRouter 上带 :free 后缀的模型免费"},
]


def _from_presets():
    for p in FREE_PRESETS:
        key = os.environ.get(p["key_env"])
        if key:
            return {"base_url": p["base_url"], "api_key": key, "provider": p["name"],
                    "model": p["model"], "models": list(p["models"]),
                    "source": "preset:" + p["key_env"]}
    return None


# ---------------------------------------------------------------- 配置
def _parse_hermes_config(text: str):
    """极简 YAML 解析：只认 providers.<name>.{api, api_key, models}"""
    providers = []
    cur = None
    in_models = False
    for raw in text.splitlines():
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        indent = len(raw) - len(raw.lstrip(" "))
        line = raw.strip()
        if indent == 2 and line.endswith(":"):
            cur = {"name": line[:-1].strip(), "api": "", "api_key": "", "models": []}
            providers.append(cur)
            in_models = False
            continue
        if cur is None:
            continue
        if indent == 4:
            if line.startswith("api:"):
                cur["api"] = line.split(":", 1)[1].strip().strip("\"'")
                in_models = False
            elif line.startswith("api_key:"):
                cur["api_key"] = line.split(":", 1)[1].strip().strip("\"'")
                in_models = False
            elif line.startswith("models:"):
                in_models = True
            else:
                in_models = False
        elif indent >= 6 and in_models and ":" in line:
            name = line.split(":", 1)[0].strip().strip("\"'")
            if name:
                cur["models"].append(name)
    return [p for p in providers if p["api"]]


def _from_hermes():
    try:
        with open(HERMES_CONFIG, "r", encoding="utf-8", errors="ignore") as fh:
            text = fh.read()
    except OSError:
        return None
    providers = _parse_hermes_config(text)
    if not providers:
        return None
    p = providers[0]
    models = p.get("models") or []
    return {
        "base_url": p["api"], "api_key": p["api_key"], "provider": p["name"],
        "model": models[0] if models else "", "models": models, "source": "hermes",
    }


def _from_env():
    base = os.environ.get("OPSBOX_AI_BASE") or os.environ.get("OPENAI_BASE_URL")
    key = os.environ.get("OPSBOX_AI_KEY") or os.environ.get("OPENAI_API_KEY")
    model = os.environ.get("OPSBOX_AI_MODEL") or os.environ.get("OPENAI_MODEL")
    if not (base and key):
        return None
    return {"base_url": base, "api_key": key, "provider": "env", "model": model or "",
            "models": [model] if model else [], "source": "env"}


def _from_file():
    try:
        with open(AI_JSON, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        if data.get("base_url"):
            data.setdefault("models", [data.get("model", "")] if data.get("model") else [])
            data.setdefault("provider", "opsbox-ai.json")
            data["source"] = "ai.json"
            return data
    except (OSError, ValueError):
        pass
    return None




def load_config():
    """返回 {base_url, api_key, model, models, provider, source}；都没有返回 None"""
    for getter in (_from_file, _from_env, _from_presets, _from_hermes):
        cfg = getter()
        if cfg:
            return cfg
    # 最后兜底：只有 hermes 配置没有任何 provider 时，尝试 hermes 文件里的其它形式
    return None


def candidates():
    """所有可用配置（按优先级去重）—— 主用挂了可以自动切换到备用（比如免费模型）"""
    out = []
    for getter in (_from_file, _from_env, _from_presets, _from_hermes):
        cfg = getter()
        if not cfg:
            continue
        sig = (cfg.get("base_url"), cfg.get("api_key"))
        if any((c.get("base_url"), c.get("api_key")) == sig for c in out):
            continue
        out.append(cfg)
    return out


def save_config(cfg: dict):
    os.makedirs(APP_DIR, exist_ok=True)
    data = {
        "base_url": cfg.get("base_url", "").rstrip("/"),
        "api_key": cfg.get("api_key", ""),
        "model": cfg.get("model", ""),
        "models": cfg.get("models", []),
    }
    with open(AI_JSON, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)
    return AI_JSON


# ---------------------------------------------------------------- 调用
def _headers(cfg):
    return {
        "Authorization": "Bearer " + cfg.get("api_key", ""),
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
        "User-Agent": "opsbox/1.0",
    }


def _http_error(exc: urllib.error.HTTPError):
    body = ""
    try:
        body = exc.read().decode("utf-8", "replace")
    except Exception:
        pass
    msg = body[:400]
    try:
        j = json.loads(body)
        err = j.get("error") or {}
        msg = err.get("message") or msg
    except Exception:
        pass
    if exc.code == 401:
        msg = "API Key 无效或已过期：" + msg
    elif exc.code == 402 or exc.code == 403:
        msg = "额度/权限不足：" + msg
    return AIError("HTTP %s - %s" % (exc.code, msg))


def list_models(cfg, timeout=15):
    """GET /models，返回 (模型 id 列表, 错误信息)"""
    url = cfg.get("base_url", "").rstrip("/") + "/models"
    req = urllib.request.Request(url, headers=_headers(cfg))
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8", "replace"))
        return [m.get("id") for m in data.get("data", []) if m.get("id")], None
    except urllib.error.HTTPError as exc:
        return [], str(_http_error(exc))
    except Exception as exc:  # noqa: BLE001
        return [], str(exc)


def chat(cfg, messages, model=None, stream=True, on_delta=None, timeout=180, temperature=0.3):
    """OpenAI 兼容 /chat/completions。返回完整文本；on_delta 用于流式增量回调。"""
    url = cfg.get("base_url", "").rstrip("/") + "/chat/completions"
    payload = {
        "model": model or cfg.get("model", ""),
        "messages": messages,
        "temperature": temperature,
        "stream": bool(stream),
    }
    req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"),
                                 headers=_headers(cfg), method="POST")
    try:
        resp = urllib.request.urlopen(req, timeout=timeout)
    except urllib.error.HTTPError as exc:
        raise _http_error(exc)
    except Exception as exc:  # noqa: BLE001
        raise AIError("请求失败: %s" % exc)

    if not stream:
        try:
            data = json.loads(resp.read().decode("utf-8", "replace"))
            return data["choices"][0]["message"].get("content") or ""
        except Exception as exc:  # noqa: BLE001
            raise AIError("响应解析失败: %s" % exc)

    chunks = []
    try:
        for raw in resp:
            line = raw.decode("utf-8", "replace").strip()
            if not line or line.startswith(":"):
                continue
            if line.startswith("data:"):
                line = line[5:].strip()
            if line == "[DONE]":
                break
            try:
                data = json.loads(line)
            except ValueError:
                continue
            try:
                delta = data["choices"][0].get("delta", {}).get("content") or ""
            except (KeyError, IndexError):
                delta = ""
            if delta:
                chunks.append(delta)
                if on_delta:
                    on_delta(delta)
    finally:
        try:
            resp.close()
        except Exception:
            pass
    return "".join(chunks)


# ---------------------------------------------------------------- 上下文
def system_context():
    """给 AI 的机器状态摘要（尽量短）"""
    try:
        from . import startup, sysinfo
        info = sysinfo.collect_sysinfo()
    except Exception as exc:  # noqa: BLE001
        return "（无法采集系统信息: %s）" % exc
    lines = ["[当前机器状态]"]
    lines.append("主机名: %s | 系统: %s | CPU: %s 核 (%s%%)" % (
        info.get("hostname"), info.get("os"), info.get("cpu_count"), info.get("cpu_percent")))
    if "mem_total" in info:
        lines.append("内存: %.1f%% 已用 / 共 %.1f GB" % (
            info.get("mem_percent", 0), info["mem_total"] / 1024 ** 3))
    for d in info.get("disks", []):
        lines.append("磁盘 %s: %.1f%% 已用，剩余 %.1f GB" % (
            d["mountpoint"], d["percent"], d["free"] / 1024 ** 3))
    lines.append("已运行: %s" % info.get("uptime"))
    try:
        items = startup.list_items()
        enabled = [i["name"] for i in items if i.get("enabled")]
        lines.append("启动项 %d 个（启用 %d）：%s" % (len(items), len(enabled), ", ".join(enabled[:12])))
    except Exception:
        pass
    return "\n".join(lines)
