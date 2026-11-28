# -*- coding: utf-8 -*-
"""
把 HuggingFace 的 smolagents（ToolCallingAgent）接进壳子里当主力引擎。

为什么用它：它是 GitHub 上维护得很勤的成熟 Agent 框架（Apache-2.0），
工具调用、步数控制、错误重试、工具结果回填都由它负责，我们只提供：
  - 模型（本地 llama-server 或云端 OpenAI 兼容接口）
  - 工具（复用自己的 ToolRegistry，沙箱规则不变）
  - 事件回调（把步骤 / 工具卡片 / token 流回界面）
"""
from __future__ import annotations

import inspect
import json
import re
import threading
import time
from typing import Any, Dict, List, Optional

from smolagents import OpenAIServerModel, Tool, ToolCallingAgent
from smolagents.agents import ActionStep, FinalAnswerStep, PlanningStep
from smolagents.models import ChatMessageStreamDelta

from .llm import normalize_base_url
from .persona import build_system_prompt
from .tools import ToolRegistry

_JSON_TO_SMOL = {
    "string": "string", "integer": "integer", "number": "number",
    "boolean": "boolean", "array": "array", "object": "object",
}


class BridgeTool(Tool):
    """把 OpenAI 风格的 function 描述直接变成 smolagents Tool，执行前后回吐卡片事件。"""

    # 我们的参数是运行时 JSON 决定的，跳过 smolagents 的签名一致性检查
    skip_forward_signature_validation = True

    def __init__(self, spec: Dict[str, Any], runner, emit) -> None:
        fn = spec.get("function") or {}
        self.name = fn.get("name") or "tool"
        self.description = fn.get("description") or ""
        params = (fn.get("parameters") or {}).get("properties") or {}
        required = set((fn.get("parameters") or {}).get("required") or [])
        self.inputs = {
            key: {
                "type": _JSON_TO_SMOL.get((val or {}).get("type", "string"), "string"),
                "description": (val or {}).get("description", ""),
                "nullable": key not in required,
            }
            for key, val in params.items()
        }
        self.output_type = "string"
        super().__init__()
        self._runner = runner
        self._emit = emit

    def forward(self, **kwargs):  # noqa: D401 - 实际参数由 __signature__ 决定
        args = {k: v for k, v in kwargs.items() if v is not None}
        cid = f"call_{int(time.time() * 1000)}_{threading.get_ident()}"
        self._emit("step", f"→ 调用 {self.name}", {})
        self._emit("tool_call", json.dumps(args, ensure_ascii=False)[:1200], {"name": self.name, "id": cid})
        try:
            out = self._runner(self.name, args)
        except Exception as e:  # 兜底：永远别让异常炸穿 Agent 循环
            out = f"工具异常：{type(e).__name__}: {e}"
        self._emit("tool_result", str(out)[:3000], {"name": self.name, "id": cid})
        first = str(out).strip().splitlines()[0][:200] if str(out).strip() else "完成"
        self._emit("step", f"✓ {self.name}：{first}", {})
        return str(out)


