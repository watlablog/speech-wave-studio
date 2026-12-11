import hashlib
import json
import tempfile
import unittest
from pathlib import Path

import numpy as np
import soundfile as sf

from speech_wave_studio.core import InputError, MORA, align, load_aligner, phonemes, read_wav


class ReadingTests(unittest.TestCase):
    def test_phoneme_sequences(self):
        for kana, expected in [
            ("か\u3099っこう", "pau g a cl k o u pau"), ("きゃ", "pau ky a pau"),
            ("ん", "pau N pau"), ("ぢづ", "pau j i z u pau"), ("きょお", "pau ky o o pau"),
        ]:
            with self.subTest(kana=kana):
                self.assertEqual(phonemes(kana), expected.split())

    def test_rejected_text(self):
        for text in ("", " あ", "あ　", "あ。", "あー", "ゃ", "漢字", "カナ", "ｱ", "あ1", "a", "あ\n"):
            with self.subTest(text=text), self.assertRaises(InputError):
                phonemes(text)


class RealModelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.model = load_aligner()

    def test_manifest_and_all_recordings(self):
        rows = json.loads((MORA / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(len(rows), 104)
        for voice in ("adult_male", "adult_female"):
            self.assertEqual({p.name for p in (MORA / voice).glob("*.wav")}, {r["filename"] for r in rows})
            for row in rows:
                with self.subTest(voice=voice, kana=row["kana"]):
                    file = MORA / voice / row["filename"]
                    self.assertEqual(hashlib.sha256(file.read_bytes()).hexdigest(), row["sha256"][voice])
                    audio = read_wav(file)
                    tokens = phonemes(row["kana"])
                    segments = align(self.model, audio.samples, audio.rate, tokens)
                    self.assertEqual([label.lower() for _, _, label in segments], [t.lower() for t in tokens])
                    self.assertEqual(segments[0][0], 0)
                    self.assertAlmostEqual(segments[-1][1], audio.duration, places=5)

    def test_word_and_resampling(self):
        from scipy.signal import resample_poly

        pieces = [read_wav(next((MORA / "adult_male").glob(f"p-{number}_*.wav"))).samples
                  for number in ("051", "006", "046")]  # ざ・か・ん with intervening closure
        mono = np.concatenate([pieces[0], np.zeros(1600, dtype="float32"), *pieces[1:]])
        resampled = resample_poly(mono, 441, 160)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "ステレオ.wav"
            sf.write(path, np.column_stack([resampled, resampled * 0.5]), 44100)
            audio = read_wav(path)
        self.assertEqual((audio.rate, audio.channels), (44100, 2))
        result = align(self.model, audio.samples, audio.rate, phonemes("ざっかん"))
        self.assertEqual([s[2] for s in result], ["pau", "z", "a", "cl", "k", "a", "N", "pau"])
        self.assertAlmostEqual(result[-1][1], audio.duration, delta=1 / 16000)

    def test_short_silent_and_broken_inputs(self):
        for samples in (np.ones(4, dtype="float32"), np.zeros(16000, dtype="float32")):
            with self.assertRaises(InputError):
                align(self.model, samples, 16000, phonemes("あ"))
        with tempfile.TemporaryDirectory() as directory:
            bad = Path(directory) / "broken.wav"
            bad.write_text("not audio")
            with self.assertRaises(InputError):
                read_wav(bad)
            with self.assertRaisesRegex(InputError, "phoneme transition model is missing"):
                load_aligner(bad.with_suffix(".onnx"))
            with self.assertRaisesRegex(InputError, "SHA-256"):
                load_aligner(bad)
