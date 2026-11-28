# -*- coding: utf-8 -*-
"""
Agent 循环（改造自 llama-cpp-agent 的 FunctionCallingAgent.generate_response）。

原项目的循环骨架是：
    user -> 模型 -> 若返回函数调用，就执行并把「Function Calling Results」塞回对话 -> 再问模型
           -> 直到模型直接给出文本（或调用 send_message 结束）
这里保留这个骨架，只把「函数调用」的载体从 GBNF 语法约束换成 OpenAI 的 tools 协议，
并改成流式输出：思考过程与正文 token 实时抛给界面，工具结果再回填给模型继续。
"""
from __future__ import annotations

import json
import re
import time
from typing import Any, Callable, Dict, List, Optional, Tuple

from .llm import BackendError, stream_chat_completion
from .persona import build_system_prompt
from .tools import ToolRegistry


class Agent:
    """一次会话一个实例，history 常驻内存，实现跨轮上下文记忆。"""

    def __init__(self, cfg: Dict[str, Any], emit: Callable[[str, str, dict], None]):
        self.cfg = cfg
        self.emit = emit                 # 回调：emit(kind, text, meta)
        self.history: List[Dict[str, str]] = []
        self._stop = False

    # ------------------------------------------------------------ 控制
    def stop(self) -> None:
        """UI 点「中断」时置位，循环在每步开头检查（正在生成的那一句会先跑完）。"""
        self._stop = True

    def reset(self) -> None:
        self.history.clear()

    # ------------------------------------------------------------ 历史裁剪
    def _trim_history(self) -> None:
        """
        按上下文字符预算裁剪历史：1 token 粗算 2 个字符。
        系统提示词本身不小，所以只给历史留 55% 的预算。
        """
        budget = max(1500, int(self.cfg.get("context_size", 4096)) * 2 * 0.55)
        kept: List[Dict[str, str]] = []
        total = 0
        for m in reversed(self.history):
            size = len(m.get("content") or "")
            if kept and total + size > budget:
                break
            kept.append(m)
            total += size
        kept.reverse()
        self.history = kept

    # ------------------------------------------------------------ 主循环
    def run(self, user_text: str, backend: Dict[str, str], images: Optional[List[str]] = None) -> None:
        self._stop = False
        self._trim_history()

        registry = ToolRegistry(self.cfg.get("workspace", ""), self.cfg.get("cloud", {}))
        system_prompt = build_system_prompt(
            str(registry.workspace), use_persona=bool(self.cfg.get("use_persona", False))
        )

        messages: List[Dict[str, Any]] = [{"role": "system", "content": system_prompt}]
        messages.extend(self.history)
        # 有图就走多模态 content 数组；历史里只留文字，避免 base64 把上下文撑爆
        if images:
            parts: List[Dict[str, Any]] = [{"type": "text", "text": user_text}]
            for url in images:
                parts.append({"type": "image_url", "image_url": {"url": url}})
            messages.append({"role": "user", "content": parts})
            self.history.append({"role": "user", "content": user_text + f"（附 {len(images)} 张图）"})
        else:
            messages.append({"role": "user", "content": user_text})
            self.history.append({"role": "user", "content": user_text})

        max_steps = max(1, int(self.cfg.get("max_steps", 8)))
        tools = registry.schemas()

        for step in range(1, max_steps + 1):
            if self._stop:
                self.emit("info", "已被中断。", {})
                break

            self.emit("step", f"第 {step} 步", {"step": step})
            # 每问一次模型，界面上就新开一个「深寻」气泡，token 往里灌
            self.emit("turn_start", "", {"step": step})

            seen = {"any": False}

            def on_delta(kind: str, text: str) -> None:
                seen["any"] = True
                self.emit("reasoning" if kind == "reasoning" else "token", text, {})

            try:
                message, usage = stream_chat_completion(
                    base_url=backend["base_url"],
                    api_key=backend.get("api_key", ""),
                    model=backend["model"],
                    messages=messages,
                    tools=tools,
                    temperature=float(self.cfg.get("temperature", 0.7)),
                    max_tokens=int(self.cfg.get("max_tokens", 2048)),
                    on_delta=on_delta,
                    thinking=bool((self.cfg.get("features") or {}).get("thinking", True)),
                    effort=str((self.cfg.get("features") or {}).get("thinking_effort", "medium")),
                )
            except BackendError as e:
                # 已经吐了一半的正文要留在界面上，不能因为报错就把它抹掉
                self.emit("turn_end", "", {"empty": not seen["any"]})
                self.emit("error", str(e), {})
                return

            content = (message.get("content") or "").strip()
            raw_calls = message.get("tool_calls") or []

            # 有些本地模型不支持 tools 字段，会把调用写成 JSON 文本，这里做一次兜底解析
            if not raw_calls and content:
                parsed, cleaned = self._parse_text_tool_calls(content)
                if parsed:
                    raw_calls = [
                        {
                            "id": f"call_{int(time.time() * 1000)}_{i}",
                            "type": "function",
                            "function": {"name": name, "arguments": json.dumps(args, ensure_ascii=False)},
                        }
                        for i, (name, args) in enumerate(parsed)
                    ]
                    if cleaned != content:
                        # 界面已经流式打印过带 JSON 的原文，这里提示一句，避免它当成正式答复
                        self.emit("info", "检测到文本形式的工具调用，已转成真正的工具执行。", {})
                        content = cleaned

            # ---- 没有工具调用：模型给出最终答复，循环结束 ----
            if not raw_calls:
                final_text = content or "（模型没有返回内容。可能是上下文太短或模型太小，试试调大上下文。）"
                self.emit("final", final_text, {"usage": usage, "streamed": bool(content)})
                self.history.append({"role": "assistant", "content": final_text})
                break

            # ---- 有工具调用：先结束这个气泡，再逐个执行 ----
            self.emit("turn_end", "", {"empty": not content})
            if content:
                self.history.append({"role": "assistant", "content": content})

            assistant_msg: Dict[str, Any] = {"role": "assistant", "content": content}
            assistant_msg["tool_calls"] = raw_calls
            messages.append(assistant_msg)

            for tc in raw_calls:
                call_id = tc.get("id") or f"call_{int(time.time() * 1000)}"
                fn = tc.get("function") or {}
                name = fn.get("name") or ""
                args, arg_error = self._load_args(fn.get("arguments"))

                self.emit(
                    "tool_call", self._preview_call(name, args, arg_error),
                    {"id": call_id, "name": name},
                )

                if arg_error:
                    result = f"工具参数不是合法 JSON：{arg_error}。请重新发起调用，arguments 必须是 JSON 对象。"
                else:
                    result = registry.execute(name, args)

                self.emit("tool_result", result, {"id": call_id, "name": name})
                messages.append({
                    "role": "tool",
                    "tool_call_id": call_id,
                    "name": name,
                    "content": result[:8000],   # 防止一次工具输出把上下文撑爆
                })

            if self._stop:
                self.emit("info", "已被中断。", {})
                break
        else:
            # for 正常跑完都没 break = 步数用尽
            self.emit("turn_end", "", {"empty": True})
            self.emit(
                "error",
                f"已经用满 {max_steps} 步还没收工，我先停手。把任务拆小一点，或者明确告诉我这一步只做什么。",
                {},
            )
            return

        self._trim_history()

    # ------------------------------------------------------------ 辅助
    @staticmethod
    def _load_args(raw: Any) -> Tuple[Dict[str, Any], Optional[str]]:
        """工具参数可能是 JSON 字符串，也可能是已经解析好的 dict。"""
        if isinstance(raw, dict):
            return raw, None
        if not raw:
            return {}, None
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, dict):
                return parsed, None
            return {}, "arguments 不是 JSON 对象"
        except Exception as e:
            return {}, f"{e}"

    @staticmethod
    def _preview_call(name: str, args: Dict[str, Any], arg_error: Optional[str]) -> str:
        """给界面看的简短调用描述。"""
        if arg_error:
            return f"{name}（参数解析失败）"
        text = json.dumps(args, ensure_ascii=False)
        if len(text) > 180:
            text = text[:180] + "…"
        return f"{name} {text}"

    @staticmethod
    def _parse_text_tool_calls(content: str) -> Tuple[List[Tuple[str, Dict[str, Any]]], str]:
        """
        兜底解析：从小模型的纯文本输出里捞工具调用。
        支持 <tool_call>{...}</tool_call>、```json {...}```、以及整段就是 JSON 的情况。
        """
        candidates: List[str] = []
        candidates += re.findall(r"<tool_call>(.*?)</tool_call>", content, re.S)
        candidates += re.findall(r"```(?:json)?\s*(.*?)```", content, re.S)
        stripped = content.strip()
        if stripped.startswith("{"):
            candidates.append(stripped)

        calls: List[Tuple[str, Dict[str, Any]]] = []
        for raw in candidates:
            try:
                obj = json.loads(raw.strip())
            except Exception:
                continue
            name = obj.get("name") or obj.get("tool") or obj.get("function")
            args = obj.get("arguments") or obj.get("args") or obj.get("parameters") or {}
            if isinstance(args, str):
                try:
                    args = json.loads(args)
                except Exception:
                    args = {}
            if isinstance(name, str) and isinstance(args, dict):
                calls.append((name, args))

        if not calls:
            return [], content

        cleaned = content
        for raw in candidates:
            if raw.strip():
                cleaned = cleaned.replace(raw, "").strip()
        cleaned = re.sub(r"<tool_call>.*?</tool_call>", "", cleaned, flags=re.S).strip()
        return calls, cleaned
