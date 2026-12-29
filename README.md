# オムニバス短編集 〜 観察者の記録

AIをテーマとしたオムニバス小説『オムニバス短編集 〜 観察者の記録』の執筆・編集・統合ビルド、およびオーディオブック制作・配布を行うプロジェクトです。

設定やアイデアの管理から Markdown 形式での執筆、短編集としての原稿統合、TTS（音声合成）を用いた音声データの作成・校正、そして**静的な HTML 形式の Web アプリ（PWA）としてそのまま配布可能なオーディオブック**の出力までを一貫して行えます。

---

## 全体の制作ワークフロー

```mermaid
flowchart LR
    A["1. 設定・メタデータ<br/>(docs/)"] --> B["2. アイデア・プロット<br/>(work/ ※Git管理外)"]
    B --> C["3. Markdown執筆<br/>(src/)"]
    C --> D["4. 短編集ビルド<br/>(novel-studio/scripts/build.py)"]
    D --> E["統合原稿<br/>(latest/novel.md)"]
    C --> F["5. 音声一括更新<br/>(novel-studio/scripts/build_audiobook.py)"]
    F --> G["6. Audiobook Studio<br/>(novel-studio/run_studio.py / 微調整)"]
    G --> H["7. 静的Webアプリ出力<br/>(dist/audiobook/)"]
```

1. **設定資料・メタデータの定義（`docs/`）**: 登場人物、AIの役割・仕様、各話のテーママトリクスを管理します。
2. **アイデアのストック（`work/`）**: プロット骨子、下書き、改稿案などを蓄積します（ローカル作業用・Git管理外）。
3. **小説の執筆（`src/`）**: 各エピソードを Markdown 形式で執筆し、挿絵画像を `src/images/` に配置します。
4. **オムニバス短編集の統合（`novel-studio/scripts/build.py`）**: `src/` 内の原稿と見出しレベルを自動整形して結合し、`latest/novel.md` を生成します。
5. **音声データの一括生成・更新（`novel-studio/scripts/build_audiobook.py`）**: Markdown の記法区分に応じてボイスを自動割り当てし、変更・未生成ブロックの音声合成と `dist/audiobook/` の更新を一括実行します。
6. **音声データの調整・校正（`novel-studio/run_studio.py`）**: ローカル Web スタジオ「Audiobook Studio」を起動し、読み方辞書の微調整や主人公以外の男性ボイスの切り替えを行います。
7. **配布用オーディオブックの出力（`dist/audiobook/`）**: 各章の結合音声（MP3）、ミリ秒単位の同期データ、および静的 HTML / PWA リーダーを出力します。

---

## ディレクトリ構成

| パス | 役割 | 備考 |
| :--- | :--- | :--- |
| `docs/` | 作品設定・メタデータ（登場人物・AI仕様・エピソード一覧） | `characters.md`, `ai_roles.md`, `episode_matrix.md` |
| `work/` | ネタ帳・プロット・下書き案・作業ファイル | **Git管理外**（ローカル作業用） |
| `src/` | 各エピソードの原稿正本（Markdown）および挿絵（`images/`） | 原稿の編集は必ずここに対して行う |
| `novel-studio/` | 共通ビルド・オーディオブック製作エンジン（Git サブモジュール） | `scripts/build.py`, `scripts/build_audiobook.py`, `run_studio.py` |
| `studio_data/` | 作品固有の辞書・ボイス設定・音声状態・キャッシュ | `dictionary.json`, `voice_presets.json`, `reader_config.json`, `project_state.json` |
| `latest/` | ビルド成果物（`novel.md`, `images/`） | **直接編集禁止**（スクリプトで自動生成） |
| `dist/audiobook/` | 配布用オーディオブック（静的 HTML / PWA アプリ） | **直接編集禁止**（ツールからエクスポート生成） |
| `AGENTS.md` | 作品の世界観・文体・執筆運用規約 | 執筆・編集時のガイドライン |

---

## 1. 小説の執筆と短編集のビルド

