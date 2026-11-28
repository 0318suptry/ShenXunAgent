# -*- coding: utf-8 -*-
"""
界面层：PySide6（Qt6），做成“聊天软件”的样子。

- 遐蝶的消息靠右、蓝色气泡；深寻的消息靠左、带头像；
- 思考过程单独一块可折叠区域，实时流进来；
- 正文 token 一个字一个字往外冒；
- 工具调用 / 返回做成聊天流里的小卡片，不另开侧栏。
"""
from __future__ import annotations

import base64
import html
import io
import math
import os
import re
import subprocess
import sys
import threading
import time
import wave
from pathlib import Path
from typing import Any, Dict, List, Optional

from PySide6.QtCore import (
    QBuffer, QEvent, QIODevice, QObject, QPointF, QRectF, Qt, QTimer, Signal,
)
from PySide6.QtGui import (
    QAction, QBrush, QColor, QFont, QGuiApplication, QIcon, QImage,
    QLinearGradient, QPainter, QPainterPath, QPen, QPixmap, QRadialGradient,
)
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog,
    QFormLayout, QFrame, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QMainWindow, QMenu, QMessageBox, QPlainTextEdit, QPushButton,
    QScrollArea, QSizePolicy, QSpinBox, QSplitter, QTextBrowser, QToolButton,
    QVBoxLayout, QWidget,
)

try:  # 录音优先用 QtMultimedia；Essentials 版常常没这个模块，就用 sounddevice 兜底
    from PySide6.QtMultimedia import QAudioFormat, QAudioSource, QMediaDevices
    AUDIO_OK = True
except Exception:  # pragma: no cover
    AUDIO_OK = False

try:
    import sounddevice as _sd
    SD_OK = True
except Exception:  # pragma: no cover
    _sd = None
    SD_OK = False

AUDIO_AVAILABLE = AUDIO_OK or SD_OK

from . import config as cfgmod
from . import projects as projmod
from .settings import SettingsDialog
try:
    # 主力引擎：HuggingFace 官方 smolagents（成熟开源 Agent 框架），工具调用/步数/回填都由它负责
    from .engine_smol import SmolEngine as Agent
except Exception:  # 没装 smolagents 时退回自研循环，至少不至于打不开
    from .agent import Agent
from .llm import (
    BackendError, classify_model, detect_model_id, filter_models,
    list_remote_models, stream_chat_completion, transcribe_audio,
)
from .persona import build_system_prompt
from .server import LlamaServer

# 界面偏好（设置面板写这里，所有新气泡都按这个走）
UI_PREFS = {"typing": True, "speed": 40, "stats": True, "steps": True, "cards": True}
# 人设显示名（改人设卡后头像/名字跟着变）
PERSONA_UI = {"name": "深寻", "avatar": "深", "user_name": "遐蝶", "user_avatar": "遐"}

# ---------------- 配色 ----------------
BG = "#0A1120"
PANEL = "#101A2C"
PANEL2 = "#16233A"
ACCENT = "#4D6BFE"
ACCENT_DIM = "#35499B"
TEXT = "#E8EEFC"
MUTED = "#8EA3C8"
LINE = "#25334F"
AMBER = "#FFC857"
GREEN = "#3ED598"
RED = "#FF6B7A"
FONT = "Microsoft YaHei UI"
CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0

QSS = f"""
QWidget {{ background: {BG}; color: {TEXT}; font-family: "{FONT}"; font-size: 13px; }}
QFrame#header {{ background: {PANEL}; }}
QLabel#title {{ color: {ACCENT}; font-size: 24px; font-weight: 700; }}
QLabel#subtitle {{ color: {TEXT}; font-size: 14px; }}
QLabel#subsub {{ color: {MUTED}; font-size: 11px; }}
QLabel#chip {{ color: {MUTED}; font-size: 12px; padding: 4px 10px; border-radius: 9px;
               background: {PANEL2}; }}
QLabel#backend {{ color: {MUTED}; font-size: 11px; }}
QLabel#hint {{ color: {MUTED}; font-size: 11px; }}
QPushButton {{ background: {PANEL2}; color: {TEXT}; border: none; border-radius: 6px;
               padding: 7px 14px; font-size: 12px; }}
QPushButton:hover {{ background: #1E2E4C; }}
QPushButton:pressed {{ background: {ACCENT_DIM}; }}
QPushButton:disabled {{ color: #5A6C8C; background: #131C2C; }}
QPushButton#primary {{ background: {ACCENT}; color: #FFFFFF; font-weight: 600; }}
QPushButton#primary:hover {{ background: #5F7BFF; }}
QPushButton#primary:disabled {{ background: {ACCENT_DIM}; color: #C9D4F5; }}
QToolButton {{ color: {MUTED}; border: none; background: transparent; font-size: 11px;
               padding: 2px 0; text-align: left; }}
QToolButton:hover {{ color: #9FB4FF; }}
QPlainTextEdit#input {{
    background: {PANEL2}; border: 1px solid #22314C; border-radius: 8px;
    color: {TEXT}; padding: 6px; selection-background-color: {ACCENT_DIM};
}}
QFrame#inputbar {{ background: {PANEL2}; border-radius: 10px; }}
QFrame#userBubble {{ background: {ACCENT}; border-radius: 12px; }}
QFrame#attachChip {{ background: #16233A; border: 1px solid #24334F; border-radius: 8px; }}
QToolButton#plus {{ background:{PANEL2}; color:{TEXT}; border:1px solid #24334F;
                    border-radius:16px; font-size:19px; font-weight:600; padding:0 0 3px 0; }}
QToolButton#plus:hover {{ background:#1E2E4C; color:#9FB4FF; }}
QToolButton#mic {{ background:{PANEL2}; color:{MUTED}; border:1px solid #24334F;
                   border-radius:16px; font-size:15px; }}
QToolButton#mic:hover {{ color:#9FB4FF; }}
QToolButton#mic:checked {{ background:{RED}; color:#FFFFFF; border-color:{RED}; }}
QFrame#userBubble {{ background: {ACCENT}; border-radius: 12px; }}
QFrame#toolCard {{ background: {PANEL2}; border-radius: 8px; }}
QScrollArea {{ background: {BG}; border: none; }}
QWidget#chatbox {{ background: {BG}; }}
QStatusBar {{ background: {PANEL}; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: #24334F; border-radius: 5px; min-height: 24px; }}
QScrollBar::handle:vertical:hover {{ background: {ACCENT_DIM}; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0px; }}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: transparent; }}
QDialog {{ background: {PANEL}; }}
QLineEdit, QSpinBox, QComboBox {{
    background: {PANEL2}; border: 1px solid #22314C; border-radius: 6px;
    color: {TEXT}; padding: 6px; min-height: 20px;
}}
QComboBox QAbstractItemView {{ background: {PANEL2}; color: {TEXT}; selection-background-color: {ACCENT_DIM}; }}
"""


# ================================================================ 聊天气泡组件
class Avatar(QLabel):
    """圆头像：用户「遐」，深寻「深」。"""

    def __init__(self, char: str, fg: str, bg: str):
        super().__init__(char)
        self.setFixedSize(32, 32)
        self.setAlignment(Qt.AlignCenter)
        self.setStyleSheet(
            f"background:{bg}; color:{fg}; border-radius:16px; font-size:13px; font-weight:700;"
        )


class UserMessage(QWidget):
    """遐蝶的消息：靠右、蓝色气泡。附图直接贴在气泡里。"""

    def __init__(self, text: str, images: Optional[List[str]] = None):
        super().__init__()
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        lay.addStretch(1)

        bubble = QFrame()
        bubble.setObjectName("userBubble")
        bl = QVBoxLayout(bubble)
        bl.setContentsMargins(14, 9, 14, 9)
        bl.setSpacing(6)
        self.label = QLabel(text)
        self.label.setWordWrap(True)
        self.label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.label.setStyleSheet("color:#FFFFFF; font-size:13.5px; background:transparent;")
        bl.addWidget(self.label)

        for path in (images or []):
            pm = QPixmap(path)
            if pm.isNull():
                continue
            lb = QLabel()
            lb.setPixmap(pm.scaled(240, 170, Qt.KeepAspectRatio, Qt.SmoothTransformation))
            lb.setStyleSheet("background:transparent; border-radius:8px;")
            bl.addWidget(lb)

        lay.addWidget(bubble, 0, Qt.AlignTop)

        lay.addWidget(Avatar(PERSONA_UI.get("user_avatar") or "遐", "#C9D6FF", "#2B3A5C"), 0, Qt.AlignTop)

    def set_max_width(self, width: int) -> None:
        self.label.setMaximumWidth(max(260, int(width * 0.74)))


