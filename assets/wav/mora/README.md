# モーラの参照音声（正解データ）

発話練習で使用するお手本の合成音声です。正解音声の再生・波形の可視化などで参照するため、
発話内容とWAVの対応を[manifest.json](manifest.json)に記録しています。
清音・濁音・半濁音・拗音を含む104項目について、男声・女声の計208ファイルを保管しています。

## 作成方法・生成元

| 項目 | 内容 |
|---|---|
| 作成方法 | TTSによる機械音声（音声合成）。人間の発話を収録した音声ではありません |
| 生成元 | **Gemini 3.8 TTS**（作成者申告の表記） |
| 生成日時 | 未記録 |
| 個別の音声名・voice ID | 未記録 |
| 生成プロンプト・生成設定 | 未記録 |
| 生成後の加工履歴 | 未記録 |

生成元は各項目に共通する情報として、このREADMEで管理します。manifestの`target_label`は
採点モデルのクラス名であり、音声を生成したモデルの名前とは別の情報です。

## 音声仕様と配置

全ファイルはWAV（非圧縮PCM）、16,000 Hz、モノラル、16 bitです。
現在のファイル長は男声0.76〜1.56秒、女声0.80〜1.28秒です。

```text
assets/wav/mora/
├── README.md
├── manifest.json
├── adult_male/       # 成人男声の区分：104ファイル
│   ├── p-001_a.wav
│   ├── p-002_i.wav
│   └── …
└── adult_female/     # 成人女声の区分：104ファイル
    ├── p-001_a.wav
    ├── p-002_i.wav
    └── …
```

`adult_male`・`adult_female`は合成音声の声の区分です。生成サービスで指定した個別のvoice IDは未記録です。
男女で同じ104個のファイル名を使用し、発話の並び順も共通です。

### ファイル名

`p-001_a.wav`の形式です。`001`〜`104`は五十音等の配列に沿った固定番号、末尾は発音の表記です。
`p-`に外部システム上の特別な意味はありません。既存の番号・ファイル名を維持しています。
この番号はTeacherのクラスIDではありません。

## manifestの形式

manifestは男女共通の104項目を固定番号順に並べたJSON配列です。
各項目のフィールドは次の4つです。

| フィールド | 型 | 内容 |
|---|---|---|
| `filename` | 文字列 | 声のフォルダ内のファイル名。例：`p-006_k_a.wav` |
| `kana` | 文字列 | 発話内容を表すかな。例：`か` |
| `target_label` | 文字列 | 既存Teacherの採点ラベル。例：`k_a` |
| `sha256` | オブジェクト | `adult_male`・`adult_female`をキーとする、各WAV全体の64桁のSHA-256 |

ハッシュはWAVのヘッダーを含めたファイル全体から計算しています。
同じ発話でも男女は別のファイルなので、ハッシュもそれぞれ保持します。
manifestには配信先に依存するURLを保存せず、声のフォルダと`filename`からパスを組み立てます。

### 特別な対応と項目の識別

| ファイル名 | `kana` | `target_label` |
|---|---|---|
| `p-045_w_o.wav` | を | `o` |
| `p-046_N.wav` | ん | `n` |
| `p-053_j_i.wav` | じ | `j_i` |
| `p-058_j_i.wav` | ぢ | `j_i` |
| `p-054_z_u.wav` | ず | `z_u` |
| `p-059_z_u.wav` | づ | `z_u` |

「じ／ぢ」「ず／づ」は別の項目・別のWAVとして保持し、採点用ラベルを共有します。
`target_label`だけでは音声を一意に選べないため、現在のmoraでは`kana`と声の区分を指定して選択します。
ファイル名を加工して採点用ラベルを推測する代わりに、manifestの`target_label`を参照してください。

このビューアは `kana` を入力として扱います。「ぢ」「づ」もそれぞれ「じ」「ず」と同じ音素列に変換します。

## プログラムからの参照例

リポジトリのルートをカレントディレクトリとして、「か」の女声を選ぶ例です。

```python
import hashlib
import json
from pathlib import Path

manifest_path = Path("assets/wav/mora/manifest.json")
items = json.loads(manifest_path.read_text(encoding="utf-8"))
item = next(item for item in items if item["kana"] == "か")
voice = "adult_female"
wav_path = manifest_path.parent / voice / item["filename"]
wav_bytes = wav_path.read_bytes()
if hashlib.sha256(wav_bytes).hexdigest() != item["sha256"][voice]:
    raise ValueError("参照音声のSHA-256が一致しません")
```

この例では`assets/wav/mora/adult_female/p-006_k_a.wav`を選択します。
ここに記載したパスはGit上・ローカルの保管パスです。ブラウザで利用する際の配信URLやAPI、
アプリへの読み込み・再生・可視化の組み込みは別途実装します。

## 今後の音声カテゴリ

単語や文章など、モーラ以外の音声は`assets/wav/`直下の別カテゴリで管理します。
例えば将来の`assets/wav/words/`には、そのカテゴリ専用の`README.md`と`manifest.json`を置きます。
カテゴリごとに発話内容・ファイル・生成元を管理し、全カテゴリを一つの巨大なmanifestに混在させません。

`kana`・`target_label`は現在のmora向けの情報です。将来のカテゴリは発話テキストなどの必要な項目を定義し、
moraの104項目へ単語・文章を追加しません。生成元が異なる場合も、該当カテゴリのREADMEへ記録します。

## 変更時の確認

- 声の区分ごとに、manifestの104項目とファイル名が過不足なく対応していることを確認します。
- WAVを更新する場合は、該当する声の`sha256`も実ファイルから再計算します。
- `.DS_Store`などのOS用ファイルを、音声資産のコミットに含めません。
