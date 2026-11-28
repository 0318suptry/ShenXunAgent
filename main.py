# -*- coding: utf-8 -*-
"""
深寻 · 本机 Agent —— 程序入口。

双击运行（开发期）：python main.py
打包后：dist\\ShenXunAgent.exe

自检（无界面，验证 Agent 引擎能不能真干活）：
    ShenXunAgent.exe --selftest "任务描述"
    结果写到 exe 同目录 selftest.log
"""
import sys
from pathlib import Path

# 保证从任意目录启动都能找到 app 包
BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

if "--selftest" in sys.argv:
    import io
    import traceback
    from app import config as cfgmod

    prompt = "在当前目录创建 selftest_out 文件夹，并在里面写一个 index.html，标题 Hello，正文一行 hi。"
    if len(sys.argv) > sys.argv.index("--selftest") + 1:
        prompt = sys.argv[sys.argv.index("--selftest") + 1]

    cfgmod.ensure_layout()
    cfg = cfgmod.load_config()
    log = io.StringIO()

    def emit(kind, text, meta):
        log.write(f"[{kind}] {text}\n")

    try:
        from app.engine_smol import SmolEngine
        backend = {
            "base_url": "http://127.0.0.1:18080/v1",
            "api_key": "sk-local",
            "model": "local-gguf",
        }
        SmolEngine(cfg, emit).run(prompt, backend)
        log.write("\n[selftest] OK\n")
    except Exception:
        log.write("\n[selftest] FAILED\n" + traceback.format_exc())
    Path(BASE_DIR, "selftest.log").write_text(log.getvalue(), encoding="utf-8")
    sys.exit(0)

from app.ui import run  # noqa: E402

if __name__ == "__main__":
    run()
