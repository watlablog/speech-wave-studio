#!/usr/bin/env bash
# Run from any working directory. Keep build products inside this repository.
set -euo pipefail
cd "$(dirname "$0")/.."
source_dir=.build/pydomino
revision=4930396642fdd85618884c7a209218a628fd3c34
python3.12 -m venv .venv
python=.venv/bin/python
"$python" -m pip install -r requirements.txt
if [[ ! -d "$source_dir/.git" ]]; then
    git clone --depth 1 --branch 1.2.1 https://github.com/DwangoMediaVillage/pydomino.git "$source_dir"
fi
if [[ "$(git -C "$source_dir" rev-parse HEAD)" != "$revision" ]]; then
    echo "pydominoのソースが指定版と一致しません。" >&2
    exit 1
fi
git -C "$source_dir" submodule update --init --recursive --depth 1
if ! "$python" -c 'import pydomino' 2>/dev/null; then
    DEBUG=0 CMAKE_BUILD_PARALLEL_LEVEL=4 "$python" -m pip install "$source_dir"
fi
mkdir -p models
"$python" - <<'PY'
import hashlib
import shutil
from pathlib import Path
from speech_wave_studio.core import MODEL, MODEL_HASH, load_aligner

src = Path(".build/pydomino/onnx_model/phoneme_transition_model.onnx")
if hashlib.sha256(src.read_bytes()).hexdigest() != MODEL_HASH:
    raise SystemExit("配布モデルのSHA-256が一致しません。")
if not MODEL.exists():
    tmp = MODEL.with_suffix(".tmp")
    shutil.copyfile(src, tmp)
    tmp.replace(MODEL)
load_aligner()
print("起動: .venv/bin/python -m speech_wave_studio")
PY
