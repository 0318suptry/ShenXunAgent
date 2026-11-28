# -*- coding: utf-8 -*-
"""
llama-server 进程管理：启动 / 探活 / 停止本地 GGUF 推理服务。

固定参数里必须带 --jinja，否则模型的聊天模板和工具调用格式不会生效，
这是本地模型能不能走通 Agent 循环的关键开关。
"""
from __future__ import annotations

import os
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path
from typing import Optional, Tuple

import requests

from .config import app_dir, data_dir, shenxun_root

CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0


def find_llama_server(configured: str = "") -> Optional[str]:
    """
    找 llama-server 可执行文件，顺序：
    1. 用户在设置里手动指定的路径
    2. exe/程序目录下的 llama\\llama-server.exe（推荐把整个 llama.cpp 解压到这里）
    3. 程序目录根下的 llama-server.exe
    4. 系统 PATH
    """
    if configured:
        p = Path(configured)
        if p.is_file():
            return str(p)
    names = ["llama-server.exe", "llama-server"]
    root = shenxun_root()
    extra = []
    if root:
        extra += [root / "Ollama必要启动库", root / "主文件" / "llama", root / "主文件"]
    for name in names:
        for candidate in (app_dir() / "llama" / name, app_dir() / name, *[d / name for d in extra]):
            if candidate.is_file():
                return str(candidate)
    for name in names:
        found = shutil.which(name)
        if found:
            return found
    return None


def _port_free(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) != 0


def pick_port(preferred: int) -> int:
    """配置端口被占用时自动换一个空闲端口。"""
    if _port_free(preferred):
        return preferred
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class LlamaServer:
    """一个 llama-server 子进程的生命周期管理。"""

    def __init__(self) -> None:
        self.proc: Optional[subprocess.Popen] = None
        self.port: int = 0
        self.log_path: Path = data_dir() / "llama_server.log"
        self._log_file = None
        self._gpu_note: str = ""

    # ---------- 状态 ----------
    @property
    def alive(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}/v1"

    # ---------- 启动 ----------
    def start(
        self,
        model_path: str,
        context_size: int,
        threads: int,
        gpu_layers: int,
        preferred_port: int = 18080,
        server_exe: str = "",
        gpu_backend: str = "auto",
    ) -> Tuple[bool, str]:
        """启动推理服务并等到它就绪。返回 (成功?, 说明文字)。

        gpu_backend: auto = 有 Vulkan 后端就开 GPU（失败自动退回 CPU）；
                     cpu  = 强制纯 CPU。
        """
        if self.alive:
            return True, "本地推理已在运行。"

        model = Path(model_path)
        if not model.is_file():
            return False, "没找到模型文件，请点「选择模型」重新选一个 .gguf。"
        if model.suffix.lower() != ".gguf":
            return False, "选中的不是 .gguf 文件。"

        exe = find_llama_server(server_exe)
        if not exe:
            return False, (
                "没找到 llama-server.exe。\n"
                "请到 llama.cpp 官方 Release 下载 Windows 版本，解压后把整个文件夹放进程序目录的 llama\\ 里，"
                "或在「本地推理设置」里手动指定 exe 路径。"
            )

        self.port = pick_port(int(preferred_port) or 18080)

        # ---- 决定这一轮到底用 GPU 还是 CPU ----
        from . import hardware
        mode = str(gpu_backend or "auto").lower()
        vk_ok, vk_note = hardware.vulkan_ready(exe)
        self._gpu_note = ""
        if mode == "cpu":
            want_gpu = False
        elif mode == "gpu":
            want_gpu = vk_ok
            if not vk_ok:
                self._gpu_note = "没找到 Vulkan 后端库，本次改用 CPU（" + vk_note + "）"
        else:
            want_gpu, why = hardware.prefer_gpu(exe)
            if not want_gpu:
                self._gpu_note = why
        ngl = int(gpu_layers)
        if want_gpu:
            if ngl <= 0:            # 自动模式没手动填层数，就按「全部卸载」来
                ngl = 99
        else:
            ngl = 0

        attempts = [(ngl, want_gpu and ngl > 0)]
        if ngl > 0:                 # 先试 GPU，挂了就退回 CPU，绝不让用户开不了机
            attempts.append((0, False))

        last_msg = ""
        for layers, use_gpu in attempts:
            cmd = [
                exe,
                "-m", str(model),
                "--host", "127.0.0.1",
                "--port", str(self.port),
                "-c", str(int(context_size)),
                "-t", str(int(threads)),
                "-ngl", str(int(layers)),
                "--jinja",                 # 必须：启用聊天模板与工具调用
            ]
            if not use_gpu:
                cmd += ["--device", "none"]

            # 把服务端日志写到文件，出问题好排查（也给 UI 显示最后几行）
            try:
                self._log_file = open(self.log_path, "w", encoding="utf-8", errors="replace")
            except Exception:
                self._log_file = None

            try:
                self.proc = subprocess.Popen(
                    cmd,
                    stdout=self._log_file if self._log_file else subprocess.DEVNULL,
                    stderr=subprocess.STDOUT if self._log_file else subprocess.DEVNULL,
                    cwd=str(app_dir()),
                    creationflags=CREATE_NO_WINDOW,
                )
            except Exception as e:
                last_msg = f"启动 llama-server 失败：{e}"
                continue

            ok, msg = self._wait_ready(timeout=300)
            if ok:
                backend = "GPU（Vulkan）" if use_gpu else "CPU"
                extra = f"，{ngl} 层卸载到显卡" if use_gpu else ""
                if not use_gpu and self._gpu_note:
                    extra = "，" + self._gpu_note
                return True, (f"本地推理已就绪（端口 {self.port}，上下文 {context_size}，"
                              f"后端 {backend}{extra}）。")
            last_msg = msg
            tail = self.log_tail()
            self.stop()
            if not use_gpu:
                last_msg = msg + ("\n\n服务端日志：\n" + tail if tail else "")

        return False, last_msg

    def _wait_ready(self, timeout: int = 300) -> Tuple[bool, str]:
        """轮询 /health，最多等 5 分钟（大模型首次加载很慢）。"""
        deadline = time.time() + timeout
        while time.time() < deadline:
            if self.proc is not None and self.proc.poll() is not None:
                return False, f"llama-server 启动后立即退出（退出码 {self.proc.returncode}）。"
            try:
                r = requests.get(f"http://127.0.0.1:{self.port}/health", timeout=3)
                if r.status_code == 200:
                    return True, "ok"
            except Exception:
                pass
            time.sleep(1.5)
        return False, "等待模型加载超时（5 分钟）。可以换更小的量化模型，或调小上下文。"

    def log_tail(self, lines: int = 12) -> str:
        """读服务端日志末尾几行，用于报错。"""
        try:
            if not self.log_path.exists():
                return ""
            content = self.log_path.read_text(encoding="utf-8", errors="replace").splitlines()
            return "\n".join(content[-lines:])
        except Exception:
            return ""

    # ---------- 停止 ----------
    def stop(self) -> None:
        """结束进程，先温和后强硬。"""
        p = self.proc
        self.proc = None
        if p is None:
            return
        try:
            if p.poll() is None:
                p.terminate()
                try:
                    p.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    p.kill()
        except Exception:
            pass
        try:
            if self._log_file:
                self._log_file.close()
        except Exception:
            pass
        self._log_file = None
