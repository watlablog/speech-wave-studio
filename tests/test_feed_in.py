import tempfile
import unittest
from pathlib import Path

import numpy as np
import soundfile as sf

from speech_wave_studio.core import read_wav
from speech_wave_studio.editing import FeedIn, FeedInWriter, Revision


class FeedInTests(unittest.TestCase):
    def test_endpoints_slope_and_inflection(self):
        t = np.linspace(0.0, 1.0, 1001)
        for steepness in (0, 50, 100):
            for position in (1, 30, 50, 99):
                gain = FeedIn(steepness, position).gain(t)
                self.assertEqual((gain[0], gain[-1]), (0.0, 1.0))
                self.assertTrue(np.all(np.diff(gain) >= 0))
                self.assertAlmostEqual(t[np.diff(gain).argmax()], position / 100, delta=0.002)
        soft, sharp = (FeedIn(k, 50).gain(t) for k in (0, 100))
        self.assertLess(abs(soft - t).max(), 0.02)
        self.assertGreater(np.diff(sharp).max(), 8 * np.diff(soft).max())

    def test_multichannel_precision_across_blocks(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "stereo.wav"
            i = np.arange(70001, dtype=np.int32)
            data = np.column_stack((123456789 + i, -100000019 - 5*i))
            sf.write(path, data, 44100, subtype="PCM_32")
            source = Revision(path, read_wav(path))
            effect = FeedIn(70, 30)
            first, end = 61507, 69113
            writer = FeedInWriter(source, first, end, effect, None)
            writer.run()
            self.assertEqual(writer.error, "")
            samples, rate = sf.read(writer.result.path, always_2d=True)
            self.assertEqual(rate, 44100)
            expected = data / 2**31
            expected[first:end] *= effect.gain(np.arange(end-first) / (end-first-1))[:, None]
            np.testing.assert_array_equal(samples, expected)
            np.testing.assert_array_equal(writer.result.audio.samples, samples.astype("float32").mean(axis=1))
            np.testing.assert_array_equal(sf.read(path, dtype="int32")[0], data)
