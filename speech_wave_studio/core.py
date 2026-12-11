from __future__ import annotations

import hashlib
import json
import math
import unicodedata
from dataclasses import dataclass
from functools import cache
from pathlib import Path

import numpy as np
import soundfile as sf


ROOT = Path(__file__).resolve().parents[1]
MORA = ROOT / "assets" / "wav" / "mora"
MODEL = ROOT / "models" / "phoneme_transition_model.onnx"
MODEL_HASH = "ce3f5d7cb39e4fec08ed0380338f10193d5e00b9d032277485fa862075191710"
ALIGN_RATE = 16_000


class InputError(ValueError):
    """An actionable error suitable for display in the GUI."""


@cache
def kana_dictionary() -> dict[str, tuple[str, ...]]:
    rows = json.loads((MORA / "manifest.json").read_text(encoding="utf-8"))
    entries = {row["kana"]: tuple(row["target_label"].split("_")) for row in rows}
    entries.update({"ん": ("N",), "っ": ("cl",), "ゔ": ("v", "u")})
    return entries


def phonemes(text: str) -> list[str]:
    text = unicodedata.normalize("NFC", text)
    if not text:
        raise InputError("Enter the pronunciation in hiragana.")
    for i, ch in enumerate(text):
        if not "ぁ" <= ch <= "ゖ":
            raise InputError(f"Invalid character {ch!r} at position {i + 1}. Use hiragana only.")
    table = kana_dictionary()
    result = ["pau"]
    i = 0
    while i < len(text):
        kana = text[i:i + 2]
        if kana not in table:
            kana = text[i]
        if kana not in table:
            raise InputError(f"Unsupported hiragana combination at position {i + 1} ({kana!r}).")
        result.extend(table[kana])
        i += len(kana)
    return [*result, "pau"]


@dataclass(frozen=True)
class Audio:
    samples: np.ndarray
    rate: int
    channels: int

    @property
    def duration(self) -> float:
        return len(self.samples) / self.rate


def read_wav(path: Path) -> Audio:
    try:
        with sf.SoundFile(path) as source:
            if source.format not in {"WAV", "WAVEX", "RF64"}:
                raise InputError("Select a WAV file.")
            samples = source.read(dtype="float32", always_2d=True).mean(axis=1)
            rate, channels = source.samplerate, source.channels
    except (OSError, sf.LibsndfileError) as exc:
        raise InputError("Could not read the WAV file. Check its format and contents.") from exc
    if not samples.size or not np.isfinite(samples).all():
        raise InputError("The WAV file contains no valid audio samples.")
    return Audio(samples, rate, channels)


def load_aligner(path: Path = MODEL):
    if not path.is_file():
        raise InputError("The phoneme transition model is missing. Run scripts/setup.sh.")
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != MODEL_HASH:
            raise InputError("Model SHA-256 checksum mismatch. Move the model aside and run scripts/setup.sh again.")
    import pydomino
    return pydomino.Aligner(str(path))


def align(aligner, samples: np.ndarray, rate: int, tokens: list[str]) -> list[tuple[float, float, str]]:
    from scipy.signal import resample_poly

    if rate != ALIGN_RATE:
        divisor = math.gcd(rate, ALIGN_RATE)
        samples = resample_poly(samples, ALIGN_RATE // divisor, rate // divisor)
    # The native decoder needs a positive frame budget per speech token.
    if samples.size < max(512, 160 * (len(tokens) + 1)):
        raise InputError("The WAV file is too short for the number of phonemes. Check the pronunciation and audio.")
    peak = np.max(np.abs(samples))
    if peak == 0:
        raise InputError("The audio is silent. Phoneme boundaries cannot be estimated.")
    waveform = np.ascontiguousarray(samples / peak, dtype=np.float32)
    try:
        segments = aligner.align(waveform, " ".join(tokens), 3)
    except RuntimeError as exc:
        if "Transition from" in str(exc):
            raise InputError(f"pydomino cannot align this phoneme sequence ({exc}).") from exc
        raise InputError("Alignment failed. Check the audio duration and the pronunciation.") from exc
    previous = 0.0
    if len(segments) != len(tokens):
        raise InputError("Some phonemes could not be aligned.")
    for start, end, label in segments:
        if (not math.isfinite(start) or not math.isfinite(end) or start != previous
                or end < start or (label != "pau" and end == start)):
            raise InputError("Could not determine the phoneme boundaries. Check the pronunciation and audio.")
        previous = end
    if abs(previous - len(waveform) / ALIGN_RATE) > 1 / ALIGN_RATE:
        raise InputError("The aligned intervals do not match the duration of the audio.")
    return segments