### 原稿執筆時の基本ルール（`src/`）
- **ファイル構成と収録順**: `title.md`（作品タイトル）を先頭に、`src/book_order.json` の `episodes` 配列に定義された順序で各エピソードを収録します。新規エピソードを追加する際は既存ファイルをリネームせず、新しいファイル（例：`ep_xxx.md`）を作成して `src/book_order.json` の任意の位置に差し込みます。
- **見出しレベル**: `src/` 内の各エピソードは通し番号（「第X話」）を付けず `## [エピソードタイトル]`（見出しレベル2）から始め、各章は `### 第1章 [章タイトル]`（レベル3）を使用します（`#` は作品タイトル専用）。
- **日本語組版**: 三点リーダーは2マス分（`……`）、ダッシュは2マス分（`――`）、会話文 `「〜」` の文末には句点 `。` をつけません。
- **音声区分に対応した括弧・記法ルール**:
  - `「...」` の段落：男性セリフ（地の文中の会話・内言も `「」`）
  - `『...』` の段落：女性セリフ・枠線
  - ` ```text ... ``` `：AIの応答・システム出力・コード・ログ（英語含む）
  - 地の文・セリフ内の強調・固有名詞・UIラベル等：`""`
  - **AI名等の直前の間（ポーズ）**: 「対話型アシスタント、 "クエスター"」「パーソナル旅エージェント、 "ネビュラ"」のように、AI名や固有名詞の前に肩書き・説明がつく場合は、音声合成時に自然な間が空くよう読点 `、`（または `の`）を入れる。
- 詳細な世界観や文体ルールは [AGENTS.md](./AGENTS.md) を参照してください。

### 統合原稿のビルド
`src/` 配下の原稿を1つのオムニバス短編集（`latest/novel.md`）としてまとめます。

```bash
./.venv/bin/python novel-studio/scripts/build.py
```

- 各エピソードのトップ見出しをレベル2（`##`）に自動補正し、配下の見出しも相対シフトします（コードブロックや YAML Frontmatter は保護されます）。
- `src/images/` 内の画像も `latest/images/` へ自動的に同期・コピーされます。

---

## 2. オーディオブック制作（Audiobook Studio）

`src/` の Markdown 原稿をもとに、音声合成・読み方校正・配布データ出力を行うローカル Web ツールです。詳細は [novel-studio/README.md](./novel-studio/README.md) も参照してください。

### 主な機能
- **章単位の自動分割**: `src/*.md` を `### 第X章` 単位で自動的に切り出します。
- **複数 TTS エンジン対応**:
  - **Azure TTS（推奨・配布音声用）**: Azure AI Speech Service（REST API + SSML）による高品質な日本語・多言語 Neural ボイス（プロジェクトルートの `.env` に `AZURE_SPEECH_KEY` / `AZURE_SPEECH_REGION` を設定すると有効化されます。`.env` がない環境では自動的に利用不可となり、Edge-TTS へ安全にフォールバックします）
  - **Edge-TTS**: ローカル試聴・検証用の軽量エンジン（APIキー不要）
  - **AivisSpeech**: 自然な抑揚のローカルAI音声合成（`localhost:10101` 等を自動検出）
  - **VOICEVOX**: ローカルキャラクターボイス（`localhost:50021` 等を自動検出）
  - **COEIROINK**: 感情表現豊かなローカルボイス（`localhost:50032` 等を自動検出）
- **インライン試聴＆差分キャッシュ**: 段落ごとのピンポイント再生と、変更があった段落のみの高速な差分再生成に対応。
- **読み間違い辞書・個別調整**: 全話共通の置換辞書（`studio_data/dictionary.json`）へのワンクリック登録や、原文 Markdown を汚さずに段落単位の読み上げテキストだけを調整する機能を備えています。
- **段落ズレの自動補正**: 原稿の編集（段落の結合・分割・追加・削除）で連番ID（`sec_XXX`）がずれた場合でも、`build_audiobook.py` がテキスト照合によって既存の音声設定を正しい段落へ自動再配置します。
- **リーダー設定ファイル**: `studio_data/reader_config.json` で読者ビューのデフォルト再生速度（`default_playback_rate`、初期値 `1.2`）を設定でき、ビルド時に `book.json` / `book_bundle.js` へ反映されます。

### 一括ビルド・アップデート（CLI）
スタジオを起動する前に、文章区分に応じたデフォルトボイスで全章を一括生成し、`dist/audiobook/` までまとめて更新できます。

```bash
# 未生成・変更のある段落のみを差分生成し、dist/audiobook/ を更新
./.venv/bin/python novel-studio/scripts/build_audiobook.py

# 主なオプション:
#   --dry-run        更新対象と割り当てボイスを事前確認
#   --reset-voices   保存済みボイス設定をリセットし、現在の区分プリセットで再生成
#   --chapter <ID>   指定したチャプターのみ更新（例: 01_episode_ch01）
#   --export-only    音声合成は行わず、配布用アセットのみ再出力
```

### スタジオの起動方法（微調整・辞書校正）
プロジェクトのルートディレクトリで以下を実行します（引数でポート番号の指定も可能です）。

