# -*- coding: utf-8 -*-
"""
启动 / 加载模型时的开屏动画：白鲸从右上角游进深海徽标（用户视频逐帧复刻），
下方是计时 + 进度条。视频无音轨画面，程序里也就不带声音。
"""
from __future__ import annotations

import sys
import time
from pathlib import Path
from typing import List

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import (
    QBrush, QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen,
    QPixmap, QRadialGradient,
)
from PySide6.QtWidgets import QApplication, QWidget

FONT = "Microsoft YaHei UI"
ACCENT = "#4D6BFE"


def resource_path(rel: str) -> str:
    base = getattr(sys, "_MEIPASS", None)
    if base:
        p = Path(base) / rel
        if p.exists():
            return str(p)
    return str(Path(__file__).resolve().parent.parent / rel)


class Splash(QWidget):
    W, H = 580, 660
    IMG = 460
    FRAME_MS = 84          # 12fps，跟抽帧时一致

    def __init__(self, parent=None):
        super().__init__(None, Qt.SplashScreen | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setFixedSize(self.W, self.H)
        self._frames: List[QPixmap] = self._load_frames()
        self._fi = 0
        self._phase = 0.0
        self._pct = 0.0
        self._caption = "正在唤醒深寻…"
        self._indeterminate = True
        self._t0 = time.time()
        self._done = False
        self._timer = QTimer(self)
        self._timer.setInterval(self.FRAME_MS)
        self._timer.timeout.connect(self._tick)

    # ------------------------------------------------ 帧
    def _load_frames(self) -> List[QPixmap]:
        d = Path(resource_path("assets/whale"))
        if not d.exists():
            return []
        out: List[QPixmap] = []
        for f in sorted(d.glob("f_*.jpg")):
            pm = QPixmap(str(f))
            if not pm.isNull():
                out.append(pm.scaled(self.IMG, self.IMG, Qt.KeepAspectRatio,
                                     Qt.SmoothTransformation))
        return out

    # ------------------------------------------------ 控制
    def start(self, caption: str = "正在唤醒深寻…", indeterminate: bool = True) -> None:
        self._caption = caption
        self._indeterminate = indeterminate
        self._pct = 0.0
        self._fi = 0
        self._t0 = time.time()
        self._done = False
        self._center_on_screen()
        self.show()
        self.raise_()
        self._timer.start()
        QApplication.processEvents()

    def _center_on_screen(self) -> None:
        g = QApplication.primaryScreen().availableGeometry()
        self.move(g.center().x() - self.width() // 2,
                  g.center().y() - self.height() // 2)

    def _tick(self) -> None:
        self._phase += 0.1
        if self._frames and self._fi < len(self._frames) - 1:
            self._fi += 1
        if not self._done and self._indeterminate:
            elapsed = time.time() - self._t0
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
        p.setRenderHint(QPainter.SmoothPixmapTransform, True)

        # 外层深海底
        bg = QRadialGradient(QPointF(self.W / 2, 240), 460)
        bg.setColorAt(0.0, QColor("#07182F"))
        bg.setColorAt(0.8, QColor("#02060D"))
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(bg))
        p.drawRoundedRect(QRectF(0, 0, self.W, self.H), 26, 26)
        p.setPen(QPen(QColor(255, 255, 255, 22), 1))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(QRectF(0.5, 0.5, self.W - 1, self.H - 1), 26, 26)

        img_rect = QRectF((self.W - self.IMG) / 2, 18, self.IMG, self.IMG)
        if self._frames:
            clip = QPainterPath()
            clip.addRoundedRect(img_rect, 26, 26)
            p.save()
            p.setClipPath(clip)
            p.drawPixmap(img_rect.topLeft(), self._frames[self._fi])
            p.restore()
            p.setPen(QPen(QColor(120, 217, 236, 45), 1))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(img_rect, 26, 26)
        else:
            # 帧图缺了就退化成静态徽章
            icon = QPixmap(resource_path("assets/icon.png"))
            if not icon.isNull():
                p.drawPixmap(img_rect.toRect(),
                             icon.scaled(img_rect.size().toSize(), Qt.KeepAspectRatio,
                                         Qt.SmoothTransformation))

        # 计时 + 说明
        elapsed = time.time() - self._t0
        caption = f"⏱ {self._caption}  {int(elapsed // 60)}:{int(elapsed % 60):02d}"
        p.setFont(QFont(FONT, 11, QFont.DemiBold))
        p.setPen(QColor("#E8EEFC"))
        p.drawText(QRectF(0, 496, self.W, 26), Qt.AlignCenter, caption)

        # 进度条
        track = QRectF(130, 534, 300, 10)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#16233A"))
        p.drawRoundedRect(track, 5, 5)
        w = max(6.0, track.width() * self._pct / 100.0)
        fill = QLinearGradient(track.topLeft(), QPointF(track.left() + w, track.top()))
        fill.setColorAt(0.0, QColor("#35499B") if not self._done else QColor("#4D6BFE"))
        fill.setColorAt(1.0, QColor("#78D9EC"))
        p.setBrush(QBrush(fill))
        p.drawRoundedRect(QRectF(track.left(), track.top(), w, track.height()), 5, 5)
        if not self._done:
            shimmer = track.left() + (track.width() * ((self._phase * 6) % 100) / 100)
            if shimmer < track.left() + w:
                p.setBrush(QColor(255, 255, 255, 70))
                p.drawRoundedRect(QRectF(shimmer, track.top(), 16, track.height()), 5, 5)

        p.setFont(QFont(FONT, 9))
        p.setPen(QColor("#8EA3C8"))
        p.drawText(QRectF(438, 528, 60, 22), Qt.AlignLeft, f"{int(self._pct)}%")
        p.drawText(QRectF(0, 596, self.W, 20), Qt.AlignCenter,
                   "ShenXun Agent · 深海鲸灵 · 本地 GGUF / 云端 API")
