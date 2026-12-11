from __future__ import annotations

import json
from pathlib import Path
import sys

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import QPointF, QProcess, Qt, Slot
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import (QApplication, QFileDialog, QFrame, QHBoxLayout,
                               QLabel, QLineEdit, QMainWindow, QPushButton, QVBoxLayout,
                               QWidget)

from .core import Audio, InputError, MORA, ROOT, phonemes, read_wav
from .playback import PlaybackButton


APP_NAME = "Speech Wave Studio"
STYLE = """
QMainWindow, QWidget#root { background: #10151d; color: #e5edf2; }
QLabel { color: #e5edf2; }
QLabel#title { font-size: 22px; font-weight: 650; }
QLabel#file { color: #c0ccd6; }
QLabel#meta, QLabel#hint { color: #97a8b9; }
QFrame#panel { background: #171f2a; border: 1px solid #2e3a48; border-radius: 12px; }
QLineEdit { background: #0e151d; color: #eef6fb; padding: 10px;
            border: 1px solid #40505e; border-radius: 7px; }
QLineEdit:focus, QPushButton:focus { border: 1px solid #72dbc8; }
QPushButton { color: #e1edf4; background: #263342; padding: 8px 14px;
              font-weight: 550; border: 1px solid #435364; border-radius: 7px; }
QPushButton:hover { background: #344659; }
QPushButton#align { background: #75dfc6; color: #0c2924; border-color: #75dfc6; }
QPushButton#align:hover { background: #9aebd6; }
QPushButton:disabled, QPushButton#align:disabled { background: #26313a; color: #86949e; border-color: #34414a; }
"""


class RangeCursor(pg.InfiniteLine):
    def __init__(self, color, hover_color, handle_fraction):
        super().__init__(pos=0, angle=90, movable=False, pen=pg.mkPen(color, width=2),
                         hoverPen=pg.mkPen(hover_color, width=3),
                         markers=[("o", handle_fraction, 9)])
        self.handle_fraction = handle_fraction
        self.partner = None
        self.setZValue(10)

    def on_partner_handle(self, scene_pos):
        if self.partner is None or not self.partner.isVisible():
            return False
        rect = self.partner.boundingRect()
        along = rect.left() + self.partner.handle_fraction * rect.width()
        center = self.partner.mapToScene(QPointF(along, 0))
        return abs(scene_pos.x() - center.x()) <= 7 and abs(scene_pos.y() - center.y()) <= 9

    def hoverEvent(self, event):
        if not event.isExit() and self.on_partner_handle(event.scenePos()):
            self.setMouseHover(False)
            return
        super().hoverEvent(event)

    def mouseDragEvent(self, event):
        if event.isStart() and self.on_partner_handle(event.buttonDownScenePos()):
            return
        super().mouseDragEvent(event)


