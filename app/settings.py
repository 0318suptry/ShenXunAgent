# -*- coding: utf-8 -*-
"""
统一设置面板：把所有零散开关收进一个窗口（左右分栏，像豆包/微信的设置）。

分五页：
  1. 对话模式   —— Agent 工作模式（会调工具干活）/ 普通对话，以及步骤、工具卡片、逐字吐字
  2. 模型与 API —— 本地 GGUF 参数 + 云端 API（base_url / key / 文本·图像·语音模型，可拉取列表）
  3. 功能开关   —— 记忆、项目栏、截图、语音
  4. 人设卡片   —— 角色名 / 对用户的称呼 / 人设正文，可直接编辑、导入导出、预览
  5. 运行环境   —— 内置 Python 与常用库检查、一键补全
"""
from __future__ import annotations

import os
import subprocess
import threading
from copy import deepcopy
from pathlib import Path
from typing import Any, Dict, List, Optional

from PySide6.QtCore import Qt, QThread, QTimer, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout,
    QFrame, QHBoxLayout, QLabel, QLineEdit, QListWidget, QMessageBox, QPlainTextEdit,
    QPushButton, QScrollArea, QSpinBox, QTabWidget, QVBoxLayout, QWidget,
)

from . import config as cfgmod
from . import localscan
from . import persona as personamod
from .llm import filter_models, list_remote_models

ACCENT = "#4D6BFE"
ACCENT_DIM = "#35499B"
TEXT = "#E8EEFC"
MUTED = "#8EA3C8"
PANEL = "#101A2C"
PANEL2 = "#16233A"
GREEN = "#3ED598"
RED = "#FF6B7A"

CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0


class _ScanThread(QThread):
    """后台扫本机模型服务，别把设置窗口卡住。"""

    done = Signal(list)

    def run(self) -> None:  # noqa: D401
        try:
            found = localscan.scan()
        except Exception:
            found = []
        self.done.emit(found)

LIB_IMPORT = {
    "numpy": "numpy", "pandas": "pandas", "matplotlib": "matplotlib",
    "openpyxl": "openpyxl", "python-docx": "docx", "beautifulsoup4": "bs4",
    "lxml": "lxml", "pyperclip": "pyperclip", "pypdf": "pypdf",
    "requests": "requests", "pillow": "PIL",
}


