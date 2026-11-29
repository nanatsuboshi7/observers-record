import os
import re
import json
import hashlib
from typing import List, Dict, Any, Optional

DEFAULT_DICT_PATH = os.path.join(os.path.dirname(__file__), "data", "dictionary.json")
DEFAULT_PRESETS_PATH = os.path.join(os.path.dirname(__file__), "data", "voice_presets.json")
BOOK_ORDER_FILENAME = "book_order.json"


def resolve_ordered_markdown_files(src_dir: str) -> List[str]:
    """`src/book_order.json` に従って `title.md` を先頭とした収録順の `.md` ファイル名一覧を返す。

    `book_order.json` に未記載の `.md` ファイルがある場合は `99_epilogue.md` の直前（なければ末尾）に配置する。
    """
    if not os.path.isdir(src_dir):
        return []

    all_md = [f for f in os.listdir(src_dir) if f.endswith(".md")]
    has_title = "title.md" in all_md
    episode_set = {f for f in all_md if f != "title.md"}

    order_path = os.path.join(src_dir, BOOK_ORDER_FILENAME)
    ordered_episodes: List[str] = []
    seen = set()

    if os.path.exists(order_path):
        try:
            with open(order_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            configured = data.get("episodes", []) if isinstance(data, dict) else []
            for name in configured:
                if isinstance(name, str) and name != "title.md" and name in episode_set and name not in seen:
                    ordered_episodes.append(name)
                    seen.add(name)
        except Exception:
            ordered_episodes = []
            seen = set()

    unlisted = sorted(f for f in episode_set if f not in seen)
    if unlisted:
        if "99_epilogue.md" in ordered_episodes:
            ep_idx = ordered_episodes.index("99_epilogue.md")
            ordered_episodes[ep_idx:ep_idx] = unlisted
        else:
            ordered_episodes.extend(unlisted)

    return (["title.md"] if has_title else []) + ordered_episodes


def get_ordered_episode_stems(src_dir: str) -> List[str]:
    """収録順のエピソードID（`00_cover`, `00_prologue`, `01_episode`, ...）一覧を返す。"""
    stems: List[str] = []
    for fname in resolve_ordered_markdown_files(src_dir):
        if fname == "title.md":
            stems.append("00_cover")
        else:
            stems.append(os.path.splitext(fname)[0])
    return stems

DEFAULT_VOICE_PRESETS: Dict[str, Dict[str, Any]] = {
    "narration": {"engine": "edge-tts", "voice": "ja-JP-NanamiNeural", "speed": 1.0},
    "dialogue": {"engine": "edge-tts", "voice": "ja-JP-KeitaNeural", "speed": 1.0},
    "dialogue_sub": {"engine": "edge-tts", "voice": "en-US-AndrewMultilingualNeural", "speed": 1.0},
    "dialogue_female": {"engine": "edge-tts", "voice": "en-US-AvaMultilingualNeural", "speed": 1.0},
    "code": {"engine": "edge-tts", "voice": "en-US-AvaMultilingualNeural", "speed": 1.05},
}

SPEAKABLE_CHAR_RE = re.compile(r"[\u3040-\u309f\u30a0-\u30ff\u4e00-\u9fffA-Za-z0-9ａ-ｚＡ-Ｚ０-９]")

def load_voice_presets(path: str = DEFAULT_PRESETS_PATH) -> Dict[str, Dict[str, Any]]:
    presets = {k: dict(v) for k, v in DEFAULT_VOICE_PRESETS.items()}
    if not os.path.exists(path):
        return presets
    try:
        with open(path, "r", encoding="utf-8") as f:
            loaded = json.load(f)
        if isinstance(loaded, dict):
            # 旧キー ai_quote との後方互換
            if "ai_quote" in loaded and "dialogue_female" not in loaded and isinstance(loaded["ai_quote"], dict):
                presets["dialogue_female"].update(loaded["ai_quote"])
            for k, v in loaded.items():
                if k in presets and isinstance(v, dict):
                    presets[k].update(v)
    except Exception:
        pass
    return presets

def save_voice_presets(presets: Dict[str, Dict[str, Any]], path: str = DEFAULT_PRESETS_PATH) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(presets, f, ensure_ascii=False, indent=2)

def load_dictionary(path: str = DEFAULT_DICT_PATH) -> Dict[str, str]:
    if not os.path.exists(path):
        return {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}

def save_dictionary(dictionary: Dict[str, str], path: str = DEFAULT_DICT_PATH) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(dictionary, f, ensure_ascii=False, indent=2)

def is_pure_english_text(text: str) -> bool:
    """ひらがな・カタカナ・漢字を一切含まない英語のみの段落か判定する"""
    return not bool(re.search(r"[\u3040-\u309f\u30a0-\u30ff\u4e00-\u9fff]", text))

def apply_dictionary(text: str, dictionary: Dict[str, str]) -> str:
    if not dictionary:
        return text
    # すべて英語の段落ではカタカナ読み辞書（API -> エーピーアイ等）を適用しない
    if is_pure_english_text(text):
        return text
    sorted_words = sorted(dictionary.keys(), key=len, reverse=True)
    pattern = re.compile("|".join(re.escape(word) for word in sorted_words))
    return pattern.sub(lambda m: dictionary[m.group(0)], text)

def compute_hash(text: str, engine: str, voice: str, speed: float) -> str:
    key = f"{text}_{engine}_{voice}_{speed}"
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:16]

