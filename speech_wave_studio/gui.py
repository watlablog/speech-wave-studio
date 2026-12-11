from __future__ import annotations

import json
from pathlib import Path
import sys

from PySide6.QtCore import QProcess, Qt, Slot
from PySide6.QtGui import QColor, QKeySequence, QPalette
from PySide6.QtWidgets import (QApplication, QFileDialog, QFrame, QHBoxLayout,
                               QLabel, QLineEdit, QMainWindow, QPushButton, QSizePolicy,
                               QSlider, QStackedWidget, QStyle, QVBoxLayout, QWidget)

from .core import Audio, InputError, MORA, ROOT, phonemes, read_wav
from .editing import FeedIn, FeedInWriter, Revision
from .playback import PlaybackButton
from .waveform import Waveform


APP_NAME = "Speech Wave Studio"
STYLE = """
QMainWindow, QWidget#root { background: #10151d; color: #e5edf2; }
QLabel { color: #e5edf2; }
QLabel#title { font-size: 22px; font-weight: 650; }
QLabel#file { color: #c0ccd6; }
QLabel#meta, QLabel#hint { color: #97a8b9; }
QFrame#panel { background: #171f2a; border: 1px solid #2e3a48; border-radius: 12px; }
QFrame#effect { background: #18231e; border: 1px solid #45573c; border-radius: 10px; }
QFrame#divider { background: #41505c; }
QFrame#timeHandle { background: #9ed8ce; border: 1px solid #b3e9df; border-radius: 4px; }
QFrame#timeHandle:hover, QFrame#timeHandle:focus { background: #cefff4; border-color: white; }
QFrame#timeHandle:disabled { background: #465560; border-color: #566570; }
QLabel#gainValue { color: #c6ee8a; font-weight: 600; }
QSlider::groove:horizontal { background: #394940; height: 4px; border-radius: 2px; }
QSlider::sub-page:horizontal { background: #a8d667; border-radius: 2px; }
QSlider::handle:horizontal { background: #d3f59d; width: 16px; margin: -6px 0; border-radius: 8px; }
QLineEdit { background: #0e151d; color: #eef6fb; padding: 10px;
            border: 1px solid #40505e; border-radius: 7px; }
QLineEdit:focus, QPushButton:focus { border: 1px solid #72dbc8; }
QPushButton { color: #e1edf4; background: #263342; padding: 8px 14px;
              font-weight: 550; border: 1px solid #435364; border-radius: 7px; }
QPushButton:hover { background: #344659; }
QPushButton#align { background: #75dfc6; color: #0c2924; border-color: #75dfc6; }
QPushButton#align:hover { background: #9aebd6; }
QPushButton#transport { background: #b2e3dc; border-radius: 18px; padding: 1px; }
QPushButton#transport:hover { background: #d0f5ed; }
QPushButton#effectToggle:checked, QPushButton#assign { background: #badf86; color: #182315; border-color: #badf86; }
QPushButton#restore { background: transparent; }
QPushButton#transport:disabled, QPushButton#assign:disabled { background: #37423e; border-color: #46504b; color: #859184; }
QPushButton:disabled, QPushButton#align:disabled { background: #26313a; color: #86949e; border-color: #34414a; }
"""


class FeedInPanel(QFrame):
    def __init__(self):
        super().__init__(objectName="effect")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(18, 12, 18, 12)
        layout.setSpacing(22)
        self.steepness = self.add_slider(layout, "Steepness", 0, 100)
        self.position = self.add_slider(layout, "Rise position", 1, 99, "%")
        self.notice = QLabel("Select at least two samples.")
        self.notice.hide()
        layout.addWidget(self.notice)
        self.assign = QPushButton("Assign", objectName="assign")
        self.assign.setAccessibleName("Apply Feed-in to the selection")
        layout.addWidget(self.assign)

    def add_slider(self, layout, title, minimum, maximum, suffix=""):
        column = QVBoxLayout()
        row = QHBoxLayout()
        label = QLabel(title)
        value = QLabel(f"50{suffix}", objectName="gainValue")
        row.addWidget(label)
        row.addStretch()
        row.addWidget(value)
        column.addLayout(row)
        slider = QSlider(Qt.Orientation.Horizontal)
        slider.setAccessibleName(title)
        label.setBuddy(slider)
        slider.setRange(minimum, maximum)
        slider.setValue(50)
        slider.valueChanged.connect(lambda n: value.setText(f"{n}{suffix}"))
        column.addWidget(slider)
        layout.addLayout(column, stretch=1)
        return slider

    def effect(self):
        return FeedIn(self.steepness.value(), self.position.value())