class SmolEngine:
    """一进程一个引擎实例；对话记忆交给 smolagents 自己的 memory。"""

    def __init__(self, cfg: Dict[str, Any], emit) -> None:
        self.cfg = cfg
        self.emit = emit
        self._agent: Optional[ToolCallingAgent] = None
        self._key: Optional[tuple] = None
        self._lock = threading.Lock()
        self.history: List[Dict[str, str]] = []
        self._stop = False

    def stop(self) -> None:
        self._stop = True

    def invalidate(self) -> None:
        """设置改了（人设/工具/步数/工作目录）之后强制下次重建 agent，但保留对话历史。"""
        with self._lock:
            self._agent = None
            self._key = None

    def _drain_answer(self) -> None:
        """从 final_answer 的参数碎片里抠出 answer 文本，增量吐给界面。"""
        raw = getattr(self, "_ans_raw", "")
        m = re.search(r'"answer"\s*:\s*"', raw)
        if not m:
            return
        s = raw[m.end():]
        # 去掉结尾的 JSON 收尾（可能还没到），再做常见反转义
        if s.endswith('"}'):
            s = s[:-2]
        elif s.endswith('"'):
            s = s[:-1]
        s = s.replace("\\n", "\n").replace('\\"', '"').replace("\\\\", "\\")
        emitted = getattr(self, "_ans_emitted", "")
        if len(s) > len(emitted):
            new = s[len(emitted):]
            self._ans_emitted = s
            self.emit("token", new, {})

    def reset(self) -> None:
        with self._lock:
            self._agent = None
            self._key = None
            self.history.clear()

    # ------------------------------------------------ 构建
    def _build(self, backend: Dict[str, str]) -> ToolCallingAgent:
        key = (backend.get("base_url"), backend.get("model"), self.cfg.get("workspace"),
               self.cfg.get("max_steps"), bool(self.cfg.get("use_persona")),
               bool((self.cfg.get("features") or {}).get("memory", True)))
        if self._agent is not None and self._key == key:
            return self._agent

        registry = ToolRegistry(self.cfg.get("workspace", ""), self.cfg.get("cloud", {}))
        tools = [BridgeTool(spec, registry.execute, self.emit) for spec in registry.schemas()]

        model = OpenAIServerModel(
            model_id=backend["model"],
            api_base=normalize_base_url(backend["base_url"]),
            api_key=backend.get("api_key", ""),
            flatten_messages_as_text=False,
            timeout=90,
        )
        agent = ToolCallingAgent(
            tools=tools,
            model=model,
            max_steps=max(1, int(self.cfg.get("max_steps", 8))),
            planning_interval=None,
            verbosity_level=0,
            stream_outputs=True,
        )

        # 把我们的工作规则/人设补到 smolagents 的系统提示词后面
        rules = build_system_prompt(
            str(registry.workspace), use_persona=bool(self.cfg.get("use_persona", False))
        )
        try:
            from .memory import index_text
            mem_idx = index_text(12)
        except Exception:
            mem_idx = ""
        if (self.cfg.get("features") or {}).get("memory", True):
            rules += (
                "\n\n# 长期记忆\n"
                "遇到用户身份、稳定偏好、长期项目、明确要求记住的事、重要结论，调用 save_memory 记下来；"
                "回答前如果涉及用户以前说过的事，先调用 search_memory 查。不要记一次性闲聊。"
            )
            if mem_idx:
                rules += "\n\n已有记忆索引（细节用 search_memory 查）：\n" + mem_idx
        else:
            rules += "\n\n# 长期记忆\n本轮长期记忆功能已关闭：不要调用 save_memory / search_memory。"
        try:
            agent.prompt_templates["system_prompt"] = (
                agent.prompt_templates["system_prompt"]
                + "\n\n# 额外约束（优先级高于上面的默认说明）\n\n"
                + rules
                + "\n\n最终答案用 `final_answer` 工具提交。"
            )
        except Exception:
            pass

        self._agent = agent
        self._key = key
        return agent

    # ------------------------------------------------ 跑一轮
    def run(self, task: str, backend: Dict[str, str], images: Optional[List[str]] = None) -> None:
        agent = self._build(backend)
        self._stop = False

        pil_images = []
        for item in images or []:
            try:
                import base64, io
                from PIL import Image
                b64 = item.split(",", 1)[1] if item.startswith("data:") else None
                if b64:
                    pil_images.append(Image.open(io.BytesIO(base64.b64decode(b64))).convert("RGB"))
            except Exception:
                continue

        # 把之前的对话作为上下文前缀（smolagents 自己的 memory 跨进程不保存）
        ctx = ""
        recent = [m for m in self.history[-8:] if m.get("content")]
        if recent:
            ctx = "以下是之前的对话摘要，供参考：\n" + "\n".join(
                f"{'用户' if m.get('role') == 'user' else '助手'}：{m.get('content', '')[:400]}" for m in recent
            ) + "\n\n本轮任务：\n"
        proj = str(self.cfg.get("active_project") or "")
        head = ""
        if proj:
            head = f"【当前项目：{proj}｜工作目录：{self.cfg.get('workspace')}】\n"
        text = head + ctx + task + ("\n\n（用户附了图片，见消息里的图片内容。）" if pil_images else "")

        self.emit("step", "正在分析任务…", {"step": 0})
        self._ans_raw = ""
        self._ans_emitted = ""
        self._in_answer = False
        self._obs = []
        streamed = ""
        final = ""
        kwargs = {"stream": True, "reset": False, "max_steps": max(1, int(self.cfg.get("max_steps", 8)))}
        try:
            if pil_images and "images" in inspect.signature(agent.run).parameters:
                kwargs["images"] = pil_images
        except Exception:
            pass
        try:
            for item in agent.run(text, **kwargs):
                if self._stop:
                    self.emit("info", "（已中断，当前这一句生成完就停。）", {})
                    break
                if isinstance(item, ChatMessageStreamDelta):
                    piece = getattr(item, "content", None)
                    if piece:
                        self.emit("reasoning", piece, {})
                    # final_answer 的正文是以工具参数形式流出来的，拆出来实时显示
                    for tc in (getattr(item, "tool_calls", None) or []):
                        fn = getattr(tc, "function", None)
                        name = getattr(fn, "name", "") or ""
                        args = getattr(fn, "arguments", "") or ""
                        if name and "final_answer" in str(name):
                            self._in_answer = True
                        if self._in_answer and args:
                            self._ans_raw += args if isinstance(args, str) else str(args)
                            self._drain_answer()
                            streamed = self._ans_emitted
                elif isinstance(item, ActionStep):
                    if getattr(item, "error", None):
                        self.emit("info", f"（第 {item.step_number} 步出错：{item.error}）", {})
                    out = getattr(item, "model_output", None)
                    if out:
                        self.emit("reasoning", str(out)[:3000], {})
                    obs = getattr(item, "observations", None)
                    if obs:
                        self._obs.append(str(obs))
                elif isinstance(item, PlanningStep):
                    plan = getattr(item, "plan", "") or ""
                    if plan:
                        self.emit("reasoning", plan + "\n", {})
                elif isinstance(item, FinalAnswerStep):
                    final = str(getattr(item, "output", "") or "")
        except Exception as e:
            msg = str(e)
            if any(k in msg.lower() for k in ("timeout", "timed out", "idle", "connection")):
                self.emit("error",
                          f"模型 {90} 秒内没有返回（可能是免费池限流、网络抖动，或本地模型太慢）。\n"
                          f"处理办法：点「中断」后重发；或换一个模型/切到云端。\n\n原始信息：{type(e).__name__}: {msg[:300]}", {})
            else:
                self.emit("error", f"smolagents 出错：{type(e).__name__}: {e}", {})
            return

        answer = final or streamed
        # 模型有时会输出 "Calling tools: [...]" 这种半成品，换成最近一次工具结果
        if answer.startswith("Calling tools") or "Reached max steps" in answer or not answer:
            answer = (self._obs[-1] if self._obs else "任务已执行完，但没有拿到可用的最终答复。")
        self.history.append({"role": "user", "content": task})
        if answer:
            self.history.append({"role": "assistant", "content": answer[:2000]})

        # 可选：最终答复再用真流式接口重写一遍（更顺滑，但多一次 API 往返 → 默认关闭）
        real = ""
        if (not streamed
                and (self.cfg.get("ui") or {}).get("extra_stream", False)
                and not str(backend.get("base_url", "")).startswith("http://127.0.0.1")):
            real = self._stream_final(task, backend, answer, self._obs)
        if real:
            streamed = real

        self.emit("final", "" if streamed else answer, {"streamed": bool(streamed)})

    def _stream_final(self, task: str, backend: Dict[str, str], draft: str, obs: List[str]) -> str:
        """把已有结果交给模型，用真流式接口生成最终答复；失败就返回空串走打字机兜底。"""
        try:
            from .llm import stream_chat_completion

            out: List[str] = []

            def on_delta(kind: str, text: str) -> None:
                if not text:
                    return
                if kind == "reasoning":
                    self.emit("reasoning", text, {})
                else:
                    out.append(text)
                    self.emit("token", text, {})

            trace = "\n".join(f"- {x[:500]}" for x in obs[-4:]) or "（无工具记录）"
            messages = [
                {"role": "system", "content": "你是桌面 AI 助手。根据任务和执行记录，用中文简洁回答用户；只陈述已发生的事实，不要调用工具，不要编造。"},
                {"role": "user", "content": f"任务：{task}\n\n工具执行记录：\n{trace}\n\n当前结果草稿：\n{draft[:1500]}\n\n请直接给出最终答复。"},
            ]
            stream_chat_completion(
                backend["base_url"],
                backend.get("api_key", ""),
                backend["model"],
                messages,
                max_tokens=min(1024, int(self.cfg.get("max_tokens", 2048))),
                on_delta=on_delta,
                timeout=120,
            )
            return "".join(out).strip()
        except Exception:
            return ""