HEADING_BLOCK_TYPES = ("h1", "h2", "h3", "h4")

def clean_text_for_tts(text: str, block_type: Optional[str] = None) -> str:
    """Markdown記法やルビ記法を音声合成用にクリーンアップ"""
    # コードブロックのフェンス（```text ... ```）が万一残っている場合は除去
    text = re.sub(r"^```\w*\s*\n?", "", text.strip())
    text = re.sub(r"\n?```\s*$", "", text)
    # 対話ログの話者プレフィックス（[User (Asano)]: / [Agent]: / [Remote Party]: 等）は読み上げ時には除去
    text = re.sub(r"^\[(User|Agent|Remote Party)[^\]]*\]:\s*", "", text)
    # ルビ記法: ｜?([^《]+)《([^》]+)》 -> \2
    text = re.sub(r"[｜|]?([^《\s]+)《([^》]+)》", r"\2", text)
    # 太字、斜体
    text = re.sub(r"\*\*([^*]+)\*\*", r"\1", text)
    text = re.sub(r"\*([^*]+)\*", r"\1", text)
    # リンク [text](url) -> text
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    # コードインライン `code` -> code
    text = re.sub(r"`([^`]+)`", r"\1", text)
    text = text.strip()
    # 見出しブロック（h1〜h4）の空白や波ダッシュ区切りを読点に変換して自然な間を入れる
    if block_type in HEADING_BLOCK_TYPES and text and not is_pure_english_text(text):
        text = re.sub(r"[ \t\u3000]*[〜～][ \t\u3000]*", "、", text)
        text = re.sub(r"[ \t\u3000]+", "、", text)
        text = re.sub(r"、{2,}", "、", text)
        text = re.sub(r"([。！？])、", r"\1", text)
        text = text.strip("、")
    return text

def is_speakable_text(text: str) -> bool:
    """音声合成可能な文字（日本語・英数字）を1文字以上含むか判定する"""
    cleaned = clean_text_for_tts(text)
    return bool(SPEAKABLE_CHAR_RE.search(cleaned))

def classify_block_category(block_type: str, raw_text: str) -> str:
    """ブロックの文章区分（narration / dialogue / dialogue_female / code）を判定する"""
    if block_type in ("h1", "h2", "h3", "h4"):
        return "narration"
    raw_trimmed = (raw_text or "").strip()
    is_pre = block_type in ("pre", "code") or (raw_trimmed.startswith("```") and raw_trimmed.endswith("```"))
    if is_pre:
        return "code"
    if raw_trimmed.startswith("「") and raw_trimmed.endswith("」"):
        return "dialogue"
    if raw_trimmed.startswith("『") and (raw_trimmed.endswith("』") or "』――" in raw_trimmed):
        return "dialogue_female"
    return "narration"