class AssistantMessage(QWidget):
    """深寻的消息：靠左、头像 + 可折叠思考块 + 正文（流式写入）。"""

    def __init__(self, static: bool = False):
        super().__init__()
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)

        lay.addWidget(Avatar(PERSONA_UI.get("avatar") or "深", "#9FB4FF", "#16233A"), 0, Qt.AlignTop)

        col = QVBoxLayout()
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(3)

        self.name = QLabel(PERSONA_UI.get("name") or "深寻")
        self.name.setStyleSheet(f"color:{ACCENT}; font-size:11px; font-weight:600; background:transparent;")
        col.addWidget(self.name)

        # ---- 思考过程 ----
        self.think_box = QWidget()
        self.think_box.setStyleSheet("background:transparent;")
        tv = QVBoxLayout(self.think_box)
        tv.setContentsMargins(0, 0, 0, 0)
        tv.setSpacing(2)
        self.think_btn = QToolButton()
        self.think_btn.setText("💭 思考中…")
        self.think_btn.setCheckable(True)
        self.think_btn.setChecked(True)
        self.think_btn.setCursor(Qt.PointingHandCursor)
        tv.addWidget(self.think_btn, 0, Qt.AlignLeft)
        self.think_label = QLabel("")
        self.think_label.setWordWrap(True)
        self.think_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.think_label.setStyleSheet(
            f"color:{MUTED}; font-size:11.5px; background:#0D1626;"
            f"border-left:2px solid {ACCENT_DIM}; border-radius:4px; padding:7px;"
        )
        tv.addWidget(self.think_label)
        self.think_box.setVisible(False)
        col.addWidget(self.think_box)

        # ---- 正文 ----
        self.body = QLabel("")
        self.body.setWordWrap(True)
        self.body.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.body.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Minimum)
        self.body.setStyleSheet(f"color:{TEXT}; font-size:13.5px; background:transparent;")
        col.addWidget(self.body)

        # ---- 吐字速度 ----
        self.stats = QLabel("")
        self.stats.setStyleSheet(f"color:{MUTED}; font-size:10.5px; background:transparent;")
        self.stats.setVisible(False)
        col.addWidget(self.stats)

        lay.addLayout(col, 1)
        lay.addStretch(1)

        self._reasoning = ""
        self._content = ""
        self.streaming = True
        self._t0: Optional[float] = None
        self._tokens = 0
        self._last_stats = 0.0
        # 逐字吐字：模型给的是整块还是碎片都没关系，先进缓冲区，再由定时器匀速吐出来
        self._pend_reason = ""
        self._pend_body = ""
        self._finishing = False
        self._finish_total = 0
        self._type_done = None
        self._cps = max(2.0, float(UI_PREFS.get("speed", 40)))   # 每秒吐几个字，设置里可调
        self._acc = 0.0                                          # 攒够一整字才吐，速度再快也不会掉字
        self._last_tick = 0.0
        self._pause_until = 0.0                                  # 标点处的自然停顿
        self._show_stats = bool(UI_PREFS.get("stats", True))
        self._typing = bool(UI_PREFS.get("typing", True)) and not static
        self._typer = QTimer(self)
        self._typer.setInterval(16)
        self._typer.timeout.connect(self._type_tick)
        self.think_btn.toggled.connect(self._on_toggle)

    # ---- 速度统计（按实际吐出的字数算，比 token 计数更贴近观感） ----
    def _on_token(self, n: int = 1) -> None:
        now = time.monotonic()
        if self._t0 is None:
            self._t0 = now
        self._tokens += n
        if now - self._last_stats >= 0.12 and self._show_stats:
            self._last_stats = now
            el = max(0.05, now - self._t0)
            self.stats.setText(
                f"⚡ {self._tokens} 字 · {el:0.1f}s · ≈{self._tokens / el:0.1f} 字/s"
            )
            self.stats.setVisible(True)

    # ---- 思考区折叠 ----
    def _on_toggle(self, on: bool) -> None:
        self.think_label.setVisible(on)
        if self._reasoning:
            if on:
                self.think_btn.setText("💭 思考中…" if self.streaming else "💭 思考过程")
            else:
                self.think_btn.setText("💭 已思考（点击展开）")

    def add_reasoning(self, text: str) -> None:
        if not text:
            return
        self.think_box.setVisible(True)
        if not self._reasoning and not self._pend_reason:
            self.think_btn.setChecked(True)
            self.think_label.setVisible(True)
        if not self._typing:
            self._reasoning += text
            self._on_token(len(text))
            self.think_label.setText(self._reasoning[:4000])
            return
        self._pend_reason += text
        self._start_typer()

    def add_content(self, text: str) -> None:
        if not text:
            return
        # 正文开始出现时，把思考过程自动收起来，让回答更清爽
        if not self._content and not self._pend_body and self._reasoning:
            self.think_btn.setChecked(False)
            self.think_btn.setText("💭 已思考（点击展开）")
        if not self._typing:
            self._content += text
            self._on_token(len(text))
            self.body.setText(self._content + "▍")
            return
        self._pend_body += text
        self._start_typer()

    def type_out(self, text: str, on_done=None) -> None:
        """模型一次性返回整段：覆盖正文，用同一个匀速吐字管线补出来。"""
        self._content = ""
        self._reasoning = ""
        self._pend_reason = ""
        self._pend_body = text or ""
        self._type_done = on_done
        self._finishing = True
        self._acc = 0.0
        self._pause_until = 0.0
        if not self._typing:
            self._content = self._pend_body
            self._pend_body = ""
            self._finalize()
            return
        self.body.setText("")
        self._start_typer()

    # ---- 吐字管线：所有文字先进缓冲区，定时器按「字/秒」匀速放出来 ----
    def _start_typer(self) -> None:
        if not self._typer.isActive():
            self._last_tick = 0.0
            self._typer.start()

    def set_typing(self, enabled: bool, speed: float = 40) -> None:
        """设置里关掉逐字后，直接整块显示，不再有打字延迟。"""
        self._cps = max(2.0, float(speed))
        if not enabled:
            self._typer.stop()
            if self._pend_reason:
                self._reasoning += self._pend_reason
                self._pend_reason = ""
                self.think_label.setText(self._reasoning[:4000])
            if self._pend_body:
                self._content += self._pend_body
                self._pend_body = ""
                self.body.setText(self._content)

    def _type_tick(self) -> None:
        now = time.monotonic()
        dt = now - self._last_tick if self._last_tick else 0.016
        self._last_tick = now
        if now < self._pause_until:      # 标点停顿，读起来有呼吸感
            return
        cps = self._cps
        backlog = len(self._pend_reason) + len(self._pend_body)
        if backlog > 3000:
            cps *= 4.0
        elif backlog > 1200:
            cps *= 2.5
        elif backlog > 400:
            cps *= 1.5
        # 上游已说完、还剩一坨没吐：按"收尾总量"定速，保证最多 4.5 秒吐完
        if self._finishing and self._finish_total:
            cps = max(cps, self._finish_total / 4.5)
        self._fast = cps > self._cps * 1.6
        self._acc += cps * min(dt, 0.30)
        budget = int(self._acc)
        if budget <= 0:
            return
        moved = 0
        # 思考区先吐（它一般来得更早），正文紧随其后
        if self._pend_reason and budget > 0:
            chunk = self._take_chunk(self._pend_reason, budget, now)
            self._reasoning += chunk
            self._pend_reason = self._pend_reason[len(chunk):]
            moved += len(chunk)
            budget -= len(chunk)
            shown = self._reasoning
            if len(shown) > 4000:
                shown = shown[:4000] + "\n…（思考过长，已截断显示）"
            self.think_label.setText(shown)
        if self._pend_body and budget > 0:
            chunk = self._take_chunk(self._pend_body, budget, now)
            self._content += chunk
            self._pend_body = self._pend_body[len(chunk):]
            moved += len(chunk)
            self.body.setText(self._content + "▍")
        if moved:
            self._acc = max(0.0, self._acc - moved)
            self._on_token(moved)
        if not self._pend_reason and not self._pend_body:
            self._typer.stop()
            if self._finishing:
                self._finishing = False
                self._finalize()

    def _take_chunk(self, buf: str, budget: int, now: float) -> str:
        """取最多 budget 个字；吃到标点就收口，并记一个停顿。"""
        i = 0
        limit = min(budget, len(buf))
        heavy = 1.0 if getattr(self, "_fast", False) else 2.6
        while i < limit:
            ch = buf[i]
            i += 1
            if ch in "。！？!?\n":
                self._pause_until = now + 0.05 * heavy
                break
            if ch in "，、；：,;:":
                self._pause_until = now + 0.025 * heavy
                break
        return buf[:i]

    def flush(self) -> None:
        """立刻把剩下的全放出来（中断/异常时用，避免有字被憋住）。"""
        self._typer.stop()
        self._reasoning += self._pend_reason
        self._pend_reason = ""
        self._content += self._pend_body
        self._pend_body = ""
        if self._reasoning:
            self.think_label.setText(self._reasoning[:4000])
        self.body.setText(self._content)
        self._finishing = False
        self._finalize()

    def finish(self) -> None:
        """上游说完了，但缓冲区里可能还有字没吐：交给管线按速度吐完再收尾。"""
        self.streaming = False
        if self._typing and (self._pend_reason or self._pend_body):
            self._finishing = True
            self._finish_total = len(self._pend_reason) + len(self._pend_body)
            self._start_typer()
            return
        self._finalize()

    def _finalize(self) -> None:
        self.streaming = False
        self._acc = 0.0
        self._last_tick = 0.0
        self._pause_until = 0.0
        self.body.setText(self._content)
        if self._t0 is not None and self._tokens and self._show_stats:
            el = max(0.05, time.monotonic() - self._t0)
            self.stats.setText(
                f"⚡ 共 {self._tokens} 字 · {el:0.1f}s · ≈{self._tokens / el:0.1f} 字/s"
            )
            self.stats.setVisible(True)
        if self._reasoning:
            self.think_btn.setText(
                "💭 思考过程" if self.think_btn.isChecked() else "💭 已思考（点击展开）"
            )
        self.think_box.setVisible(bool(self._reasoning))
        cb = self._type_done
        self._type_done = None
        if cb:
            cb()

    def mousePressEvent(self, event) -> None:
        """正在吐字时点一下气泡＝直接看全文，不用干等。"""
        if self._typer.isActive():
            self.flush()
        super().mousePressEvent(event)

    def set_error(self, text: str) -> None:
        self._content = text
        self.body.setText(text)
        self.body.setStyleSheet(f"color:{RED}; font-size:13px; background:transparent;")
        self.streaming = False

    def is_empty(self) -> bool:
        return not self._content.strip() and not self._reasoning.strip()

    def set_max_width(self, width: int) -> None:
        w = max(280, int(width * 0.82))
        self.body.setMaximumWidth(w)
        self.think_label.setMaximumWidth(w)


class ToolCard(QFrame):
    """工具调用小卡片：调了什么、参数、返回了什么。"""

    def __init__(self, name: str, detail: str):
        super().__init__()
        self.setObjectName("toolCard")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 8, 12, 8)
        lay.setSpacing(3)

        head = QLabel(f"🔧 调用工具 · {name}")
        head.setStyleSheet(f"color:{AMBER}; font-size:11.5px; font-weight:600; background:transparent;")
        lay.addWidget(head)

        self.detail = QLabel(detail or "")
        self.detail.setWordWrap(True)
        self.detail.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.detail.setStyleSheet(f"color:{MUTED}; font-size:11px; background:transparent;")
        lay.addWidget(self.detail)

        self.result = QLabel("执行中…")
        self.result.setWordWrap(True)
        self.result.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.result.setStyleSheet(f"color:#AFC0DE; font-size:11px; background:transparent;")
        lay.addWidget(self.result)

        # 长的工具返回默认只露前几行，想看全的点开，别让聊天流被一坨日志淹没
        self._full = ""
        self.more = QToolButton()
        self.more.setText("展开返回内容")
        self.more.setCheckable(True)
        self.more.setCursor(Qt.PointingHandCursor)
        self.more.setVisible(False)
        self.more.toggled.connect(self._toggle)
        lay.addWidget(self.more, 0, Qt.AlignLeft)

    @staticmethod
    def _short(text: str, max_chars: int = 260, max_lines: int = 6) -> str:
        lines = (text or "").splitlines()
        out = "\n".join(lines[:max_lines])
        if len(out) > max_chars:
            out = out[:max_chars]
        if out != (text or ""):
            out += f"\n…（共 {len(text)} 字符，点「展开返回内容」看全部）"
        return out

    def _toggle(self, on: bool) -> None:
        self.result.setText("↳ " + (self._full if on else self._short(self._full)))
        self.more.setText("收起返回内容" if on else "展开返回内容")

    def set_result(self, text: str, error: bool = False) -> None:
        self._full = text or ""
        collapsed = len(self._full.splitlines()) > 6 or len(self._full) > 260
        self.more.setVisible(collapsed)
        self.more.setChecked(False)
        self.result.setText("↳ " + self._short(self._full))
        if error:
            self.result.setStyleSheet(f"color:{RED}; font-size:11px; background:transparent;")

    def set_max_width(self, width: int) -> None:
        self.detail.setMaximumWidth(max(260, int(width * 0.8)))
        self.result.setMaximumWidth(max(260, int(width * 0.8)))

    def add_image(self, path: str) -> None:
        """图像模型生成的图，直接贴在卡片里。"""
        pm = QPixmap(path)
        if pm.isNull():
            return
        pic = QLabel()
        pic.setPixmap(pm.scaledToWidth(min(360, pm.width()), Qt.SmoothTransformation))
        pic.setStyleSheet("background:transparent;")
        self.layout().addWidget(pic)


class SearchResultsDialog(QDialog):
    """把这次联网搜到的东西摊开：标题、链接、摘要、正文节选。"""

    def __init__(self, data: Dict[str, Any], parent=None):
        super().__init__(parent)
        self.setWindowTitle("联网搜索详情")
        self.resize(820, 640)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(8)

        q = str(data.get("query") or "")
        head = QLabel(f"搜索词：{q}　·　检索时间 {data.get('at', '')}")
        head.setStyleSheet(f"color:{MUTED}; font-size:12px;")
        head.setWordWrap(True)
        lay.addWidget(head)

        view = QTextBrowser()
        view.setOpenExternalLinks(True)
        view.setStyleSheet(
            f"QTextBrowser {{ background:{PANEL2}; color:{TEXT}; border:1px solid {LINE};"
            f" border-radius:8px; padding:8px; font-size:13px; }}"
        )
        view.setHtml(_search_html(data))
        lay.addWidget(view, 1)

        btns = QDialogButtonBox(QDialogButtonBox.Close)
        btns.button(QDialogButtonBox.Close).setText("关掉")
        btns.rejected.connect(self.reject)
        lay.addWidget(btns)


def _search_html(data: Dict[str, Any]) -> str:
    """拼成深色可读的 HTML，链接点了用系统浏览器打开。"""
    esc = html.escape
    parts = ['<div style="font-family:Microsoft YaHei; line-height:1.7;">']
    res = data.get("results") or []
    parts.append(f"<h3 style='color:{ACCENT}; margin:0 0 8px 0;'>搜到的 {len(res)} 条结果</h3>")
    for i, it in enumerate(res, 1):
        title = esc(str(it.get("title") or "（无标题）"))
        url = str(it.get("url") or "")
        snip = esc(str(it.get("snippet") or "")[:300])
        parts.append(
            f"<p style='margin:0 0 12px 0;'><b style='color:{TEXT};'>[{i}] {title}</b><br>"
            f"<a href='{esc(url)}' style='color:{ACCENT};'>{esc(url)}</a><br>"
            f"<span style='color:{MUTED};'>{snip}</span></p>"
        )
    pages = data.get("pages") or []
    if pages:
        parts.append(f"<hr><h3 style='color:{ACCENT}; margin:8px 0;'>读到的正文节选（{len(pages)} 篇）</h3>")
        for pg in pages:
            body = esc(str(pg.get("text") or ""))
            link = esc(str(pg.get("url") or ""))
            parts.append(
                f"<p style='margin:0 0 6px 0;'><b>{esc(str(pg.get('title') or ''))}</b>"
                f"　<a href='{link}' style='color:{ACCENT};'>原文</a></p>"
                f"<pre style='white-space:pre-wrap; color:#C9D6EF; background:#101A2C;"
                f" padding:10px; border-radius:6px; font-size:12px;'>{body}</pre>"
            )
    parts.append("</div>")
    return "".join(parts)


