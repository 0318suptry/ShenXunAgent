# -*- coding: utf-8 -*-
"""
硬件加速探测：显卡是谁、Vulkan 后端库在不在、llama-server 能不能真的用上 GPU。

llama.cpp 的 Windows 版把不同后端拆成独立的 ggml-*.dll，程序运行时按
「exe 同目录里有哪些 dll」自动加载。所以「开硬件加速」= 把 Vulkan 版的
ggml-vulkan.dll 放进 主文件/Ollama必要启动库/，再给 llama-server 传「GPU 层数」。
"""
from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Dict, List, Tuple

CREATE_NO_WINDOW = 0x08000000


def lib_root(exe_path: str = "") -> Path:
    """llama-server.exe 所在目录；没指定就在常见位置里找。"""
    if exe_path and Path(exe_path).is_file():
        return Path(exe_path).resolve().parent
    try:
        from .server import find_llama_server, app_dir
        exe = find_llama_server("")
        if exe:
            return Path(exe).resolve().parent
    except Exception:
        pass
    try:
        from .config import app_dir as _ad
        return Path(_ad())
    except Exception:
        return Path(os.getcwd())


def gpu_adapters() -> List[str]:
    """本机显卡名字（独显/核显都列）。先读注册表，不行再叫系统命令。"""
    # 注册表里显示适配器类：DriverDesc 就是显卡名，最快也最不依赖外部命令
    try:
        import winreg
        key_path = r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}"
        names: List[str] = []
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key_path) as root:
            for i in range(64):
                try:
                    sub = winreg.EnumKey(root, i)
                except OSError:
                    break
                if not sub.isdigit():
                    continue
                try:
                    with winreg.OpenKey(root, sub) as k:
                        desc, _ = winreg.QueryValueEx(k, "DriverDesc")
                        if desc and str(desc) not in names:
                            names.append(str(desc))
                except OSError:
                    continue
        if names:
            return names[:4]
    except Exception:
        pass

    for exe in ("powershell", r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe", "wmic"):
        try:
            if exe == "wmic":
                cmd = [exe, "path", "win32_VideoController", "get", "name"]
            else:
                cmd = [exe, "-NoProfile", "-Command",
                       "Get-CimInstance Win32_VideoController | Select-Object -ExpandProperty Name"]
            out = subprocess.run(cmd, capture_output=True, text=True, timeout=12,
                                 creationflags=CREATE_NO_WINDOW)
            lines = [x.strip() for x in (out.stdout or "").splitlines()
                     if x.strip() and "Name" not in x.strip() and "Caption" not in x.strip()]
            if lines:
                return lines[:4]
        except Exception:
            continue
    return []


VULKAN_DLL = "ggml-vulkan.dll"
_DEDICATED = ("nvidia", "geforce", "rtx", "gtx", "radeon", "rx ", "arc ", "quadro", "tesla", "firepro")


def prefer_gpu(exe_path: str = "") -> Tuple[bool, str]:
    """「自动」模式该不该用 GPU。核显跟 CPU 抢内存带宽，实测反而更慢，所以默认让它走 CPU。"""
    ok, _ = vulkan_ready(exe_path)
    if not ok:
        return False, "没找到 Vulkan 后端库，走 CPU"
    gpus = gpu_adapters()
    ded = [g for g in gpus if any(k in g.lower() for k in _DEDICATED)]
    if ded:
        return True, "检测到独显：" + ded[0]
    first = gpus[0] if gpus else "未知显卡"
    return False, f"只有核显（{first}），核显和内存共用带宽、实测更慢，自动模式下用 CPU"


def vulkan_ready(exe_path: str = "") -> Tuple[bool, str]:
    """返回 (能否用 Vulkan 后端, 说明)。"""
    d = lib_root(exe_path)
    vk = d / VULKAN_DLL
    if vk.is_file():
        return True, f"已检测到 Vulkan 后端：{vk}"
    other = sorted(p.name for p in d.glob("ggml-*.dll")) if d.is_dir() else []
    guess = "（目录里现有：" + "、".join(other[:4]) + "）" if other else ""
    return False, f"没找到 {VULKAN_DLL}（应在 {d}）{guess}"


def summary(exe_path: str = "") -> Dict[str, object]:
    """给设置页显示的一段探测结果。"""
    gpus = gpu_adapters()
    ok, note = vulkan_ready(exe_path)
    return {
        "gpus": gpus,
        "vulkan": ok,
        "note": note,
        "dir": str(lib_root(exe_path)),
    }


def describe(exe_path: str = "") -> str:
    s = summary(exe_path)
    gpus = s["gpus"] or ["（没查到显卡型号）"]
    txt = "显卡：" + "、".join(str(g) for g in gpus)
    txt += "\nVulkan 后端：" + ("可用 → 可以把模型层卸载到 GPU" if s["vulkan"] else "不可用 → 只能用 CPU")
    txt += "\n后端目录：" + str(s["dir"])
    if s["vulkan"]:
        prefer, why = prefer_gpu(exe_path)
        txt += "\n自动模式的选择：" + ("开 GPU（" if prefer else "走 CPU（") + why + "）"
        txt += "\n说明：核显与 CPU 共用内存带宽，实测在小模型上反而更慢；有独显才会明显变快。"
    else:
        txt += "\n提示：把 Vulkan 版 llama.cpp 的 ggml-vulkan.dll 拷进上面的目录，重启推理即可开启。"
    return txt
