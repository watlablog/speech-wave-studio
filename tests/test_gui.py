import os
from pathlib import Path
import shutil
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
import wave

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import pyqtgraph as pg
import numpy as np
import soundfile as sf
from PySide6.QtCore import QPoint, QPointF, QCoreApplication, QEventLoop, Qt, QTimer
from PySide6.QtMultimedia import QMediaPlayer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from speech_wave_studio.core import MORA, ROOT
from speech_wave_studio.clip import ClipWriter
from speech_wave_studio.editing import FeedInWriter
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

    def drag_line(self, line, target, *, handle=False):
        wave = self.win.wave
        view = wave.getViewBox()
        run_event_loop(40)
        low, high = view.viewRange()[1]
        y = low + line.handle_fraction * (high - low) if handle else 0

        def viewport_point(seconds):
            return wave.mapFromScene(view.mapViewToScene(QPointF(seconds, y)))

        offset = QPoint(-2 if line is wave.end_cursor else 2, 0)
        start = viewport_point(line.value()) + offset
        finish = viewport_point(target) + offset
        widget = wave.viewport()
        QTest.mouseMove(widget, start)
        run_event_loop(40)
        QTest.mousePress(widget, Qt.MouseButton.LeftButton, pos=start)
        QTest.mouseMove(widget, (start + finish) / 2)
        run_event_loop(40)
        QTest.mouseMove(widget, finish)
        run_event_loop(40)
        QTest.mouseRelease(widget, Qt.MouseButton.LeftButton, pos=finish)

    def drag_playhead(self, target):
        self.drag_line(self.win.wave.start_cursor, target)
        self.assertAlmostEqual(self.win.wave.start_cursor.value(), target, delta=0.01)

    def test_time_slider_drag_and_plot_zoom_stay_in_sync(self):
        wave = self.win.wave
        slider = wave.time_slider
        self.assertFalse(slider.isEnabled())
        self.win.open_file(next((MORA / "adult_male").glob("p-001_*.wav")))
        QCoreApplication.processEvents()
        duration = self.win.audio.duration
        view = wave.getViewBox()
        amplitude = view.viewRange()[1]
        track = slider.right.x() - slider.left.geometry().right() - 1
        tolerance = duration / track

        def drag(handle, fraction):
            start = handle.rect().center()
            self.assertIs(slider.childAt(handle.mapToParent(start)), handle)
            end = handle.mapToParent(start) + QPoint(round(fraction * track), 0)
            QTest.mousePress(handle, Qt.MouseButton.LeftButton, pos=start)
            QTest.mouseMove(handle, handle.mapFromParent(end))
            QTest.mouseRelease(handle, Qt.MouseButton.LeftButton, pos=handle.mapFromParent(end))

        drag(slider.left, 0.25)
        left, right = view.viewRange()[0]
        self.assertAlmostEqual(left, duration * 0.25, delta=tolerance)
        self.assertEqual(right, duration)
        drag(slider.right, -0.25)
        self.assertEqual(view.viewRange()[0][0], left)
        self.assertAlmostEqual(view.viewRange()[0][1], duration * 0.75, delta=tolerance)

        right = view.viewRange()[0][1]
        drag(slider.left, 0.6)
        np.testing.assert_allclose(view.viewRange()[0], (right - 0.010, right))
        drag(slider.right, -0.4)
        np.testing.assert_allclose(view.viewRange()[0], (right - 0.010, right))

        view.scaleBy(x=4)
        view.translateBy(x=-0.1)
        left, right = view.viewRange()[0]
        self.assertAlmostEqual(right - left, 0.04)
        self.assertAlmostEqual(slider.left.x(), track * left / duration, delta=0.5)
        self.assertAlmostEqual(slider.right.x() - slider.left.width(),
                               track * right / duration, delta=0.5)
        self.assertEqual(view.viewRange()[1], amplitude)
        self.assertEqual((wave.start_cursor.value(), wave.end_cursor.value()), (0, duration))

    def test_time_slider_resets_on_file_change_and_disables_for_short_audio(self):
        wave = self.win.wave
        slider = wave.time_slider
        with tempfile.TemporaryDirectory() as directory:
            for index, frames in enumerate((16000, 160, 8, 32000)):
                path = Path(directory) / f"{index}.wav"
                sf.write(path, np.zeros(frames), 16000)
                self.win.open_file(path)
                self.assertEqual(wave.viewRange()[0], [0, frames / 16000])
                self.assertEqual(slider.isEnabled(), frames > 160)
                self.assertEqual(slider.left.x(), 0)
                self.assertEqual(slider.right.geometry().right(), slider.width() - 1)
                wave.setXRange(0.2, 0.5, padding=0)
                if frames <= 160:
                    np.testing.assert_allclose(wave.viewRange()[0], (0, frames / 16000), atol=1e-15)

    def test_play_pause_resume_and_replay(self):
        button = self.win.play_button
        cursor = self.win.wave.start_cursor
        self.assertFalse(button.isEnabled())
        self.assertEqual(cursor.value(), 0)
        self.win.open_file(next((MORA / "adult_male").glob("p-001_*.wav")))
        self.wait_for(button.isEnabled)
        self.drag_playhead(0.2)
        start = cursor.value()
        button.click()
        self.wait_for(lambda: self.win.wave.playhead.value() > start + 0.08)
        self.assertEqual(button.accessibleName(), "Pause")
        self.assertFalse(cursor.movable)
        self.assertEqual(cursor.value(), start)
        self.assertAlmostEqual(self.win.wave.playhead.value(), start + button.player.position() / 1000, delta=0.08)
        button.click()
        paused = self.win.wave.playhead.value()
        run_event_loop(90)
        self.assertTrue(cursor.movable)
        self.assertEqual(button.accessibleName(), "Resume")
        self.assertEqual(self.win.wave.playhead.value(), paused)
        button.click()
        self.wait_for(lambda: self.win.wave.playhead.value() > paused + 0.05)
        self.wait_for(lambda: button.accessibleName() == "Play")
        self.assertEqual(cursor.value(), start)
        button.click()
        self.wait_for(lambda: self.win.wave.playhead.value() > start + 0.05)
        self.assertGreater(button.player.position(), 0)
        self.wait_for(lambda: button.accessibleName() == "Play")
        self.assertEqual(cursor.value(), start)

    def test_drag_after_pause_and_limit_start_at_end(self):
        button = self.win.play_button
        cursor = self.win.wave.start_cursor
        self.win.open_file(next((MORA / "adult_female").glob("p-001_*.wav")))
        self.wait_for(button.isEnabled)
        button.click()
        self.wait_for(lambda: self.win.wave.playhead.value() > 0.08)
        button.click()
        self.drag_playhead(0.6)
        self.assertEqual(button.accessibleName(), "Play")
        start = cursor.value()
        button.click()
        self.wait_for(lambda: button.accessibleName() == "Play")
        self.assertEqual(cursor.value(), start)
        cursor.setValue(self.win.audio.duration)
        last_start = (button.total_frames - button.min_gap) / button.rate
        self.assertEqual(cursor.value(), last_start)
        button.click()
        self.wait_for(lambda: button.accessibleName() == "Play")
        self.assertEqual(cursor.value(), last_start)

    def test_fractional_seek_on_first_play_and_replay(self):
        button = self.win.play_button
        cursor = self.win.wave.start_cursor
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
                self.assertEqual(button.media_frames[0], 44000)
                self.assertGreaterEqual(self.win.wave.playhead.value(), 2.75)
                self.wait_for(lambda: button.accessibleName() == "Play")
                self.assertEqual(cursor.value(), 2.75)

    def test_boundary_handles_and_minimum_gap(self):
        wave, button = self.win.wave, self.win.play_button
        self.assertFalse(wave.end_cursor.isVisible())
        self.win.open_file(next((MORA / "adult_male").glob("p-001_*.wav")))
        self.assertEqual(wave.end_cursor.value(), self.win.audio.duration)
        self.drag_playhead(0.35)
        start = wave.start_cursor.value()
        self.drag_line(wave.end_cursor, 0.15, handle=True)
        self.assertEqual(wave.start_cursor.value(), start)
        self.assertEqual(button.end_frame - button.start_frame, button.min_gap)
        self.drag_line(wave.end_cursor, 0.7, handle=True)
        end = wave.end_cursor.value()
        self.assertAlmostEqual(end, 0.7, delta=0.01)
        self.assertEqual(wave.start_cursor.value(), start)
        self.drag_line(wave.start_cursor, 0.87, handle=True)
        self.assertEqual(wave.end_cursor.value(), end)
        self.assertEqual(button.end_frame - button.start_frame, button.min_gap)
        self.drag_line(wave.start_cursor, 0.25, handle=True)
        self.assertAlmostEqual(wave.start_cursor.value(), 0.25, delta=0.01)
        self.assertEqual(wave.end_cursor.value(), end)

    def test_exact_stereo_samples_cache_and_cleanup(self):
        button, wave = self.win.play_button, self.win.wave
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "stereo.wav"
            rate, first, end = 44100, 7001, 24903
            left = np.arange(rate, dtype=np.int32) * 256
            original = np.column_stack((left, -left))
            original[[first - 1, end]] = 0x7fffff00
            sf.write(path, original, rate, subtype="PCM_24")
            self.win.open_file(path)
            wave.start_cursor.setValue(first / rate)
            wave.end_cursor.setValue(end / rate)
            button.click()
            self.wait_for(lambda: button.accessibleName() == "Pause")
            self.assertFalse(wave.end_cursor.movable)
            cached = button.player
            clip_path = Path(cached.source().toLocalFile())
            clip, clip_rate = sf.read(clip_path, dtype="int32", always_2d=True)
            self.assertEqual(clip_rate, rate)
            np.testing.assert_array_equal(clip, original[first:end])
            self.wait_for(lambda: button.accessibleName() == "Play")
            self.assertEqual(wave.start_cursor.value(), first / rate)
            button.click()
            self.assertIs(button.player, cached)
            self.wait_for(lambda: button.accessibleName() == "Play")
            wave.end_cursor.setValue((end + 10) / rate)
            self.wait_for(lambda: not clip_path.exists())

    def test_editing_paused_end_keeps_original_start(self):
        button, wave = self.win.play_button, self.win.wave
        self.win.open_file(next((MORA / "adult_female").glob("p-001_*.wav")))
        wave.start_cursor.setValue(0.1)
        button.click()
        self.wait_for(lambda: wave.playhead.value() > 0.2)
        button.click()
        paused = button.paused_frame
        wave.end_cursor.setValue(0.12)
        self.assertEqual(button.end_frame, paused + button.min_gap)
        wave.end_cursor.setValue(0.8)
        self.assertEqual(button.accessibleName(), "Resume")
        self.assertEqual(wave.playhead.value(), paused / button.rate)
        self.assertEqual(wave.start_cursor.value(), 0.1)
        button.click()
        self.wait_for(lambda: button.accessibleName() == "Pause")
        self.assertEqual(button.media_frames, (paused, round(button.rate * 0.8)))
        self.wait_for(lambda: button.accessibleName() == "Play")
        self.assertEqual(wave.start_cursor.value(), 0.1)
        self.assertEqual(wave.end_cursor.value(), 0.8)

    def test_superseded_clip_preparation(self):
        button, wave = self.win.play_button, self.win.wave
        wav = next((MORA / "adult_male").glob("p-001_*.wav"))
        self.win.open_file(wav)
        wave.end_cursor.setValue(0.5)
        written, finish = threading.Event(), threading.Event()
        write_clip = ClipWriter.run

        def delayed(writer):
            write_clip(writer)
            written.set()
            finish.wait(5)

        with patch.object(ClipWriter, "run", delayed):
            button.click()
            self.wait_for(written.is_set)
            old_directory = Path(button.writer.directory.name)
            self.win.open_file(MORA / "adult_female" / wav.name)
            finish.set()
            self.wait_for(lambda: not old_directory.exists())
        self.assertEqual(button.accessibleName(), "Play")
        self.assertIsNone(button.player)
        self.assertEqual(wave.start_cursor.value(), 0)
        self.assertEqual(wave.end_cursor.value(), self.win.audio.duration)

    def test_sub_millisecond_wav_uses_full_source(self):
        button, wave = self.win.play_button, self.win.wave
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "tiny.wav"
            sf.write(path, np.zeros(8), 16000)
            self.win.open_file(path)
            wave.start_cursor.setValue(0.0004)
            wave.end_cursor.setValue(0.0001)
            self.assertEqual((button.start_frame, button.end_frame), (0, 8))
            button.click()
            self.wait_for(lambda: button.accessibleName() == "Play")
            self.assertEqual(Path(button.player.source().toLocalFile()), path.resolve())
            self.assertEqual(wave.start_cursor.value(), 0)

    def test_replacing_playing_wav_ignores_stale_events(self):
        button = self.win.play_button
        cursor = self.win.wave.start_cursor
        wav = next((MORA / "adult_male").glob("p-001_*.wav"))
        self.win.open_file(wav)
        self.wait_for(button.isEnabled)
        button.click()
        self.wait_for(lambda: self.win.wave.playhead.value() > 0.05)
        old_player = button.player
        self.win.open_file(MORA / "adult_female" / wav.name)
        self.assertEqual(old_player.playbackState(), QMediaPlayer.PlaybackState.StoppedState)
        self.assertEqual(cursor.value(), 0)
        self.assertEqual(button.accessibleName(), "Play")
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

    def apply_effect(self):
        self.assertTrue(self.win.settings.assign.isEnabled())
        self.win.settings.assign.click()
        self.wait_for(lambda: self.win.edit_job is None)
        self.assertFalse(self.win.feedback.text(), self.win.feedback.text())

    def test_curve_preview_layout_and_single_sample(self):
        win, wave = self.win, self.win.wave
        win.open_file(next((MORA / "adult_male").glob("p-001_*.wav")))
        wave.setXRange(0.1, 0.75, padding=0)
        run_event_loop(80)
        geometry = wave.getViewBox().sceneBoundingRect()
        zoom = wave.viewRange()
        win.feed_button.click()
        win.settings.steepness.setValue(85)
        win.settings.position.setValue(30)
        wave.start_cursor.setValue(0.25)
        wave.end_cursor.setValue(0.55)
        x, y = wave.gain.getData()
        self.assertEqual((x[0], x[-1]), (0.25, (win.play_button.end_frame - 1) / win.audio.rate))
        self.assertEqual((y[0], y[-1]), (0, 1))
        np.testing.assert_allclose(y, win.settings.effect().gain((x-x[0]) / (x[-1]-x[0])), atol=1e-14)
        self.assertIs(win.play_button.source, win.original)
        for _ in range(2):
            win.feed_button.click()
            run_event_loop(50)
            self.assertEqual(wave.gain.isVisible(), win.feed_button.isChecked())
            self.assertEqual(wave.getViewBox().sceneBoundingRect(), geometry)
            self.assertEqual(wave.viewRange(), zoom)
        self.assertEqual(win.settings.position.value(), 30)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "one.wav"
            sf.write(path, [0.5], 16000)
            win.open_file(path)
            win.feed_button.click()
            self.assertTrue(win.settings.notice.isVisible())
            self.assertFalse(win.settings.assign.isEnabled())
            self.assertFalse(wave.gain.isVisible())

    def test_apply_stack_play_align_and_restore(self):
        win, wave, button = self.win, self.win.wave, self.win.play_button
        path = next((MORA / "adult_female").glob("p-001_*.wav"))
        original, rate = sf.read(path, dtype="float32")
        win.open_file(path)
        wave.start_cursor.setValue(0.2)
        wave.end_cursor.setValue(0.75)
        first, end = button.start_frame, button.end_frame
        # Both selection boundaries are off screen during editing and playback.
        wave.setXRange(0.35, 0.45, padding=0)
        zoom = wave.viewRange()
        win.feed_button.click()
        gain = win.settings.effect().gain(np.arange(end-first) / (end-first-1))
        expected = original.copy()
        for _ in range(2):
            wave.set_segments([(0, .2, "pau"), (.2, .75, "a")])
            self.apply_effect()
            expected[first:end] *= gain
            np.testing.assert_array_equal(win.audio.samples, expected)
            np.testing.assert_array_equal(wave.curve.getOriginalDataset()[1], expected)
            self.assertEqual(wave.overlays, [])
            self.assertTrue(wave.gain.isVisible())
            self.assertEqual(wave.viewRange(), zoom)
        win.reading.setText("あ")
        with patch("speech_wave_studio.gui.QProcess") as process:
            win.start()
            payload = process.return_value.write.call_args.args[0]
            np.testing.assert_array_equal(np.frombuffer(payload, dtype="<f4"), expected)
            win.invalidate()
        button.click()
        self.wait_for(lambda: button.playing)
        self.assertFalse(win.settings.assign.isEnabled())
        self.assertFalse(win.restore_button.isEnabled())
        clip, _ = sf.read(button.player.source().toLocalFile(), dtype="float32")
        np.testing.assert_array_equal(clip, expected[first:end])
        self.assertEqual(wave.viewRange(), zoom)
        button.click()
        win.restore_button.click()
        self.assertIs(button.source, win.original)
        self.assertIsNone(button.paused_frame)
        self.assertFalse(wave.playhead.isVisible())
        self.assertFalse(win.restore_button.isEnabled())
        self.assertEqual(wave.viewRange(), zoom)
        self.assertEqual((button.start_frame, button.end_frame), (first, end))
        np.testing.assert_array_equal(win.audio.samples, original)
        np.testing.assert_array_equal(sf.read(path, dtype="float32")[0], original)

    def test_paused_seek_preserves_selection_and_assigns_whole_interval(self):
        win, wave, button = self.win, self.win.wave, self.win.play_button
        win.open_file(next((MORA / "adult_male").glob("p-001_*.wav")))
        original = win.audio.samples
        wave.start_cursor.setValue(0.28)
        wave.end_cursor.setValue(0.9)
        win.feed_button.click()
        x, _ = wave.gain.getData()
        self.assertFalse(wave.playhead.isVisible())
        button.click()
        self.wait_for(lambda: wave.playhead.isVisible() and wave.playhead.value() > .32)
        button.click()
        self.drag_line(wave.playhead, 0.6, handle=True)
        seek = button.paused_frame
        self.assertAlmostEqual(seek/button.rate, 0.6, delta=0.01)
        self.assertEqual(wave.start_cursor.value(), 0.28)
        self.assertEqual(wave.end_cursor.value(), 0.9)
        np.testing.assert_array_equal(wave.gain.getData()[0], x)
        button.click()
        self.wait_for(lambda: button.playing)
        self.assertEqual(button.media_frames, (seek, button.end_frame))
        button.click()
        self.apply_effect()
        self.assertFalse(wave.playhead.isVisible())
        self.assertEqual(button.accessibleName(), "Play")
        self.assertGreater(abs(original[button.start_frame:seek]).max(), 0.01)
        self.assertFalse(np.array_equal(win.audio.samples[button.start_frame:seek],
                                        original[button.start_frame:seek]))

    def test_failed_and_superseded_edits_do_not_replace_audio(self):
        win, button = self.win, self.win.play_button
        wav = next((MORA / "adult_male").glob("p-001_*.wav"))
        win.open_file(wav)
        win.feed_button.click()
        self.apply_effect()
        previous = button.source
        with patch.object(FeedInWriter, "render", side_effect=OSError("test error")):
            win.settings.assign.click()
            self.wait_for(lambda: win.edit_job is None)
            self.assertIn("test error", win.feedback.text())
            self.assertIs(button.source, previous)
        ready, release = threading.Event(), threading.Event()
        render = FeedInWriter.render

        def delayed(writer):
            result = render(writer)
            ready.set()
            release.wait(5)
            return result

        with patch.object(FeedInWriter, "render", delayed):
            win.settings.assign.click()
            self.wait_for(ready.is_set)
            win.open_file(MORA / "adult_female" / wav.name)
            release.set()
            self.wait_for(lambda: not win.findChildren(FeedInWriter))
        self.assertIs(button.source, win.original)
        self.assertFalse(win.restore_button.isEnabled())
        self.assertFalse(win.feed_button.isChecked())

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
        self.assertIn("hiragana", self.win.feedback.text())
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
                self.complete("phoneme transition model is missing")
        self.assertEqual(self.win.wave.overlays, [])
        self.win.run_button.click()
        self.complete()
        self.assertTrue(self.win.wave.overlays)