class SettingsDialog(QDialog):
    """一个窗口管全部设置。保存后返回 True，调用方自己应用配置。"""

    gpu_text = Signal(str)      # 检测线程 -> 界面（跨线程只走信号，别直接改控件）

    def __init__(self, cfg: Dict[str, Any], parent=None) -> None:
        super().__init__(parent)
        self.gpu_text.connect(self._show_gpu)
        self.setWindowTitle("设置 · ShenXun Agent")
        # 按屏幕可用区域收一下：小屏 / 200% 缩放时也不会把「保存并应用」顶到屏幕外
        scr = QApplication.primaryScreen().availableGeometry() if QApplication.primaryScreen() else None
        w, h = 980, 760
        if scr is not None:
            w = min(w, max(760, scr.width() - 60))
            h = min(h, max(540, scr.height() - 90))
        self.resize(w, h)
        self.setMinimumSize(min(820, w), min(560, h))
        self.setSizeGripEnabled(True)
        self.setWindowFlags(self.windowFlags() | Qt.WindowMaximizeButtonHint)
        self.cfg = deepcopy(cfg)
        self._persona = personamod.load_persona()
        self._model_cache: List[Dict[str, Any]] = []

        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 12)
        lay.setSpacing(10)

        title = QLabel("设置")
        title.setStyleSheet(f"color:{TEXT}; font-size:17px; font-weight:700;")
        lay.addWidget(title)

        self.tabs = QTabWidget()
        self.tabs.setStyleSheet(
            f"QTabWidget::pane{{border:1px solid #22314C; border-radius:8px; background:{PANEL};}}"
            f"QTabBar::tab{{background:{PANEL2}; color:{MUTED}; padding:7px 14px;"
            f"border-top-left-radius:7px; border-top-right-radius:7px; margin-right:2px;}}"
            f"QTabBar::tab:selected{{background:{ACCENT_DIM}; color:#FFFFFF;}}"
        )
        lay.addWidget(self.tabs, 1)

        self.tabs.addTab(self._page_mode(), "对话模式")
        self.tabs.addTab(self._page_models(), "模型与 API")
        self.tabs.addTab(self._page_features(), "功能开关")
        self.tabs.addTab(self._page_persona(), "人设卡片")
        self.tabs.addTab(self._page_runtime(), "运行环境")

        btns = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        btns.button(QDialogButtonBox.Save).setText("保存并应用")
        btns.button(QDialogButtonBox.Cancel).setText("取消")
        btns.button(QDialogButtonBox.Save).setObjectName("primary")
        btns.accepted.connect(self._on_save)
        btns.rejected.connect(self.reject)
        lay.addWidget(btns)

    # ------------------------------------------------------------ 小工具
    @staticmethod
    def _scroll_page() -> tuple:
        """每页都套一层滚动区：内容再长也不会把底部的「保存并应用」顶出屏幕。"""
        inner = QWidget()
        inner.setAutoFillBackground(False)
        outer = QVBoxLayout(inner)
        outer.setContentsMargins(16, 14, 16, 14)
        outer.setSpacing(10)

        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setWidget(inner)
        area.setFrameShape(QFrame.NoFrame)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        area.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        area.setStyleSheet(
            "QScrollArea{background:transparent; border:none;}"
            "QScrollArea > QWidget > QWidget{background:transparent;}"
            f"QScrollBar:vertical{{background:{PANEL}; width:9px; margin:0;}}"
            f"QScrollBar::handle:vertical{{background:{ACCENT_DIM}; border-radius:4px; min-height:28px;}}"
            "QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical{height:0;}"
            "QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical{background:transparent;}"
        )
        return area, outer

    @staticmethod
    def _section(parent_lay: QVBoxLayout, text: str) -> QVBoxLayout:
        head = QLabel(text)
        head.setStyleSheet(f"color:{ACCENT}; font-size:13px; font-weight:700; padding-top:2px;")
        parent_lay.addWidget(head)
        box = QVBoxLayout()
        box.setContentsMargins(6, 0, 0, 0)
        box.setSpacing(6)
        parent_lay.addLayout(box)
        return box

    @staticmethod
    def _hint(parent_lay: VBoxLayout, text: str) -> None:
        lb = QLabel(text)
        lb.setWordWrap(True)
        lb.setStyleSheet(f"color:{MUTED}; font-size:11px;")
        parent_lay.addWidget(lb)

    # ------------------------------------------------------------ 1. 对话模式
    def _page_mode(self) -> QWidget:
        page, outer = self._scroll_page()

        box = self._section(outer, "Agent 功能")
        self.chk_agent = QCheckBox("启用 Agent 工作模式（会自己调工具：读写文件、跑脚本、联网查）")
        self.chk_agent.setChecked(str(self.cfg.get("mode", "agent")) != "chat")
        box.addWidget(self.chk_agent)
        self._hint(
            box,
            "关掉 = 普通对话模式：只聊天，不碰你的文件、不执行工具，回复更快更省钱。\n"
            "开着 = 工作模式：像豆包办公那样先列步骤再动手，聊天流里会显示每一步做了什么。",
        )

        box2 = self._section(outer, "界面与流式输出")
        ui = self.cfg.get("ui") or {}
        self.chk_steps = QCheckBox("显示执行步骤（→ 调用 xx / ✓ 结果）")
        self.chk_steps.setChecked(bool(ui.get("steps", True)))
        self.chk_cards = QCheckBox("显示工具卡片（参数 + 返回值，可展开）")
        self.chk_cards.setChecked(bool(ui.get("tool_cards", True)))
        self.chk_typing = QCheckBox("逐字吐字（模型一次给一大段，也一个字一个字冒出来）")
        self.chk_typing.setChecked(bool(ui.get("typing", True)))
        self.chk_stats = QCheckBox("显示速度统计（多少字 / 每秒多少字）")
        self.chk_stats.setChecked(bool(ui.get("stats", True)))
        self.chk_extra = QCheckBox("最终答复再走一遍真流式（更顺滑，但多一次 API 调用）")
        self.chk_extra.setChecked(bool(ui.get("extra_stream", False)))
        for w in (self.chk_steps, self.chk_cards, self.chk_typing, self.chk_stats, self.chk_extra):
            box2.addWidget(w)

        speed_row = QHBoxLayout()
        speed_row.addWidget(QLabel("吐字速度"))
        self.spin_speed = QSpinBox()
        self.spin_speed.setRange(5, 200)
        self.spin_speed.setSingleStep(5)
        self.spin_speed.setValue(int(ui.get("type_speed", 40)))
        self.spin_speed.setSuffix("  字 / 秒")
        speed_row.addWidget(self.spin_speed)
        speed_row.addStretch(1)
        box2.addLayout(speed_row)
        self._hint(
            box2,
            "40 字/秒接近真人打字节奏，想更慢就调到 15～20；拦住长回答时程序会自动提速，"
            "标点处会自然停顿，点一下气泡可直接看全文。",
        )

        box3 = self._section(outer, "会话与启动")
        self.chk_session = QCheckBox("退出时保存对话，下次启动自动恢复")
        self.chk_session.setChecked(bool(self.cfg.get("remember_session", True)))
        self.chk_splash = QCheckBox("启动时播放深寻徽标动画")
        self.chk_splash.setChecked(bool(self.cfg.get("show_splash", True)))
        box3.addWidget(self.chk_session)
        box3.addWidget(self.chk_splash)

        form = QFormLayout()
        form.setSpacing(8)
        self.spin_steps = QSpinBox()
        self.spin_steps.setRange(1, 40)
        self.spin_steps.setValue(int(self.cfg.get("max_steps", 8)))
        self.spin_steps.setSuffix(" 步")
        self.spin_temp = QSpinBox()
        self.spin_temp.setRange(0, 20)
        self.spin_temp.setSingleStep(1)
        self.spin_temp.setValue(int(round(float(self.cfg.get("temperature", 0.7)) * 10)))
        self.spin_temp.setSuffix("  ×0.1")
        self.spin_maxtok = QSpinBox()
        self.spin_maxtok.setRange(256, 32768)
        self.spin_maxtok.setSingleStep(256)
        self.spin_maxtok.setValue(int(self.cfg.get("max_tokens", 2048)))

        ws_row = QWidget()
        wl = QHBoxLayout(ws_row)
        wl.setContentsMargins(0, 0, 0, 0)
        self.ed_ws = QLineEdit(self.cfg.get("workspace", ""))
        browse = QPushButton("浏览")
        browse.clicked.connect(self._pick_workspace)
        wl.addWidget(self.ed_ws, 1)
        wl.addWidget(browse)

        form.addRow("Agent 最多几步", self.spin_steps)
        form.addRow("温度", self.spin_temp)
        form.addRow("单次最大字数", self.spin_maxtok)
        form.addRow("工作目录", ws_row)
        box3.addLayout(form)

        outer.addStretch(1)
        return page

    def _pick_workspace(self) -> None:
        p = QFileDialog.getExistingDirectory(self, "选择 Agent 的工作目录", self.ed_ws.text() or "")
        if p:
            self.ed_ws.setText(p)

    # ------------------------------------------------------------ 2. 模型与 API
    def _page_models(self) -> QWidget:
        page, outer = self._scroll_page()

        box = self._section(outer, "后端")
        self.cmb_backend = QComboBox()
        self.cmb_backend.addItems(["本地 GGUF（llama-server，离线）", "云端 API（OpenAI 兼容）"])
        self.cmb_backend.setCurrentIndex(1 if self.cfg.get("backend") == "cloud" else 0)
        box.addWidget(self.cmb_backend)

        # ---- 本地 ----
        box_local = self._section(outer, "本地 GGUF")
        form_l = QFormLayout()
        form_l.setSpacing(8)
        model_row = QWidget()
        ml = QHBoxLayout(model_row)
        ml.setContentsMargins(0, 0, 0, 0)
        self.ed_model = QLineEdit(self.cfg.get("model_path", ""))
        self.ed_model.setPlaceholderText(r"E:\模型\xxx-Q4_K_M.gguf")
        btn_pick = QPushButton("选择")
        btn_pick.clicked.connect(self._pick_model)
        ml.addWidget(self.ed_model, 1)
        ml.addWidget(btn_pick)

        self.spin_ctx = QSpinBox()
        self.spin_ctx.setRange(512, 131072)
        self.spin_ctx.setSingleStep(512)
        self.spin_ctx.setValue(int(self.cfg.get("context_size", 4096)))

        self.spin_threads = QSpinBox()
        self.spin_threads.setRange(1, 64)
        self.spin_threads.setValue(int(self.cfg.get("threads", 6)))

        self.spin_ngl = QSpinBox()
        self.spin_ngl.setRange(0, 999)
        self.spin_ngl.setValue(int(self.cfg.get("gpu_layers", 0)))
        self.spin_ngl.setToolTip("0 = 交给下面的「硬件加速」自己判断；填 99 = 全部层都放到显卡")

        self.cmb_gpu = QComboBox()
        self.cmb_gpu.addItem("自动（有独显就开 GPU，只有核显就走 CPU）", "auto")
        self.cmb_gpu.addItem("强制 GPU（Vulkan）", "gpu")
        self.cmb_gpu.addItem("强制纯 CPU（最稳、省显存）", "cpu")
        idx = self.cmb_gpu.findData(str(self.cfg.get("gpu_backend", "auto")))
        self.cmb_gpu.setCurrentIndex(max(0, idx))

        gpu_row = QWidget()
        gr = QHBoxLayout(gpu_row)
        gr.setContentsMargins(0, 0, 0, 0)
        gr.setSpacing(6)
        self.btn_gpu = QPushButton("检测显卡")
        self.btn_gpu.clicked.connect(self._check_gpu)
        gr.addWidget(self.cmb_gpu, 1)
        gr.addWidget(self.btn_gpu)

        self.lbl_gpu = QLabel("点「检测显卡」看看这台机器能不能开硬件加速。")
        self.lbl_gpu.setWordWrap(True)
        self.lbl_gpu.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.lbl_gpu.setStyleSheet(f"color:{MUTED}; font-size:11px;")

        self.spin_port = QSpinBox()
        self.spin_port.setRange(1024, 65535)
        self.spin_port.setValue(int(self.cfg.get("port", 18080)))

        exe_row = QWidget()
        el = QHBoxLayout(exe_row)
        el.setContentsMargins(0, 0, 0, 0)
        self.ed_llama = QLineEdit(self.cfg.get("llama_server_path", ""))
        self.ed_llama.setPlaceholderText(r"留空自动找 Ollama必要启动库\llama-server.exe")
        btn_exe = QPushButton("浏览")
        btn_exe.clicked.connect(self._pick_llama)
        el.addWidget(self.ed_llama, 1)
        el.addWidget(btn_exe)

        form_l.addRow("模型文件", model_row)
        form_l.addRow("上下文", self.spin_ctx)
        form_l.addRow("CPU 线程", self.spin_threads)
        form_l.addRow("硬件加速", gpu_row)
        form_l.addRow("GPU 层数", self.spin_ngl)
        form_l.addRow("端口", self.spin_port)
        form_l.addRow("llama-server", exe_row)
        box_local.addLayout(form_l)
        box_local.addWidget(self.lbl_gpu)
        self._hint(box_local, "16G 内存建议上下文 4096；显存不够时把 GPU 层数调小，或选「强制纯 CPU」。"
                              "改动要重新启动本地推理才生效。")

        # ---- 扫描本机已跑起来的服务 ----
        box_scan = self._section(outer, "本地模型已在跑？扫一下就有 URL 和 Key")
        scan_row = QWidget()
        sr = QHBoxLayout(scan_row)
        sr.setContentsMargins(0, 0, 0, 0)
        self.btn_scan = QPushButton("扫描本机服务")
        self.btn_scan.clicked.connect(self._scan_local)
        self.lbl_scan = QLabel("点「扫描本机服务」：会把 11434(Ollama) / 1234(LM Studio) / 8080 / 18080 这些端口探一遍。")
        self.lbl_scan.setWordWrap(True)
        self.lbl_scan.setStyleSheet(f"color:{MUTED}; font-size:11px;")
        sr.addWidget(self.btn_scan)
        sr.addWidget(self.lbl_scan, 1)
        box_scan.addWidget(scan_row)

        self.lst_scan = QListWidget()
        self.lst_scan.setMinimumHeight(84)
        self.lst_scan.setMaximumHeight(150)
        self.lst_scan.setStyleSheet(
            f"QListWidget{{background:{PANEL2}; border:1px solid #24344F; border-radius:8px;"
            f" color:{TEXT}; font-size:12px;}}"
        )
        self.lst_scan.itemDoubleClicked.connect(lambda _i: self._apply_scan())
        box_scan.addWidget(self.lst_scan)

        scan_btns = QWidget()
        sb = QHBoxLayout(scan_btns)
        sb.setContentsMargins(0, 0, 0, 0)
        self.btn_use = QPushButton("用这个（填进下面 Base URL / Key）")
        self.btn_use.clicked.connect(self._apply_scan)
        self.btn_copy = QPushButton("复制 URL + Key + 模型")
        self.btn_copy.clicked.connect(self._copy_scan)
        self.btn_copy_fmt = QPushButton("复制格式说明")
        self.btn_copy_fmt.clicked.connect(
            lambda: self._clip(localscan.format_card(), "格式说明已复制到剪贴板"))
        sb.addWidget(self.btn_use)
        sb.addWidget(self.btn_copy)
        sb.addWidget(self.btn_copy_fmt)
        sb.addStretch(1)
        box_scan.addWidget(scan_btns)

        self.txt_fmt = QPlainTextEdit()
        self.txt_fmt.setReadOnly(True)
        self.txt_fmt.setMinimumHeight(150)
        self.txt_fmt.setPlainText(localscan.format_card())
        self.txt_fmt.setStyleSheet(
            f"QPlainTextEdit{{background:{PANEL2}; color:{TEXT}; border:1px solid #24344F;"
            f" border-radius:8px; font-family:Consolas,monospace; font-size:12px;}}"
        )
        box_scan.addWidget(self.txt_fmt)
        self._hint(box_scan,
                   "扫描只读本机端口，不发外网请求；扫到服务后再点「用这个」，Base URL / Key / 模型会一起填好，"
                   "点下面的「拉取」还能校验一次。")

        # ---- 云端 ----
        box_cloud = self._section(outer, "云端 API（OpenAI 兼容：OpenRouter / DeepSeek / 自建都行）")
        form_c = QFormLayout()
        form_c.setSpacing(8)
        c = self.cfg.get("cloud") or {}
        self.ed_base = QLineEdit(c.get("base_url", ""))
        self.ed_base.setPlaceholderText("https://openrouter.ai/api/v1")
        self.ed_key = QLineEdit(c.get("api_key", ""))
        self.ed_key.setEchoMode(QLineEdit.Password)
        self.ed_key.setPlaceholderText("sk-...")

        self.cmb_model = QComboBox()
        self.cmb_model.setEditable(True)
        if c.get("model"):
            self.cmb_model.addItem(c.get("model"))
        btn_fetch_text = QPushButton("拉取")
        btn_fetch_text.clicked.connect(lambda: self._fetch_models("text", self.cmb_model))

        self.cmb_image = QComboBox()
        self.cmb_image.setEditable(True)
        if c.get("image_model"):
            self.cmb_image.addItem(c.get("image_model"))
        self.cmb_image.lineEdit().setPlaceholderText("gpt-image-1 / flux / seedream …")
        btn_fetch_img = QPushButton("拉取")
        btn_fetch_img.clicked.connect(lambda: self._fetch_models("image", self.cmb_image))

        self.cmb_asr = QComboBox()
        self.cmb_asr.setEditable(True)
        if c.get("asr_model"):
            self.cmb_asr.addItem(c.get("asr_model"))
        self.cmb_asr.lineEdit().setPlaceholderText("whisper-1 / whisper-large-v3 …")
        btn_fetch_asr = QPushButton("拉取")
        btn_fetch_asr.clicked.connect(lambda: self._fetch_models("audio", self.cmb_asr))

        def combo_row(combo: QWidget, btn: QPushButton) -> QWidget:
            w = QWidget()
            rl = QHBoxLayout(w)
            rl.setContentsMargins(0, 0, 0, 0)
            rl.addWidget(combo, 1)
            rl.addWidget(btn)
            return w

        self.chk_free = QCheckBox("拉取时只看免费模型")
        self.chk_free.setChecked(bool(c.get("free_only", True)))
        self.lbl_api_status = QLabel("点「拉取」会从 Base URL 的 /v1/models 读列表；服务端不给价格就列全部。")
        self.lbl_api_status.setWordWrap(True)
        self.lbl_api_status.setStyleSheet(f"color:{MUTED}; font-size:11px;")

        form_c.addRow("Base URL", self.ed_base)
        form_c.addRow("API Key", self.ed_key)
        form_c.addRow("文本模型", combo_row(self.cmb_model, btn_fetch_text))
        form_c.addRow("图像模型", combo_row(self.cmb_image, btn_fetch_img))
        form_c.addRow("语音模型", combo_row(self.cmb_asr, btn_fetch_asr))
        box_cloud.addLayout(form_c)
        box_cloud.addWidget(self.chk_free)
        box_cloud.addWidget(self.lbl_api_status)

        QTimer.singleShot(150, self._scan_local)  # 打开设置就顺手扫一遍
        outer.addStretch(1)
        return page

    # ------------------------------------------------------------ 扫描本机服务
    def _clip(self, text: str, tip: str = "已复制到剪贴板") -> None:
        QApplication.clipboard().setText(text)
        try:
            self.lbl_api_status.setText(tip)
        except Exception:
            pass

    def _scan_local(self) -> None:
        self.btn_scan.setEnabled(False)
        self.lbl_scan.setText("扫描中…（每个端口最多等 2 秒）")
        self.lst_scan.clear()
        self._scan_results = []
        self._scan_thread = _ScanThread(self)
        self._scan_thread.done.connect(self._on_scan)
        self._scan_thread.start()

    def _on_scan(self, found: list) -> None:
        self.btn_scan.setEnabled(True)
        self._scan_results = found or []
        if not found:
            self.lbl_scan.setText("没扫到在跑的服务。确认服务已启动、端口没被防火墙拦；也可以手动填 Base URL。")
            return
        for info in found:
            n = len(info.get("models") or [])
            key_hint = "需要填真实 Key" if info.get("needs_key") else f"Key: {info.get('suggest_key')}"
            self.lst_scan.addItem(f"{info['name']} · {info['base_url']} · {n} 个模型 · {key_hint}")
        self.lbl_scan.setText(f"扫到 {len(found)} 个在跑的服务；双击某一行，或点「用这个」就填进下面。")

    def _current_scan(self) -> Optional[Dict[str, Any]]:
        row = self.lst_scan.currentRow()
        results = getattr(self, "_scan_results", []) or []
        if not results or row < 0 or row >= len(results):
            return None
        return results[row]

    def _apply_scan(self) -> None:
        info = self._current_scan()
        if not info:
            self.lbl_api_status.setText("先扫一遍，并在列表里点中一个服务。")
            return
        self.cmb_backend.setCurrentIndex(1)  # 走云端 OpenAI 兼容这条路
        self.ed_base.setText(info["base_url"])
        self.ed_key.setText(info.get("suggest_key") or "")
        first = (info.get("models") or [""])[0]
        if first:
            self.cmb_model.setEditText(first)
        self.lbl_api_status.setText(
            f"已填入 {info['name']}：{info['base_url']}，模型 {first or '（列表为空，手动填）'}")
        if first:
            self._fetch_models("text", self.cmb_model)

    def _copy_scan(self) -> None:
        info = self._current_scan()
        if not info:
            self.lbl_api_status.setText("先扫一遍并选中一个服务，再复制。")
            return
        self._clip(localscan.copy_block(info), "已复制：URL / Key / 模型，可直接粘到别的客户端")

    def _pick_model(self) -> None:
        p, _ = QFileDialog.getOpenFileName(self, "选择本地 GGUF 模型", "", "GGUF 模型 (*.gguf);;所有文件 (*.*)")
        if p:
            self.ed_model.setText(p)

    def _pick_llama(self) -> None:
        p, _ = QFileDialog.getOpenFileName(self, "选择 llama-server.exe", "", "可执行文件 (*.exe);;所有文件 (*.*)")
        if p:
            self.ed_llama.setText(p)

    def _check_gpu(self) -> None:
        """查显卡 + 查 Vulkan 后端库在不在，顺便告诉用户怎么开。"""
        self.btn_gpu.setEnabled(False)
        self.lbl_gpu.setText("正在检测…")

        def worker() -> None:
            from . import hardware
            try:
                txt = hardware.describe(self.ed_llama.text().strip())
            except Exception as e:
                txt = f"检测失败：{type(e).__name__}: {e}"
            self.gpu_text.emit(txt)

        threading.Thread(target=worker, daemon=True).start()

    def _show_gpu(self, txt: str) -> None:
        self.lbl_gpu.setText(txt)
        self.btn_gpu.setEnabled(True)

    def _fetch_models(self, kind: str, combo: QComboBox) -> None:
        base = self.ed_base.text().strip()
        if not base:
            self.lbl_api_status.setText("先把 Base URL 填上。")
            return
        self.lbl_api_status.setText("拉取中…")
        QApplication.processEvents()
        try:
            models = list_remote_models(base, self.ed_key.text().strip())
        except Exception as e:
            self.lbl_api_status.setText(f"拉取失败：{e}")
            return
        self._model_cache = models
        self._fill(combo, kind)
        self.lbl_api_status.setText(f"服务端共返回 {len(models)} 个模型，已按类别填好。")

    def _fill(self, combo: QComboBox, kind: str) -> None:
        if not self._model_cache:
            return
        shown = filter_models(self._model_cache, kind, self.chk_free.isChecked())
        keep = combo.currentText().strip()
        combo.blockSignals(True)
        combo.clear()
        combo.addItems([m["id"] for m in shown])
        if keep and any(m["id"] == keep for m in shown):
            combo.setCurrentText(keep)
        combo.blockSignals(False)

    # ------------------------------------------------------------ 3. 功能开关
    def _page_features(self) -> QWidget:
        page, outer = self._scroll_page()
        f = self.cfg.get("features") or {}
        box = self._section(outer, "功能开关（关掉就真的不启用，省 token 也省心）")
        self.chk_mem = QCheckBox("长期记忆：让它把你的偏好、项目、结论记进 记忆.txt / MEMORY.md")
        self.chk_mem.setChecked(bool(f.get("memory", True)))
        self.chk_proj = QCheckBox("项目栏：左侧「一个项目 = 一个工作目录」，可导入 ZIP / DeepSeek 对话包")
        self.chk_proj.setChecked(bool(f.get("projects", True)))
        self.chk_shot = QCheckBox("截图提问（按 ＋ 号里的截图，隐藏窗口后截全屏）")
        self.chk_shot.setChecked(bool(f.get("screenshot", True)))
        self.chk_voice = QCheckBox("语音：麦克风录音转文字 / 上传音频转写")
        self.chk_voice.setChecked(bool(f.get("voice", True)))
        for w in (self.chk_mem, self.chk_proj, self.chk_shot, self.chk_voice):
            box.addWidget(w)

        box_th = self._section(outer, "深度思考（像 DeepSeek 的「思考」开关）")
        self.chk_think = QCheckBox("开启深度思考：先想再答，聊天流里会出现可折叠的思考区")
        self.chk_think.setChecked(bool(f.get("thinking", True)))
        box_th.addWidget(self.chk_think)
        row_th = QHBoxLayout()
        row_th.addWidget(QLabel("思考强度"))
        self.cmb_effort = QComboBox()
        self.cmb_effort.addItem("low · 想得少，快", "low")
        self.cmb_effort.addItem("medium · 平衡", "medium")
        self.cmb_effort.addItem("high · 想得深，慢", "high")
        cur = str(f.get("thinking_effort", "medium"))
        for i in range(self.cmb_effort.count()):
            if self.cmb_effort.itemData(i) == cur:
                self.cmb_effort.setCurrentIndex(i)
        row_th.addWidget(self.cmb_effort)
        row_th.addStretch(1)
        box_th.addLayout(row_th)
        self._hint(
            box_th,
            "OpenRouter 走 reasoning.effort；DashScope / 硅基流动 / 本地 vLLM 走 enable_thinking；"
            "deepseek-reasoner、o1/o3 这类本身就是思考模型，关掉也只影响显示。\n"
            "关掉后不会再把思考内容显示出来，能省一部分输出 token。",
        )

        box_ws = self._section(outer, "联网搜索（像 DeepSeek 客户端的联网问答）")
        self.chk_web = QCheckBox("开启联网搜索：回答前先搜一遍、读几篇正文，再带 [1][2] 引用作答")
        self.chk_web.setChecked(bool(f.get("web_search", False)))
        box_ws.addWidget(self.chk_web)
        row_ws = QHBoxLayout()
        row_ws.addWidget(QLabel("每次读几篇正文"))
        self.spin_pages = QSpinBox()
        self.spin_pages.setRange(1, 5)
        self.spin_pages.setValue(int(f.get("search_pages", 3) or 3))
        self.spin_pages.setSuffix(" 篇")
        row_ws.addWidget(self.spin_pages)
        row_ws.addStretch(1)
        box_ws.addLayout(row_ws)
        self._hint(
            box_ws,
            "不需要任何搜索 API Key：中文走 360 / 百度、英文走 Bing RSS，"
            "自动挑最相关的一份结果，再把正文抽出来喂给模型。\n"
            "普通对话模式会在回答前自动搜；工作 Agent 模式里模型可以自己调 web_search 工具。",
        )

        box2 = self._section(outer, "数据在哪")
        self._hint(
            box2,
            f"配置：{cfgmod.data_dir()}\n"
            f"记忆：{'聊天记录及记忆\\user\\记忆.txt' if cfgmod.shenxun_root() else '程序目录\\memory'}\n"
            f"人设卡片：{personamod.persona_path()}\n"
            "都是纯文本 / JSON，随时可以手改或备份。",
        )
        row = QHBoxLayout()
        b_mem = QPushButton("打开记忆目录")
        b_mem.clicked.connect(self._open_memory_dir)
        b_data = QPushButton("打开配置目录")
        b_data.clicked.connect(lambda: self._open_dir(cfgmod.data_dir()))
        row.addWidget(b_mem)
        row.addWidget(b_data)
        row.addStretch(1)
        box2.addLayout(row)

        outer.addStretch(1)
        return page

    @staticmethod
    def _open_dir(path) -> None:
        try:
            os.startfile(str(path))
        except Exception as e:
            QMessageBox.warning(None, "打不开", str(e))

    def _open_memory_dir(self) -> None:
        try:
            from . import memory as mem
            self._open_dir(mem.memory_dir())
        except Exception as e:
            QMessageBox.warning(self, "打不开", str(e))

    # ------------------------------------------------------------ 4. 人设卡片
    def _page_persona(self) -> QWidget:
        page, outer = self._scroll_page()

        box = self._section(outer, "开关与称呼")
        self.chk_persona = QCheckBox("启用人设（关闭 = 中性桌面助手，不扮演任何角色）")
        self.chk_persona.setChecked(bool(self.cfg.get("use_persona", False)))
        box.addWidget(self.chk_persona)

        form = QFormLayout()
        form.setSpacing(8)
        self.ed_name = QLineEdit(self._persona.get("name", "深寻"))
        self.ed_user = QLineEdit(self._persona.get("user_name", "遐蝶"))
        self.ed_avatar = QLineEdit(self._persona.get("avatar", "深"))
        self.ed_avatar.setMaxLength(1)
        form.addRow("角色名", self.ed_name)
        form.addRow("称呼你为", self.ed_user)
        form.addRow("头像字（1 个字）", self.ed_avatar)
        box.addLayout(form)
        self._hint(box, "改了角色名 / 称呼，内置人设卡里的名字会自动替换，不会叫错人。")

        box2 = self._section(outer, "人设正文（可直接编辑）")
        self.txt_card = QPlainTextEdit()
        self.txt_card.setPlainText(self._persona.get("card") or personamod.default_card())
        self.txt_card.setStyleSheet(
            "background:#0D1626; border:1px solid #22314C; border-radius:8px;"
            "padding:8px; font-size:12px;"
        )
        self.txt_card.setMinimumHeight(240)
        box2.addWidget(self.txt_card)

        row = QHBoxLayout()
        btn_default = QPushButton("载入内置默认卡")
        btn_default.clicked.connect(lambda: self.txt_card.setPlainText(personamod.default_card()))
        btn_import = QPushButton("从 txt 导入")
        btn_import.clicked.connect(self._import_card)
        btn_export = QPushButton("导出 txt")
        btn_export.clicked.connect(self._export_card)
        btn_preview = QPushButton("预览系统提示词")
        btn_preview.clicked.connect(self._preview_prompt)
        for b in (btn_default, btn_import, btn_export, btn_preview):
            row.addWidget(b)
        row.addStretch(1)
        box2.addLayout(row)
        self._hint(box2, "卡片存在 设置里，保存后下一条消息生效；想换角色就整篇替换，不用改代码。")

        outer.addStretch(1)
        return page

    def _import_card(self) -> None:
        p, _ = QFileDialog.getOpenFileName(self, "导入人设卡", "", "文本 (*.txt *.md);;所有文件 (*.*)")
        if not p:
            return
        try:
            self.txt_card.setPlainText(Path(p).read_text(encoding="utf-8"))
        except Exception as e:
            QMessageBox.warning(self, "导入失败", str(e))

    def _export_card(self) -> None:
        p, _ = QFileDialog.getSaveFileName(self, "导出人设卡", "人设卡片.txt", "文本 (*.txt)")
        if not p:
            return
        try:
            Path(p).write_text(self.txt_card.toPlainText(), encoding="utf-8")
            QMessageBox.information(self, "已导出", p)
        except Exception as e:
            QMessageBox.warning(self, "导出失败", str(e))

    def _preview_prompt(self) -> None:
        try:
            personamod.save_persona({
                "name": self.ed_name.text().strip(),
                "user_name": self.ed_user.text().strip(),
                "avatar": self.ed_avatar.text().strip()[:1] or "深",
                "card": self.txt_card.toPlainText().strip(),
            })
            text = personamod.build_system_prompt(self.ed_ws.text().strip() or str(Path.home()), True)
        except Exception as e:
            text = f"生成失败：{e}"
        dlg = QDialog(self)
        dlg.setWindowTitle("系统提示词预览")
        dlg.resize(720, 560)
        v = QVBoxLayout(dlg)
        view = QPlainTextEdit()
        view.setReadOnly(True)
        view.setPlainText(text)
        view.setStyleSheet("background:#0D1626; font-size:12px; padding:8px;")
        v.addWidget(view, 1)
        close = QDialogButtonBox(QDialogButtonBox.Close)
        close.button(QDialogButtonBox.Close).setText("关闭")
        close.rejected.connect(dlg.reject)
        v.addWidget(close)
        dlg.exec()

    # ------------------------------------------------------------ 5. 运行环境
    def _page_runtime(self) -> QWidget:
        page, outer = self._scroll_page()
        py = cfgmod.runtime_python()
        head = QLabel(f"内置 Python：{py or '未找到 内置Python文件\\\\python.exe'}")
        head.setWordWrap(True)
        head.setStyleSheet(f"color:{TEXT}; font-size:12px;")
        outer.addWidget(head)
        self._hint(outer, "Agent 跑脚本时优先用这个自带解释器，不依赖系统 Python。绿字=已装，红字=缺。")

        self.lbl_libs = QLabel("检查中…")
        self.lbl_libs.setWordWrap(True)
        self.lbl_libs.setStyleSheet(f"color:{MUTED}; font-size:11.5px;")
        outer.addWidget(self.lbl_libs)

        self.log_runtime = QPlainTextEdit()
        self.log_runtime.setReadOnly(True)
        self.log_runtime.setStyleSheet(
            "background:#0D1626; color:#E8EEFC; font-family:Consolas,'Cascadia Mono',monospace;"
            "font-size:11px; border-radius:6px; padding:8px;"
        )
        self.log_runtime.setMinimumHeight(200)
        outer.addWidget(self.log_runtime, 1)

        row = QHBoxLayout()
        self.btn_check = QPushButton("检查运行库")
        self.btn_check.clicked.connect(self._check_libs)
        self.btn_fix = QPushButton("一键补全")
        self.btn_fix.clicked.connect(lambda: self._install(list(LIB_IMPORT.keys())))
        self.chk_mirror = QCheckBox("用清华镜像")
        self.chk_mirror.setChecked(True)
        self.ed_extra = QLineEdit()
        self.ed_extra.setPlaceholderText("额外要装的包，空格分隔，如 sympy seaborn")
        self.btn_extra = QPushButton("安装")
        self.btn_extra.clicked.connect(
            lambda: self._install([x for x in self.ed_extra.text().replace("，", " ").split() if x])
        )
        for w in (self.btn_check, self.btn_fix, self.chk_mirror, self.ed_extra, self.btn_extra):
            row.addWidget(w)
        outer.addLayout(row)

        self._runtime_lines: List[str] = []
        self._runtime_timer = None
        self._start_runtime_pump()
        if py:
            self.log_runtime.appendPlainText(f"运行时：{py}")
        self._check_libs()
        return page

    def _start_runtime_pump(self) -> None:
        from PySide6.QtCore import QTimer

        self._runtime_timer = QTimer(self)
        self._runtime_timer.setInterval(150)

        def pump() -> None:
            while self._runtime_lines:
                self.log_runtime.appendPlainText(self._runtime_lines.pop(0))

        self._runtime_timer.timeout.connect(pump)
        self._runtime_timer.start()

    def _check_libs(self) -> None:
        py = cfgmod.runtime_python()
        if not py:
            self.lbl_libs.setText(f"<span style='color:{RED}'>没找到内置运行时，跑脚本会退回系统 Python。</span>")
            self.lbl_libs.setTextFormat(Qt.RichText)
            return
        self.lbl_libs.setText("检查中…")
        self._check_result: Optional[str] = None
        mods = list(LIB_IMPORT.values())
        code = (
            "import importlib\n"
            f"mods = {mods!r}\n"
            "bad = []\n"
            "for m in mods:\n"
            "    try:\n"
            "        importlib.import_module(m)\n"
            "    except Exception:\n"
            "        bad.append(m)\n"
            "print('OK' if not bad else 'MISSING:' + ','.join(bad))\n"
        )

        def worker() -> None:
            try:
                out = subprocess.run(
                    [py, "-c", code], capture_output=True, text=True,
                    encoding="utf-8", errors="replace", timeout=120,
                    creationflags=CREATE_NO_WINDOW,
                ).stdout.strip()
            except Exception as e:
                out = f"ERR:{e}"
            self._check_result = out

        threading.Thread(target=worker, daemon=True).start()
        from PySide6.QtCore import QTimer
        QTimer.singleShot(300, self._apply_check_result)

    def _apply_check_result(self) -> None:
        res = getattr(self, "_check_result", None)
        if res is None:
            from PySide6.QtCore import QTimer
            QTimer.singleShot(300, self._apply_check_result)
            return
        if res.startswith("MISSING:"):
            missing = res.split(":", 1)[1].split(",")
            parts = []
            for pkg, mod in LIB_IMPORT.items():
                color = GREEN if mod not in missing else RED
                parts.append(f"<span style='color:{color}'>{pkg}</span>")
            self.lbl_libs.setText("已装：" + "  ".join(parts))
        elif res == "OK":
            self.lbl_libs.setText(f"<span style='color:{GREEN}'>11 个常用库全部可用。</span>")
        elif res.startswith("ERR:"):
            self.lbl_libs.setText(f"检查出错：{res[4:]}")
        else:
            self.lbl_libs.setText(res or "没有输出")
        self.lbl_libs.setTextFormat(Qt.RichText)

    def _install(self, pkgs: List[str]) -> None:
        py = cfgmod.runtime_python()
        if not py or not pkgs:
            self.lbl_libs.setText("没有内置 Python 或没填包名。")
            return
        cmd = [py, "-m", "pip", "install", "--upgrade", "--disable-pip-version-check",
               "--no-warn-script-location"] + pkgs
        if self.chk_mirror.isChecked():
            cmd += ["-i", "https://pypi.tuna.tsinghua.edu.cn/simple"]
        self.log_runtime.appendPlainText("$ pip install " + " ".join(pkgs))

        def worker() -> None:
            try:
                proc = subprocess.Popen(
                    cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                    text=True, encoding="utf-8", errors="replace",
                    creationflags=CREATE_NO_WINDOW,
                )
                for line in proc.stdout:
                    self._runtime_lines.append(line.rstrip())
                proc.wait()
                self._runtime_lines.append(f"—— 安装结束，退出码 {proc.returncode}")
            except Exception as e:
                self._runtime_lines.append(f"安装失败：{e}")

        threading.Thread(target=worker, daemon=True).start()

    # ------------------------------------------------------------ 保存
    def _on_save(self) -> None:
        ui = dict(self.cfg.get("ui") or {})
        ui.update({
            "steps": self.chk_steps.isChecked(),
            "tool_cards": self.chk_cards.isChecked(),
            "typing": self.chk_typing.isChecked(),
            "type_speed": self.spin_speed.value(),
            "stats": self.chk_stats.isChecked(),
            "extra_stream": self.chk_extra.isChecked(),
        })
        features = dict(self.cfg.get("features") or {})
        features.update({
            "memory": self.chk_mem.isChecked(),
            "projects": self.chk_proj.isChecked(),
            "screenshot": self.chk_shot.isChecked(),
            "voice": self.chk_voice.isChecked(),
            "thinking": self.chk_think.isChecked(),
            "thinking_effort": self.cmb_effort.currentData(),
            "web_search": self.chk_web.isChecked(),
            "search_pages": self.spin_pages.value(),
        })
        cloud = dict(self.cfg.get("cloud") or {})
        cloud.update({
            "base_url": self.ed_base.text().strip(),
            "api_key": self.ed_key.text().strip(),
            "model": self.cmb_model.currentText().strip(),
            "image_model": self.cmb_image.currentText().strip(),
            "asr_model": self.cmb_asr.currentText().strip(),
            "free_only": self.chk_free.isChecked(),
        })
        self.cfg.update({
            "mode": "agent" if self.chk_agent.isChecked() else "chat",
            "ui": ui,
            "features": features,
            "cloud": cloud,
            "backend": "cloud" if self.cmb_backend.currentIndex() == 1 else "local",
            "model_path": self.ed_model.text().strip(),
            "context_size": self.spin_ctx.value(),
            "threads": self.spin_threads.value(),
            "gpu_layers": self.spin_ngl.value(),
            "gpu_backend": self.cmb_gpu.currentData() or "auto",
            "port": self.spin_port.value(),
            "llama_server_path": self.ed_llama.text().strip(),
            "max_steps": self.spin_steps.value(),
            "temperature": round(self.spin_temp.value() / 10, 2),
            "max_tokens": self.spin_maxtok.value(),
            "remember_session": self.chk_session.isChecked(),
            "show_splash": self.chk_splash.isChecked(),
            "use_persona": self.chk_persona.isChecked(),
            "workspace": self.ed_ws.text().strip() or str(Path.home()),
            "persona": {
                "name": self.ed_name.text().strip() or "深寻",
                "user_name": self.ed_user.text().strip() or "遐蝶",
                "avatar": self.ed_avatar.text().strip()[:1] or "深",
                "card": self.txt_card.toPlainText().strip(),
            },
        })
        personamod.save_persona(self.cfg["persona"])
        cfgmod.save_config(self.cfg)
        self.accept()