class SearchLine(QWidget):
    """聊天流里的“联网搜索”一行：摘要 + 一个能点开看详情的按钮。"""

    def __init__(self, text: str, data: Dict[str, Any]):
        super().__init__()
        self._data = data
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(2)
        self.lbl = QLabel(text)
        self.lbl.setAlignment(Qt.AlignCenter)
        self.lbl.setWordWrap(True)
        self.lbl.setStyleSheet(f"color:{MUTED}; font-size:11px; background:transparent;")
        lay.addWidget(self.lbl)

        n = len(data.get("results") or [])
        btn = QPushButton(f"🔍 查看搜到的 {n} 条结果" if n else "🔍 查看搜索详情")
        btn.setCursor(Qt.PointingHandCursor)
        btn.setStyleSheet(
            f"QPushButton {{ color:{ACCENT}; background:transparent; border:none;"
            f" font-size:11px; padding:2px 8px; }}"
            f"QPushButton:hover {{ color:{TEXT}; text-decoration:underline; }}"
        )
        btn.clicked.connect(lambda: SearchResultsDialog(self._data, self).exec())
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.addStretch(1)
        row.addWidget(btn)
        row.addStretch(1)
        lay.addLayout(row)

    def set_max_width(self, width: int) -> None:
        self.setMaximumWidth(max(300, int(width * 0.9)))


class SystemLine(QLabel):
    """居中灰字：步数、提示。"""

    def __init__(self, text: str):
        super().__init__(text)
        self.setAlignment(Qt.AlignCenter)
        self.setWordWrap(True)
        self.setStyleSheet(f"color:{MUTED}; font-size:11px; background:transparent;")

    def set_max_width(self, width: int) -> None:
        self.setMaximumWidth(max(300, int(width * 0.9)))


# ================================================================ 聊天区
class ChatView(QScrollArea):
    """整块聊天流，所有气泡按时间顺序排下去，自动滚到底。"""

    def __init__(self):
        super().__init__()
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setStyleSheet(f"QScrollArea {{ background:{BG}; border:none; }}")

        self.box = QWidget()
        self.box.setObjectName("chatbox")
        self.lay = QVBoxLayout(self.box)
        self.lay.setContentsMargins(26, 16, 26, 18)
        self.lay.setSpacing(12)
        self.lay.addStretch(1)
        self.setWidget(self.box)

        self.items: list[QWidget] = []
        # 自动跟随：只要用户没自己往上翻，就一直贴着底部滚
        self._follow = True
        self.verticalScrollBar().valueChanged.connect(self._on_value)
        self.verticalScrollBar().rangeChanged.connect(self._on_range)

    def _on_value(self, value: int) -> None:
        bar = self.verticalScrollBar()
        self._follow = value >= bar.maximum() - 40

    def _on_range(self, _min: int, _max: int) -> None:
        if self._follow:
            self.verticalScrollBar().setValue(_max)

    def _insert(self, w: QWidget) -> None:
        self.lay.insertWidget(self.lay.count() - 1, w)
        self.items.append(w)
        self._apply_width(w)
        self.scroll_bottom()

    def add_user(self, text: str, images: Optional[List[str]] = None) -> UserMessage:
        w = UserMessage(text, images)
        self._insert(w)
        return w

    def add_assistant(self) -> AssistantMessage:
        w = AssistantMessage()
        self._insert(w)
        return w

    def add_assistant_static(self, text: str) -> AssistantMessage:
        w = AssistantMessage(static=True)
        w.add_content(text)
        w.finish()
        self._insert(w)
        return w

    def add_error(self, text: str) -> AssistantMessage:
        w = AssistantMessage()
        w.set_error("⚠ " + text)
        self._insert(w)
        return w

    def add_system(self, text: str) -> SystemLine:
        w = SystemLine(text)
        self._insert(w)
        return w

    def add_search_info(self, text: str, data: Dict[str, Any]) -> SearchLine:
        w = SearchLine(text, data)
        self._insert(w)
        return w

    def add_tool(self, name: str, detail: str) -> ToolCard:
        w = ToolCard(name, detail)
        self._insert(w)
        return w

    def remove(self, w: QWidget) -> None:
        if w in self.items:
            self.items.remove(w)
        self.lay.removeWidget(w)
        w.setParent(None)
        w.deleteLater()

    def clear_all(self) -> None:
        for w in list(self.items):
            self.remove(w)

    def scroll_bottom(self) -> None:
        self._follow = True
        # 等布局算完高度再滚，不然拿到的还是旧的 maximum
        QTimer.singleShot(0, self._to_bottom)

    def _to_bottom(self) -> None:
        bar = self.verticalScrollBar()
        bar.setValue(bar.maximum())

    def _apply_width(self, w: QWidget) -> None:
        setter = getattr(w, "set_max_width", None)
        if setter:
            setter(max(360, int(self.viewport().width() * 0.86)))

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        for w in self.items:
            self._apply_width(w)


# ================================================================ 主窗口
# ================================================================ 资源路径
def resource_path(rel: str) -> str:
    """开发时从项目目录取，打包后从 PyInstaller 的解压目录取。"""
    base = getattr(sys, "_MEIPASS", None)
    if base:
        p = Path(base) / rel
        if p.exists():
            return str(p)
    return str(Path(__file__).resolve().parent.parent / rel)


def app_icon() -> QIcon:
    return QIcon(resource_path("assets/icon.ico"))


class _LegacySplash(QWidget):
    """
    旧版纯绘制徽标动效，留着当备用（当前实际用的是 app/splash.py 里的逐帧白鲸版）。
    """

    W, H = 620, 440

    def __init__(self, parent=None):
        super().__init__(None, Qt.SplashScreen | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setFixedSize(self.W, self.H)
        self._phase = 0.0
        self._pct = 0.0
        self._caption = "正在唤醒深寻…"
        self._indeterminate = True
        self._t0 = time.time()
        self._done = False
        self._timer = QTimer(self)
        self._timer.setInterval(30)
        self._timer.timeout.connect(self._tick)

    # ------------------------------------------------ 控制
    def start(self, caption: str = "正在唤醒深寻…", indeterminate: bool = True) -> None:
        self._caption = caption
        self._indeterminate = indeterminate
        self._pct = 0.0
        self._t0 = time.time()
        self._done = False
        self._center_on_screen()
        self.show()
        self.raise_()
        self._timer.start()
        QApplication.processEvents()

    def _center_on_screen(self) -> None:
        g = QGuiApplication.primaryScreen().availableGeometry()
        self.move(g.center().x() - self.width() // 2, g.center().y() - self.height() // 2)

    def _tick(self) -> None:
        self._phase += 0.03
        if not self._done and self._indeterminate:
            elapsed = time.time() - self._t0
            # llama-server 不吐加载进度，按耗时做渐近估算，最多爬到 90%
            self._pct = max(self._pct, 90.0 * (1 - 2.7182818 ** (-elapsed / 6.0)))
        self.update()

    def set_caption(self, caption: str) -> None:
        self._caption = caption
        self.update()

    def set_done(self) -> None:
        self._done = True
        self._pct = 100.0
        self.update()

    def finish(self, _win=None) -> None:
        self._timer.stop()
        self.hide()
        self.close()

    # ------------------------------------------------ 绘制
    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)

        # 外层深色底
        bg = QRadialGradient(QPointF(self.W / 2, 150), 420)
        bg.setColorAt(0.0, QColor("#07182F"))
        bg.setColorAt(0.75, QColor("#02060D"))
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(bg))
        p.drawRoundedRect(QRectF(0, 0, self.W, self.H), 20, 20)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(255, 255, 255, 22), 1))
        p.drawRoundedRect(QRectF(0.5, 0.5, self.W - 1, self.H - 1), 20, 20)

        cx, cy = self.W / 2, 26 + 130
        card = QRectF(cx - 130, 26, 260, 260)

        # 徽标底盘
        g = QLinearGradient(card.topLeft(), card.bottomRight())
        g.setColorAt(0.0, QColor("#0B2A4D"))
        g.setColorAt(1.0, QColor("#05142B"))
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(g))
        p.drawRoundedRect(card, 45, 45)

        # 内环
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(120, 217, 236, 52), 2))
        p.drawEllipse(QPointF(cx, cy), 100, 100)

        # 旋转星轨
        p.save()
        p.translate(cx, cy)
        p.rotate(self._phase * 24.0)  # ≈15 秒转一圈
        p.setPen(QPen(QColor(120, 217, 236, 120), 1, Qt.DashLine))
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(QPointF(0, 0), 110, 110)
        for dot_y in (-110, 110):
            glow = QRadialGradient(QPointF(0, dot_y), 12)
            glow.setColorAt(0.0, QColor(120, 217, 236, 220))
            glow.setColorAt(1.0, QColor(120, 217, 236, 0))
            p.setPen(Qt.NoPen)
            p.setBrush(QBrush(glow))
            p.drawEllipse(QPointF(0, dot_y), 12, 12)
            p.setBrush(QColor("#78D9EC"))
            p.drawEllipse(QPointF(0, dot_y), 3.2, 3.2)
        p.restore()

        # 脉冲光晕
        pulse = 0.5 + 0.4 * (1 + math.sin(self._phase * 2.0)) / 2
        halo = QRadialGradient(QPointF(cx, cy + 8), 60)
        halo.setColorAt(0.0, QColor(77, 107, 254, int(200 * pulse)))
        halo.setColorAt(0.45, QColor(77, 107, 254, int(90 * pulse)))
        halo.setColorAt(1.0, QColor(77, 107, 254, 0))
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(halo))
        p.drawEllipse(QPointF(cx, cy + 8), 60, 60)

        # 鲸尾
        tail = QPainterPath()
        tail.moveTo(50, 85)
        tail.cubicTo(35, 70, 10, 45, 25, 25)
        tail.cubicTo(35, 10, 55, 15, 50, 40)
        tail.cubicTo(45, 15, 65, 10, 75, 25)
        tail.cubicTo(90, 45, 65, 70, 50, 85)
        tail.closeSubpath()
        s = 0.92
        p.save()
        p.translate(cx - 50 * s, cy - 50 * s)
        p.scale(s, s)
        tg = QLinearGradient(QPointF(0, 0), QPointF(100, 100))
        tg.setColorAt(0.0, QColor("#78D9EC"))
        tg.setColorAt(0.5, QColor("#4D6BFE"))
        tg.setColorAt(1.0, QColor("#B3E5FC"))
        p.setBrush(QBrush(tg))
        p.setPen(QPen(QColor(179, 229, 252, 90), 1.2))
        p.drawPath(tail)
        p.restore()

        # 代码括号
        bf = QFont("Consolas", 40, QFont.Bold)
        p.setFont(bf)
        p.setPen(QColor(120, 217, 236, 180))
        p.drawText(QRectF(card.left() + 8, cy - 50, 60, 100), Qt.AlignCenter, "<")
        p.drawText(QRectF(card.right() - 68, cy - 50, 60, 100), Qt.AlignCenter, ">")

        # 说明文字
        p.setFont(QFont(FONT, 11, QFont.DemiBold))
        p.setPen(QColor("#E8EEFC"))
        elapsed = time.time() - self._t0
        caption = self._caption
        if self._indeterminate and not self._done:
            caption = f"{caption}  {elapsed:0.0f}s"
        p.drawText(QRectF(0, 306, self.W, 26), Qt.AlignCenter, caption)

        # 进度条
        track = QRectF(160, 346, 300, 10)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#16233A"))
        p.drawRoundedRect(track, 5, 5)
        w = max(6.0, track.width() * self._pct / 100.0)
        if self._done:
            fill = QLinearGradient(track.topLeft(), track.topRight())
            fill.setColorAt(0.0, QColor("#4D6BFE"))
            fill.setColorAt(1.0, QColor("#78D9EC"))
            p.setBrush(QBrush(fill))
            p.drawRoundedRect(QRectF(track.left(), track.top(), w, track.height()), 5, 5)
        else:
            fill = QLinearGradient(track.topLeft(), QPointF(track.left() + w, track.top()))
            fill.setColorAt(0.0, QColor("#35499B"))
            fill.setColorAt(1.0, QColor("#78D9EC"))
            p.setBrush(QBrush(fill))
            p.drawRoundedRect(QRectF(track.left(), track.top(), w, track.height()), 5, 5)
            # 流光
            shimmer = track.left() + (track.width() * ((self._phase * 60) % 100) / 100)
            if shimmer < track.left() + w:
                p.setBrush(QColor(255, 255, 255, 70))
                p.drawRoundedRect(QRectF(shimmer, track.top(), 16, track.height()), 5, 5)

        p.setFont(QFont(FONT, 9))
        p.setPen(QColor("#8EA3C8"))
        p.drawText(QRectF(468, 340, 60, 22), Qt.AlignLeft, f"{int(self._pct)}%")
        p.drawText(QRectF(0, 382, self.W, 20), Qt.AlignCenter,
                   "ShenXun Agent · 深海鲸灵 · 本地 GGUF / 云端 API")


