import os
from pathlib import Path
import shutil
import tempfile
import time
import unittest
from unittest.mock import patch
import wave

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import pyqtgraph as pg
from PySide6.QtCore import QPoint, QPointF, QCoreApplication, QEventLoop, Qt, QTimer
from PySide6.QtMultimedia import QMediaPlayer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from speech_wave_studio.core import MORA, ROOT
from speech_wave_studio.gui import Window


def run_event_loop(ms):
    # exec() releases the GIL while Qt's audio and GUI threads exchange events.
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


class GuiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.win = Window()
        self.win.play_button.output.setMuted(True)
        self.win.show()
        self.addCleanup(self.win.close)

    def wait_for(self, condition):
        deadline = time.monotonic() + 5
        while not condition() and time.monotonic() < deadline:
            run_event_loop(10)
        self.assertTrue(condition(), self.win.feedback.text())

    def drag_playhead(self, target):
        wave = self.win.wave
        view = wave.getViewBox()

        def viewport_point(seconds):
            return wave.mapFromScene(view.mapViewToScene(QPointF(seconds, 0)))

        # Grab just inside the viewport, even when the line is at the left edge.
        start = viewport_point(wave.playhead.value()) + QPoint(2, 0)
        finish = viewport_point(target) + QPoint(2, 0)
        widget = wave.viewport()
        QTest.mouseMove(widget, start)
        run_event_loop(40)
        QTest.mousePress(widget, Qt.MouseButton.LeftButton, pos=start)
        QTest.mouseMove(widget, (start + finish) / 2)
        run_event_loop(40)
        QTest.mouseMove(widget, finish)
        run_event_loop(40)
        QTest.mouseRelease(widget, Qt.MouseButton.LeftButton, pos=finish)
        self.assertAlmostEqual(wave.playhead.value(), target, delta=0.01)

    def test_play_pause_resume_and_replay(self):
        button = self.win.play_button
        cursor = self.win.wave.playhead
        self.assertFalse(button.isEnabled())
        self.assertEqual(cursor.value(), 0)
        self.win.open_file(next((MORA / "adult_male").glob("p-001_*.wav")))
        self.wait_for(button.isEnabled)
        self.drag_playhead(0.2)
        start = cursor.value()
        button.click()
        self.wait_for(lambda: cursor.value() > start + 0.08)
        self.assertEqual(button.text(), "一時停止")
        self.assertFalse(cursor.movable)
        self.assertAlmostEqual(cursor.value(), button.player.position() / 1000, delta=0.08)
        button.click()
        paused = cursor.value()
        run_event_loop(90)
        self.assertTrue(cursor.movable)
        self.assertEqual(button.text(), "再開")
        self.assertEqual(cursor.value(), paused)
        button.click()
        self.wait_for(lambda: cursor.value() > paused + 0.05)
        self.wait_for(lambda: button.text() == "再生")
        self.assertEqual(cursor.value(), start)
        button.click()
        self.wait_for(lambda: cursor.value() > start + 0.05)
        self.assertGreaterEqual(button.player.position(), round(start * 1000))
        self.wait_for(lambda: button.text() == "再生")
        self.assertEqual(cursor.value(), start)

    def test_drag_after_pause_and_play_from_end(self):
        button = self.win.play_button
        cursor = self.win.wave.playhead
        self.win.open_file(next((MORA / "adult_female").glob("p-001_*.wav")))
        self.wait_for(button.isEnabled)
        button.click()
        self.wait_for(lambda: cursor.value() > 0.08)
        button.click()
        self.drag_playhead(0.6)
        self.assertEqual(button.text(), "再生")
        start = cursor.value()
        button.click()
        self.wait_for(lambda: button.text() == "再生")
        self.assertEqual(cursor.value(), start)
        cursor.setValue(self.win.audio.duration)
        button.click()
        self.wait_for(lambda: 0.05 < cursor.value() < 0.5)
        self.wait_for(lambda: button.text() == "再生")
        self.assertEqual(cursor.value(), 0)

    def test_fractional_seek_on_first_play_and_replay(self):
        button = self.win.play_button
        cursor = self.win.wave.playhead
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "seek.wav"
            with wave.open(str(path), "wb") as wav:
                wav.setparams((2, 2, 16000, 0, "NONE", "not compressed"))
                wav.writeframes(bytes(4 * 16000 * 4))
            self.win.open_file(path)
            self.wait_for(button.isEnabled)
            self.assertEqual(cursor.value(), 0)
            cursor.setValue(2.75)
            for _ in range(2):
                button.click()
                run_event_loop(300)
                self.assertGreaterEqual(button.player.position(), 2750)
                self.assertGreaterEqual(cursor.value(), 2.75)
                self.wait_for(lambda: button.text() == "再生")
                self.assertEqual(cursor.value(), 2.75)

    def test_replacing_playing_wav_ignores_stale_events(self):
        button = self.win.play_button
        cursor = self.win.wave.playhead
        wav = next((MORA / "adult_male").glob("p-001_*.wav"))
        self.win.open_file(wav)
        self.wait_for(button.isEnabled)
        button.click()
        self.wait_for(lambda: cursor.value() > 0.05)
        old_player = button.player
        self.win.open_file(MORA / "adult_female" / wav.name)
        self.assertEqual(old_player.playbackState(), QMediaPlayer.PlaybackState.StoppedState)
        self.assertEqual(cursor.value(), 0)
        self.assertEqual(button.text(), "再生")
        cursor.setValue(0.25)
        old_player.mediaStatusChanged.emit(QMediaPlayer.MediaStatus.EndOfMedia)
        self.assertEqual(cursor.value(), 0.25)
        self.wait_for(button.isEnabled)
        with patch("speech_wave_studio.gui.QFileDialog.getOpenFileName", return_value=("", "")):
            self.win.choose_wav()
        self.win.open_file(MORA / "missing.wav")
        self.assertEqual(cursor.value(), 0.25)
        self.assertTrue(button.isEnabled())
        self.win.reading.setText("あ")
        self.win.run_button.click()
        self.complete()
        self.assertEqual(cursor.value(), 0.25)
        self.assertTrue(cursor.isVisible())
        self.assertTrue(self.win.wave.overlays)

    def complete(self, expected_error=""):
        deadline = time.monotonic() + 25
        while self.win.job is not None and time.monotonic() < deadline:
            run_event_loop(20)
        self.assertIsNone(self.win.job)
        self.assertTrue(self.win.run_button.isEnabled())
        if expected_error:
            self.assertIn(expected_error, self.win.feedback.text())
        else:
            self.assertEqual(self.win.feedback.text(), "")

    def test_real_gui_boundaries(self):
        for voice in ("adult_male", "adult_female"):
            for pattern, reading, expected in (("p-001_*", "あ", ["a"]), ("p-072_*", "きゃ", ["ky", "a"])):
                with self.subTest(voice=voice, reading=reading):
                    wav = next((MORA / voice).glob(pattern))
                    with patch("speech_wave_studio.gui.QFileDialog.getOpenFileName", return_value=(str(wav), "")):
                        self.win.choose_wav()
                    self.win.reading.setText(reading)
                    self.win.run_button.click()
                    self.complete()
                    lines = [o.value() for o in self.win.wave.overlays if isinstance(o, pg.InfiniteLine)]
                    labels = [o for o in self.win.wave.overlays if isinstance(o, pg.TextItem)]
                    self.assertEqual(len(lines), len(expected) + 1)
                    self.assertEqual([o.toPlainText() for o in labels], expected)
                    for tag, start, end in zip(labels, lines, lines[1:]):
                        self.assertAlmostEqual(tag.pos().x(), (start + end) / 2)

    def test_file_change_and_invalid_reading(self):
        wav = next((MORA / "adult_male").glob("p-001_*"))
        self.win.open_file(wav)
        self.win.reading.setText("あ")
        self.win.start()
        first = self.win.job
        self.win.open_file(MORA / "adult_female" / wav.name)
        self.win.reading.setText("あA")
        self.win.run_button.click()
        first.waitForFinished(5000)
        QCoreApplication.processEvents()
        self.assertIsNone(self.win.job)
        self.assertIn("ひらがな", self.win.feedback.text())
        self.assertEqual(self.win.wave.overlays, [])
        self.assertTrue(self.win.run_button.isEnabled())

    def test_worker_without_model_then_retry(self):
        self.win.open_file(next((MORA / "adult_male").glob("p-001_*.wav")))
        self.win.reading.setText("あ")
        with tempfile.TemporaryDirectory() as directory:
            # Reproduce a fresh checkout whose local model has not yet been installed.
            tmp = Path(directory)
            shutil.copytree(ROOT / "speech_wave_studio", tmp / "speech_wave_studio")
            with patch("speech_wave_studio.gui.ROOT", tmp):
                self.win.run_button.click()
                self.complete("モデルがありません")
        self.assertEqual(self.win.wave.overlays, [])
        self.win.run_button.click()
        self.complete()
        self.assertTrue(self.win.wave.overlays)
