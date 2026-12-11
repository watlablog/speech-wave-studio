import os
from pathlib import Path
import sys

from PySide6.QtCore import Qt, QTimer, QUrl, Signal, Slot
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtWidgets import QApplication, QPushButton


class PlaybackButton(QPushButton):
    error = Signal(str)

    def __init__(self, cursor):
        super().__init__("再生")
        self.setEnabled(False)
        self.cursor = cursor
        self.start_seconds: float | None = None
        self.player: QMediaPlayer | None = None
        # Select AVFoundation before Qt Multimedia initializes the default backend.
        self.native_playback = False
        if sys.platform == "darwin" and QApplication.platformName() == "cocoa":
            self.native_playback = os.environ.setdefault("QT_MEDIA_BACKEND", "darwin") == "darwin"
        self.preparing = False
        self.output = QAudioOutput(self)
        self.timer = QTimer(self)
        self.timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.timer.setInterval(30)
        self.timer.timeout.connect(self.show_position)
        self.clicked.connect(self.toggle_playback)
        self.cursor.sigDragged.connect(self.cursor_dragged)

    def release_player(self):
        self.timer.stop()
        previous, self.player = self.player, None
        if previous is not None:
            previous.stop()
            previous.setAudioOutput(None)
            previous.deleteLater()

    def load(self, path: Path, duration: float):
        self.release_player()
        self.preparing = self.native_playback
        self.start_seconds = None
        self.cursor.setBounds((0, duration))
        self.cursor.setValue(0)
        self.cursor.setMovable(True)
        self.setText("再生")
        self.setEnabled(False)
        # Each source owns its signals so a late end/error from the old WAV is ignored.
        self.player = QMediaPlayer(self)
        self.player.playbackStateChanged.connect(self.state_changed)
        self.player.mediaStatusChanged.connect(self.media_changed)
        self.player.errorOccurred.connect(self.playback_error)
        self.player.setAudioOutput(self.output)
        self.player.setSource(QUrl.fromLocalFile(str(path.resolve())))

    def toggle_playback(self):
        player = self.player
        if player is None:
            return
        state = player.playbackState()
        if state == QMediaPlayer.PlaybackState.PlayingState:
            player.pause()
            return
        if self.start_seconds is None:
            self.start_seconds = self.cursor.value()
            if self.start_seconds >= self.cursor.bounds()[1]:
                self.start_seconds = 0.0
                self.cursor.setValue(0)
            last_ms = max(0, player.duration() - 1)
            player.setPosition(min(round(self.start_seconds * 1000), last_ms))
        player.play()

    def cursor_dragged(self):
        if self.player and self.player.playbackState() == QMediaPlayer.PlaybackState.PausedState:
            self.start_seconds = None
            self.setText("再生")

    def show_position(self):
        if self.player and self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            position = self.player.position()
            if self.preparing:
                if position > 0:
                    self.player.pause()
                    self.finish_preparation()
            else:
                self.cursor.setValue(position / 1000)

    def finish_preparation(self):
        self.timer.stop()
        self.player.setAudioOutput(self.output)
        self.preparing = False
        self.setEnabled(True)

    @Slot(QMediaPlayer.PlaybackState)
    def state_changed(self, state):
        if self.sender() is not self.player or self.preparing:
            return
        playing = state == QMediaPlayer.PlaybackState.PlayingState
        self.cursor.setMovable(not playing)
        if playing:
            self.setText("一時停止")
            self.timer.start()
        else:
            self.timer.stop()
            if state == QMediaPlayer.PlaybackState.PausedState:
                self.cursor.setValue(self.player.position() / 1000)
                self.setText("再開")
            else:
                self.setText("再生")

    @Slot(QMediaPlayer.MediaStatus)
    def media_changed(self, status):
        if self.sender() is not self.player:
            return
        if status == QMediaPlayer.MediaStatus.LoadedMedia:
            if self.preparing:
                # Qt 6.8 AVFoundation seeks using currentTime.timescale. At initial
                # zero that can be 1, rounding a first seek down to a whole second.
                # Advance the clock without an output before accepting playback.
                self.player.setAudioOutput(None)
                self.player.play()
                self.timer.start()
            else:
                self.setEnabled(True)
        elif status == QMediaPlayer.MediaStatus.EndOfMedia and self.preparing:
            # A short WAV can finish before the first timer tick.
            self.finish_preparation()
        elif status == QMediaPlayer.MediaStatus.EndOfMedia and self.start_seconds is not None:
            self.cursor.setValue(self.start_seconds)
            self.start_seconds = None

    @Slot(QMediaPlayer.Error, str)
    def playback_error(self, _error, detail):
        if self.sender() is self.player:
            self.release_player()
            self.cursor.setMovable(True)
            self.setText("再生")
            self.setEnabled(False)
            self.error.emit(f"WAVを再生できません。{detail}")
