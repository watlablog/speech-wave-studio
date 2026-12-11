"""One native alignment per subprocess. stdout is reserved for the JSON result."""
import json
import os
import sys

import numpy as np

from .core import InputError, align, load_aligner


def main():
    # Native pydomino prints diagnostics to stdout. Keep its stream off the IPC channel.
    with os.fdopen(os.dup(sys.stdout.fileno()), "w", encoding="utf-8") as reply:
        os.dup2(sys.stderr.fileno(), sys.stdout.fileno())
        try:
            header = json.loads(sys.stdin.buffer.readline())
            samples = np.frombuffer(sys.stdin.buffer.read(), dtype="<f4")
            segments = align(load_aligner(), samples, header["rate"], header["tokens"])
            result = {"segments": segments}
        except InputError as exc:
            result = {"error": str(exc)}
        except (ImportError, OSError):
            result = {"error": "Could not start the alignment engine. Check the installation with scripts/setup.sh."}
        json.dump(result, reply, ensure_ascii=False, allow_nan=False)


if __name__ == "__main__":
    main()
