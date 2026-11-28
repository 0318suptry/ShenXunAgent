# -*- coding: utf-8 -*-
"""
配置管理：config.json 的读写 + .env 的极简解析。

设计原则：
1. 优先把配置放在 exe 同目录（绿色便携，拷走就能用）；
2. 如果目录不可写（比如放在 Program Files），退回到 %APPDATA%\\ShenXunAgent；
3. .env 只用标准库手写解析，不额外引入 python-dotenv。
"""
from __future__ import annotations

import json
import os
import sys
import time
from copy import deepcopy
from pathlib import Path
from typing import Any, Dict, Optional

CONFIG_NAME = "config.json"
SESSION_NAME = "session.json"

# 所有可配置项的默认值，读取时会与用户配置做深合并
DEFAULTS: Dict[str, Any] = {
    "backend": "local",            # local = 本地 GGUF（llama-server）；cloud = OpenAI 兼容接口
    "model_path": "",              # .gguf 文件的绝对路径
    "llama_server_path": "",       # llama-server.exe 路径，留空则自动在程序目录 / PATH 里找
    "context_size": 4096,          # 上下文长度（-c 参数），显存/内存不够就调小
    "threads": 6,                  # CPU 线程数
    "gpu_layers": 0,               # 卸载到 GPU 的层数，0 = 按自动模式决定
    "gpu_backend": "auto",         # auto = 有 Vulkan 后端就开 GPU（失败自动退回 CPU）；cpu = 强制纯 CPU
    "port": 18080,                 # llama-server 本地端口
    "workspace": "",               # Agent 的文件工作目录，空则用用户主目录
    "base_workspace": "",          # 没进项目时用的工作目录（切项目后自动记住）
    "active_project": "",          # 当前聊天项目（projects 目录下的文件夹名），空 = 默认工作区
    "max_steps": 8,                # 单次任务最多循环几步，防止无限调用
    "temperature": 0.7,
    "max_tokens": 2048,            # 单次回复的最大生成长度
    "remember_session": True,      # 退出时保存对话历史，下次启动自动恢复
    "cloud": {
        "base_url": "https://openrouter.ai/api/v1",
        "api_key": "",
        "model": "",
        "image_model": "",      # 文本模型的同一套 base_url 下，图像模型的 name
        "asr_model": "",        # 语音转写模型（whisper 一类），麦克风/音频文件转文字用
        "free_only": True,      # 拉取模型列表时默认只看免费模型
    },
    "show_splash": True,        # 启动时显示深寻徽标动画
    "use_persona": False,       # 默认不加载「深寻」人设，只做中性桌面助手；想角色扮演就打开
    "mode": "agent",            # agent = 工作模式（会自己调工具干活）；chat = 普通对话（直接聊，不碰工具）
    "ui": {
        "steps": True,          # 聊天流里显示执行步骤（→ 调用 xx / ✓ xx）
        "tool_cards": True,     # 显示工具调用卡片（参数 + 返回值）
        "typing": True,         # 逐字吐字：模型给的整块文字也一个字一个字冒出来
        "type_speed": 40,       # 每秒吐几个字（40 ≈ 真人打字节奏）
        "stats": True,          # 显示 tok/s 统计
        "chat_width": 0.82,     # 气泡最大宽度占比
    },
    "features": {
        "memory": True,         # 长期记忆（save_memory / search_memory + 注入记忆索引）
        "projects": True,       # 左侧项目栏（一个项目 = 一个工作目录）
        "screenshot": True,     # 截图提问
        "voice": True,          # 麦克风 / 音频转写
        "thinking": True,       # 深度思考：向模型要 reasoning，并在聊天流里显示可折叠思考区
        "thinking_effort": "medium",   # 思考强度 low / medium / high（支持 reasoner 的接口才认）
        "web_search": False,    # 联网搜索：问答前先搜一遍、读几篇正文再作答
        "search_pages": 3,      # 搜索时读几篇正文
    },
    "persona": {
        "name": "深寻",         # 人设卡片里的角色名
        "user_name": "遐蝶",    # 卡片里对用户的称呼
        "avatar": "深",         # 头像上的字
        "card": "",             # 自定义人设正文；空 = 用内置默认卡
    },
}

# 内置运行库里“常用”的那一套；「一键补全运行库」按这个清单装
RUNTIME_LIBS = [
    "numpy", "pandas", "matplotlib", "openpyxl", "python-docx",
    "beautifulsoup4", "lxml", "pyperclip", "pypdf", "requests", "pillow",
]