class Waveform(pg.PlotWidget):
    def __init__(self):
        super().__init__(background="#111923")
        self.setLabel("bottom", "時間", units="s", color="#abbfcd")
        self.getAxis("bottom").enableAutoSIPrefix(False)
        self.setLabel("left", "振幅", color="#abbfcd")
        for axis in ("bottom", "left"):
            self.getAxis(axis).setTextPen("#abbfcd")
            self.getAxis(axis).setPen("#465463")
        self.setMenuEnabled(False)
        self.hideButtons()
        self.setMouseEnabled(x=True, y=False)
        self.showGrid(x=True, y=True, alpha=0.13)
        self.curve = self.plot(pen=pg.mkPen("#7ddac4", width=1), clipToView=True,
                               autoDownsample=True, downsampleMethod="peak")
        self.playhead = RangeCursor("#ffda44", "#ffe775", 0.96)
        self.end_cursor = RangeCursor("#ff5968", "#ff8b96", 0.04)
        self.playhead.partner = self.end_cursor
        self.end_cursor.partner = self.playhead
        self.end_cursor.hide()
        self.addItem(self.playhead, ignoreBounds=True)
        self.addItem(self.end_cursor, ignoreBounds=True)
        self.overlays = []
        self.label_y = 1.0
        self.setYRange(-1, 1.25, padding=0)

    def set_audio(self, audio: Audio):
        self.clear_segments()
        self.curve.setData(np.arange(len(audio.samples)) / audio.rate, audio.samples)
        amplitude = max(float(np.max(np.abs(audio.samples))), 0.001)
        self.label_y = amplitude * 1.08
        self.setYRange(-amplitude * 1.1, amplitude * 1.48, padding=0)
        self.setLimits(xMin=0, xMax=audio.duration, minXRange=min(0.01, audio.duration))
        self.setXRange(0, audio.duration, padding=0)

    def clear_segments(self):
        for item in self.overlays:
            self.removeItem(item)
        self.overlays.clear()

    def set_segments(self, segments):
        self.clear_segments()
        for index, (start, end, label) in enumerate(segments):
            if index:
                line = pg.InfiniteLine(pos=start, angle=90, movable=False,
                                       pen=pg.mkPen("#f3b37c", width=1, style=Qt.PenStyle.DashLine))
                self.addItem(line, ignoreBounds=True)
                self.overlays.append(line)
            if label != "pau":
                tag = pg.TextItem(label, color="#ffcc97", fill="#17212b", anchor=(0.5, 0.5))
                tag.setPos((start + end) / 2, self.label_y)
                self.addItem(tag, ignoreBounds=True)
                self.overlays.append(tag)


