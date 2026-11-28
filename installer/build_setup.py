# -*- coding: utf-8 -*-
"""编译安装程序：uninstall.cs + setup.cs（csc）→ 追加 payload.zip → 单文件 Setup.exe"""
import base64
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
REL = ROOT / "release"
CSC = r"C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
ICON = ROOT / "assets" / "icon.ico"
VERSION = "1.0.4"


def run(cmd):
    print(">", " ".join(cmd))
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        print("csc stdout:", r.stdout)
        print("csc stderr:", r.stderr)
        raise SystemExit("编译失败")
    if r.stdout.strip():
        print(r.stdout.strip()[:2000])


def main():
    pyz = REL / "payload.zip"
    if not pyz.is_file():
        raise SystemExit("先跑 make_payload.py 生成 payload.zip")
    REL.mkdir(exist_ok=True)

    icon_args = [r"/win32icon:" + str(ICON)] if ICON.is_file() else []

    uninst = REL / "ShenXunUninstall.exe"
    run([CSC, "/nologo", "/target:winexe", "/codepage:65001", "/optimize",
         "/out:" + str(uninst)] + icon_args + [str(HERE / "uninstall.cs")])
    print(f"uninstaller = {uninst.stat().st_size/1024:.0f} KB")

    b64 = base64.b64encode(uninst.read_bytes()).decode("ascii")
    src = (HERE / "setup.cs").read_text(encoding="utf-8")
    if "@@UNINST_B64@@" not in src:
        raise SystemExit("setup.cs 里找不到占位符")
    built = HERE / "_setup_build.cs"
    built.write_text(src.replace("@@UNINST_B64@@", b64), encoding="utf-8")

    setup = REL / f"ShenXunSetup-{VERSION}.exe"
    run([CSC, "/nologo", "/target:winexe", "/codepage:65001", "/optimize",
         "/out:" + str(setup)] + icon_args + [str(built)])
    print(f"stub = {setup.stat().st_size/1024:.0f} KB")

    with open(setup, "ab") as f:
        f.write(pyz.read_bytes())
    print(f"setup exe = {setup.stat().st_size/1048576:.1f} MB  ({setup})")

    portable = REL / f"ShenXunAgent-{VERSION}-portable.zip"
    if portable.exists():
        portable.unlink()
    os.link(pyz, portable) if False else __import__("shutil").copyfile(pyz, portable)
    print(f"portable zip = {portable.stat().st_size/1048576:.1f} MB")
    return 0


if __name__ == "__main__":
    sys.exit(main())