def app_dir() -> Path:
    """返回程序所在目录（打包后是 exe 目录，开发时是项目根目录）。"""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def shenxun_root() -> Optional[Path]:
    """「深寻」目录：exe 在其「主文件」里时返回根；exe 单飞但已自建骨架时返回自身目录。"""
    d = app_dir()
    if d.name == "主文件":
        root = d.parent
        if ((root / "Ollama必要启动库").is_dir() or (root / "内置Python文件").is_dir()
                or (root / "聊天记录及记忆").is_dir()):
            return root
    # 单飞 exe：按同格式自建过骨架后，程序目录本身就是根
    if (d / "聊天记录及记忆").is_dir():
        return d
    return None


_DLL_NEEDED = ("vcruntime140.dll", "vcruntime140_1.dll",
               "msvcp140.dll", "msvcp140_1.dll", "msvcp140_2.dll")
_DLL_NOTE = """所需 DLL 说明（程序自动检索）
================================
缺了会提示找不到 vcruntime140.dll / msvcp140.dll 的 5 个文件就在这里：
vcruntime140.dll、vcruntime140_1.dll、msvcp140.dll、msvcp140_1.dll、msvcp140_2.dll
用法：缺库的机器装一次 vc_redist.x64.exe，或把这些 DLL 拷到 exe 旁边 / System32。
注意：补齐后支持 Win10/11；本程序基于 Python3.13+Qt6，无法运行在 Windows XP。
"""


def ensure_layout() -> Optional[Path]:
    """exe 单独放着时，按桌面「深寻」格式自动创建骨架；最先建「聊天记录及记忆\\user」。

    已有骨架（桌面版或以前建过）则原样返回，不重复动作。仅打包后生效。
    """
    if not getattr(sys, "frozen", False):
        return None
    root = shenxun_root()
    if root:
        return root
    d = app_dir()
    try:
        # ---- 1) 最先：记忆与 user
        user_dir = d / "聊天记录及记忆" / "user"
        user_dir.mkdir(parents=True, exist_ok=True)
        idx = user_dir / "记忆.txt"
        if not idx.exists():
            idx.write_text("# 长期记忆\n\n（Agent 认为值得长期记住的事会记在这里）\n", encoding="utf-8")

        # ---- 2) 内置 Python：程序目录下有 runtime 就整体挪进来（不翻倍占空间）
        rt = d / "内置Python文件"
        rt.mkdir(parents=True, exist_ok=True)
        src = d / "runtime"
        if src.is_dir() and not (rt / "python.exe").exists():
            import shutil
            for item in list(src.iterdir()):
                try:
                    shutil.move(str(item), str(rt / item.name))
                except Exception:
                    pass
            try:
                src.rmdir()  # 搬空了就把壳目录收掉
            except Exception:
                pass

        # ---- 3) llama 库：散落在根目录的 llama.cpp 文件收拢进去
        llama_dir = d / "Ollama必要启动库"
        llama_dir.mkdir(parents=True, exist_ok=True)
        for f in list(d.iterdir()):
            if not f.is_file():
                continue
            low = f.name.lower()
            if low.startswith(("llama-server", "llama.dll", "llama-cli", "ggml", "mtmd", "libomp")):
                try:
                    f.rename(llama_dir / f.name)
                except Exception:
                    pass

        # ---- 4) DLL 文件夹：本机有就拷 5 个，再写一份说明
        dll_dir = d / "适应兼容性为WindowsXP的DLL文件"
        dll_dir.mkdir(parents=True, exist_ok=True)
        note = dll_dir / "说明.txt"
        if not note.exists():
            note.write_text(_DLL_NOTE, encoding="utf-8")
        sys32 = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32"
        for name in _DLL_NEEDED:
            dst = dll_dir / name
            if not dst.exists() and (sys32 / name).is_file():
                try:
                    import shutil
                    shutil.copy2(sys32 / name, dst)
                except Exception:
                    pass
        return d
    except Exception:
        return None


def runtime_dir() -> Path:
    """内置 Python 运行时目录（和 exe 同级，也可能是 PyInstaller 解压目录）。"""
    base = getattr(sys, "_MEIPASS", None)
    if base:
        p = Path(base) / "runtime"
        if (p / "python.exe").is_file():
            return p
    p = app_dir() / "runtime"
    if (p / "python.exe").is_file():
        return p
    root = shenxun_root()
    if root:
        q = root / "内置Python文件"
        if (q / "python.exe").is_file():
            return q
    return p


