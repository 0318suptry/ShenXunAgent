# -*- coding: utf-8 -*-
"""聊天项目：每个项目一个工作目录，支持新建和导入 ZIP。

目录结构（放在程序目录/配置目录下）：
    projects/<项目名>/           项目文件都在这里，Agent 的工具被限制在这个目录内
    projects/<项目名>/meta.json  项目元信息
"""
from __future__ import annotations

import json
import re
import time
import zipfile
from pathlib import Path
from typing import Any, Dict, List

from . import config as cfgmod


def projects_root() -> Path:
    root = cfgmod.data_dir() / "projects"
    root.mkdir(parents=True, exist_ok=True)
    return root


def _safe_name(name: str) -> str:
    name = (name or "").strip() or "新项目"
    name = re.sub(r'[\\/:*?"<>|]+', "_", name)
    return name[:60]


def list_projects() -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for d in sorted(projects_root().iterdir()):
        if not d.is_dir():
            continue
        meta = {}
        f = d / "meta.json"
        if f.exists():
            try:
                meta = json.loads(f.read_text(encoding="utf-8"))
            except Exception:
                meta = {}
        files = sum(1 for p in d.rglob("*") if p.is_file() and p.name != "meta.json")
        out.append({
            "folder": d.name,
            "name": meta.get("name") or d.name,
            "dir": str(d),
            "files": files,
            "created": meta.get("created", ""),
        })
    return out


def create_project(name: str) -> Dict[str, Any]:
    folder = _safe_name(name)
    d = projects_root() / folder
    d.mkdir(parents=True, exist_ok=True)
    meta = d / "meta.json"
    if not meta.exists():
        meta.write_text(json.dumps({
            "name": name.strip() or folder,
            "created": time.strftime("%Y-%m-%d %H:%M"),
        }, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"folder": folder, "name": name.strip() or folder, "dir": str(d)}


def _safe_target(base: Path, member: str) -> Path | None:
    """防 zip 路径穿越：绝对路径、.. 一律丢弃。"""
    member = member.replace("\\", "/")
    if member.startswith("/") or re.match(r"^[A-Za-z]:", member):
        return None
    if ".." in member.split("/"):
        return None
    parts = [p for p in member.split("/") if p not in ("", ".")]
    if not parts:
        return None
    target = base.joinpath(*parts).resolve()
    if base.resolve() not in target.parents and target != base.resolve():
        return None
    return target


def import_zip(zip_path: str, name: str | None = None) -> Dict[str, Any]:
    """把 zip 解到新项目目录里，返回项目信息。"""
    p = Path(zip_path)
    if not p.exists():
        raise FileNotFoundError(f"找不到压缩包：{zip_path}")
    proj = create_project(name or p.stem)
    base = Path(proj["dir"])
    count = 0
    skipped = 0
    with zipfile.ZipFile(p) as zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            if info.file_size > 200 * 1024 * 1024:  # 单文件 200MB 上限，防误导入巨型包
                skipped += 1
                continue
            target = _safe_target(base, info.filename)
            if target is None:
                skipped += 1
                continue
            if len(str(target)) > 235:  # Windows 260 字符上限，长路径直接跳过而不是报错
                skipped += 1
                continue
            try:
                target.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(info) as src, open(target, "wb") as dst:
                    dst.write(src.read())
                count += 1
            except Exception:
                skipped += 1
                continue
    meta_file = base / "meta.json"
    try:
        meta = json.loads(meta_file.read_text(encoding="utf-8"))
    except Exception:
        meta = {"name": proj["name"]}
    meta["source_zip"] = str(p)
    meta["imported_files"] = count
    meta["skipped_files"] = skipped
    meta["imported_at"] = time.strftime("%Y-%m-%d %H:%M")
    meta_file.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    proj["files"] = count
    proj["skipped"] = skipped
    return proj


def project_path(folder: str) -> str:
    return str(projects_root() / folder)


# ------------------------------------------------------------------ DeepSeek 对话导出包

def is_deepseek_zip(zip_path: str) -> bool:
    try:
        with zipfile.ZipFile(zip_path) as zf:
            names = zf.namelist()
        return any(n.endswith("chat_session_index.json") or n.startswith("chat_sessions/") for n in names)
    except Exception:
        return False


def _frag_text(frags, kinds) -> str:
    out = []
    for f in frags or []:
        if (f.get("type") or "").upper() in kinds:
            c = f.get("content")
            if isinstance(c, str) and c.strip():
                out.append(c.strip())
    return "\n".join(out)


def import_deepseek(zip_path: str) -> Dict[str, Any]:
    """把 DeepSeek 官方导出包变成项目：会话存成 conversations.json + 每段一份 Markdown。

    图片附件不复制（导出包里文件名极长，容易触发 Windows 260 字符上限），只保留文字与思考。
    """
    p = Path(zip_path)
    if not p.exists():
        raise FileNotFoundError(f"找不到压缩包：{zip_path}")
    name = p.stem.replace("deepseek_data-", "DeepSeek 对话 ").replace("_", " ")
    proj = create_project(name)
    base = Path(proj["dir"])
    sessions: List[Dict[str, Any]] = []
    with zipfile.ZipFile(p) as zf:
        names = zf.namelist()
        for n in names:
            if not (n.startswith("chat_sessions/") and n.endswith(".json")):
                continue
            try:
                raw = json.loads(zf.read(n).decode("utf-8", "replace"))
            except Exception:
                continue
            msgs = []
            for m in raw.get("messages") or []:
                role = "user" if str(m.get("role", "")).upper() == "USER" else "assistant"
                text = _frag_text(m.get("fragments"), ("REQUEST", "RESPONSE", "TEXT"))
                think = _frag_text(m.get("fragments"), ("THINK", "REASONING"))
                if not text and not think:
                    continue
                msgs.append({
                    "role": role,
                    "content": text[:20000],
                    "thinking": think[:8000],
                    "time": m.get("inserted_at", ""),
                })
            sessions.append({
                "id": raw.get("id") or Path(n).stem,
                "title": raw.get("title") or "未命名对话",
                "updated": raw.get("updated_at", ""),
                "messages": msgs,
            })
    sessions.sort(key=lambda s: s.get("updated", ""), reverse=True)
    (base / "conversations.json").write_text(
        json.dumps(sessions, ensure_ascii=False), encoding="utf-8"
    )
    conv_dir = base / "对话"
    conv_dir.mkdir(exist_ok=True)
    for s in sessions:
        safe = _safe_name(s["title"])
        lines = [f"# {s['title']}", ""]
        for m in s["messages"]:
            who = "我" if m["role"] == "user" else "DeepSeek"
            if m.get("thinking"):
                lines += [f"> 思考：{m['thinking']}", ""]
            lines += [f"**{who}**：{m['content']}", ""]
        (conv_dir / f"{safe}.md").write_text("\n".join(lines), encoding="utf-8")

    meta_file = base / "meta.json"
    try:
        meta = json.loads(meta_file.read_text(encoding="utf-8"))
    except Exception:
        meta = {"name": proj["name"]}
    meta.update({
        "kind": "deepseek_export",
        "source_zip": str(p),
        "conversations": len(sessions),
        "imported_at": time.strftime("%Y-%m-%d %H:%M"),
    })
    meta_file.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    proj["conversations"] = len(sessions)
    proj["files"] = 1 + len(sessions)
    return proj


def load_conversations(folder: str) -> List[Dict[str, Any]]:
    f = Path(project_path(folder)) / "conversations.json"
    if not f.exists():
        return []
    try:
        return json.loads(f.read_text(encoding="utf-8"))
    except Exception:
        return []

