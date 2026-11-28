# -*- coding: utf-8 -*-
"""
模型接入层：统一走 OpenAI 兼容的 /v1/chat/completions 协议（流式）。

本地 llama-server 和云端 API 都是同一个协议，所以 Agent 循环里不用区分后端。
流式的好处不只是好看：思考过程、正文 token 都能一段段喂给界面，
用户能看见“它在想什么、写到哪了”，而不是干等一坨结果。
"""
from __future__ import annotations

import json
import time
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import urlparse

import requests


class BackendError(RuntimeError):
    """模型调用失败时抛出，UI 会把它显示成一条红色消息。"""


def normalize_base_url(base_url: str) -> str:
    """把 base_url 规整成以 /v1 结尾的形式，用户填不填 /v1 都能用。"""
    url = (base_url or "").strip().rstrip("/")
    if not url:
        return url
    if not url.endswith("/v1"):
        url += "/v1"
    return url


def list_remote_models(base_url: str, api_key: str) -> List[Dict[str, Any]]:
    """
    向云端 /v1/models 拉模型列表。

    返回 [{"id": ..., "free": True/False/None, "context": ...}, ...]
    free 的判断依据是 OpenRouter 那套 pricing 字段（prompt / completion 都为 0 就是免费）；
    普通 OpenAI 兼容服务不返回 pricing，free=None，表示“判断不了，别乱过滤”。
    """
    url = f"{normalize_base_url(base_url)}/models"
    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    r = requests.get(url, headers=headers, timeout=20)
    if r.status_code != 200:
        raise BackendError(f"拉取模型失败：HTTP {r.status_code}，{r.text[:200]}")
    data = r.json().get("data") or []

    out: List[Dict[str, Any]] = []
    for m in data:
        mid = m.get("id")
        if not mid:
            continue
        pricing = m.get("pricing") or {}
        is_free: Optional[bool] = None
        if isinstance(pricing, dict) and ("prompt" in pricing or "completion" in pricing):
            try:
                is_free = float(pricing.get("prompt") or 0) == 0 and float(pricing.get("completion") or 0) == 0
            except Exception:
                is_free = None
        out.append({
            "id": mid,
            "free": is_free,
            "context": m.get("context_length") or m.get("context_window") or 0,
        })
    out.sort(key=lambda x: (x["free"] is not True, x["id"]))
    return out


_IMAGE_HINTS = (
    "dall-e", "dalle", "image", "imagen", "flux", "seedream", "sdxl",
    "stable-diffusion", "qwen-image", "midjourney", "kolors", "gpt-image",
)
_AUDIO_HINTS = ("whisper", "transcribe", "asr", "speech", "audio", "paraformer",
                "sensevoice", "tts", "realtime", "voice")


def classify_model(model_id: str) -> str:
    """把模型 id 粗分三类：image / audio / text（拉列表时按类别过滤用）。"""
    m = (model_id or "").lower()
    if any(h in m for h in _IMAGE_HINTS):
        return "image"
    if any(h in m for h in _AUDIO_HINTS):
        return "audio"
    return "text"


def filter_models(models: List[Dict[str, Any]], kind: str, free_only: bool = True) -> List[Dict[str, Any]]:
    """按类别 + 免费与否筛一遍；服务端不返回价格（free=None）时不硬过滤。"""
    out = [m for m in models if classify_model(m["id"]) == kind]
    has_price = any(m.get("free") is not None for m in models)
    if free_only and has_price:
        out_free = [m for m in out if m.get("free") is True]
        if out_free:
            out = out_free
    return out


def transcribe_audio(base_url: str, api_key: str, model: str, wav: bytes,
                     filename: str = "audio.wav") -> str:
    """OpenAI 兼容的语音转写：POST /v1/audio/transcriptions，返回文本。"""
    if not (model or "").strip():
        raise BackendError("还没填语音（转写）模型，先点「云端设置」拉一个 whisper 类的。")
    url = f"{normalize_base_url(base_url)}/audio/transcriptions"
    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    files = {"file": (filename, wav, "audio/wav")}
    data = {"model": model, "response_format": "json"}
    r = requests.post(url, headers=headers, files=files, data=data, timeout=180)
    if r.status_code != 200:
        raise BackendError(f"语音转写失败：HTTP {r.status_code}，{r.text[:300]}")
    try:
        j = r.json()
    except Exception:
        return (r.text or "").strip()
    return (j.get("text") or j.get("transcript") or "").strip()


