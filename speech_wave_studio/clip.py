from pathlib import Path
from tempfile import TemporaryDirectory

import soundfile as sf
from PySide6.QtCore import QThread


class ClipWriter(QThread):
    """Prepare a private, frame-exact WAV without blocking waveform interaction."""

    def __init__(self, source, rate, frames, parent):
        super().__init__(parent)
        self.source = source
        self.rate = rate
        self.frames = frames
        self.directory: TemporaryDirectory | None = None
        self.error = ""

    def run(self):
        first, end = self.frames
        try:
            self.directory = TemporaryDirectory(prefix="speech-wave-studio-")
            target = Path(self.directory.name) / "selection.wav"
            with sf.SoundFile(self.source.path) as source:
                if source.samplerate != self.rate or end > len(source):
                    raise ValueError("The WAV file has changed. Reopen it to continue.")
                source.seek(first)
                subtype = source.subtype
                if subtype.startswith("PCM_"):
                    dtype = "int32"
                elif subtype == "DOUBLE":
                    dtype = "float64"
                else:
                    subtype, dtype = "FLOAT", "float32"
                remaining = end - first
                container = "RF64" if remaining * source.channels * 8 >= 2**32 - 4096 else "WAV"
                with sf.SoundFile(target, "w", self.rate, source.channels,
                                  subtype=subtype, format=container) as out:
                    while remaining and not self.isInterruptionRequested():
                        data = source.read(min(remaining, 65536), dtype=dtype, always_2d=True)
                        if not len(data):
                            raise ValueError("Could not read the selected range.")
                        out.write(data)
                        remaining -= len(data)
        except (OSError, ValueError, sf.LibsndfileError) as exc:
            self.error = str(exc)

    def discard(self):
        if self.directory is not None:
            self.directory.cleanup()
            self.directory = None
