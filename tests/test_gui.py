import os
from pathlib import Path
import shutil
import tempfile
import time
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import pyqtgraph as pg
from PySide6.QtCore import QCoreApplication
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from speech_wave_studio.core import MORA, ROOT
from speech_wave_studio.gui import Window


class GuiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.win = Window()
        self.win.show()
        self.addCleanup(self.win.close)

    def complete(self, expected_error=""):
        deadline = time.monotonic() + 25
        while self.win.job is not None and time.monotonic() < deadline:
            QTest.qWait(20)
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