from .splash import Splash  # noqa: E402  逐帧白鲸开屏动画（带计时与进度条）


class Bridge(QObject):
    """工作线程 -> 主线程的唯一通道。Qt 信号跨线程自动排队，安全。"""

    event = Signal(str, str, object)


class App(QMainWindow):
    def __init__(self):
        super().__init__()
        cfgmod.ensure_layout()          # exe 单飞时按「深寻」格式自建骨架（最先建 记忆/user）
        self.cfg: Dict[str, Any] = cfgmod.load_config()
        self.server = LlamaServer()
        self.bridge = Bridge()
        self.bridge.event.connect(self._on_event)
        self.agent = Agent(self.cfg, lambda k, t, m: self.bridge.event.emit(k, t, m))
        self.busy = False
        self.current: Optional[AssistantMessage] = None
        self.cards: Dict[str, ToolCard] = {}
        self.attachments: List[Dict[str, Any]] = []   # [{"path":..., "kind":"image", "chip":...}]
        self.splash: Optional[Splash] = None
        self._rec_src = None
        self._rec_io = None
        self._rec_fmt = None
        self._rec_buf = bytearray()
        self._sd_stream = None
        self._sd_buf = bytearray()
        self._last_event = time.time()
        self._wait_notified = False

        self.setWindowTitle("深寻 · ShenXun Agent（本机版）")
        self.setWindowIcon(app_icon())
        self.resize(1120, 800)
        self.setMinimumSize(880, 620)

        self._build()
        self._apply_ui_from_cfg()
        self._sync_persona_btn()
        self._restore_session()
        self._refresh_backend()
        self.statusBar().showMessage("就绪")

        # 等待模型时的看门狗：不再让界面一声不吭地干等
        self._wd = QTimer(self)
        self._wd.setInterval(2000)
        self._wd.timeout.connect(self._watchdog)
        self._wd.start()

    def _watchdog(self) -> None:
        if not self.busy:
            return
        el = int(time.time() - self._last_event)
        if el >= 8:
            self._set_chip(f"等待响应 {el}s", AMBER)
            self.statusBar().showMessage(f"已等待模型 {el} 秒…（可点中断）")
        if el >= 60 and not self._wait_notified:
            self._wait_notified = True
            self.chat.add_system(
                f"已经 {el} 秒没收到模型任何响应。常见原因：免费模型池限流/排队、网络抖动、本地模型太慢。"
                "可以点「中断」重发，或换个模型。"
            )

    # ============================================================ 布局
    def _build(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        rootbox = QVBoxLayout(central)
        rootbox.setContentsMargins(0, 0, 0, 0)
        rootbox.setSpacing(0)

        rootbox.addWidget(self._header())
        rootbox.addWidget(self._toolbar())

        self.chat = ChatView()
        split = QSplitter(Qt.Horizontal)
        split.setChildrenCollapsible(False)
        self.sidebar = self._project_panel()
        split.addWidget(self.sidebar)
        split.addWidget(self.chat)
        split.setSizes([238, 880])
        split.setHandleWidth(1)
        rootbox.addWidget(split, 1)

        rootbox.addWidget(self._input_bar())

    # ---------------------------------------------------------- 项目栏
    def _project_panel(self) -> QWidget:
        panel = QFrame()
        panel.setObjectName("sidebar")
        panel.setFixedWidth(238)
        panel.setStyleSheet("QFrame#sidebar{background:#0B1220; border-right:1px solid #243450;}")
        lay = QVBoxLayout(panel)
        lay.setContentsMargins(12, 14, 10, 12)
        lay.setSpacing(8)

        head = QLabel("项目")
        head.setStyleSheet(f"color:{TEXT}; font-size:13px; font-weight:700; background:transparent;")
        lay.addWidget(head)

        tip = QLabel("像豆包的项目栏：一个项目 = 一个工作目录")
        tip.setWordWrap(True)
        tip.setStyleSheet(f"color:{MUTED}; font-size:10.5px; background:transparent;")
        lay.addWidget(tip)

        self.proj_list = QListWidget()
        self.proj_list.setStyleSheet(
            f"QListWidget{{background:transparent; border:none; color:{TEXT}; font-size:12px;}}"
            f"QListWidget::item{{padding:7px 8px; border-radius:6px;}}"
            f"QListWidget::item:selected{{background:{PANEL2}; color:{ACCENT};}}"
        )
        self.proj_list.itemClicked.connect(self._on_project_clicked)
        lay.addWidget(self.proj_list, 1)

        self.conv_head = QLabel("对话记录")
        self.conv_head.setStyleSheet(f"color:{MUTED}; font-size:11px; background:transparent;")
        self.conv_head.setVisible(False)
        lay.addWidget(self.conv_head)

        self.conv_list = QListWidget()
        self.conv_list.setStyleSheet(self.proj_list.styleSheet())
        self.conv_list.setMaximumHeight(150)
        self.conv_list.setVisible(False)
        self.conv_list.itemClicked.connect(self._on_conv_clicked)
        lay.addWidget(self.conv_list)

        row = QHBoxLayout()
        row.setSpacing(6)
        self.btn_new_proj = QPushButton("＋ 新建")
        self.btn_new_proj.setCursor(Qt.PointingHandCursor)
        self.btn_new_proj.setStyleSheet(
            f"QPushButton{{background:{PANEL2}; color:{TEXT}; border:1px solid #243450;"
            f"border-radius:7px; padding:5px 8px; font-size:11px;}}"
            f"QPushButton:hover{{border-color:{ACCENT};}}"
        )
        self.btn_new_proj.clicked.connect(self._new_project)
        row.addWidget(self.btn_new_proj)

        self.btn_zip_proj = QPushButton("导入 ZIP")
        self.btn_zip_proj.setCursor(Qt.PointingHandCursor)
        self.btn_zip_proj.setStyleSheet(self.btn_new_proj.styleSheet())
        self.btn_zip_proj.clicked.connect(self._import_zip_project)
        row.addWidget(self.btn_zip_proj)
        lay.addLayout(row)

        self._refresh_projects()
        return panel

    def _refresh_projects(self) -> None:
        self.proj_list.clear()
        item = QListWidgetItem("默认工作区")
        item.setData(Qt.UserRole, "")
        self.proj_list.addItem(item)
        active = self.cfg.get("active_project", "")
        for p in projmod.list_projects():
            it = QListWidgetItem(f"{p['name']}  ·  {p['files']} 个文件")
            it.setData(Qt.UserRole, p["folder"])
            it.setToolTip(p["dir"])
            self.proj_list.addItem(it)
            if p["folder"] == active:
                self.proj_list.setCurrentItem(it)
        if not active:
            self.proj_list.setCurrentRow(0)
        self._refresh_conversations(active)

    def _refresh_conversations(self, folder: str) -> None:
        self.conv_list.clear()
        convs = projmod.load_conversations(folder) if folder else []
        has = bool(convs)
        self.conv_head.setVisible(has)
        self.conv_list.setVisible(has)
        for i, c in enumerate(convs):
            it = QListWidgetItem(f"{c.get('title') or '未命名'} · {len(c.get('messages') or [])} 条")
            it.setData(Qt.UserRole, i)
            self.conv_list.addItem(it)
        if has:
            self.conv_list.setCurrentRow(0)

    def _on_conv_clicked(self, item: QListWidgetItem) -> None:
        idx = item.data(Qt.UserRole) or 0
        self._render_conversation(int(idx))

    def _render_conversation(self, idx: int) -> None:
        folder = self.cfg.get("active_project") or ""
        convs = projmod.load_conversations(folder)
        if not (0 <= idx < len(convs)):
            return
        conv = convs[idx]
        self.chat.clear_all()
        for m in (conv.get("messages") or [])[-120:]:
            if m.get("role") == "user":
                self.chat.add_user(m.get("content", ""))
            else:
                w = AssistantMessage(static=True)
                if m.get("thinking"):
                    w.add_reasoning(m["thinking"])
                w.add_content(m.get("content", ""))
                w.finish()
                self.chat._insert(w)
        self.chat.add_system(f"—— 以上是导入的 DeepSeek 对话「{conv.get('title')}」，只读 ——")
        # 后续提问能引用这段对话的最近内容
        self.agent.history = [
            {"role": m["role"], "content": m.get("content", "")[:2000]}
            for m in (conv.get("messages") or [])[-20:]
        ]
        self.statusBar().showMessage(f"正在查看导入对话：{conv.get('title')}")

    def _on_project_clicked(self, item: QListWidgetItem) -> None:
        folder = item.data(Qt.UserRole) or ""
        self._switch_project(folder)

    def _switch_project(self, folder: str) -> None:
        if folder:
            path = projmod.project_path(folder)
            if not self.cfg.get("base_workspace"):
                self.cfg["base_workspace"] = self.cfg.get("workspace") or str(Path.home())
            self.cfg["workspace"] = path
            self.cfg["active_project"] = folder
            name = next((p["name"] for p in projmod.list_projects() if p["folder"] == folder), folder)
            self.chat.add_system(f"已进入项目「{name}」 · 工作目录 {path}")
        else:
            self.cfg["active_project"] = ""
            self.cfg["workspace"] = self.cfg.get("base_workspace") or str(Path.home())
            self.chat.add_system("已切回默认工作区")
        self.cfg["workspace"] = os.path.expanduser(self.cfg.get("workspace") or "~")
        cfgmod.save_config(self.cfg)
        self._refresh_projects()

    def _new_project(self) -> None:
        name, ok = QInputDialog.getText(self, "新建项目", "项目名（会作为工作目录名）：")
        if not ok or not name.strip():
            return
        p = projmod.create_project(name.strip())
        self._refresh_projects()
        self._switch_project(p["folder"])

    def _import_zip_project(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "导入 ZIP 到新项目", "", "ZIP 压缩包 (*.zip)")
        if not path:
            return
        try:
            if projmod.is_deepseek_zip(path):
                p = projmod.import_deepseek(path)
            else:
                p = projmod.import_zip(path)
        except Exception as e:
            QMessageBox.warning(self, "导入失败", f"{type(e).__name__}: {e}")
            return
        self._refresh_projects()
        self._switch_project(p["folder"])
        if p.get("conversations"):
            self._render_conversation(0)
            self.chat.add_system(f"已导入 {p['conversations']} 段 DeepSeek 对话（文字+思考；图片附件未复制）")
        else:
            self.chat.add_system(f"已从 {Path(path).name} 导入 {p.get('files', 0)} 个文件"
                                 + (f"，跳过 {p.get('skipped', 0)} 个（路径过长或异常）" if p.get("skipped") else ""))


    def _header(self) -> QWidget:
        head = QFrame()
        head.setObjectName("header")
        head.setFixedHeight(74)
        lay = QHBoxLayout(head)
        lay.setContentsMargins(22, 10, 22, 10)
        lay.setSpacing(12)

        icon = QLabel()
        pm = QPixmap(resource_path("assets/icon.ico"))
        if not pm.isNull():
            icon.setPixmap(pm.scaled(40, 40, Qt.KeepAspectRatio, Qt.SmoothTransformation))
            icon.setStyleSheet("background:transparent;")
            lay.addWidget(icon)

        self.lbl_title = QLabel(PERSONA_UI.get("name") or "深寻")
        self.lbl_title.setObjectName("title")
        lay.addWidget(self.lbl_title)

        col = QVBoxLayout()
        col.setSpacing(1)
        sub = QLabel("ShenXun Agent · 深海鲸灵")
        sub.setObjectName("subtitle")
        self.lbl_subsub = QLabel("本地 GGUF / 云端 API · 原生桌面 Agent")
        self.lbl_subsub.setObjectName("subsub")
        col.addWidget(sub)
        col.addWidget(self.lbl_subsub)
        lay.addLayout(col)
        lay.addStretch(1)

        self.chip = QLabel("● 待机")
        self.chip.setObjectName("chip")
        lay.addWidget(self.chip)
        return head

    def _button(self, text: str, slot, primary: bool = False) -> QPushButton:
        b = QPushButton(text)
        b.setCursor(Qt.PointingHandCursor)
        if primary:
            b.setObjectName("primary")
        b.clicked.connect(slot)
        return b

    def _toolbar(self) -> QWidget:
        bar = QWidget()
        lay = QHBoxLayout(bar)
        lay.setContentsMargins(22, 6, 22, 2)
        lay.setSpacing(8)

        self.cmb_mode = QComboBox()
        self.cmb_mode.addItems(["工作 Agent", "普通对话"])
        self.cmb_mode.setCurrentIndex(0 if str(self.cfg.get("mode", "agent")) != "chat" else 1)
        self.cmb_mode.setToolTip("工作 Agent：会自己调工具干活；普通对话：只聊，不碰文件")
        self.cmb_mode.setFixedWidth(110)
        self.cmb_mode.currentIndexChanged.connect(self._on_mode_changed)

        self.btn_settings = self._button("⚙  设置", self.open_settings, primary=True)
        self.btn_server = self._button("启动本地推理", self.toggle_server)
        self.btn_clear = self._button("清空对话", self.clear_chat)
        self.btn_persona = QPushButton("人设：关")     # 兼容旧逻辑，不显示
        self.btn_persona.setVisible(False)
        self.btn_persona.setCheckable(True)
        self.btn_persona.setChecked(bool(self.cfg.get("use_persona", False)))
        self.btn_persona.toggled.connect(self.toggle_persona)

        for b in (self.cmb_mode, self.btn_settings, self.btn_server, self.btn_clear):
            lay.addWidget(b)
        lay.addStretch(1)

        self.lbl_backend = QLabel("")
        self.lbl_backend.setObjectName("backend")
        lay.addWidget(self.lbl_backend)
        return bar

    def _input_bar(self) -> QWidget:
        wrap = QWidget()
        wl = QVBoxLayout(wrap)
        wl.setContentsMargins(22, 6, 22, 10)

        bar = QFrame()
        bar.setObjectName("inputbar")
        bv = QVBoxLayout(bar)
        bv.setContentsMargins(8, 8, 8, 8)
        bv.setSpacing(6)

        # ---- 附件预览条（没图就藏起来） ----
        self.attach_box = QWidget()
        self.attach_lay = QHBoxLayout(self.attach_box)
        self.attach_lay.setContentsMargins(0, 0, 0, 0)
        self.attach_lay.setSpacing(8)
        self.attach_lay.addStretch(1)
        self.attach_box.setVisible(False)
        bv.addWidget(self.attach_box)

        self.input = QPlainTextEdit()
        self.input.setObjectName("input")
        self.input.setPlaceholderText("让它干活：读文件、写文件、跑脚本、联网查资料……")
        self.input.setFixedHeight(72)
        self.input.installEventFilter(self)
        bv.addWidget(self.input)

        row = QHBoxLayout()
        row.setSpacing(6)

        # ---- 加号：截图 / 上传图片 / 上传音频 ----
        self.btn_plus = QToolButton()
        self.btn_plus.setObjectName("plus")
        self.btn_plus.setText("＋")
        self.btn_plus.setFixedSize(30, 30)
        self.btn_plus.setCursor(Qt.PointingHandCursor)
        self.btn_plus.setToolTip("截图提问 · 上传图片 · 上传音频转写")
        menu = QMenu(self)
        act_shot = QAction("截图提问（隐藏窗口后截全屏）", self)
        act_shot.triggered.connect(self.screenshot_ask)
        act_img = QAction("上传图片…", self)
        act_img.triggered.connect(self.upload_images)
        act_audio = QAction("上传音频并转文字…", self)
        act_audio.triggered.connect(self.upload_audio)
        menu.addAction(act_shot)
        menu.addAction(act_img)
        menu.addAction(act_audio)
        self.btn_plus.setMenu(menu)
        self.btn_plus.setPopupMode(QToolButton.InstantPopup)
        row.addWidget(self.btn_plus)

        # ---- 麦克风：按住说话，松手转文字 ----
        self.btn_mic = QToolButton()
        self.btn_mic.setObjectName("mic")
        self.btn_mic.setText("🎤")
        self.btn_mic.setFixedSize(30, 30)
        self.btn_mic.setCursor(Qt.PointingHandCursor)
        self.btn_mic.setCheckable(True)
        self.btn_mic.setToolTip("点一下开始录音，再点一下结束并转文字")
        self.btn_mic.clicked.connect(self.toggle_record)
        self.btn_mic.setVisible(AUDIO_AVAILABLE)
        row.addWidget(self.btn_mic)

        # ---- 思考强度：直接放在输入栏，随手就能切 ----
        self.cmb_think = QComboBox()
        self.cmb_think.addItem("🧠 思考：关", "off")
        self.cmb_think.addItem("🧠 思考：低", "low")
        self.cmb_think.addItem("🧠 思考：中", "medium")
        self.cmb_think.addItem("🧠 思考：高", "high")
        self.cmb_think.setFixedWidth(112)
        self.cmb_think.setToolTip("思考强度：关 = 不要思考过程（最省 token）；高 = 想得更久更细")
        self.cmb_think.setCurrentIndex(self._think_index())
        self.cmb_think.currentIndexChanged.connect(self._on_think_changed)
        row.addWidget(self.cmb_think)

        hint = QLabel("Ctrl+Enter 发送 · Enter 换行")
        hint.setObjectName("hint")
        row.addWidget(hint)
        row.addStretch(1)
        self.btn_stop = self._button("中断", self.stop_task)
        self.btn_stop.setEnabled(False)
        self.btn_send = self._button("发送", self.send, primary=True)
        row.addWidget(self.btn_stop)
        row.addWidget(self.btn_send)
        bv.addLayout(row)

        wl.addWidget(bar)
        return wrap

    # ============================================================ 附件
    def _add_attachment(self, path: str, kind: str = "image") -> None:
        pm = QPixmap(path)
        if pm.isNull():
            self.chat.add_system(f"这张图读不出来：{path}")
            return
        chip = QFrame()
        chip.setObjectName("attachChip")
        cl = QHBoxLayout(chip)
        cl.setContentsMargins(6, 4, 6, 4)
        cl.setSpacing(6)
        thumb = QLabel()
        thumb.setPixmap(pm.scaled(52, 52, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        thumb.setStyleSheet("background:transparent;")
        name = QLabel(Path(path).name)
        name.setStyleSheet(f"color:{MUTED}; font-size:11px; background:transparent;")
        close = QToolButton()
        close.setText("✕")
        close.setCursor(Qt.PointingHandCursor)
        entry: Dict[str, Any] = {"path": path, "kind": kind, "chip": chip}
        close.clicked.connect(lambda: self._drop_attachment(entry))
        cl.addWidget(thumb)
        cl.addWidget(name)
        cl.addWidget(close)
        self.attachments.append(entry)
        self.attach_lay.insertWidget(self.attach_lay.count() - 1, chip)
        self.attach_box.setVisible(True)

    def _drop_attachment(self, entry: Dict[str, Any]) -> None:
        if entry in self.attachments:
            self.attachments.remove(entry)
        chip = entry.get("chip")
        if chip is not None:
            chip.setParent(None)
            chip.deleteLater()
        self.attach_box.setVisible(bool(self.attachments))

    def _clear_attachments(self) -> None:
        for entry in list(self.attachments):
            self._drop_attachment(entry)

    def _data_url(self, path: str) -> str:
        """图片转 data URL；超过 1600px 先缩，避免请求体太大。"""
        pm = QPixmap(path)
        if pm.isNull():
            return ""
        if pm.width() > 1600:
            pm = pm.scaledToWidth(1600, Qt.SmoothTransformation)
        buf = QBuffer()
        buf.open(QIODevice.WriteOnly)
        pm.save(buf, "JPEG", 88)
        raw = bytes(buf.data())
        buf.close()
        return "data:image/jpeg;base64," + base64.b64encode(raw).decode()

    def screenshot_ask(self) -> None:
        if self.busy:
            return
        self.hide()
        QApplication.processEvents()
        QTimer.singleShot(700, self._shot_capture)

    def _shot_capture(self) -> None:
        scr = QGuiApplication.primaryScreen()
        pm = scr.grabWindow(0)
        self.show()
        self.raise_()
        self.activateWindow()
        if pm.isNull():
            self.chat.add_system("截屏失败，可能被系统权限拦住了。")
            return
        d = Path(self.cfg.get("workspace") or Path.home()) / "screens"
        d.mkdir(parents=True, exist_ok=True)
        f = d / f"shot_{time.strftime('%Y%m%d_%H%M%S')}.png"
        pm.save(str(f), "PNG")
        self._add_attachment(str(f))
        self.input.setFocus()

    def upload_images(self) -> None:
        files, _ = QFileDialog.getOpenFileNames(
            self, "选择图片", "", "图片 (*.png *.jpg *.jpeg *.bmp *.webp);;所有文件 (*.*)"
        )
        for f in files:
            self._add_attachment(f)

    def upload_audio(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "选择音频", "", "音频 (*.wav *.mp3 *.m4a *.ogg *.flac);;所有文件 (*.*)"
        )
        if not path:
            return
        try:
            raw = Path(path).read_bytes()
        except Exception as e:
            self.chat.add_system(f"读音频失败：{e}")
            return
        self._transcribe(raw, Path(path).name)

    # ============================================================ 录音
    def toggle_record(self) -> None:
        if not AUDIO_AVAILABLE:
            self.chat.add_system("这个版本没带录音组件。")
            return
        if self._rec_src is not None or self._sd_stream is not None:
            self._stop_record()
            return
        if AUDIO_OK:
            self._qt_record()
        else:
            self._sd_record()

    def _qt_record(self) -> None:
        dev = QMediaDevices.defaultAudioInput()
        if dev.isNull():
            self.chat.add_system("没找到麦克风设备。")
            self.btn_mic.setChecked(False)
            return
        fmt = QAudioFormat()
        fmt.setSampleRate(16000)
        fmt.setChannelCount(1)
        fmt.setSampleFormat(QAudioFormat.SampleFormat.Int16)
        if not dev.isFormatSupported(fmt):
            fmt = dev.preferredFormat()
            if fmt.sampleFormat() != QAudioFormat.SampleFormat.Int16:
                self.chat.add_system("麦克风不支持 16bit PCM，没法转 wav。")
                self.btn_mic.setChecked(False)
                return
        self._rec_fmt = fmt
        self._rec_buf.clear()
        self._rec_src = QAudioSource(dev, fmt, self)
        self._rec_io = self._rec_src.start()
        self._rec_io.readyRead.connect(self._rec_collect)
        self.btn_mic.setChecked(True)
        self.btn_mic.setText("■")
        self.statusBar().showMessage("录音中…再点一次麦克风结束")

    def _sd_record(self) -> None:
        if _sd is None:
            self.chat.add_system("sounddevice 没装好，录音用不了。")
            return
        self._sd_buf.clear()

        def cb(indata, _frames, _t, _status) -> None:
            self._sd_buf.extend(bytes(indata))

        try:
            self._sd_stream = _sd.InputStream(
                samplerate=16000, channels=1, dtype="int16", callback=cb
            )
            self._sd_stream.start()
        except Exception as e:
            self._sd_stream = None
            self.chat.add_system(f"麦克风打不开：{e}")
            self.btn_mic.setChecked(False)
            return
        self.btn_mic.setChecked(True)
        self.btn_mic.setText("■")
        self.statusBar().showMessage("录音中…再点一次麦克风结束")

    def _rec_collect(self) -> None:
        if self._rec_io is not None:
            self._rec_buf.extend(bytes(self._rec_io.readAll()))

    def _stop_record(self) -> None:
        src, io_dev = self._rec_src, self._rec_io
        self._rec_src = None
        self._rec_io = None
        if src is not None:
            try:
                if io_dev is not None:
                    self._rec_buf.extend(bytes(io_dev.readAll()))
                src.stop()
                src.deleteLater()
            except Exception:
                pass

        raw = b""
        rate, chans = 16000, 1
        if self._sd_stream is not None:
            try:
                self._sd_stream.stop()
                self._sd_stream.close()
            except Exception:
                pass
            self._sd_stream = None
            raw = bytes(self._sd_buf)
            self._sd_buf.clear()
        elif self._rec_fmt is not None:
            raw = bytes(self._rec_buf)
            self._rec_buf.clear()
            rate, chans = self._rec_fmt.sampleRate(), self._rec_fmt.channelCount()

        self.btn_mic.setChecked(False)
        self.btn_mic.setText("🎤")
        if len(raw) < 2000:
            self.chat.add_system("录得太短了，再说两句。")
            return
        wav = self._wav_bytes(raw, rate, chans)
        if not wav:
            return
        self._transcribe(wav, "voice.wav")

    @staticmethod
    def _wav_bytes(raw: bytes, rate: int, channels: int) -> bytes:
        buf = io.BytesIO()
        with wave.open(buf, "wb") as w:
            w.setnchannels(channels)
            w.setsampwidth(2)
            w.setframerate(rate)
            w.writeframes(raw)
        return buf.getvalue()

    def _transcribe(self, audio: bytes, filename: str) -> None:
        c = self.cfg.get("cloud", {})
        if not (c.get("base_url") and c.get("api_key")):
            self.chat.add_system("语音转写要走云端：先在「云端设置」填 Base URL / API Key。")
            return
        if not (c.get("asr_model") or "").strip():
            self.chat.add_system("还没选语音模型：点「云端设置」→ 语音模型 → 拉取，选一个 whisper 类的。")
            return
        self.statusBar().showMessage("正在转写…")
        self._set_chip("转写中", AMBER)

        def worker():
            try:
                text = transcribe_audio(
                    c.get("base_url", ""), c.get("api_key", ""), c.get("asr_model", ""),
                    audio, filename,
                )
                self.bridge.event.emit("transcript", text, {})
            except Exception as e:
                self.bridge.event.emit("error", f"语音转写失败：{e}", {})

        threading.Thread(target=worker, daemon=True).start()

    def eventFilter(self, obj, event):
        """输入框里 Ctrl+Enter 直接发送。"""
        if obj is self.input and event.type() == QEvent.Type.KeyPress:
            key = event.key()
            mods = event.modifiers()
            if key in (Qt.Key_Return, Qt.Key_Enter) and (mods & Qt.ControlModifier):
                self.send()
                return True
        return super().eventFilter(obj, event)

    # ============================================================ 会话
    def _restore_session(self) -> None:
        if not self.cfg.get("remember_session", True):
            return
        history = cfgmod.load_session()
        if not history:
            return
        self.agent.history = history[-20:]
        self.chat.add_system(f"已恢复上次的 {len(self.agent.history)} 条对话记录")
        for m in self.agent.history:
            if m.get("role") == "user":
                self.chat.add_user(m.get("content", ""))
            elif m.get("content"):
                self.chat.add_assistant_static(m.get("content", ""))

    # ============================================================ 事件
    def _on_event(self, kind: str, text: str, meta: dict) -> None:
        meta = meta or {}
        self._last_event = time.time()
        self._wait_notified = False
        if kind == "step":
            if UI_PREFS.get("steps", True):
                self.chat.add_system(text or f"· 第 {meta.get('step', '?')} 步")
            self._set_chip("执行中", ACCENT)
        elif kind == "turn_start":
            self.current = self.chat.add_assistant()
        elif kind == "reasoning":
            if self.current is None:
                self.current = self.chat.add_assistant()
            self.current.add_reasoning(text)
            self.chat.scroll_bottom()
        elif kind == "token":
            if self.current is None:
                self.current = self.chat.add_assistant()
            self.current.add_content(text)
            self.chat.scroll_bottom()
        elif kind == "turn_end":
            if self.current is not None:
                if self.current.is_empty():
                    self.chat.remove(self.current)
                else:
                    self.current.finish()
                self.current = None
        elif kind == "tool_call":
            if not UI_PREFS.get("cards", True):
                self._set_chip("调用工具", AMBER)
                return
            card = self.chat.add_tool(meta.get("name", "工具"), text)
            if meta.get("id"):
                self.cards[meta["id"]] = card
            self._set_chip("调用工具", AMBER)
        elif kind == "tool_result":
            card = self.cards.get(meta.get("id", ""))
            if card is not None:
                card.set_result(text)
                if meta.get("name") == "generate_image":
                    m = re.search(r"图片已生成：([^\n]+)", text or "")
                    if m:
                        card.add_image(m.group(1).strip())
            self.chat.scroll_bottom()
        elif kind == "final":
            bubble = self.current
            self.current = None
            if bubble is None and text:
                bubble = self.chat.add_assistant()
            if bubble is not None and not meta.get("streamed") and text:
                # 模型是一次性返回整段：用打字机补出「逐字吐出」的观感
                self._set_chip("生成中", ACCENT)
                self.statusBar().showMessage("生成中…")
                bubble.type_out(text, lambda: (self._set_chip("就绪", GREEN), self.statusBar().showMessage("就绪")))
            else:
                if bubble is not None:
                    bubble.finish()
                self._set_chip("就绪", GREEN)
                self.statusBar().showMessage("就绪")
        elif kind == "error":
            if self.current is not None:
                if self.current.is_empty():
                    self.chat.remove(self.current)
                else:
                    self.current.flush()
                self.current = None
            self.chat.add_error(text)
            self._set_chip("出错", RED)
            self.statusBar().showMessage("出错")
        elif kind == "info":
            if meta.get("search"):
                self.chat.add_search_info(text, meta["search"])
            else:
                self.chat.add_system(text)
        elif kind == "splash":
            self._splash_begin(text or "正在加载模型…")
        elif kind == "splash_done":
            self._splash_end()
        elif kind == "transcript":
            if text:
                cur = self.input.toPlainText().strip()
                self.input.setPlainText((cur + "\n" + text).strip() if cur else text)
                self.input.setFocus()
                self.statusBar().showMessage("转写完成")
            else:
                self.chat.add_system("转写结果是空的，可能没听清。")
            self._set_chip("就绪", GREEN)
        elif kind == "status":
            self.statusBar().showMessage(text)
        elif kind == "head":
            self._set_chip(text, meta.get("color", ACCENT))
        elif kind == "done":
            self._set_busy(False)
        elif kind == "server_state":
            self._sync_server_button()

    def _set_chip(self, text: str, color: str) -> None:
        self.chip.setText("● " + text)
        self.chip.setStyleSheet(
            f"color:{color}; background:{PANEL2}; border-radius:9px; padding:4px 10px; font-size:12px;"
        )

    def _set_busy(self, busy: bool) -> None:
        self.busy = busy
        self._last_event = time.time()
        self._wait_notified = False
        self.btn_send.setEnabled(not busy)
        self.btn_stop.setEnabled(busy)
        self.btn_settings.setEnabled(not busy)
        self.btn_server.setEnabled(not busy)
        self.cmb_mode.setEnabled(not busy)

    def _refresh_backend(self) -> None:
        if self.cfg.get("backend") == "cloud":
            c = self.cfg.get("cloud", {})
            self.lbl_backend.setText(f"后端：云端 API · {c.get('model', '')}")
        else:
            name = Path(self.cfg.get("model_path", "")).name or "未选择模型"
            self.lbl_backend.setText(f"后端：本地 GGUF · {name}")

    # ============================================================ 加载动画
    def _splash_begin(self, caption: str = "正在加载模型…") -> None:
        if not self.cfg.get("show_splash", True):
            return
        if self.splash is None:
            self.splash = Splash(self)
        self.splash.start(caption, True)

    def _splash_end(self) -> None:
        if self.splash is None:
            return
        self.splash.set_done()

        def _close():
            if self.splash is not None:
                self.splash.finish()
                self.splash = None

        QTimer.singleShot(600, _close)

    # ============================================================ 发送
    def send(self) -> None:
        if self.busy:
            return
        text = self.input.toPlainText().strip()
        images = [e["path"] for e in self.attachments if e.get("kind") == "image"]
        if not text and not images:
            return

        if images and self.cfg.get("backend") != "cloud":
            self.chat.add_system("本地 GGUF 模型一般不支持看图，先把后端切到云端、并选一个能看图的文本模型。")
            return
        if images and not text:
            text = "看看这张图，把你看到的关键内容和问题告诉我。"

        self.input.clear()
        self.chat.add_user(text, images)
        urls = []
        for p in images:
            u = self._data_url(p)
            if u:
                urls.append(u)
        self._clear_attachments()

        self._set_busy(True)
        self._set_chip("执行中", ACCENT)
        self.statusBar().showMessage("执行中…")
        threading.Thread(target=self._run_task, args=(text, urls), daemon=True).start()

    def _run_task(self, text: str, images: Optional[List[str]] = None) -> None:
        try:
            backend = self._prepare_backend()
            if str(self.cfg.get("mode", "agent")) == "chat":
                self._run_chat(text, backend, images)
            else:
                self.agent.run(text, backend, images=images)
        except BackendError as e:
            self.bridge.event.emit("error", str(e), {})
        except Exception as e:
            self.bridge.event.emit("error", f"内部错误：{type(e).__name__}: {e}", {})
        finally:
            self.bridge.event.emit("done", "", {})

    def _run_chat(self, text: str, backend: Dict[str, str], images: Optional[List[str]] = None) -> None:
        """普通对话模式：不经过 Agent 引擎，直接走真流式 SSE —— 一个字一个字吐出来。

        开了「联网搜索」就先搜一遍、读几篇正文，把资料塞进提示词，再让模型带着 [1][2]
        编号作答（和 DeepSeek 客户端的联网问答一个路子）。
        """
        from .persona import build_chat_prompt
        from . import websearch as wsmod

        self.bridge.event.emit("turn_start", "", {})

        feats = self.cfg.get("features") or {}
        search_block = ""
        if feats.get("web_search"):
            q = re.sub(r"^(请|帮我|麻烦|能不能|可以)?(联网)?(搜索|查一下|查查|搜一下)[：:，,\s]*", "", text).strip()
            q = (q or text).replace("\n", " ")[:120]
            self.bridge.event.emit("head", "联网搜索", {"color": ACCENT})
            self.bridge.event.emit("status", f"正在搜索「{q}」…", {})
            try:
                g = wsmod.gather(q, count=6, pages=int(feats.get("search_pages", 3) or 3))
                search_block = wsmod.to_context(g)
                self.bridge.event.emit("info", "🌐 " + wsmod.brief(g), {"search": g})
            except Exception as e:
                self.bridge.event.emit("info", f"🌐 联网搜索失败：{type(e).__name__}", {})

        hist = list(getattr(self.agent, "history", []) or [])[-16:]
        sys_prompt = build_chat_prompt(bool(self.cfg.get("use_persona", False)))
        if search_block:
            sys_prompt += "\n\n" + search_block
        messages: List[Dict[str, Any]] = [{"role": "system", "content": sys_prompt}]
        for m in hist:
            if m.get("content"):
                messages.append({"role": m.get("role", "user"), "content": m["content"]})

        if images:
            parts: List[Dict[str, Any]] = [{"type": "text", "text": text}]
            for url in images:
                parts.append({"type": "image_url", "image_url": {"url": url}})
            messages.append({"role": "user", "content": parts})
        else:
            messages.append({"role": "user", "content": text})

        parts_out: List[str] = []

        def on_delta(kind: str, piece: str) -> None:
            if not piece:
                return
            if kind == "reasoning":
                self.bridge.event.emit("reasoning", piece, {})
            else:
                parts_out.append(piece)
                self.bridge.event.emit("token", piece, {})

        try:
            self.bridge.event.emit("status", "思考中…" if feats.get("thinking", True) else "生成中…", {})
            stream_chat_completion(
                backend["base_url"],
                backend.get("api_key", ""),
                backend["model"],
                messages,
                temperature=float(self.cfg.get("temperature", 0.7)),
                max_tokens=int(self.cfg.get("max_tokens", 2048)),
                on_delta=on_delta,
                timeout=240,
                thinking=bool(feats.get("thinking", True)),
                effort=str(feats.get("thinking_effort", "medium")),
            )
        except BackendError as e:
            self.bridge.event.emit("error", str(e), {})
            return
        except Exception as e:
            self.bridge.event.emit("error", f"对话出错：{type(e).__name__}: {e}", {})
            return

        answer = "".join(parts_out).strip()
        self.agent.history.append({"role": "user", "content": text})
        if answer:
            self.agent.history.append({"role": "assistant", "content": answer[:2000]})
        self.bridge.event.emit("final", "" if answer else "（模型没有返回内容）", {"streamed": bool(answer)})

    def _prepare_backend(self) -> Dict[str, str]:
        """每次任务前确认后端可用；本地模式必要时自动拉起 llama-server。"""
        if self.cfg.get("backend") == "cloud":
            c = self.cfg.get("cloud", {})
            base = (c.get("base_url") or "").strip()
            model = (c.get("model") or "").strip()
            if not base or not model:
                raise BackendError("云端 API 配置不完整，点「云端设置」填 base_url 和模型名。")
            if not (c.get("api_key") or "").strip():
                raise BackendError("云端 API 还缺 api_key，点「云端设置」填一个，或者切回本地 GGUF。")
            self.bridge.event.emit("status", f"云端 API：{model}", {})
            return {"base_url": base, "api_key": c.get("api_key", ""), "model": model}

        if not self.cfg.get("model_path"):
            raise BackendError("还没选模型。先点「选择模型」挑一个 .gguf 文件。")

        if not self.server.alive:
            self.bridge.event.emit("splash", "正在启动本地推理…", {})
            self.bridge.event.emit("head", "加载模型", {"color": AMBER})
            self.bridge.event.emit("status", "正在启动 llama-server（首次加载可能要几十秒）…", {})
            ok, msg = self.server.start(
                model_path=self.cfg["model_path"],
                context_size=int(self.cfg.get("context_size", 4096)),
                threads=int(self.cfg.get("threads", 6)),
                gpu_layers=int(self.cfg.get("gpu_layers", 0)),
                preferred_port=int(self.cfg.get("port", 18080)),
                server_exe=self.cfg.get("llama_server_path", ""),
                gpu_backend=str(self.cfg.get("gpu_backend", "auto")),
            )
            self.bridge.event.emit("splash_done", "", {})
            if not ok:
                self.bridge.event.emit("server_state", "", {})
                raise BackendError(msg)
            self.bridge.event.emit("server_state", "", {})
            self.bridge.event.emit("status", f"本地推理已就绪 · 端口 {self.server.port}", {})

        model_id = detect_model_id(self.server.base_url, "sk-local", "local-gguf")
        return {"base_url": self.server.base_url, "api_key": "sk-local", "model": model_id}

    def stop_task(self) -> None:
        self.agent.stop()
        self.statusBar().showMessage("正在中断…（当前这一句生成完就停）")

    # ============================================================ 推理服务
    def toggle_server(self) -> None:
        if self.server.alive:
            self.server.stop()
            self.bridge.event.emit("status", "本地推理已停止", {})
            self._sync_server_button()
            self._set_chip("待机", MUTED)
            return

        if not self.cfg.get("model_path"):
            QMessageBox.warning(self, "还没选模型", "先点「选择模型」挑一个 .gguf 文件。")
            return

        self.btn_server.setEnabled(False)
        self.btn_server.setText("加载中…")
        self._set_chip("加载模型", AMBER)
        self.bridge.event.emit("splash", "正在加载模型…", {})

        def worker():
            ok, msg = self.server.start(
                model_path=self.cfg["model_path"],
                context_size=int(self.cfg.get("context_size", 4096)),
                threads=int(self.cfg.get("threads", 6)),
                gpu_layers=int(self.cfg.get("gpu_layers", 0)),
                preferred_port=int(self.cfg.get("port", 18080)),
                server_exe=self.cfg.get("llama_server_path", ""),
                gpu_backend=str(self.cfg.get("gpu_backend", "auto")),
            )
            if ok:
                self.bridge.event.emit("splash_done", "", {})
                self.bridge.event.emit("status", msg, {})
                self.bridge.event.emit("head", "就绪", {"color": GREEN})
                self.bridge.event.emit("info", msg, {})
            else:
                self.bridge.event.emit("splash_done", "", {})
                self.bridge.event.emit("error", msg, {})
                self.bridge.event.emit("head", "待机", {"color": MUTED})
            self.bridge.event.emit("server_state", "", {})

        threading.Thread(target=worker, daemon=True).start()

    def _sync_server_button(self) -> None:
        self.btn_server.setEnabled(True)
        if self.server.alive:
            self.btn_server.setText("停止推理")
            self.statusBar().showMessage(f"本地推理运行中 · 端口 {self.server.port}")
        else:
            self.btn_server.setText("启动本地推理")

    # ============================================================ 设置
    def _apply_ui_from_cfg(self) -> None:
        """把 config 里的界面偏好刷到全局，所有新气泡都按这套走。"""
        ui = self.cfg.get("ui") or {}
        UI_PREFS.update({
            "typing": bool(ui.get("typing", True)),
            "speed": float(ui.get("type_speed", 40)),
            "stats": bool(ui.get("stats", True)),
            "steps": bool(ui.get("steps", True)),
            "cards": bool(ui.get("tool_cards", True)),
        })

        from .persona import load_persona
        p = load_persona()
        user = (p.get("user_name") or "遐蝶").strip() or "遐蝶"
        PERSONA_UI.update({
            "name": (p.get("name") or "深寻").strip() or "深寻",
            "avatar": (p.get("avatar") or "深").strip()[:1] or "深",
            "user_name": user,
            "user_avatar": user[:1],
        })
        if hasattr(self, "lbl_title"):
            self.lbl_title.setText(PERSONA_UI["name"])

        feats = self.cfg.get("features") or {}
        if hasattr(self, "sidebar"):
            self.sidebar.setVisible(bool(feats.get("projects", True)))

        mode = str(self.cfg.get("mode", "agent"))
        if hasattr(self, "cmb_mode"):
            self.cmb_mode.blockSignals(True)
            self.cmb_mode.setCurrentIndex(1 if mode == "chat" else 0)
            self.cmb_mode.blockSignals(False)
        if hasattr(self, "lbl_subsub"):
            self.lbl_subsub.setText(
                "普通对话 · 只聊，不动你的文件"
                if mode == "chat" else
                "工作 Agent · 会自己调工具干活"
            )
        self._sync_think_combo()

    # ---- 思考强度（输入栏那个下拉） ----
    def _think_index(self) -> int:
        feats = self.cfg.get("features") or {}
        if not bool(feats.get("thinking", True)):
            return 0
        return {"low": 1, "medium": 2, "high": 3}.get(str(feats.get("thinking_effort", "medium")), 2)

    def _sync_think_combo(self) -> None:
        if not hasattr(self, "cmb_think"):
            return
        self.cmb_think.blockSignals(True)
        self.cmb_think.setCurrentIndex(self._think_index())
        self.cmb_think.blockSignals(False)

    def _on_think_changed(self, _idx: int = -1) -> None:
        data = str(self.cmb_think.currentData() or "medium")
        feats = dict(self.cfg.get("features") or {})
        feats["thinking"] = data != "off"
        if data != "off":
            feats["thinking_effort"] = data
        self.cfg["features"] = feats
        try:
            cfgmod.save_config(self.cfg)
        except Exception:
            pass
        label = {"off": "关", "low": "低", "medium": "中", "high": "高"}.get(data, "中")
        self.statusBar().showMessage(f"思考强度：{label}（下一句起生效）")

    def _on_mode_changed(self, idx: int) -> None:
        self.cfg["mode"] = "chat" if idx == 1 else "agent"
        cfgmod.save_config(self.cfg)
        self._apply_ui_from_cfg()
        self.chat.add_system(
            "已切到普通对话模式：只聊天，不执行任何工具，回复更快。"
            if idx == 1 else "已切回工作 Agent：可以读写文件、跑脚本、联网查。"
        )

    def open_settings(self) -> None:
        dlg = SettingsDialog(self.cfg, self)
        if dlg.exec() != QDialog.Accepted:
            return
        self.cfg = dlg.cfg
        cfgmod.save_config(self.cfg)
        self._sync_persona_btn()
        self._apply_ui_from_cfg()
        self._refresh_backend()
        try:
            self.agent.invalidate()
        except Exception:
            pass
        self.chat.add_system("设置已保存并生效")
        self.statusBar().showMessage("设置已保存")

    def choose_model(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "选择本地 GGUF 模型", "", "GGUF 模型 (*.gguf);;所有文件 (*.*)"
        )
        if not path:
            return
        self.cfg["model_path"] = path
        cfgmod.save_config(self.cfg)
        self._refresh_backend()
        self.chat.add_system(f"已选择模型：{path}")
        self.statusBar().showMessage(f"模型：{Path(path).name}（点「启动本地推理」加载）")

    def choose_workspace(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "选择 Agent 的工作目录")
        if not path:
            return
        self.cfg["workspace"] = path
        cfgmod.save_config(self.cfg)
        self.chat.add_system(f"工作目录已切换：{path}")
        self.statusBar().showMessage(f"工作目录：{path}")

    def open_local_settings(self) -> None:
        dlg = QDialog(self)
        dlg.setWindowTitle("本地推理设置")
        dlg.setFixedWidth(560)
        form = QFormLayout(dlg)
        form.setContentsMargins(18, 18, 18, 18)

        ctx = QSpinBox()
        ctx.setRange(512, 131072)
        ctx.setSingleStep(512)
        ctx.setValue(int(self.cfg.get("context_size", 4096)))

        threads = QSpinBox()
        threads.setRange(1, 64)
        threads.setValue(int(self.cfg.get("threads", 6)))

        ngl = QSpinBox()
        ngl.setRange(0, 999)
        ngl.setValue(int(self.cfg.get("gpu_layers", 0)))

        port = QSpinBox()
        port.setRange(1024, 65535)
        port.setValue(int(self.cfg.get("port", 18080)))

        exe_row = QWidget()
        exe_lay = QHBoxLayout(exe_row)
        exe_lay.setContentsMargins(0, 0, 0, 0)
        exe_path = QLineEdit(self.cfg.get("llama_server_path", ""))
        exe_path.setPlaceholderText(r"留空则自动找 程序目录\llama\llama-server.exe")
        browse = QPushButton("浏览")
        browse.clicked.connect(lambda: self._browse_exe(exe_path))
        exe_lay.addWidget(exe_path, 1)
        exe_lay.addWidget(browse)

        form.addRow("上下文长度", ctx)
        form.addRow("CPU 线程", threads)
        form.addRow("GPU 层数", ngl)
        form.addRow("端口", port)
        form.addRow("llama-server", exe_row)
        note = QLabel("上下文越大越吃内存，16G 内存建议 4096；GPU 层数 0 = 纯 CPU。")
        note.setObjectName("hint")
        note.setWordWrap(True)
        form.addRow("", note)

        btns = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        btns.button(QDialogButtonBox.Save).setText("保存")
        btns.button(QDialogButtonBox.Cancel).setText("取消")
        btns.accepted.connect(dlg.accept)
        btns.rejected.connect(dlg.reject)
        form.addRow(btns)

        if dlg.exec() == QDialog.Accepted:
            self.cfg["context_size"] = ctx.value()
            self.cfg["threads"] = threads.value()
            self.cfg["gpu_layers"] = ngl.value()
            self.cfg["port"] = port.value()
            self.cfg["llama_server_path"] = exe_path.text().strip()
            cfgmod.save_config(self.cfg)
            self.chat.add_system("本地推理设置已保存（重新启动推理后生效）")

    def _browse_exe(self, line: QLineEdit) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "选择 llama-server.exe", "", "可执行文件 (*.exe);;所有文件 (*.*)"
        )
        if path:
            line.setText(path)

    def open_cloud_settings(self) -> None:
        dlg = QDialog(self)
        dlg.setWindowTitle("后端与云端 API 设置")
        dlg.setFixedWidth(640)
        form = QFormLayout(dlg)
        form.setContentsMargins(18, 18, 18, 18)

        backend = QComboBox()
        backend.addItems(["本地 GGUF", "云端 API"])
        backend.setCurrentIndex(1 if self.cfg.get("backend") == "cloud" else 0)

        c = self.cfg.get("cloud", {})
        base = QLineEdit(c.get("base_url", ""))
        base.setPlaceholderText("https://openrouter.ai/api/v1")
        key = QLineEdit(c.get("api_key", ""))
        key.setEchoMode(QLineEdit.Password)

        model_row = QWidget()
        ml = QHBoxLayout(model_row)
        ml.setContentsMargins(0, 0, 0, 0)
        ml.setSpacing(6)
        model = QComboBox()
        model.setEditable(True)
        if c.get("model"):
            model.addItem(c.get("model"))
        fetch_btn = QPushButton("拉取模型")
        fetch_btn.setCursor(Qt.PointingHandCursor)
        ml.addWidget(model, 1)
        ml.addWidget(fetch_btn)

        free = QCheckBox("只看免费模型")
        free.setChecked(bool(c.get("free_only", True)))

        status = QLabel("点「拉取模型」从 Base URL 的 /v1/models 读取列表")
        status.setObjectName("hint")
        status.setWordWrap(True)

        def make_row(current: str) -> tuple:
            w = QWidget()
            row_lay = QHBoxLayout(w)
            row_lay.setContentsMargins(0, 0, 0, 0)
            row_lay.setSpacing(6)
            combo = QComboBox()
            combo.setEditable(True)
            if current:
                combo.addItem(current)
            btn = QPushButton("拉取")
            btn.setCursor(Qt.PointingHandCursor)
            row_lay.addWidget(combo, 1)
            row_lay.addWidget(btn)
            return w, combo, btn

        img_row, image_model, img_fetch = make_row(c.get("image_model", ""))
        asr_row, asr_model, asr_fetch = make_row(c.get("asr_model", ""))
        image_model.lineEdit().setPlaceholderText("gpt-image-1 / flux / seedream …")
        asr_model.lineEdit().setPlaceholderText("whisper-1 / whisper-large-v3 …")

        form.addRow("当前后端", backend)
        form.addRow("Base URL", base)
        form.addRow("API Key", key)
        form.addRow("文本模型", model_row)
        form.addRow("图像模型", img_row)
        form.addRow("语音模型", asr_row)
        form.addRow("", free)
        form.addRow("", status)

        note = QLabel(
            "三个「拉取」按模型 id 粗分类：含 image/flux/dall-e 的进图像，含 whisper/asr/speech 的进语音，"
            "其余算文本。默认只留免费（依据 OpenRouter 的 pricing）；服务端不给价格就列全部。"
            "图像走 /v1/images/generations，语音转写走 /v1/audio/transcriptions，共用同一套 Base URL 和 Key。"
        )
        note.setObjectName("hint")
        note.setWordWrap(True)
        form.addRow("", note)

        cache = {"models": []}

        def fetch(kind: str, combo: QComboBox, _label: str = "") -> None:
            b = base.text().strip()
            if not b:
                status.setText("先把 Base URL 填上。")
                return
            status.setText("拉取中…")
            QApplication.processEvents()
            try:
                cache["models"] = list_remote_models(b, key.text().strip())
            except Exception as e:
                status.setText(f"拉取失败：{e}")
                return
            models = cache["models"]
            if not models:
                status.setText("这个服务没有返回任何模型。")
                return
            shown = filter_models(models, kind, free.isChecked())
            kind_name = {"text": "文本", "image": "图像", "audio": "语音"}.get(kind, kind)
            combo.blockSignals(True)
            combo.clear()
            combo.addItems([m["id"] for m in shown])
            combo.blockSignals(False)
            n_free = len([m for m in shown if m.get("free") is True])
            extra = f"，其中免费 {n_free} 个" if n_free else ""
            if not shown:
                status.setText(f"没有认出{kind_name}类模型；服务端共返回 {len(models)} 个，可以手动填 id。")
            else:
                status.setText(f"{kind_name}类 {len(shown)} 个{extra}；服务端共返回 {len(models)} 个。")

        def refill_all() -> None:
            if not cache["models"]:
                return
            for kind, combo in (("text", model), ("image", image_model), ("audio", asr_model)):
                shown = filter_models(cache["models"], kind, free.isChecked())
                keep = combo.currentText().strip()
                combo.blockSignals(True)
                combo.clear()
                combo.addItems([m["id"] for m in shown])
                if keep and any(m["id"] == keep for m in shown):
                    combo.setCurrentText(keep)
                combo.blockSignals(False)

        fetch_btn.clicked.connect(lambda: fetch("text", model, status))
        img_fetch.clicked.connect(lambda: fetch("image", image_model, status))
        asr_fetch.clicked.connect(lambda: fetch("audio", asr_model, status))
        free.stateChanged.connect(lambda _=0: refill_all())

        btns = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        btns.button(QDialogButtonBox.Save).setText("保存")
        btns.button(QDialogButtonBox.Cancel).setText("取消")
        btns.accepted.connect(dlg.accept)
        btns.rejected.connect(dlg.reject)
        form.addRow(btns)

        if dlg.exec() == QDialog.Accepted:
            self.cfg["cloud"] = {
                "base_url": base.text().strip(),
                "api_key": key.text().strip(),
                "model": model.currentText().strip(),
                "image_model": image_model.currentText().strip(),
                "asr_model": asr_model.currentText().strip(),
                "free_only": free.isChecked(),
            }
            self.cfg["backend"] = "cloud" if backend.currentIndex() == 1 else "local"
            cfgmod.save_config(self.cfg)
            self._refresh_backend()
            self.chat.add_system(
                f"后端已切换为：{'云端 API' if self.cfg['backend'] == 'cloud' else '本地 GGUF'}"
            )

    # ============================================================ 运行环境
    LIB_IMPORT = {
        "numpy": "numpy", "pandas": "pandas", "matplotlib": "matplotlib",
        "openpyxl": "openpyxl", "python-docx": "docx", "beautifulsoup4": "bs4",
        "lxml": "lxml", "pyperclip": "pyperclip", "pypdf": "pypdf",
        "requests": "requests", "pillow": "PIL",
    }

    def open_memory_folder(self) -> None:
        from . import memory as mem
        d = mem.memory_dir()
        try:
            os.startfile(str(d))  # 直接打开资源管理器
        except Exception:
            pass
        self.chat.add_system(f"长期记忆目录：{d}\nMEMORY.md 是索引，notes/ 里一条一份 Markdown。")

    def open_runtime_settings(self) -> None:
        dlg = QDialog(self)
        dlg.setWindowTitle("运行环境 · 内置运行库")
        dlg.resize(760, 580)
        lay = QVBoxLayout(dlg)
        lay.setContentsMargins(18, 16, 18, 14)
        lay.setSpacing(8)

        py = cfgmod.runtime_python()
        head = QLabel(
            f"内置 Python：{py or '未找到 runtime\\python.exe'}"
        )
        head.setWordWrap(True)
        lay.addWidget(head)

        hint = QLabel(
            "Agent 跑 python 脚本时优先用这个自带解释器（不依赖系统 Python）。"
            "下面是常用库清单，绿字=已有，红字=缺。"
        )
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        lay.addWidget(hint)

        libs_label = QLabel("检查中…")
        libs_label.setWordWrap(True)
        libs_label.setStyleSheet(f"color:{MUTED}; font-size:11.5px;")
        lay.addWidget(libs_label)

        log = QPlainTextEdit()
        log.setReadOnly(True)
        log.setStyleSheet(
            f"background:#0D1626; color:{TEXT}; font-family:Consolas,'Cascadia Mono',monospace;"
            "font-size:11px; border-radius:6px; padding:8px;"
        )
        log.setMinimumHeight(230)
        lay.addWidget(log, 1)

        row = QHBoxLayout()
        btn_check = QPushButton("检查运行库")
        btn_fix = QPushButton("一键补全运行库")
        btn_fix.setObjectName("primary")
        mirror = QCheckBox("用清华镜像")
        mirror.setChecked(True)
        extra = QLineEdit()
        extra.setPlaceholderText("额外要装的包，用空格分隔，例如 sympy seaborn")
        btn_extra = QPushButton("安装")
        row.addWidget(btn_check)
        row.addWidget(btn_fix)
        row.addWidget(mirror)
        row.addWidget(extra, 1)
        row.addWidget(btn_extra)
        lay.addLayout(row)

        close_btn = QDialogButtonBox(QDialogButtonBox.Close)
        close_btn.button(QDialogButtonBox.Close).setText("关闭")
        close_btn.rejected.connect(dlg.reject)
        lay.addWidget(close_btn)

        lines: List[str] = []
        state = {"running": False}

        timer = QTimer(dlg)
        timer.setInterval(150)

        def pump() -> None:
            while lines:
                log.appendPlainText(lines.pop(0))
            if not state["running"]:
                timer.stop()

        timer.timeout.connect(pump)

        def collect(kind: str, text: str) -> None:
            lines.append(text)

        def finish_status() -> None:
            state["running"] = False
            btn_check.setEnabled(True)
            btn_fix.setEnabled(True)
            btn_extra.setEnabled(True)

        def check_libs() -> None:
            if state["running"]:
                return
            if not py:
                libs_label.setText(f"<span style='color:{RED}'>没找到内置运行时，点「一键补全」也不会凭空长出来。</span>")
                libs_label.setTextFormat(Qt.RichText)
                return
            state["running"] = True
            btn_check.setEnabled(False)
            libs_label.setText("检查中…")
            mods = list(self.LIB_IMPORT.values())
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

            def worker():
                try:
                    out = subprocess.run(
                        [py, "-c", code], capture_output=True, text=True,
                        encoding="utf-8", errors="replace", timeout=120,
                        creationflags=CREATE_NO_WINDOW,
                    ).stdout.strip()
                except Exception as e:
                    out = f"ERR:{e}"
                self.bridge.event.emit("runtime_check", out, {})

            threading.Thread(target=worker, daemon=True).start()

        def install(pkgs: List[str]) -> None:
            if state["running"] or not py:
                return
            if not pkgs:
                return
            state["running"] = True
            btn_fix.setEnabled(False)
            btn_extra.setEnabled(False)
            log.appendPlainText("$ pip install " + " ".join(pkgs))
            cmd = [py, "-m", "pip", "install", "--upgrade", "--disable-pip-version-check",
                   "--no-warn-script-location"]
            cmd += pkgs
            if mirror.isChecked():
                cmd += ["-i", "https://pypi.tuna.tsinghua.edu.cn/simple"]

            def worker():
                try:
                    proc = subprocess.Popen(
                        cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                        text=True, encoding="utf-8", errors="replace",
                        creationflags=CREATE_NO_WINDOW,
                    )
                    for line in proc.stdout:
                        lines.append(line.rstrip())
                    proc.wait()
                    lines.append(f"—— 安装结束，退出码 {proc.returncode}")
                    lines.append("重新点「检查运行库」确认一下。")
                except Exception as e:
                    lines.append(f"安装失败：{e}")
                finally:
                    self.bridge.event.emit("runtime_done", "", {})

            threading.Thread(target=worker, daemon=True).start()

        def on_event(kind: str, text: str, _meta) -> None:
            if kind == "runtime_check":
                if text.startswith("MISSING:"):
                    missing = text.split(":", 1)[1].split(",")
                    parts = []
                    for pkg, mod in self.LIB_IMPORT.items():
                        ok = mod not in missing
                        color = GREEN if ok else RED
                        parts.append(f"<span style='color:{color}'>{pkg}</span>")
                    libs_label.setText("已装：" + "  ".join(parts))
                elif text == "OK":
                    libs_label.setText(f"<span style='color:{GREEN}'>11 个常用库全部可用。</span>")
                else:
                    libs_label.setText(f"检查出错：{text}")
                libs_label.setTextFormat(Qt.RichText)
                finish_status()
            elif kind == "runtime_done":
                finish_status()
                pump()

        self.bridge.event.connect(on_event)
        dlg.finished.connect(lambda _=0: self.bridge.event.disconnect(on_event))

        btn_check.clicked.connect(check_libs)
        btn_fix.clicked.connect(lambda: install(list(self.LIB_IMPORT.keys())))
        btn_extra.clicked.connect(lambda: install([p for p in re.split(r"[\s,，]+", extra.text()) if p]))

        if py:
            log.appendPlainText(f"运行时：{py}")
        timer.start()
        check_libs()
        dlg.exec()

    def _sync_persona_btn(self) -> None:
        on = bool(self.cfg.get("use_persona", False))
        self.btn_persona.blockSignals(True)
        self.btn_persona.setChecked(on)
        self.btn_persona.blockSignals(False)
        self.btn_persona.setText("人设：深寻" if on else "人设：关")

    def toggle_persona(self, on: bool) -> None:
        self.cfg["use_persona"] = bool(on)
        cfgmod.save_config(self.cfg)
        self._sync_persona_btn()
        self.chat.add_system(
            "已启用「深寻」人设，下一条消息开始生效"
            if on else "已关闭人设：从现在起按标准桌面助手说话（下一条消息生效）"
        )

    # ============================================================ 清空 / 退出
    def clear_chat(self) -> None:
        ok = QMessageBox.question(
            self, "清空对话", "确定清空当前对话和上下文记忆吗？",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        )
        if ok != QMessageBox.Yes:
            return
        self.agent.reset()
        self.chat.clear_all()
        self.cards.clear()
        self.current = None
        cfgmod.save_session([])
        self.chat.add_system("记忆已清空，重新开始")

    def closeEvent(self, event) -> None:
        try:
            self.server.stop()
        except Exception:
            pass
        try:
            cfgmod.save_config(self.cfg)
            if self.cfg.get("remember_session", True):
                cfgmod.save_session(self.agent.history)
        except Exception:
            pass
        event.accept()


def run() -> None:
    app = QApplication(sys.argv)
    app.setWindowIcon(app_icon())
    app.setStyleSheet(QSS)
    app.setFont(QFont(FONT, 10))

    splash = None
    if cfgmod.load_config().get("show_splash", True):
        splash = Splash()
        splash.start("正在唤醒深寻…", True)

    win = App()
    win.show()
    if splash is not None:
        def _wrap_up() -> None:
            splash.set_done()

            def _close() -> None:
                splash.finish(win)

            QTimer.singleShot(450, _close)

        QTimer.singleShot(1200, _wrap_up)

    sys.exit(app.exec())