def runtime_python() -> str:
    """内置运行时的 python.exe；没装就返回空串。"""
    p = runtime_dir() / "python.exe"
    return str(p) if p.exists() else ""


def _writable(d: Path) -> bool:
    """用一次真实写入判断目录是否可写，避免权限判断的平台差异。"""
    try:
        d.mkdir(parents=True, exist_ok=True)
        probe = d / ".write_probe"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        return True
    except Exception:
        return False


def data_dir() -> Path:
    """配置与会话的存放目录。"""
    d = app_dir()
    if _writable(d):
        return d
    base = os.environ.get("APPDATA") or str(Path.home())
    fallback = Path(base) / "ShenXunAgent"
    fallback.mkdir(parents=True, exist_ok=True)
    return fallback


def _deep_merge(base: Dict[str, Any], patch: Dict[str, Any]) -> Dict[str, Any]:
    """把用户配置合并到默认配置上，缺失字段用默认值补齐。"""
    out = deepcopy(base)
    for k, v in (patch or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def read_env_file() -> Dict[str, str]:
    """
    读取程序目录下的 .env（KEY=VALUE 每行一条，支持 # 注释）。
    只用来给云端 API 兜底，不覆盖 config.json 里已填好的值。
    """
    env: Dict[str, str] = {}
    f = app_dir() / ".env"
    if not f.exists():
        return env
    try:
        for raw in f.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, val = line.split("=", 1)
            val = val.strip().strip('"').strip("'")
            env[key.strip()] = val
    except Exception:
        pass
    return env


def load_config() -> Dict[str, Any]:
    """读取配置：默认值 <- .env <- config.json。"""
    cfg = deepcopy(DEFAULTS)

    env = read_env_file()
    if env.get("OPENAI_BASE_URL"):
        cfg["cloud"]["base_url"] = env["OPENAI_BASE_URL"]
    if env.get("OPENAI_API_KEY"):
        cfg["cloud"]["api_key"] = env["OPENAI_API_KEY"]
    if env.get("OPENAI_MODEL"):
        cfg["cloud"]["model"] = env["OPENAI_MODEL"]

    path = data_dir() / CONFIG_NAME
    if path.exists():
        try:
            user_cfg = json.loads(path.read_text(encoding="utf-8"))
            cfg = _deep_merge(cfg, user_cfg)
        except Exception:
            # 配置损坏时不要崩，直接用默认值，用户重进设置即可覆盖
            pass

    # 工作目录兜底
    if not cfg.get("workspace"):
        cfg["workspace"] = str(Path.home())

    # 老配置迁移：type_speed 旧单位是「字/16ms」(1~12)，新单位是「字/秒」(5~200)
    try:
        ui = cfg.setdefault("ui", {})
        ts = float(ui.get("type_speed", 40))
        ui["type_speed"] = int(max(15, min(200, ts * 30))) if ts < 13 else int(max(5, min(200, ts)))
    except Exception:
        cfg.setdefault("ui", {})["type_speed"] = 40
    return cfg


def save_config(cfg: Dict[str, Any]) -> None:
    """写回 config.json（缩进保存，方便用户手改）。"""
    path = data_dir() / CONFIG_NAME
    path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")


def load_session() -> list:
    """读取上次的对话历史，失败返回空列表。"""
    path = data_dir() / SESSION_NAME
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []


def save_session(history: list) -> None:
    """保存对话历史（只存 role/content，避免把工具调用结构写脏）。"""
    keep = [
        {"role": m.get("role"), "content": m.get("content")}
        for m in history
        if m.get("role") in ("user", "assistant") and m.get("content")
    ][-40:]
    path = data_dir() / SESSION_NAME
    try:
        path.write_text(json.dumps(keep, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass
    # 桌面「深寻」布局：再追加一份人类可读的聊天记录
    root = shenxun_root()
    if root:
        try:
            log = root / "聊天记录及记忆" / "聊天记录.txt"
            log.parent.mkdir(parents=True, exist_ok=True)
            stamp = time.strftime("%Y-%m-%d %H:%M:%S")
            with open(log, "a", encoding="utf-8") as f:
                f.write(f"\n===== {stamp} =====\n")
                for m in keep:
                    who = "用户" if m.get("role") == "user" else "深寻"
                    f.write(f"{who}：{m.get('content')}\n")
        except Exception:
            pass
