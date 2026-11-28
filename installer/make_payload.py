# -*- coding: utf-8 -*-
"""把 dist 部署目录整理成安装包 payload.zip（不含任何用户数据）。"""
import json
import os
import sys
import zipfile
from pathlib import Path

DIST = Path(r"I:\新建文件夹\Doubao\chats\2026-11-27\ShenXunAgent\dist")
OUT = Path(r"I:\新建文件夹\Doubao\chats\2026-11-27\ShenXunAgent\release")
OUT.mkdir(parents=True, exist_ok=True)
ZIP = OUT / "payload.zip"

KEEP_DIRS = ["内置Python文件", "Ollama必要启动库", "适应兼容性为WindowsXP的DLL文件"]

CONFIG_TEMPLATE = {
    "backend": "cloud",
    "model_path": "",
    "llama_server_path": "",
    "context_size": 8192,
    "threads": 6,
    "gpu_layers": 0,
    "port": 18080,
    "workspace": "",
    "base_workspace": "",
    "active_project": "",
    "max_steps": 8,
    "temperature": 0.7,
    "max_tokens": 2048,
    "remember_session": True,
    "cloud": {
        "base_url": "https://openrouter.ai/api/v1",
        "api_key": "",
        "model": "",
        "image_model": "",
        "asr_model": "",
        "free_only": True,
    },
    "show_splash": True,
    "use_persona": True,
    "mode": "agent",
    "ui": {
        "steps": True,
        "tool_cards": True,
        "typing": True,
        "type_speed": 40,
        "stats": True,
        "chat_width": 0.82,
    },
    "features": {
        "memory": True,
        "projects": True,
        "screenshot": True,
        "voice": True,
        "thinking": True,
        "thinking_effort": "medium",
        "web_search": True,
        "search_pages": 3,
    },
    "persona": {"name": "深寻", "user_name": "遐蝶", "avatar": "深", "card": ""},
}

README = """深寻 ShenXun Agent 安装后目录说明
=================================
主文件\\              ShenXunAgent.exe 主程序 + config.json 配置 + projects 项目目录
内置Python文件\\     独立 Python 3.13 运行时（run_python 工具用它跑代码，已带 numpy/pandas 等）
Ollama必要启动库\\   llama.cpp 的 llama-server.exe 与 ggml 各微架构 DLL（本地 GGUF 模式）
适应兼容性为WindowsXP的DLL文件\\
                     vc_redist.x64.exe 与 5 个 VC 运行库 DLL。只在系统缺 vcruntime140.dll 时
                     需要：装一次 vc_redist.x64.exe，或把 5 个 DLL 拷到 exe 旁边 / System32。
                     （程序本身基于 Python 3.13 + Qt6，不能在 Windows XP 上跑，这个文件夹
                     只是历史命名，方便缺库的机器一键补齐。）
聊天记录及记忆\\     聊天记录.txt、user\\记忆.txt —— 你自己的对话与长期记忆，升级安装不会覆盖

配置文件：主文件\\config.json。API Key 需要自己填：设置 → 模型与 API，或直接改 config.json 里的
cloud.api_key。安装包里不会带任何人的 Key。

本地模型：把 .gguf 放进任意目录，设置 → 运行环境 里填模型路径即可；程序会自动找
Ollama必要启动库\\llama-server.exe。
"""


def main() -> int:
    if not (DIST / "ShenXunAgent.exe").is_file():
        print("!! dist 里没有 ShenXunAgent.exe")
        return 1
    if not (DIST / "内置Python文件" / "python.exe").is_file():
        print("!! 内置Python文件\\python.exe 缺失")
        return 1

    entries = []
    total = 0
    for d in KEEP_DIRS:
        base = DIST / d
        if not base.is_dir():
            print(f"!! 缺目录 {d}")
            return 1
        for root, _dirs, files in os.walk(base):
            for f in files:
                p = Path(root) / f
                try:
                    sz = p.stat().st_size
                except OSError:
                    continue
                entries.append((p, f"{d}/{p.relative_to(base).as_posix()}", sz))
                total += sz

    exe = DIST / "ShenXunAgent.exe"
    entries.append((exe, "主文件/ShenXunAgent.exe", exe.stat().st_size))
    total += exe.stat().st_size

    print(f"待打包 {len(entries)} 个文件，原始 {total/1048576:.1f} MB")

    tmp_cfg = OUT / "_config_template.json"
    tmp_cfg.write_text(json.dumps(CONFIG_TEMPLATE, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp_readme = OUT / "_说明.txt"
    tmp_readme.write_text(README, encoding="utf-8")

    if ZIP.exists():
        ZIP.unlink()

    done = 0
    with zipfile.ZipFile(ZIP, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for src, name, _sz in entries:
            z.write(src, name)
            done += 1
            if done % 500 == 0:
                print(f"  {done}/{len(entries)} …", flush=True)
        z.write(tmp_cfg, "主文件/config.json")
        z.write(tmp_readme, "说明.txt")
        z.writestr("主文件/projects/", "")
        z.writestr("聊天记录及记忆/user/记忆.txt",
                   "# 长期记忆\n\n（Agent 认为值得长期记住的事会记在这里）\n")
        z.writestr("聊天记录及记忆/聊天记录.txt", "")

    tmp_cfg.unlink(missing_ok=True)
    tmp_readme.unlink(missing_ok=True)
    print(f"payload.zip = {ZIP.stat().st_size/1048576:.1f} MB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
