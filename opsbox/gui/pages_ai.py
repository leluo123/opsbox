# -*- coding: utf-8 -*-
"""opsbox GUI：AI 助手页 + AI 设置对话框"""
from __future__ import annotations

import queue
import threading
import tkinter as tk
from tkinter import messagebox, ttk

from .. import agent as agent_mod
from .. import ai
from . import widgets as W
from .pages_core import BasePage


class AISettingsDialog(tk.Toplevel):
    def __init__(self, master, cfg, on_saved):
        super().__init__(master)
        self.title("AI 设置")
        self.configure(bg=W.BG)
        self.geometry("640x360")
        self.transient(master)
        self.grab_set()
        self.on_saved = on_saved
        self.cfg = dict(cfg or {})

        pad = ttk.Frame(self, padding=18)
        pad.pack(fill="both", expand=True)

        ttk.Label(pad, text="AI 接口设置（OpenAI 兼容）", style="H1.TLabel").pack(anchor="w")
        ttk.Label(pad, text="默认自动读取本机 Hermes 配置；也可以在这里单独指定任意 OpenAI 兼容服务",
                  style="Muted.TLabel").pack(anchor="w", pady=(2, 12))

        preset_row = ttk.Frame(pad)
        preset_row.pack(fill="x", pady=(0, 4))
        ttk.Label(preset_row, text="免费模型预设", width=12).pack(side="left")
        self.preset_box = ttk.Combobox(preset_row, state="readonly", width=44,
                                       values=[p["name"] for p in ai.FREE_PRESETS])
        self.preset_box.pack(side="left", fill="x", expand=True)
        self.preset_box.bind("<<ComboboxSelected>>", self._on_preset)
        ttk.Label(pad, text="选一个预设会自动填 Base URL / Model；把对应平台的 API Key 粘到下面即可（或设置环境变量）",
                  style="Muted.TLabel").pack(anchor="w", pady=(0, 10))

        form = ttk.Frame(pad)
        form.pack(fill="x")
        self.base = self._row(form, 0, "Base URL", self.cfg.get("base_url", ""))
        self.key = self._row(form, 1, "API Key", self.cfg.get("api_key", ""))
        self.model = self._row(form, 2, "Model", self.cfg.get("model", ""))
        form.columnconfigure(1, weight=1)

        btns = ttk.Frame(pad)
        btns.pack(fill="x", pady=14)
        ttk.Button(btns, text="从 Hermes 配置读取", command=self.load_hermes).pack(side="left")
        ttk.Button(btns, text="拉取模型列表", command=self.fetch_models).pack(side="left", padx=8)
        ttk.Button(btns, text="测试连接", command=self.test).pack(side="left")
        ttk.Button(btns, text="保存", style="Accent.TButton", command=self.save).pack(side="right")

        self.msg = ttk.Label(pad, text="", style="Muted.TLabel")
        self.msg.pack(anchor="w")

    def _row(self, parent, row, label, value):
        ttk.Label(parent, text=label, width=10).grid(row=row, column=0, sticky="w", pady=5)
        entry = ttk.Entry(parent)
        entry.insert(0, value or "")
        entry.grid(row=row, column=1, sticky="ew", pady=5)
        return entry

    def _collect(self):
        return {"base_url": self.base.get().strip().rstrip("/"), "api_key": self.key.get().strip(),
                "model": self.model.get().strip()}

    def _on_preset(self, _event=None):
        idx = self.preset_box.current()
        if idx < 0:
            return
        p = ai.FREE_PRESETS[idx]
        self.base.delete(0, "end")
        self.base.insert(0, p["base_url"])
        self.model.delete(0, "end")
        self.model.insert(0, p["model"])
        self.msg.configure(text="%s ｜ Key 环境变量: %s ｜ %s" % (p["name"], p["key_env"], p["note"]))

    def load_hermes(self):
        cfg = ai._from_hermes()
        if not cfg:
            self.msg.configure(text="没找到 Hermes 配置（%s）" % ai.HERMES_CONFIG)
            return
        self.base.delete(0, "end")
        self.base.insert(0, cfg["base_url"])
        self.key.delete(0, "end")
        self.key.insert(0, cfg["api_key"])
        self.model.delete(0, "end")
        self.model.insert(0, cfg.get("model", ""))
        self.msg.configure(text="已读取 Hermes 配置：%s（%d 个模型）" % (cfg.get("provider"), len(cfg.get("models", []))))

    def fetch_models(self):
        cfg = self._collect()
        self.msg.configure(text="拉取中…")

        def job():
            return ai.list_models(cfg)

        W.run_bg(self, job, self._show_models)

    def _show_models(self, result):
        models, err = result
        if err:
            self.msg.configure(text="拉取失败: %s" % err[:200])
            return
        self.msg.configure(text="共 %d 个模型：%s" % (len(models), ", ".join(models[:8])))
        if models and not self.model.get().strip():
            self.model.insert(0, models[0])

    def test(self):
        cfg = self._collect()
        self.msg.configure(text="测试中…")

        def job():
            return ai.list_models(cfg)

        def done(result):
            models, err = result
            if err:
                self.msg.configure(text="连接失败: %s" % err[:200])
            else:
                self.msg.configure(text="连接成功，可用模型 %d 个" % len(models))

        W.run_bg(self, job, done)

    def save(self):
        cfg = self._collect()
        if not cfg["base_url"] or not cfg["api_key"]:
            messagebox.showwarning("提示", "Base URL 和 API Key 不能为空", parent=self)
            return
        ai.save_config(cfg)
        self.on_saved()
        self.destroy()