class Window(QMainWindow):
    def __init__(self):
        super().__init__()
        self.audio: Audio | None = None
        self.directory = MORA
        self.job: QProcess | None = None
        self.setWindowTitle(APP_NAME)
        self.resize(980, 580)
        self.setMinimumSize(620, 420)
        root = QWidget(objectName="root")
        self.setCentralWidget(root)
        layout = QVBoxLayout(root)
        layout.setContentsMargins(25, 22, 25, 20)
        layout.setSpacing(14)

        bar = QHBoxLayout()
        bar.addWidget(QLabel(APP_NAME, objectName="title"))
        bar.addStretch()
        opener = QPushButton("WAVを開く…")
        opener.setShortcut("Ctrl+O")
        opener.clicked.connect(self.choose_wav)
        bar.addWidget(opener)
        layout.addLayout(bar)

        panel = QFrame(objectName="panel")
        plot_layout = QVBoxLayout(panel)
        plot_layout.setContentsMargins(14, 13, 14, 10)
        details = QHBoxLayout()
        self.file_label = QLabel("WAVが選択されていません", objectName="file")
        self.file_label.setTextFormat(Qt.TextFormat.PlainText)
        details.addWidget(self.file_label)
        details.addStretch()
        self.meta = QLabel(objectName="meta")
        details.addWidget(self.meta)
        plot_layout.addLayout(details)
        self.wave = Waveform()
        self.play_button = PlaybackButton(self.wave.playhead, self.wave.end_cursor)
        self.play_button.error.connect(lambda text: self.message(text, error=True))
        details.addWidget(self.play_button)
        self.wave.setToolTip("黄色は再生開始、赤は再生終了。線が近いときは上の黄・下の赤のつまみで調整。"
                             "波形をドラッグして移動、スクロールで拡大・縮小")
        plot_layout.addWidget(self.wave)
        layout.addWidget(panel, stretch=1)

        self.reading = QLineEdit()
        self.reading.setPlaceholderText("例：きゃく")
        caption = QLabel("発音どおりのひらがな")
        caption.setBuddy(self.reading)
        layout.addWidget(caption)
        controls = QHBoxLayout()
        controls.addWidget(self.reading, stretch=1)
        self.run_button = QPushButton("Alignment", objectName="align")
        self.run_button.setEnabled(False)
        controls.addWidget(self.run_button)
        layout.addLayout(controls)
        self.feedback = QLabel(objectName="hint")
        self.feedback.setTextFormat(Qt.TextFormat.PlainText)
        self.feedback.setWordWrap(True)
        layout.addWidget(self.feedback)
        self.reading.textChanged.connect(self.invalidate)
        self.reading.returnPressed.connect(self.start)
        self.run_button.clicked.connect(self.start)

    def message(self, text="", error=False):
        self.feedback.setStyleSheet("color: #ffae9d;" if error else "")
        self.feedback.setText(text)

    def invalidate(self):
        if self.job is not None:
            job, self.job = self.job, None
            job.kill()
        self.wave.clear_segments()
        self.run_button.setEnabled(self.audio is not None)
        self.message()

    def choose_wav(self):
        name, _ = QFileDialog.getOpenFileName(self, "WAVを開く", str(self.directory),
                                               "WAV音声 (*.wav *.WAV);;すべてのファイル (*)")
        if name:
            self.open_file(Path(name))

    def open_file(self, path: Path):
        try:
            audio = read_wav(path)
        except InputError as exc:
            self.invalidate()
            self.message(str(exc), error=True)
            return
        self.invalidate()
        self.audio = audio
        self.directory = path.parent
        self.file_label.setText(path.name)
        self.meta.setText(f"{audio.rate:,} Hz   ·   {audio.channels} ch   ·   {audio.duration:.3f} 秒")
        self.wave.set_audio(audio)
        self.play_button.load(path, audio.rate, len(audio.samples))
        self.run_button.setEnabled(True)
        self.reading.setFocus()

    def start(self):
        if self.audio is None or self.job is not None:
            return
        self.wave.clear_segments()
        try:
            tokens = phonemes(self.reading.text())
        except InputError as exc:
            self.message(str(exc), error=True)
            return
        job = QProcess(self)
        self.job = job
        job.setWorkingDirectory(str(ROOT))
        job.finished.connect(self.process_finished)
        job.errorOccurred.connect(self.process_error)
        self.message("アライメント中…")
        self.run_button.setEnabled(False)
        job.start(sys.executable, ["-m", "speech_wave_studio.worker"])
        header = json.dumps({"rate": self.audio.rate, "tokens": tokens}) + "\n"
        job.write(header.encode("utf-8"))
        job.write(self.audio.samples.astype("<f4", copy=False).tobytes())
        job.closeWriteChannel()

    @Slot(QProcess.ProcessError)
    def process_error(self, error):
        if error == QProcess.ProcessError.FailedToStart:
            self.finished(self.sender(), -1)

    @Slot(int, QProcess.ExitStatus)
    def process_finished(self, code, _exit_status):
        self.finished(self.sender(), code)

    def finished(self, job, code):
        job.deleteLater()
        if job is not self.job:
            return
        self.job = None
        self.run_button.setEnabled(True)
        try:
            if code != 0:
                raise ValueError()
            result = json.loads(bytes(job.readAllStandardOutput()))
            if "error" in result:
                self.message(result["error"], error=True)
                return
            self.wave.set_segments(result["segments"])
            self.message()
        except (ValueError, KeyError):
            self.message("解析を完了できませんでした。セットアップと入力内容を確認してください。", error=True)

    def closeEvent(self, event):
        self.play_button.shutdown()
        for job in self.findChildren(QProcess):
            if job.state() != QProcess.ProcessState.NotRunning:
                job.kill()
                job.waitForFinished(2000)
        super().closeEvent(event)


def main():
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationDisplayName(APP_NAME)
    app.setStyle("Fusion")
    palette = app.palette()
    for role, color in {"Window": "#10151d", "WindowText": "#e5edf2", "Base": "#111923",
                        "Text": "#e5edf2", "Button": "#263342", "ButtonText": "#e5edf2",
                        "Highlight": "#3d776e", "HighlightedText": "#ffffff"}.items():
        palette.setColor(getattr(QPalette.ColorRole, role), QColor(color))
    app.setPalette(palette)
    app.setStyleSheet(STYLE)
    window = Window()
    window.show()
    sys.exit(app.exec())