def parse_markdown_chapters(file_path: str) -> List[Dict[str, Any]]:
    """
    Markdown ファイルを「章（Chapter）」単位に分割して構造化データを返す。
    ・## [エピソードタイトル]
    ・![挿絵](path) -> エピソードまたは直近の章の挿絵
    ・### [章タイトル] -> 新しいチャプターの開始
    """
    if not os.path.exists(file_path):
        return []

    file_basename = os.path.splitext(os.path.basename(file_path))[0]

    with open(file_path, "r", encoding="utf-8") as f:
        content = f.read()

    lines = content.splitlines()

    is_title_file = file_basename == "title"
    episode_title = file_basename
    episode_illustration = None

    # 第一パス: エピソードタイトルとメイン挿絵の抽出
    for line in lines:
        s = line.strip()
        if is_title_file and s.startswith("# ") and episode_title == file_basename:
            episode_title = s[2:].strip()
        if s.startswith("## ") and episode_title == file_basename:
            episode_title = s[3:].strip()
        img_match = re.match(r"!\[(.*?)\]\((.*?)\)", s)
        if img_match and not episode_illustration:
            episode_illustration = img_match.group(2)

    # 第二パス: 章ごとの分割
    chapters = []
    current_chapter_num = 0
    current_chapter_title = episode_title
    current_chapter_blocks = []
    current_para = []
    block_index = 0
    current_illustration = episode_illustration

    def flush_paragraph():
        nonlocal current_para, block_index, current_chapter_blocks
        if current_para:
            text = " ".join(current_para).strip()
            if text:
                current_chapter_blocks.append({
                    "id": f"sec_{block_index:03d}",
                    "index": block_index,
                    "type": "p",
                    "raw_text": text,
                })
                block_index += 1
            current_para = []

    def flush_chapter():
        nonlocal current_chapter_blocks, current_chapter_num, current_chapter_title, current_illustration, block_index
        flush_paragraph()
        if current_chapter_blocks:
            ch_suffix = f"ch{current_chapter_num:02d}" if current_chapter_num > 0 else "intro"
            ch_id = f"{file_basename}_{ch_suffix}"
            
            # プロローグなど章がない場合はファイル名そのものをIDに
            if is_title_file:
                ch_id = "00_cover"
            elif current_chapter_num == 0 and len(lines) < 60:
                ch_id = file_basename

            chapters.append({
                "chapter_id": ch_id,
                "episode_id": "00_cover" if is_title_file else file_basename,
                "episode_title": episode_title,
                "chapter_title": current_chapter_title,
                "display_title": f"表紙：{episode_title}" if is_title_file else (f"{episode_title} - {current_chapter_title}" if current_chapter_title != episode_title else episode_title),
                "illustration": current_illustration,
                "blocks": current_chapter_blocks
            })
            current_chapter_blocks = []
            block_index = 0

    has_h3 = any(l.strip().startswith("### ") for l in lines)
    in_code_block = False
    current_code_lines: List[str] = []
    in_quote_box = False
    quote_close_char = ""

    def flush_code_block():
        nonlocal current_code_lines, block_index, current_chapter_blocks, in_code_block
        if current_code_lines:
            code_text = "\n".join(current_code_lines).strip("\n")
            if code_text:
                current_chapter_blocks.append({
                    "id": f"sec_{block_index:03d}",
                    "index": block_index,
                    "type": "pre",
                    "raw_text": code_text,
                })
                block_index += 1
        current_code_lines = []

    for line in lines:
        stripped = line.strip()

        # コードブロック（``` または ~~~）の開始・終了判定
        if stripped.startswith("```") or stripped.startswith("~~~"):
            if in_code_block:
                flush_code_block()
                in_code_block = False
            else:
                flush_paragraph()
                in_quote_box = False
                in_code_block = True
                current_code_lines = []
            continue

        # コードブロック内部は改行・インデントを保持したまま蓄積
        # ただし対話ログ ([User...]: / [Agent...]: / [Remote Party]:) は話者ごとに別ブロックへ分割
        if in_code_block:
            if re.match(r"^\[(User|Agent|Remote Party)[^\]]*\]:", stripped) and current_code_lines:
                flush_code_block()
            current_code_lines.append(line.rstrip("\r\n"))
            continue

        if not stripped or (stripped.startswith("<!--") and stripped.endswith("-->")):
            flush_paragraph()
            in_quote_box = False
            continue

        # 水平線（---, ***, ___）や記号のみの区切り行（◇ など）は音声生成できないためスキップ
        if stripped in ("---", "***", "___") or not is_speakable_text(stripped):
            flush_paragraph()
            in_quote_box = False
            continue

        # 挿絵の更新
        img_match = re.match(r"!\[(.*?)\]\((.*?)\)", stripped)
        if img_match:
            flush_paragraph()
            in_quote_box = False
            current_illustration = img_match.group(2)
            continue

        # 作品タイトル (# )
        if stripped.startswith("# "):
            flush_paragraph()
            in_quote_box = False
            current_chapter_blocks.append({
                "id": f"sec_{block_index:03d}",
                "index": block_index,
                "type": "h1",
                "raw_text": stripped[2:].strip(),
            })
            block_index += 1
            continue

        # エピソードタイトル (## )
        if stripped.startswith("## "):
            flush_paragraph()
            in_quote_box = False
            # 章立てがない作品（プロローグなど）の場合は、最初の見出しブロックとして登録
            if not has_h3:
                current_chapter_blocks.append({
                    "id": f"sec_{block_index:03d}",
                    "index": block_index,
                    "type": "h2",
                    "raw_text": stripped[3:].strip(),
                })
                block_index += 1
            continue

        # 章タイトル (### ) -> 新しいチャプターの開始！
        if stripped.startswith("### "):
            flush_chapter()
            in_quote_box = False
            current_chapter_num += 1
            current_chapter_title = stripped[4:].strip()
            # 第1章の先頭にはエピソードタイトル (h2) を追加して読み上げ＆表示対象にする
            # 既存キャッシュ (sec_000〜) のIDずれを防ぐため固定ID "sec_ep" を使用
            if current_chapter_num == 1 and episode_title and episode_title != file_basename:
                current_chapter_blocks.append({
                    "id": "sec_ep",
                    "index": -1,
                    "type": "h2",
                    "raw_text": episode_title,
                })
            # 章の最初のブロックとして章見出しを登録
            current_chapter_blocks.append({
                "id": f"sec_{block_index:03d}",
                "index": block_index,
                "type": "h3",
                "raw_text": current_chapter_title,
            })
            block_index += 1
            continue

        # 節 (#### )
        if stripped.startswith("#### "):
            flush_paragraph()
            in_quote_box = False
            current_chapter_blocks.append({
                "id": f"sec_{block_index:03d}",
                "index": block_index,
                "type": "h4",
                "raw_text": stripped[5:].strip(),
            })
            block_index += 1
            continue

        # 複数行にわたるセリフ・システム応答（『...』や「...」）の継続処理
        if in_quote_box:
            current_para.append(stripped)
            if stripped.endswith(quote_close_char):
                flush_paragraph()
                in_quote_box = False
            continue

        # セリフ行（「...」）やAI・枠線メッセージ行（『...』）は前後の地の文・他者のセリフと混ざらないよう個別ブロックに分離
        if stripped.startswith("「") or stripped.startswith("『"):
            close_ch = "」" if stripped.startswith("「") else "』"
            if stripped.endswith(close_ch) or (close_ch == "』" and "』――" in stripped):
                flush_paragraph()
                current_para.append(stripped)
                flush_paragraph()
                continue
            elif close_ch not in stripped:
                flush_paragraph()
                in_quote_box = True
                quote_close_char = close_ch
                current_para.append(stripped)
                continue

        # 段落の行継続
        current_para.append(stripped)

    if in_code_block:
        flush_code_block()
        in_code_block = False
    flush_chapter()
    return chapters
