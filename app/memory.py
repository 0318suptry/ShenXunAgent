# -*- coding: utf-8 -*-
"""长期记忆：放在程序同目录的 memory 文件夹里，纯 Markdown，随时能自己打开看。

    memory/
      MEMORY.md              索引（一行一条）
      notes/20261128-0930-标题.md
"""
from __future__ import annotations

import re
import time
from pathlib import Path
from typing import List

from . import config as cfgmod


def _index_path(d: Path) -> Path:
    """桌面「深寻」布局下用用户预置的 记忆.txt，否则用 MEMORY.md。"""
    return d / "记忆.txt" if d.name == "user" else d / "MEMORY.md"


def memory_dir() -> Path:
    root = None
    try:
        from .config import shenxun_root
        root = shenxun_root()
    except Exception:
        root = None
    d = (root / "聊天记录及记忆" / "user") if root else (cfgmod.data_dir() / "memory")
    (d / "notes").mkdir(parents=True, exist_ok=True)
    index = _index_path(d)
    if not index.exists():
        index.write_text("# 长期记忆\n\n（Agent 认为值得长期记住的事会记在这里）\n", encoding="utf-8")
    return d


def _slug(title: str) -> str:
    s = re.sub(r'[\\/:*?"<>|\s]+', "-", (title or "记忆").strip())
    return s.strip("-")[:40] or "记忆"


def _notes() -> List[Path]:
    return sorted(memory_dir().joinpath("notes").glob("*.md"), reverse=True)


def save(title: str, content: str, tags: str = "") -> str:
    title = (title or "").strip()
    content = (content or "").strip()
    if not title or not content:
        return "错误：title 和 content 都不能为空。"
    d = memory_dir()
    stamp = time.strftime("%Y%m%d-%H%M")
    fname = f"{stamp}-{_slug(title)}.md"
    path = d / "notes" / fname
    # 同一标题已有记忆就追加，不制造一堆重复文件
    for old in _notes():
        parts = old.stem.split("-", 2)
        if len(parts) == 3 and parts[2] == _slug(title):
            path = old
            break
    existed = path.exists()
    body = f"# {title}\n\n- 时间：{time.strftime('%Y-%m-%d %H:%M')}\n- 标签：{tags or '无'}\n\n{content}\n"
    path.write_text(body, encoding="utf-8")
    if not existed:
        idx = _index_path(d)
        line = f"- {time.strftime('%Y-%m-%d %H:%M')} · {title} · {tags or '-'} · notes/{path.name}\n"
        with open(idx, "a", encoding="utf-8") as f:
            f.write(line)
    return f"已记住：{title}（{path.name}）"


def index_text(limit: int = 12) -> str:
    idx = _index_path(memory_dir())
    try:
        lines = [l.strip() for l in idx.read_text(encoding="utf-8").splitlines() if l.strip().startswith("- ")]
    except Exception:
        return ""
    return "\n".join(lines[-limit:])


def search(query: str, limit: int = 5) -> str:
    q = (query or "").strip()
    if not q:
        return "错误：query 不能为空。"
    keys = [k for k in re.split(r"\s+", q) if k]
    hits = []
    for p in _notes():
        try:
            text = p.read_text(encoding="utf-8", errors="replace")
        except Exception:
            continue
        title = text.splitlines()[0].lstrip("# ").strip() if text else p.stem
        score = sum(text.count(k) for k in keys)
        if score:
            hits.append((score, title, text, p))
    if not hits:
        return f"没有找到和「{q}」相关的记忆。"
    hits.sort(key=lambda x: x[0], reverse=True)
    out = [f"找到 {len(hits)} 条相关记忆："]
    for score, title, text, p in hits[: max(1, min(10, limit))]:
        snippet = text.replace("\n", " ")[:300]
        out.append(f"\n## {title}\n{snippet}\n（文件：notes/{p.name}）")
    return "\n".join(out)


def all_memories() -> List[dict]:
    out = []
    for p in _notes():
        try:
            text = p.read_text(encoding="utf-8", errors="replace")
        except Exception:
            continue
        out.append({"file": p.name, "title": text.splitlines()[0].lstrip("# ").strip(), "text": text})
    return out
