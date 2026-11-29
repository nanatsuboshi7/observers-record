# Audiobook Studio（オーディオブック制作ツール）

『オムニバス短編集 〜 観察者の記録』の原稿（Markdown）から、オーディオブック用アセット（同期JSON＋結合音声）を作成・校正するためのローカルWebスタジオです。

---

## 主な機能

- **章（Chapter）単位の自動分割＆収録順管理**: `src/book_order.json` の収録順に従ってエピソードを読み込み、`src/*.md` を `### 第X章` で自動切り出し（1章あたり10〜20段落・約2〜4分）。
- **インライン音声試聴**: 段落横の「▶ 再生」ボタンで、その文だけをピンポイント試聴。
- **読み間違い辞書（Pronunciation Dictionary）**:
  - 全エピソード共通の置換辞書（UIからワンクリック登録・即時反映）。
  - 段落ごとの一時的な読み上げテキスト修正（原文Markdownを汚さず個別調整可能、↩リセット対応）。
- **複数TTSエンジン対応**:
  - **Azure TTS（推奨）**: Azure AI Speech Service（REST API + SSML）による日本語・多言語 Neural ボイス（プロジェクトルートの `.env` に `AZURE_SPEECH_KEY` / `AZURE_SPEECH_REGION` を設定すると自動有効化。`.env` がない環境では利用不可となり Edge-TTS へ自動フォールバック）
  - **Edge-TTS**: ローカル試聴・検証用エンジン（APIキー不要）
  - **AivisSpeech**: 自然な抑揚のローカルAI音声合成（デフォルト `localhost:10101`・自動ポート検出）
  - **VOICEVOX**: ローカルキャラクターボイス（デフォルト `localhost:50021`・自動ポート検出）
  - **COEIROINK**: 豊かな感情表現ボイス（デフォルト `localhost:50032`・自動ポート検出）
- **高速キャッシュ＆一括生成**: 変更があった段落のみを差分生成（CLIスクリプト `scripts/build_audiobook.py` による全章一括更新にも対応。段落の結合・分割・追加等で連番IDがずれた場合も、テキスト照合により音声設定を自動再配置）。
- **文章区分による自動ボイス割り当て（5区分・Azure TTS 既定値）**:
  - **ナレーション・見出し（`narration`）**: `ja-JP-NanamiNeural`（H1〜H4、地の文）
  - **セリフ男性・主人公（`dialogue`）**: `ja-JP-KeitaNeural`（`「...」` で囲まれた段落）
  - **セリフ男性・主人公以外（`dialogue_sub`）**: `ja-JP-DaichiNeural`（スタジオ上での手動切替用プリセット。Edge-TTS 環境では `Keita` へフォールバック）
  - **セリフ女性・枠線（`dialogue_female`）**: `ja-JP-ShioriNeural`（`『...』` で囲まれた会話・枠線。Edge-TTS 環境では `Nanami` へフォールバック）
  - **コード・ログ（`code`）**: `en-US-AvaMultilingualNeural`（` ``` ` で囲まれたブロック、英語ログ含む）
- **配布データエクスポート**: 各章の音声を自然な無音間隔で1本に結合し、ミリ秒単位の同期マップ（`dist/audiobook/`）を出力。
- **Kindle風 読者ビュー（PWAリーダー）**:
  - PC目次常時表示（2カラム）、挿絵表示、Audible風ハイライト追従、再生速度の＋／－調整、オフライン再生（Service Worker）。

---

## 起動方法

プロジェクトのルートディレクトリで以下のコマンドを実行します。

```bash
# 仮想環境のPythonで起動
./.venv/bin/python run_studio.py
```

ブラウザで以下のURLを開きます：
👉 **http://localhost:8000** （制作スタジオ）
👉 **http://localhost:8000/reader/** （読者ビュー・リーダー）

---

### CLIによる一括更新（音声生成＆配布データ出力）

スタジオWebUIを起動せず、全章の差分音声合成と `dist/audiobook/` の更新を一括実行することもできます。

```bash
# 全章を差分生成して dist/audiobook/ を更新
./.venv/bin/python scripts/build_audiobook.py

# 区分プリセット（voice_presets.json）でボイス設定をリセットして再生成
./.venv/bin/python scripts/build_audiobook.py --reset-voices

# 更新対象のみ事前確認（ドライラン）
./.venv/bin/python scripts/build_audiobook.py --dry-run
```

---

## ディレクトリ構成

- `tools/audiobook_studio/`
  - `server.py`: Python標準ライブラリベースの軽量HTTP / APIサーバー
  - `core.py`: Markdown解析（章分割）・区分判定・辞書置換・キャッシュ計算
  - `tts_engine.py`: Azure TTS / Edge-TTS / AivisSpeech / VOICEVOX / COEIROINK アダプター
  - `audio_utils.py`: MP3/WAV時間算出・結合・タイムスタンプ生成
  - `exporter.py`: 章単位の配布アセット出力・リーダーUIテンプレート同期
  - `static/index.html`: 単一ファイルWebUI（Tailwind CSS）
  - `reader/`: 読者ビュー（PWAリーダー）のテンプレート正本（`index.html` / `manifest.json` / `sw.js`）
  - `data/`
    - `dictionary.json`: 置換辞書
    - `voice_presets.json`: 5区分のデフォルトボイス設定
    - `reader_config.json`: 読者ビュー設定（デフォルト再生速度 `default_playback_rate` 等）
    - `project_state.json`: 段落ごとのカスタム読み上げテキストと音声キャッシュ状態
    - `cache/`: 段落単位の音声キャッシュ
- `dist/audiobook/`: 配布用完成データ（エクスポート先・PWAリーダー本体）
  - `index.html`: Kindle風リーダーアプリ（Webサーバー配信＆`file://`直接起動の両対応）
  - `book_bundle.js`: ローカル直接起動（`file://`）用の全章バンドルデータ
  - `book.json`: 全体目次・書誌情報（HTTP配信用）
  - `manifest.json` & `sw.js`: PWA設定
  - `images/`: カバー・挿絵画像