def detect_model_id(base_url: str, api_key: str, fallback: str) -> str:
    """
    本地 llama-server 要求 model 字段和加载的模型对得上，
    这里直接向 /v1/models 问一次；问不到就用兜底名字。
    """
    try:
        r = requests.get(
            f"{normalize_base_url(base_url)}/models",
            headers={"Authorization": f"Bearer {api_key}"} if api_key else {},
            timeout=10,
        )
        if r.status_code == 200:
            data = r.json().get("data") or []
            if data and data[0].get("id"):
                return data[0]["id"]
    except Exception:
        pass
    return fallback


class _ThinkSplitter:
    """
    有些模型的思考是写在正文里的：DeepSeek-R1-Distill、Qwen3 都会用
    然后把内容包起来。服务端不一定帮忙拆成 reasoning_content，
    所以这里在流上做一个状态机：open 之前算正文，open 之后算思考，
    close 之后又回到正文。标签可能被切在两个 chunk 里，尾巴先扣住不发。
    """

    OPEN = "<" + "think" + ">"
    CLOSE = "<" + "/" + "think" + ">"

    def __init__(self) -> None:
        self.inside = False
        self.pending = ""

    def feed(self, text: str) -> List[Tuple[str, str]]:
        self.pending += text
        return self._drain(final=False)

    def flush(self) -> List[Tuple[str, str]]:
        return self._drain(final=True)

    def _drain(self, final: bool) -> List[Tuple[str, str]]:
        out: List[Tuple[str, str]] = []
        while self.pending:
            tag = self.CLOSE if self.inside else self.OPEN
            idx = self.pending.find(tag)
            if idx >= 0:
                if idx > 0:
                    out.append(("reasoning" if self.inside else "content", self.pending[:idx]))
                self.pending = self.pending[idx + len(tag):]
                self.inside = not self.inside
                continue

            if final:
                out.append(("reasoning" if self.inside else "content", self.pending))
                self.pending = ""
                break

            # 末尾可能是半个标签，先留着等下一个 chunk
            keep = 0
            for k in range(min(len(tag) - 1, len(self.pending)), 0, -1):
                if tag.startswith(self.pending[-k:]):
                    keep = k
                    break
            emit_len = len(self.pending) - keep
            if emit_len > 0:
                out.append(("reasoning" if self.inside else "content", self.pending[:emit_len]))
                self.pending = self.pending[emit_len:]
            break
        return out