class AiPage(BasePage):
    title = "AI 助手"

    QUICK = [
        ("分析当前系统状态", "请根据下面的机器状态，指出 3 个最值得注意的问题，并给出可执行的 opsbox / PowerShell 命令。"),
        ("给出清理建议", "根据系统状态，帮我判断 C 盘最该清理什么、哪些不能碰。"),
        ("排查 DNS 问题", "我的 DNS 可能有问题，告诉我一步步怎么排查（给出 opsbox dnsdiag 用法）。"),
        ("检查启动项", "帮我看看启动项是否正常，哪些可以禁用。"),
    ]

    def __init__(self, app):
        super().__init__(app)
        self.cfg = ai.load_config()
        self.history = []          # [{role, content}]
        self._agent_msgs = []      # Agent 模式的完整消息（含 tool_calls / tool）
        self._abort = threading.Event()
        self.busy = False
        self._q = queue.Queue()

        head = ttk.Frame(self)
        head.pack(fill="x")
        ttk.Label(head, text="AI 助手", style="H1.TLabel").pack(side="left")
        self.model_var = tk.StringVar()
        self.model_box = ttk.Combobox(head, textvariable=self.model_var, width=26, state="normal")
        self.model_box.pack(side="left", padx=(12, 6))
        self.model_box.bind("<<ComboboxSelected>>", self._on_model_selected)
        self.model_box.bind("<Return>", self._on_model_selected)
        ttk.Button(head, text="拉取模型列表", command=self.fetch_models).pack(side="left")
        ttk.Button(head, text="设置", command=self.open_settings).pack(side="left", padx=6)
        ttk.Button(head, text="清空对话", command=self.clear).pack(side="right")

        self.status = ttk.Label(self, text="", style="Muted.TLabel")
        self.status.pack(anchor="w", pady=(6, 6))

        frame, self.view = W.scrolled_text(self, height=22)
        frame.pack(fill="both", expand=True)
        self.view.configure(state="normal", wrap="word", font=W.FONT_UI)
        self.view.tag_configure("user", foreground="#79c0ff")
        self.view.tag_configure("assistant", foreground="#e6edf3")
        self.view.tag_configure("sys", foreground="#8b949e")
        self.view.tag_configure("err", foreground="#f85149")
        self.view.configure(state="disabled")

        bottom = ttk.Frame(self)
        bottom.pack(fill="x", pady=(8, 0))
        frame2, self.input = W.scrolled_text(bottom, height=3, readonly=False, mono=False)
        frame2.pack(side="left", fill="x", expand=True)
        right = ttk.Frame(bottom)
        right.pack(side="left", padx=(8, 0), fill="y")
        ttk.Button(right, text="发送", style="Accent.TButton", command=self.send).pack(fill="x")
        self.use_ctx = tk.BooleanVar(value=True)
        ttk.Checkbutton(right, text="附带\n系统上下文", variable=self.use_ctx).pack(pady=6)
        self.use_agent = tk.BooleanVar(value=True)
        ttk.Checkbutton(right, text="Agent\n模式", variable=self.use_agent).pack(pady=(0, 6))

        quick = ttk.Frame(self)
        quick.pack(fill="x", pady=(8, 0))
        ttk.Label(quick, text="快捷提问:", style="Muted.TLabel").pack(side="left")
        for label, prompt in self.QUICK:
            ttk.Button(quick, text=label, command=lambda p=prompt: self.send(p)).pack(side="left", padx=4)

        self.input.bind("<Control-Return>", lambda e: self.send())
        # 直觉优先：Enter 直接发送，Shift+Enter 才换行
        self.input.bind("<Return>", self._on_enter_key)
        self.input.bind("<Shift-Return>", lambda e: None)
        self.after(100, self._poll)
        self.reload_config()

    # ---------------- 配置
    def reload_config(self):
        self.cfg = ai.load_config()
        if not self.cfg:
            self.status.configure(text="未配置 AI：点「设置」填写 Base URL / API Key（或先配置 Hermes）")
            self.model_box["values"] = []
            return
        models = self.cfg.get("models") or ([self.cfg.get("model")] if self.cfg.get("model") else [])
        self.model_box["values"] = models
        if self.cfg.get("model"):
            self.model_var.set(self.cfg["model"])
        elif models:
            self.model_var.set(models[0])
        self.status.configure(text="%s · %s · 模型 %d 个" % (
            self.cfg.get("provider", "?"), self.cfg.get("base_url", ""), len(models)))

    def open_settings(self):
        AISettingsDialog(self, self.cfg or {}, self.reload_config)

    # ---------------- 拉取模型列表 / 切换模型 ----------------
    def fetch_models(self):
        if not self.cfg:
            messagebox.showinfo("提示", "还没有配置 AI")
            return
        cfg = dict(self.cfg)
        self.status.configure(text="正在拉取模型列表…")
        W.run_bg(self, lambda: ai.list_models(cfg), self._show_models,
                 lambda e: self.status.configure(text="拉取失败: %s" % e))

    def _show_models(self, res):
        models, err = res
        if err:
            messagebox.showerror("拉取模型列表失败", str(err)[:300])
            self.status.configure(text="拉取模型列表失败: %s" % str(err)[:140])
            return
        self.model_box["values"] = models
        self.cfg["models"] = list(models)
        cur = self.model_var.get().strip()
        if models and cur not in models:
            self.model_var.set(models[0])
        self.status.configure(text="拉到 %d 个模型，下拉选一个即可替换当前模型" % len(models))

    def _on_model_selected(self, _event=None):
        m = self.model_var.get().strip()
        if not m or not self.cfg:
            return
        cfg = dict(self.cfg)
        cfg["model"] = m
        cfg["models"] = list(self.model_box["values"] or [m])
        try:
            ai.save_config(cfg)
            self.status.configure(text="已保存模型：%s" % m)
        except Exception as exc:  # noqa: BLE001
            self.status.configure(text="保存失败: %s" % exc)
        self.cfg = cfg

    # ---------------- 对话框
    def _append(self, text, tag="assistant", newline=True):
        self.view.configure(state="normal")
        if newline and self.view.get("1.0", "end-1c").strip():
            self.view.insert("end", "\n")
        self.view.insert("end", text, tag)
        self.view.see("end")
        self.view.configure(state="disabled")

    def _on_enter_key(self, _event=None):
        self.send()
        return "break"

    def clear(self):
        self.history = []
        self._agent_msgs = []
        self._abort.set()
        self.view.configure(state="normal")
        self.view.delete("1.0", "end")
        self.view.configure(state="disabled")

    # ---------------- 发送
    def send(self, prompt=None):
        if self.busy:
            return
        text = prompt or self.input.get("1.0", "end").strip()
        if not text:
            return
        if not self.cfg:
            messagebox.showinfo("提示", "还没有配置 AI，请先点「设置」")
            return
        if prompt is None:
            self.input.delete("1.0", "end")

        if getattr(self, "use_agent", None) is not None and self.use_agent.get():
            self._send_agent(text)
            return

        message = text
        if self.use_ctx.get() and "机器状态" not in text:
            message = text + "\n\n" + ai.system_context()

        self.history.append({"role": "user", "content": message})
        self._append("\n[我] " + text.strip()[:600], "user")
        self._append("[AI] ", "assistant", newline=False)

        messages = [{"role": "system", "content": ai.SYSTEM_PROMPT}]
        for h in self.history[-12:]:
            messages.append({"role": h["role"], "content": h["content"]})

        model = self.model_var.get() or self.cfg.get("model")
        cfg = dict(self.cfg)
        self.busy = True
        self.app.set_status("AI 正在思考…")

        def on_delta(chunk):
            self._q.put(("delta", chunk))

        def job():
            # 主用配置挂了（额度用尽 403/402、503 无渠道、429 限流）→ 自动切到下一个候选（比如 hy 混元免费模型）
            chain = [cfg]
            for c in ai.candidates():
                if (c.get("base_url"), c.get("api_key")) != (cfg.get("base_url"), cfg.get("api_key")):
                    chain.append(c)
            last_err = None
            for i, c in enumerate(chain):
                try:
                    full = ai.chat(c, messages, model=(model if i == 0 else c.get("model")),
                                   stream=True, on_delta=on_delta)
                except ai.AIError as exc:
                    last_err = exc
                    low = str(exc).lower()
                    retryable = any(k in low for k in ("quota", "403", "402", "503", "429", "无可用渠道"))
                    if retryable and i + 1 < len(chain):
                        self._q.put(("note", "\n[切换] %s 不可用（%s），改用 %s" % (
                            c.get("provider"), str(exc)[:90], chain[i + 1].get("provider"))))
                        continue
                    self._q.put(("error", str(exc)))
                    return None
                except Exception as exc:  # noqa: BLE001
                    self._q.put(("error", "%s: %s" % (type(exc).__name__, exc)))
                    return None
                if i > 0:
                    self._q.put(("note", "\n[已切到备用] %s / %s" % (c.get("provider"), c.get("model"))))
                self._q.put(("done", full))
                return full
            if last_err:
                self._q.put(("error", str(last_err)))
            return None

        import threading
        threading.Thread(target=job, daemon=True).start()

    # ---------------- Agent 模式（pi agent 式工具循环）
    def _send_agent(self, text):
        content = text
        if self.use_ctx.get() and "机器状态" not in text:
            content = text + "\n\n" + ai.system_context()
        self._append("\n[我] " + text.strip()[:600], "user")
        self._append("[Agent] 启动（工具循环）…", "sys")
        self._agent_msgs.append({"role": "user", "content": content})
        cfg = dict(self.cfg)
        model = self.model_var.get() or cfg.get("model")
        self._abort.clear()
        self.busy = True
        self.app.set_status("Agent 正在思考…")
        q = self._q
        abort = self._abort
        hist = list(self._agent_msgs)

        def on_event(kind, *payload):
            q.put(("agent_" + kind,) + payload)

        def job():
            try:
                final, newh = agent_mod.run_agent(cfg, hist, on_event=on_event,
                                                  model=model, abort=abort)
                q.put(("agent_done", final, newh))
            except ai.AIError as exc:
                q.put(("error", str(exc)))
            except Exception as exc:  # noqa: BLE001
                q.put(("error", "%s: %s" % (type(exc).__name__, exc)))

        threading.Thread(target=job, daemon=True).start()

    def _poll(self):
        try:
            while True:
                item = self._q.get_nowait()
                kind = item[0]
                if kind == "delta":
                    self._append(item[1], "assistant", newline=False)
                elif kind == "done":
                    self.busy = False
                    self.history.append({"role": "assistant", "content": item[1] or ""})
                    self.app.set_status("AI 回复完成")
                elif kind == "error":
                    self.busy = False
                    self._append("\n[错误] " + str(item[1]), "err")
                    self.app.set_status("AI 调用失败")
                elif kind == "note":
                    self._append(item[1], "sys")
                elif kind == "agent_tool_call":
                    self._append("\n  🔧 %s %s" % (item[1], (item[2] or "")[:240]), "sys")
                elif kind == "agent_tool_result":
                    flat = " ".join(str(item[2]).split())
                    self._append("     ↳ " + flat[:280], "sys")
                elif kind == "agent_note":
                    self._append("  · " + str(item[1])[:800], "sys")
                elif kind == "agent_done":
                    final, newh = item[1], item[2]
                    self._agent_msgs = newh
                    self.busy = False
                    self._append("\n[AI] " + (final or "（空回复）"), "assistant")
                    self.history.append({"role": "assistant", "content": final or ""})
                    self.app.set_status("Agent 完成")
        except queue.Empty:
            pass
        self.after(80, self._poll)

    # ---------------- 外部调用（其它页面把数据丢给 AI）
    def ask(self, text):
        self.send(text)
