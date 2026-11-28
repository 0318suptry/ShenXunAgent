# -*- coding: utf-8 -*-
"""
工具层：Agent 能真正动的那几只手。

内置 5 个工具（不多做，够用就行）：
  web_search  联网搜索
  list_files  列目录
  read_file   读文本文件
  write_file  写文本文件
  run_python  运行 Python 脚本

所有文件工具都被限制在「工作目录」内，越界直接报错，
避免模型一高兴就跑去改系统文件。
"""
from __future__ import annotations

import base64
import html
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, List
from urllib.parse import parse_qs, unquote, urlparse

import requests

from .llm import normalize_base_url

CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0
UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"
)


class ToolError(RuntimeError):
    """工具执行失败，错误文本会原样回传给模型，让它自己纠正。"""


# ---------------------------------------------------------------- 工具声明
TOOL_SPECS: List[Dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "web_search",
            "description": "联网搜索网页信息，返回标题、链接和摘要。需要最新资料、外部事实、或核对不确定的信息时使用。",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "搜索关键词，越具体越好"},
                    "max_results": {"type": "integer", "description": "返回条数，默认 5，最多 10"},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_files",
            "description": "列出工作目录内某个文件夹下的文件和子文件夹，含大小。动手读写前先看清楚目录里有什么。",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "相对工作目录的路径，默认 . 表示工作目录本身"},
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": "读取工作目录内的文本文件内容，自动截断过长内容，可用 offset 分段续读。",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "相对工作目录的文件路径"},
                    "offset": {"type": "integer", "description": "从第几个字符开始读，默认 0"},
                    "max_chars": {"type": "integer", "description": "本次最多读多少字符，默认 6000"},
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "write_file",
            "description": "把文本内容写入工作目录内的文件（UTF-8，自动创建父目录，已存在则覆盖）。",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "相对工作目录的文件路径"},
                    "content": {"type": "string", "description": "要写入的完整文本内容"},
                },
                "required": ["path", "content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_python",
            "description": "在本机运行一段 Python 脚本并返回输出，用于计算、验证代码、处理数据。超时会自动结束。",
            "parameters": {
                "type": "object",
                "properties": {
                    "code": {"type": "string", "description": "完整可运行的 Python 代码"},
                    "timeout": {"type": "integer", "description": "超时秒数，默认 30，最多 120"},
                },
                "required": ["code"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "generate_image",
            "description": "用云端的图像模型画一张图，保存到工作目录的 images/ 里并返回文件路径。只有配置了云端图像模型时才能用。",
            "parameters": {
                "type": "object",
                "properties": {
                    "prompt": {"type": "string", "description": "画面描述，越具体越好"},
                    "size": {"type": "string", "description": "图片尺寸，默认 1024x1024"},
                },
                "required": ["prompt"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "save_memory",
            "description": "把值得长期记住的信息写进 memory 文件夹（用户身份、偏好、长期项目、明确要求记住的事、重要结论）。一次性闲聊不要记。",
            "parameters": {
                "type": "object",
                "properties": {
                    "title": {"type": "string", "description": "一句话标题，例如「用户偏好：产物放 D 盘」"},
                    "content": {"type": "string", "description": "记忆正文，写清楚事实和背景"},
                    "tags": {"type": "string", "description": "可选标签，用逗号分隔"},
                },
                "required": ["title", "content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_memory",
            "description": "在长期记忆里按关键词搜索，回答前先查一查用户以前说过什么。",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "关键词，多个词用空格分隔"},
                    "limit": {"type": "integer", "description": "返回条数，默认 5"},
                },
                "required": ["query"],
            },
        },
    },
]


# ---------------------------------------------------------------- 搜索实现
def _strip_tags(s: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", s or "")).strip()


def _ddg_real_url(href: str) -> str:
    """DuckDuckGo 的跳转链接还原成真实地址。"""
    if href.startswith("//"):
        href = "https:" + href
    if "duckduckgo.com/l/" in href:
        qs = parse_qs(urlparse(href).query)
        if qs.get("uddg"):
            return unquote(qs["uddg"][0])
    return href


def _search_bing(query: str, limit: int) -> List[Dict[str, str]]:
    r = requests.get(
        "https://cn.bing.com/search",
        params={"q": query, "setlang": "zh-hans"},
        headers={"User-Agent": UA, "Accept-Language": "zh-CN,zh;q=0.9"},
        timeout=15,
    )
    r.raise_for_status()
    results: List[Dict[str, str]] = []
    for block in re.findall(r'<li class="b_algo".*?</li>', r.text, re.S):
        m_url = re.search(r'<h2[^>]*>\s*<a[^>]*href="([^"]+)"', block)
        m_title = re.search(r"<h2[^>]*>(.*?)</h2>", block, re.S)
        m_snip = re.search(r"<p[^>]*>(.*?)</p>", block, re.S)
        if not m_url or not m_title:
            continue
        results.append({
            "title": _strip_tags(m_title.group(1))[:120],
            "url": html.unescape(m_url.group(1)),
            "snippet": _strip_tags(m_snip.group(1))[:240] if m_snip else "",
        })
        if len(results) >= limit:
            break
    return results


def _search_ddg(query: str, limit: int) -> List[Dict[str, str]]:
    r = requests.post(
        "https://html.duckduckgo.com/html/",
        data={"q": query},
        headers={"User-Agent": UA},
        timeout=15,
    )
    r.raise_for_status()
    results: List[Dict[str, str]] = []
    blocks = re.findall(r'<div class="result results_links.*?</div>\s*</div>', r.text, re.S)
    if not blocks:
        blocks = re.findall(r'<a rel="nofollow" class="result__a".*?</div>', r.text, re.S)
    for block in blocks:
        m_url = re.search(r'class="result__a"[^>]*href="([^"]+)"', block)
        m_title = re.search(r'class="result__a"[^>]*>(.*?)</a>', block, re.S)
        m_snip = re.search(r'class="result__snippet"[^>]*>(.*?)</a>', block, re.S)
        if not m_url or not m_title:
            continue
        results.append({
            "title": _strip_tags(m_title.group(1))[:120],
            "url": _ddg_real_url(html.unescape(m_url.group(1))),
            "snippet": _strip_tags(m_snip.group(1))[:240] if m_snip else "",
        })
        if len(results) >= limit:
            break
    return results


def do_web_search(query: str, max_results: int = 5) -> str:
    limit = max(1, min(int(max_results or 5), 10))
    errors = []
    for name, fn in (("Bing", _search_bing), ("DuckDuckGo", _search_ddg)):
        try:
            items = fn(query, limit)
            if items:
                lines = [f"搜索「{query}」的结果："]
                for i, it in enumerate(items, 1):
                    lines.append(f"{i}. {it['title']}\n   {it['url']}\n   {it['snippet']}")
                return "\n".join(lines)
        except Exception as e:
            errors.append(f"{name}: {e}")
    if errors:
        return "搜索失败（网络可能受限）：" + "；".join(errors) + "\n可以换个关键词，或者直接告诉我你手头的资料。"
    return f"搜索「{query}」没有返回结果，换个更具体的词再试。"


# ---------------------------------------------------------------- 文件工具
class ToolRegistry:
    """持有工作目录，并把工具名映射到真实实现。"""

    def __init__(self, workspace: str, cloud: Dict[str, Any] | None = None):
        self.workspace = Path(os.path.expanduser(workspace or "~")).resolve()
        self.workspace.mkdir(parents=True, exist_ok=True)
        self.cloud = cloud or {}

    # ---- 路径安全 ----
    def _resolve(self, raw: str) -> Path:
        p = Path(os.path.expandvars(os.path.expanduser(raw or ".")))
        target = p if p.is_absolute() else self.workspace / p
        target = target.resolve()
        if target != self.workspace and self.workspace not in target.parents:
            raise ToolError(
                f"路径越界：{target}\n只允许操作工作目录 {self.workspace} 内的文件。"
            )
        return target

    # ---- 对外接口 ----
    def set_workspace(self, workspace: str) -> None:
        self.workspace = Path(os.path.expanduser(workspace)).resolve()
        self.workspace.mkdir(parents=True, exist_ok=True)

    def schemas(self) -> List[Dict[str, Any]]:
        return TOOL_SPECS

    def execute(self, name: str, args: Dict[str, Any]) -> str:
        """执行一个工具调用，任何异常都转成文本回传给模型。"""
        handler = {
            "web_search": self._web_search,
            "list_files": self._list_files,
            "read_file": self._read_file,
            "write_file": self._write_file,
            "run_python": self._run_python,
            "generate_image": self._generate_image,
            "save_memory": self._save_memory,
            "search_memory": self._search_memory,
        }.get(name)
        if handler is None:
            return f"错误：没有名为 {name} 的工具。可用工具：web_search / list_files / read_file / write_file / run_python。"
        try:
            return handler(**(args or {}))
        except ToolError as e:
            return f"工具出错：{e}"
        except TypeError as e:
            return f"工具参数不对：{e}"
        except Exception as e:
            return f"工具异常：{type(e).__name__}: {e}"

    # ---- 各工具实现 ----
    def _save_memory(self, title: str = "", content: str = "", tags: str = "") -> str:
        from . import memory as mem
        return mem.save(title, content, tags)

    def _search_memory(self, query: str = "", limit: int = 5) -> str:
        from . import memory as mem
        return mem.search(query, int(limit or 5))

    def _web_search(self, query: str = "", max_results: int = 5) -> str:
        if not (query or "").strip():
            return "错误：query 不能为空。"
        return do_web_search(query.strip(), max_results)

    def _list_files(self, path: str = ".") -> str:
        target = self._resolve(path)
        if not target.exists():
            return f"路径不存在：{target}"
        if target.is_file():
            return f"{target.name} 是文件，大小 {target.stat().st_size} 字节。"
        entries = sorted(
            target.iterdir(), key=lambda p: (p.is_file(), p.name.lower())
        )[:200]
        if not entries:
            return f"{target} 是空文件夹。"
        lines = [f"目录 {target} 下共 {len(entries)} 项："]
        for p in entries:
            if p.is_dir():
                lines.append(f"[目录] {p.name}/")
            else:
                lines.append(f"[文件] {p.name}  ({p.stat().st_size} 字节)")
        return "\n".join(lines)

    def _read_file(self, path: str = "", offset: int = 0, max_chars: int = 6000) -> str:
        if not path:
            return "错误：path 不能为空。"
        target = self._resolve(path)
        if not target.is_file():
            return f"文件不存在：{target}"
        size = target.stat().st_size
        if size > 20 * 1024 * 1024:
            return f"文件太大（{size} 字节），不适合整篇读入。请指定更小的文件或让我用脚本处理。"
        text = target.read_text(encoding="utf-8", errors="replace")
        start = max(0, int(offset or 0))
        n = max(200, min(int(max_chars or 6000), 20000))
        chunk = text[start:start + n]
        head = f"文件：{target}（共 {len(text)} 字符，本次返回 {start}-{min(len(text), start + n)}）\n"
        tail = ""
        if start + n < len(text):
            tail = f"\n……内容未读完，可继续调用 read_file 并设置 offset={start + n}"
        return head + chunk + tail

    def _write_file(self, path: str = "", content: str = "") -> str:
        if not path:
            return "错误：path 不能为空。"
        target = self._resolve(path)
        if target.is_dir():
            return f"{target} 是目录，不能当文件写。"
        target.parent.mkdir(parents=True, exist_ok=True)
        before = target.stat().st_size if target.exists() else 0
        target.write_text(content, encoding="utf-8")
        return f"已写入：{target}\n字符数 {len(content)}，原大小 {before} 字节 → 现大小 {target.stat().st_size} 字节。"

    def _find_python(self) -> str:
        """优先用内置 runtime\\python.exe（自带 numpy/pandas 等），再退到系统 Python。"""
        from .config import runtime_python
        rt = runtime_python()
        if rt:
            return rt
        if not getattr(sys, "frozen", False):
            return sys.executable
        for name in ("python", "python3"):
            found = shutil.which(name)
            if found:
                return found
        return ""

    def _run_python(self, code: str = "", timeout: int = 30) -> str:
        if not (code or "").strip():
            return "错误：code 不能为空。"
        py = self._find_python()
        if not py:
            return (
                "找不到可用的 Python 解释器。打包版不自带解释器，"
                "请先安装 Python 并勾选「Add to PATH」，或者改用其它工具完成任务。"
            )
        limit = max(5, min(int(timeout or 30), 120))
        tmp_dir = self.workspace / ".shenxun_tmp"
        tmp_dir.mkdir(parents=True, exist_ok=True)
        script = tmp_dir / f"run_{int(time.time() * 1000)}.py"
        script.write_text(code, encoding="utf-8")
        env = os.environ.copy()
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONUTF8"] = "1"
        try:
            proc = subprocess.run(
                [py, "-X", "utf8", str(script)],
                capture_output=True, text=True, encoding="utf-8", errors="replace",
                timeout=limit, cwd=str(self.workspace), env=env,
                creationflags=CREATE_NO_WINDOW,
            )
            out = (proc.stdout or "").strip()
            err = (proc.stderr or "").strip()
            parts = [f"退出码 {proc.returncode}"]
            if out:
                parts.append("stdout:\n" + out[:3000] + ("\n…(输出过长已截断)" if len(out) > 3000 else ""))
            if err:
                parts.append("stderr:\n" + err[:2000] + ("\n…(输出过长已截断)" if len(err) > 2000 else ""))
            if not out and not err:
                parts.append("脚本没有输出。")
            return "\n".join(parts)
        except subprocess.TimeoutExpired:
            return f"脚本运行超过 {limit} 秒，已强制结束。检查有没有死循环或阻塞的输入。"
        finally:
            try:
                script.unlink()
            except Exception:
                pass

    def _generate_image(self, prompt: str = "", size: str = "1024x1024", model: str = "") -> str:
        """调用云端 /v1/images/generations，把图存进工作目录 images/。"""
        if not (prompt or "").strip():
            return "错误：prompt 不能为空。"
        cloud = self.cloud or {}
        base = (cloud.get("base_url") or "").strip()
        key = (cloud.get("api_key") or "").strip()
        name = (model or cloud.get("image_model") or "").strip()
        if not base:
            return "还没配置云端 API，先在「云端设置」里填 Base URL。"
        if not name:
            return "还没配置图像模型，先在「云端设置」里填一个图像模型名。"

        url = f"{normalize_base_url(base)}/images/generations"
        headers = {"Content-Type": "application/json"}
        if key:
            headers["Authorization"] = f"Bearer {key}"
        payload = {
            "model": name,
            "prompt": prompt.strip(),
            "n": 1,
            "size": size or "1024x1024",
            "response_format": "b64_json",
        }
        try:
            r = requests.post(url, headers=headers, json=payload, timeout=180)
        except Exception as e:
            return f"图像接口连接失败：{e}"
        if r.status_code != 200:
            return f"图像接口返回 HTTP {r.status_code}：{r.text[:300]}"

        try:
            data = r.json().get("data") or []
        except Exception:
            return "图像接口返回的不是 JSON。"
        if not data:
            return "图像接口没有返回图片。"
        item = data[0]

        outdir = self.workspace / "images"
        outdir.mkdir(parents=True, exist_ok=True)
        path = outdir / f"img_{int(time.time())}.png"
        try:
            if item.get("b64_json"):
                path.write_bytes(base64.b64decode(item["b64_json"]))
            elif item.get("url"):
                rr = requests.get(item["url"], timeout=60)
                rr.raise_for_status()
                path.write_bytes(rr.content)
            else:
                return "图像接口既没给 b64_json 也没给 url。"
        except Exception as e:
            return f"保存图片失败：{e}"
        return f"图片已生成：{path}\n模型：{name}，尺寸：{size or '1024x1024'}"
