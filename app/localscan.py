# -*- coding: utf-8 -*-
"""
扫本机正在跑的 OpenAI 兼容模型服务（LM Studio / Ollama / llama.cpp / vLLM …）。

用途：用户已经有本地模型在跑，只是想让「深寻」或别的客户端（DeepSeek Harness 之类）
连上去，但不知道 URL 和 Key 该填什么。这里把端口扫一遍，拿到 base_url、模型 id
和“该填什么 Key”的建议，并把格式直接摆出来给人抄。

只用标准库 + requests，不发任何请求到外网。
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

import requests

# (端口, 服务名, 建议 Key, 备注)
CANDIDATES: List[tuple] = [
    (11434, "Ollama", "ollama", "Ollama 的 OpenAI 兼容层，必须带 /v1"),
    (1234, "LM Studio", "lm-studio", "LM Studio 默认端口 1234"),
    (8080, "llama.cpp llama-server", "sk-no-key", "llama-server 默认 8080，深寻自己起的在 18080"),
    (18080, "深寻 · 本地 llama-server", "sk-no-key", "深寻「本地 GGUF」模式自己拉起的服务"),
    (8000, "vLLM / SGLang", "EMPTY", "vLLM 默认 8000，Key 填 EMPTY 或留空"),
    (8001, "LocalAI", "sk-no-key", "LocalAI 默认 8080/8001"),
    (5001, "KoboldCpp", "sk-no-key", "KoboldCpp 默认 5001"),
    (7860, "text-generation-webui", "sk-no-key", "oobabooga 默认 7860"),
    (9997, "Xinference", "sk-no-key", "Xinference 默认 9997"),
    (3000, "其它 OpenAI 兼容服务", "sk-no-key", "自定义端口，可手动改 URL"),
]


def _get(url: str, key: str = "", timeout: float = 2.0) -> Optional[requests.Response]:
    headers = {"Authorization": f"Bearer {key}"} if key else {}
    try:
        return requests.get(url, headers=headers, timeout=timeout)
    except Exception:
        return None


def probe(port: int, host: str = "127.0.0.1", timeout: float = 2.0) -> Optional[Dict[str, Any]]:
    """探一个端口：先打 /v1/models（OpenAI 兼容），不行再打 Ollama 的 /api/tags。"""
    base_v1 = f"http://{host}:{port}/v1"

    r = _get(f"{base_v1}/models", timeout=timeout)
    models: List[str] = []
    needs_key = False
    if r is not None and r.status_code == 200:
        try:
            for m in (r.json().get("data") or []):
                mid = m.get("id")
                if mid:
                    models.append(str(mid))
        except Exception:
            pass
    elif r is not None and r.status_code in (401, 403):
        needs_key = True

    if not models:  # 试 Ollama 原生命令
        rr = _get(f"http://{host}:{port}/api/tags", timeout=timeout)
        if rr is not None and rr.status_code == 200:
            try:
                for m in (rr.json().get("models") or []):
                    name = m.get("name") or m.get("model")
                    if name:
                        models.append(str(name))
            except Exception:
                pass

    if r is None and not models:
        return None

    return {
        "port": port,
        "host": host,
        "base_url": base_v1,
        "models": sorted(models),
        "needs_key": needs_key,
        "reachable": True,
    }


def scan(host: str = "127.0.0.1", timeout: float = 2.0) -> List[Dict[str, Any]]:
    """按候选端口逐个探，返回所有活着的服务。"""
    out: List[Dict[str, Any]] = []
    for port, name, key, note in CANDIDATES:
        info = probe(port, host=host, timeout=timeout)
        if not info:
            continue
        # 用服务名覆盖一下（同一端口可能是别的东西）
        info["name"] = name
        info["suggest_key"] = key
        info["note"] = note
        out.append(info)
    return out


def format_card(host: str = "127.0.0.1") -> str:
    """给用户抄的格式说明（纯文本，直接复制走）。"""
    return (
        "OpenAI 兼容服务的填写格式（给 深寻 / DeepSeek Harness / Cherry Studio 等任何客户端都通用）\n"
        "────────────────────────────────────────\n"
        "Base URL : http://127.0.0.1:端口/v1        ← 必须以 /v1 结尾\n"
        "API Key  : 多数本地服务不校验，随便填非空即可（Ollama 填 ollama、LM Studio 填 lm-studio）\n"
        "模型 ID  : 用扫描结果里的那个名字，原样填（如 llama3.2:3b、qwen2.5-7b-instruct）\n"
        "\n"
        "常见服务的默认地址：\n"
        f"  Ollama            http://{host}:11434/v1      （不能填 /api，要 /v1；Ollama 默认端口 11434）\n"
        f"  LM Studio         http://{host}:1234/v1       （Load 模型后开 Developer → Start Server）\n"
        f"  llama.cpp         http://{host}:8080/v1       （llama-server --port 8080）\n"
        f"  深寻本地 GGUF     http://{host}:18080/v1      （设置里「本地 GGUF」自己起的）\n"
        f"  vLLM / SGLang     http://{host}:8000/v1\n"
        "\n"
        "注意：\n"
        "  · 别把 /chat/completions 填进 Base URL，客户端会自己补\n"
        "  · 末尾多一个 / 也能用，程序会自动规整\n"
        "  · 服务端要求 Key 的话（llama-server --api-key xxx 起的），就把那个 xxx 原样填进 API Key\n"
        "  · 只想让本机用，别开 0.0.0.0 监听，避免局域网被别人连\n"
    )


def copy_block(info: Dict[str, Any]) -> str:
    """把一条扫描结果整理成可直接粘贴的一段文本。"""
    model = (info.get("models") or [""])[0]
    return (
        f"# {info.get('name', '')}\n"
        f"Base URL: {info.get('base_url', '')}\n"
        f"API Key : {info.get('suggest_key', '')}\n"
        f"模型    : {model}\n"
    )