def stream_chat_completion(
    base_url: str,
    api_key: str,
    model: str,
    messages: List[Dict[str, Any]],
    tools: Optional[List[Dict[str, Any]]] = None,
    temperature: float = 0.7,
    max_tokens: int = 2048,
    on_delta: Optional[Callable[[str, str], None]] = None,
    timeout: int = 300,
    thinking: bool = False,
    effort: str = "medium",
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """
    流式发一次对话请求，返回 (assistant message, usage)。

    on_delta(kind, text)：
      kind = "reasoning"  思考过程（DeepSeek 的 reasoning_content 等）
      kind = "content"    正文 token
    即使拿不到 reasoning 字段，正文也会正常流式输出。

    thinking=True 时按各家接口的写法要“深度思考”：
      OpenRouter  → reasoning: {enabled, effort}
      DashScope / 硅基流动 / vLLM → enable_thinking: true
      DeepSeek-R1 类模型本身就在思考，不需要额外参数
    thinking=False 时顺手把 reasoning 增量丢掉，前端不会冒出思考区。

    工具调用是增量的：每个 delta 只带一小段 arguments，这里按 index 累积，
    流结束后再拼成完整的 tool_calls 交给 Agent 循环。
    """
    url = f"{normalize_base_url(base_url)}/chat/completions"
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    payload: Dict[str, Any] = {
        "model": model,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
        "stream": True,
    }
    if tools:
        payload["tools"] = tools

    host = (urlparse(normalize_base_url(base_url)).netloc or "").lower()
    model_l = (model or "").lower()
    is_reasoner = any(x in model_l for x in ("reasoner", "r1", "thinking", "o1", "o3", "o4"))
    want_reasoning = bool(thinking) and not is_reasoner
    try:
        if "openrouter" in host:
            payload["reasoning"] = {"enabled": bool(thinking), "effort": effort}
        elif want_reasoning and any(k in host for k in ("dashscope", "aliyuncs", "siliconflow", "localhost", "127.0.0.1", "vllm")):
            payload["enable_thinking"] = True
        elif want_reasoning and is_reasoner:
            payload["reasoning_effort"] = effort
    except Exception:
        pass
    show_reasoning = bool(thinking) or is_reasoner

    last_err: Optional[Exception] = None
    for attempt in range(3):
        try:
            with requests.post(
                url, headers=headers, json=payload, stream=True, timeout=(10, timeout)
            ) as resp:
                if resp.status_code != 200:
                    # 错误响应一般不是 SSE，直接读文本
                    raise BackendError(f"模型返回 HTTP {resp.status_code}：{resp.text[:400]}")

                content_parts: List[str] = []
                reasoning_parts: List[str] = []
                tool_acc: Dict[int, Dict[str, str]] = {}
                usage: Dict[str, Any] = {}
                splitter = _ThinkSplitter()

                def dispatch(parts: List[Tuple[str, str]]) -> None:
                    for kind, piece in parts:
                        (reasoning_parts if kind == "reasoning" else content_parts).append(piece)
                        if on_delta and (kind == "content" or show_reasoning):
                            on_delta(kind, piece)

                for raw in resp.iter_lines(decode_unicode=False):
                    if not raw:
                        continue
                    # 自己按 UTF-8 解码：SSE 的 Content-Type 常常不带 charset，
                    # 交给 requests 自动解码会按 ISO-8859-1 处理，中文直接变乱码
                    line = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else raw
                    line = line.strip()
                    if not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if data == "[DONE]":
                        break
                    try:
                        obj = json.loads(data)
                    except Exception:
                        continue

                    if obj.get("usage"):
                        usage = obj["usage"]

                    choices = obj.get("choices") or []
                    if not choices:
                        continue
                    delta = choices[0].get("delta") or {}

                    reasoning = (
                        delta.get("reasoning_content")
                        or delta.get("reasoning")
                        or delta.get("thinking_content")
                    )
                    if reasoning:
                        reasoning_parts.append(reasoning)
                        if on_delta and show_reasoning:
                            on_delta("reasoning", reasoning)

                    chunk = delta.get("content")
                    if chunk:
                        dispatch(splitter.feed(chunk))

                    for i, tc in enumerate(delta.get("tool_calls") or []):
                        idx = tc.get("index", i)
                        slot = tool_acc.setdefault(idx, {"id": "", "name": "", "arguments": ""})
                        if tc.get("id"):
                            slot["id"] = tc["id"]
                        fn = tc.get("function") or {}
                        if fn.get("name"):
                            slot["name"] += fn["name"]
                        if fn.get("arguments"):
                            slot["arguments"] += fn["arguments"]

                # 流结束时把状态机里扣住的尾巴放出来
                dispatch(splitter.flush())

                content = "".join(content_parts)
                tool_calls = [
                    {
                        "id": slot["id"] or f"call_{idx}",
                        "type": "function",
                        "function": {
                            "name": slot["name"],
                            "arguments": slot["arguments"] or "{}",
                        },
                    }
                    for idx, slot in sorted(tool_acc.items())
                    if slot["name"]
                ]
                return {"content": content, "tool_calls": tool_calls}, usage

        except requests.exceptions.ConnectionError as e:
            last_err = e
            if attempt < 2:
                time.sleep(2)
                continue
            raise BackendError(
                "连不上模型服务。本地模式请先点「启动本地推理」，确认 llama-server 已在运行。"
            ) from e
        except requests.exceptions.ReadTimeout as e:
            raise BackendError(
                "模型响应超时（长时间没有新 token）。可能是上下文太长或模型太大，试试调小上下文。"
            ) from e
        except requests.exceptions.Timeout as e:
            raise BackendError("连接模型服务超时。") from e
        except requests.exceptions.RequestException as e:
            # 流被中途掐断（比如服务端崩了、代理断了）
            raise BackendError(f"模型连接中断：{e}") from e
        except ValueError as e:
            raise BackendError(f"模型返回的数据解析失败：{e}") from e

    raise BackendError(str(last_err))
