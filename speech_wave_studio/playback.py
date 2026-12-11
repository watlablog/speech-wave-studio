import os
from pathlib import Path
import sys

from PySide6.QtCore import QSignalBlocker, Qt, QTimer, QUrl, Signal, Slot
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtWidgets import QApplication, QPushButton

from .clip import ClipWriter


class PlaybackButton(QPushButton):
    error = Signal(str)

    def __init__(self, cursor, end_cursor):
        super().__init__("再生")
        self.setEnabled(False)
        self.cursor = cursor
        self.end_cursor = end_cursor
        self.path: Path | None = None
        self.rate = 1
        self.total_frames = 0
        self.min_gap = 0
        self.start_frame = self.end_frame = 0
        self.paused_frame: int | None = None

        self.player: QMediaPlayer | None = None
        self.media_frames: tuple[int, int] | None = None
        self.writer: ClipWriter | None = None
        self.pending = False
        if sys.platform == "darwin" and QApplication.platformName() == "cocoa":
            os.environ.setdefault("QT_MEDIA_BACKEND", "darwin")
        self.output = QAudioOutput(self)
        self.timer = QTimer(self)
        self.timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.timer.setInterval(30)
        self.timer.timeout.connect(self.show_position)
        self.clicked.connect(self.toggle_playback)
        self.cursor.sigPositionChanged.connect(self.start_changed)
        self.end_cursor.sigPositionChanged.connect(self.end_changed)

    def update_controls(self):
        playing = self.player is not None and self.player.isPlaying()
        movable = self.path is not None and not playing
        self.cursor.setMovable(movable)
        self.end_cursor.setMovable(movable)
        self.setEnabled(self.path is not None and not self.pending)
        if self.pending:
            self.setText("準備中…")
        elif playing:
            self.setText("一時停止")
        elif self.paused_frame is not None:
            self.setText("再開")
        else:
            self.setText("再生")

    def discard_media(self):
        self.pending = False
        self.timer.stop()
        if self.writer is not None:
            self.writer.requestInterruption()
            self.writer = None
        previous, self.player = self.player, None
        self.media_frames = None
        if previous is not None:
            previous.stop()
            previous.setSource(QUrl())
            previous.setAudioOutput(None)
            previous.deleteLater()

    def shutdown(self):
        self.discard_media()
        for writer in self.findChildren(ClipWriter):
            writer.requestInterruption()
            writer.wait()
            writer.discard()

    def load(self, path: Path, rate: int, frames: int):
        self.discard_media()
        self.path = path.resolve()
        self.rate = rate
        self.total_frames = self.end_frame = frames
        self.min_gap = min(frames, (rate + 999) // 1000)
        self.start_frame = 0
        self.paused_frame = None
        for line, frame in ((self.cursor, 0), (self.end_cursor, frames)):
            with QSignalBlocker(line):
                line.setBounds((0, frames / rate))
                line.setValue(frame / rate)
        self.end_cursor.show()
        self.update_controls()

    def set_line(self, line, frame):
        # Playback motion and sample-grid snapping are not user edits.
        with QSignalBlocker(line):
            line.setValue(frame / self.rate)

    def start_changed(self):
        frame = min(round(self.cursor.value() * self.rate), self.end_frame - self.min_gap)
        self.set_line(self.cursor, frame)
        if frame != self.start_frame or self.paused_frame is not None:
            self.discard_media()
            self.start_frame = frame
            self.paused_frame = None
            self.update_controls()

    def end_changed(self):
        earliest = self.start_frame + self.min_gap
        if self.paused_frame is not None:
            earliest = max(earliest, min(self.end_frame, self.paused_frame + self.min_gap))
        frame = max(earliest, round(self.end_cursor.value() * self.rate))
        self.set_line(self.end_cursor, frame)
        if frame != self.end_frame:
            self.discard_media()
            self.end_frame = frame
            self.update_controls()

    def toggle_playback(self):
        if self.path is None or self.pending:
            return
        if self.player is not None and self.player.isPlaying():
            self.player.pause()
            if self.player.mediaStatus() != QMediaPlayer.MediaStatus.EndOfMedia:
                self.paused_frame = self.playing_frame()
                self.set_line(self.cursor, self.paused_frame)
            self.update_controls()
            return
        if self.paused_frame is not None and self.player is not None:
            self.begin_playback()
            return

        first = self.start_frame if self.paused_frame is None else self.paused_frame
        interval = (first, self.end_frame)
        if self.player is not None and self.media_frames == interval:
            self.player.setPosition(0)
            self.begin_playback()
            return

        self.discard_media()
        self.pending = True
        self.update_controls()
        if interval == (0, self.total_frames):
            self.open_media(self.path, interval)
        else:
            self.writer = ClipWriter(self.path, self.rate, interval, self)
            self.writer.finished.connect(self.clip_finished)
            self.writer.start()

    @Slot()
    def clip_finished(self):
        writer = self.sender()
        if writer is self.writer:
            self.writer = None
            if writer.error:
                self.report_error(writer.error)
            else:
                # Keep the backing file until the player using it has been destroyed.
                directory, writer.directory = writer.directory, None
                self.open_media(Path(directory.name) / "selection.wav", writer.frames, directory)
        writer.discard()
        writer.deleteLater()

    def open_media(self, path, interval, directory=None):
        self.media_frames = interval
        self.player = QMediaPlayer(self)
        if directory is not None:
            self.player.destroyed.connect(lambda: directory.cleanup())
        self.player.mediaStatusChanged.connect(self.media_changed)
        self.player.playbackStateChanged.connect(self.state_changed)
        self.player.errorOccurred.connect(self.playback_error)
        self.player.setAudioOutput(self.output)
        self.player.setSource(QUrl.fromLocalFile(str(path)))

    def begin_playback(self):
        self.pending = False
        self.paused_frame = None
        self.player.play()
        self.update_controls()

    def playing_frame(self):
        first, end = self.media_frames
        # The end frame is exclusive, including when the player's ms clock rounds up.
        return min(end - 1, first + round(self.player.position() * self.rate / 1000))

    def show_position(self):
        if self.player is not None and self.player.isPlaying():
            self.set_line(self.cursor, self.playing_frame())

    @Slot(QMediaPlayer.PlaybackState)
    def state_changed(self, state):
        if self.sender() is not self.player:
            return
        if state == QMediaPlayer.PlaybackState.PlayingState:
            self.timer.start()
        else:
            self.timer.stop()
        self.update_controls()

    @Slot(QMediaPlayer.MediaStatus)
    def media_changed(self, status):
        if self.sender() is not self.player:
            return
        if status == QMediaPlayer.MediaStatus.LoadedMedia and self.pending:
            self.begin_playback()
        elif status == QMediaPlayer.MediaStatus.EndOfMedia:
            self.timer.stop()
            self.paused_frame = None
            self.set_line(self.cursor, self.start_frame)
            self.update_controls()

    def report_error(self, detail):
        self.discard_media()
        if self.paused_frame is None:
            self.set_line(self.cursor, self.start_frame)
        self.update_controls()
        self.error.emit(f"WAVを再生できません。{detail}")

    @Slot(QMediaPlayer.Error, str)
    def playback_error(self, _error, detail):
        if self.sender() is self.player:
            self.report_error(detail)
