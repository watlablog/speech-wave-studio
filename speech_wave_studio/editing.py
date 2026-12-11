from dataclasses import dataclass
from pathlib import Path

import numpy as np
import soundfile as sf
from PySide6.QtCore import QDir, QTemporaryDir, QThread

from .core import Audio


@dataclass(frozen=True)
class Revision:
    path: Path
    audio: Audio
    # An edited file lives as long as any player, writer or window uses this revision.
    directory: QTemporaryDir | None = None


@dataclass(frozen=True)
class FeedIn:
    steepness: int
    position: int

    def gain(self, t):
        k = 25 ** (self.steepness / 100)
        c = self.position / 100
        low = np.tanh(-k * c)
        return (np.tanh(k * (t - c)) - low) / (np.tanh(k * (1 - c)) - low)


class FeedInWriter(QThread):
    def __init__(self, source: Revision, first: int, end: int, effect: FeedIn, parent):
        super().__init__(parent)
        self.source = source
        self.first = first
        self.end = end
        self.effect = effect
        self.result: Revision | None = None
        self.error = ""

    def run(self):
        try:
            self.result = self.render()
        except (OSError, RuntimeError, MemoryError, ValueError) as exc:
            self.error = f"Could not apply the edit. {exc}"

    def render(self):
        audio = self.source.audio
        count = len(audio.samples)
        if not 0 <= self.first < self.end <= count or self.end - self.first < 2:
            raise ValueError("Select at least two samples.")
        directory = QTemporaryDir(QDir.tempPath() + "/speech-wave-studio-XXXXXX")
        if not directory.isValid():
            raise OSError(directory.errorString())
        path = Path(directory.filePath("edited.wav"))
        with sf.SoundFile(self.source.path) as src:
            if (len(src), src.samplerate, src.channels) != (count, audio.rate, audio.channels):
                raise ValueError("The WAV file has changed. Reopen it to continue.")
            # 32-bit integer PCM needs double precision to preserve samples outside the edit.
            wide = src.subtype in {"PCM_32", "DOUBLE"}
            dtype = "float64" if wide else "float32"
            container = "RF64" if count * src.channels * (8 if wide else 4) >= 2**32 - 4096 else "WAV"
            mono = np.empty(count, dtype=np.float32)
            with sf.SoundFile(path, "w", audio.rate, audio.channels, format=container,
                              subtype="DOUBLE" if wide else "FLOAT") as out:
                for offset in range(0, count, 65536):
                    if self.isInterruptionRequested():
                        return None
                    block = src.read(min(65536, count - offset), dtype=dtype, always_2d=True)
                    stop = offset + len(block)
                    if stop != min(count, offset + 65536):
                        raise ValueError("Could not read the entire WAV file.")
                    left, right = max(offset, self.first), min(stop, self.end)
                    if left < right:
                        t = np.arange(left - self.first, right - self.first) / (self.end - self.first - 1)
                        block[left - offset:right - offset] *= self.effect.gain(t)[:, None]
                    out.write(block)
                    mono[offset:stop] = block.astype(np.float32, copy=False).mean(axis=1)
        return Revision(path, Audio(mono, audio.rate, audio.channels), directory)