class Window(QMainWindow):
    def __init__(self):
        super().__init__()
        self.original: Revision | None = None
        self.edit_job: FeedInWriter | None = None
        self.directory = MORA
        self.job: QProcess | None = None
        self.setWindowTitle(APP_NAME)
        self.resize(980, 660)
        self.setMinimumSize(680, 510)
        root = QWidget(objectName="root")
        self.setCentralWidget(root)
        layout = QVBoxLayout(root)
        layout.setContentsMargins(25, 22, 25, 20)
        layout.setSpacing(14)

        bar = QHBoxLayout()
        bar.addWidget(QLabel(APP_NAME, objectName="title"))
        bar.addStretch()
        file_info = QVBoxLayout()
        file_info.setSpacing(2)
        self.file_label = QLabel("No WAV file selected", objectName="file")
        self.file_label.setTextFormat(Qt.TextFormat.PlainText)
        self.file_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.file_label.setAlignment(Qt.AlignmentFlag.AlignRight)
        file_info.addWidget(self.file_label)
        self.meta = QLabel(objectName="meta")
        self.meta.setAlignment(Qt.AlignmentFlag.AlignRight)
        file_info.addWidget(self.meta)
        bar.addLayout(file_info, stretch=2)
        opener = QPushButton("Open WAV…")
        opener.setIcon(self.style().standardIcon(QStyle.StandardPixmap.SP_DialogOpenButton))
        opener.setShortcut(QKeySequence.StandardKey.Open)
        opener.clicked.connect(self.choose_wav)
        bar.addWidget(opener)
        layout.addLayout(bar)

        panel = QFrame(objectName="panel")
        plot_layout = QVBoxLayout(panel)
        plot_layout.setContentsMargins(14, 12, 14, 10)
        self.wave = Waveform()
        self.play_button = PlaybackButton(self.wave.start_cursor, self.wave.end_cursor, self.wave.playhead)
        self.play_button.error.connect(lambda text: self.message(text, error=True))
        self.wave.setToolTip("Yellow marks the start and red marks the end. "
                             "Drag the white center handle to seek while paused.")
        plot_layout.addWidget(self.wave)
        plot_layout.addWidget(self.wave.time_slider)
        toolbar = QHBoxLayout()
        toolbar.setSpacing(10)
        toolbar.addWidget(self.play_button)
        self.range_label = QLabel(objectName="meta")
        toolbar.addWidget(self.range_label)
        divider = QFrame(objectName="divider")
        divider.setFixedSize(1, 22)
        toolbar.addWidget(divider)
        self.feed_button = QPushButton("Feed-in", objectName="effectToggle")
        self.feed_button.setCheckable(True)
        self.feed_button.setEnabled(False)
        toolbar.addWidget(self.feed_button)
        toolbar.addStretch()
        self.restore_button = QPushButton("Restore original audio", objectName="restore")
        self.restore_button.setEnabled(False)
        self.restore_button.clicked.connect(self.restore_audio)
        toolbar.addWidget(self.restore_button)
        plot_layout.addLayout(toolbar)
        layout.addWidget(panel, stretch=1)

        self.settings = FeedInPanel()
        self.settings_slot = QStackedWidget()
        self.settings_slot.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.settings_slot.addWidget(QWidget())
        self.settings_slot.addWidget(self.settings)
        layout.addWidget(self.settings_slot)

        self.reading = QLineEdit()
        self.reading.setPlaceholderText("例：きゃく")
        caption = QLabel("Pronunciation in hiragana")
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
        self.feed_button.toggled.connect(self.toggle_settings)
        self.settings.steepness.valueChanged.connect(self.refresh_preview)
        self.settings.position.valueChanged.connect(self.refresh_preview)
        self.settings.assign.clicked.connect(self.apply_feed_in)
        self.play_button.selectionChanged.connect(self.refresh_preview)
        self.play_button.transportChanged.connect(self.update_edit_controls)
        self.refresh_preview()

    @property
    def audio(self) -> Audio | None:
        source = self.play_button.source
        return source.audio if source is not None else None

    def toggle_settings(self, opened):
        self.settings_slot.setCurrentIndex(int(opened))
        self.refresh_preview()

    def refresh_preview(self):
        player = self.play_button
        first, end = player.start_frame, player.end_frame
        self.range_label.setText(f"{first/player.rate:.3f} – {end/player.rate:.3f} s" if self.audio else "")
        effect = self.settings.effect() if self.feed_button.isChecked() else None
        self.wave.preview(first, end, player.rate, effect)
        self.update_edit_controls()

    def update_edit_controls(self):
        player = self.play_button
        available = self.audio is not None and not (player.playing or player.pending)
        two_samples = player.end_frame - player.start_frame >= 2
        self.settings.notice.setVisible(self.audio is not None and not two_samples)
        self.settings.assign.setEnabled(available and two_samples and self.edit_job is None)
        self.settings.assign.setToolTip("Apply to selection" if two_samples else "Select at least two samples.")
        self.settings.assign.setText("Applying…" if self.edit_job else "Assign")
        self.restore_button.setEnabled(available and player.source is not self.original)

    def apply_feed_in(self):
        if not self.settings.assign.isEnabled() or not self.feed_button.isChecked():
            return
        player = self.play_button
        self.edit_job = FeedInWriter(player.source, player.start_frame, player.end_frame,
                                     self.settings.effect(), self)
        player.editing = True
        player.update_controls()
        self.edit_job.finished.connect(self.edit_finished)
        self.edit_job.start()

    @Slot()
    def edit_finished(self):
        job = self.sender()
        job.deleteLater()
        if job is not self.edit_job:
            return
        self.edit_job = None
        self.play_button.editing = False
        if job.result is None:
            self.play_button.update_controls()
            self.message(job.error, error=True)
        else:
            self.set_revision(job.result)

    def set_revision(self, revision):
        self.invalidate()
        self.play_button.replace_source(revision)
        self.wave.set_audio(revision.audio, keep_view=True)
        self.refresh_preview()

    def cancel_edit(self):
        if self.edit_job is not None:
            self.edit_job.requestInterruption()
            self.edit_job = None
        self.play_button.editing = False

    def restore_audio(self):
        if self.restore_button.isEnabled():
            self.cancel_edit()
            self.set_revision(self.original)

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
        # Keep the dialog controls in the same language as the rest of the window.
        name, _ = QFileDialog.getOpenFileName(self, "Open WAV", str(self.directory),
                                              "WAV audio (*.wav *.WAV);;All files (*)",
                                              options=QFileDialog.Option.DontUseNativeDialog)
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
        self.cancel_edit()
        self.original = Revision(path.resolve(), audio)
        self.directory = path.parent
        self.file_label.setText(path.name)
        self.file_label.setToolTip(str(path))
        self.meta.setText(f"{audio.rate:,} Hz   ·   {audio.channels} ch   ·   {audio.duration:.3f} s")
        self.wave.set_audio(audio)
        self.feed_button.setEnabled(True)
        self.feed_button.setChecked(False)
        self.settings.steepness.setValue(50)
        self.settings.position.setValue(50)
        self.play_button.load(self.original)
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
        self.message("Aligning…")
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
            self.message("Alignment failed. Check the setup and the pronunciation you entered.", error=True)

    def closeEvent(self, event):
        self.cancel_edit()
        for writer in self.findChildren(FeedInWriter):
            writer.requestInterruption()
            writer.wait()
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