```bash
./.venv/bin/python novel-studio/run_studio.py
```

起動後、ブラウザで以下にアクセスします。
- **制作スタジオ**: `http://localhost:8000`
- **読者ビュー（プレビュー）**: `http://localhost:8000/reader/`

---

## 3. 配布用オーディオブック（静的 Web アプリ / PWA）

Audiobook Studio から「配布データ出力（エクスポート）」を実行すると、`dist/audiobook/` に**静的ファイルのみで構成された Web アプリ**が生成されます。

### 出力される主なアセット（`dist/audiobook/`）
- `index.html`: Kindle / Audible 風のリーダーアプリ本体
- `book.json` / `book_bundle.js`: 目次・書誌情報・各章の同期データ（HTTP 配信用および `file://` ローカル直接起動用）
- `manifest.json` / `sw.js`: PWA（Progressive Web App）設定とオフラインキャッシュ用 Service Worker
- `images/`: カバー画像・各章の挿絵
- 各章の結合済み音声ファイル（`.mp3`）およびタイムスタンプ同期データ

### リーダーアプリの特徴と配布方法
- **Web サーバー不要でも閲覧可能**: 静的ホスティング（GitHub Pages、Netlify、任意の Web サーバーなど）に `dist/audiobook/` 一式をそのままアップロードして公開できるほか、`index.html` をブラウザで直接開く（`file://`）ローカル再生にも対応しています。
- **同期再生と快適な読書体験**: 音声の再生位置に連動した本文ハイライト追従（Audible 風）、PC での2カラム目次常時表示、挿絵表示、再生速度の調整、Service Worker によるオフライン再生に対応しています。

---

## 4. 音声データの生成元・ライセンスおよび公開時の注意事項

- **配布音声（`dist/audiobook/`）の生成エンジン**:
  `dist/audiobook/`（`v0.1.0`）に含まれているオーディオブック音声データは、**Azure AI Speech Service（Azure TTS）** により生成しています。
- **Azure TTS の認証設定（ローカルで再生成する場合）**:
  プロジェクトルートに `.env` ファイルを作成し、ご自身の Azure Speech リソースのキーとリージョンを設定してください（`.env` は `.gitignore` で Git 管理対象外です）。
  ```env
  AZURE_SPEECH_KEY=<your-azure-speech-key>
  AZURE_SPEECH_REGION=japaneast
  ```
- **Edge-TTS の位置づけ**:
  `.env` が存在しない環境でもローカルで手軽に試聴・検証できるよう Edge-TTS へのフォールバック機能を備えていますが、Edge-TTS で生成した音声をそのまま一般公開・再配布することは避け、公開用音声は Azure TTS または利用規約・再配布条件が明確なエンジン（VOICEVOX、COEIROINK、AivisSpeech 等）で生成してください。
- **ローカル TTS エンジン（VOICEVOX / COEIROINK / AivisSpeech）の音声利用条件**:
  これらのエンジンを使用して音声を生成・公開・再配布する場合は、ソフトウェア本体の規約に加えて、**使用するキャラクター・話者・音声モデルごとに定められた個別の利用条件**（クレジット表記の要否・形式、商用利用の可否、禁止事項など）を必ず確認・遵守してください。
  - **VOICEVOX**:
    - 原則として `VOICEVOX:キャラクター名` の形式でクレジット表記が必要です。
    - 商用利用の可否、法人利用時の事前申請の要否、禁止事項などはキャラクター（権利者）ごとに異なるため、公式サイトおよび各キャラクターの個別利用規約を確認してください。
  - **COEIROINK（MYCOEIROINK を含む）**:
    - 原則として `COEIROINK:合成音声名（キャラクター名）` の形式でクレジット表記が必要です。
    - 商用利用の可否や利用範囲はキャラクターごとに異なります。また、ユーザー配布の **MYCOEIROINK** を利用する場合は、COEIROINK の共通規約に加えて、各音声提供者（作者）が定める個別の利用規約・ガイドラインに従う必要があります。
  - **AivisSpeech**:
    - 音声モデル（AivisHub 等で配布されるモデルを含む）ごとに適用ライセンスが異なります（例: 商用利用可能な **ACML 1.0**、非営利限定の **ACML-NC 1.0**、CC0、制作者独自の個別ライセンス等）。
    - 商用利用の可否、クレジット表記の要否、共通の禁止事項（なりすましや政治・宗教利用の制限など）について、使用する音声モデルの配布ページ等で最新条件を確認してください。

