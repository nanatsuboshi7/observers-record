import os
import re
import json
import shutil
import base64
import hashlib
from typing import List, Dict, Any, Optional, Tuple
from .audio_utils import concatenate_mp3_files, get_audio_duration_ms
from .core import get_ordered_episode_stems

BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
SRC_DIR = os.path.join(BASE_DIR, "src")
SRC_IMAGES_DIR = os.path.join(SRC_DIR, "images")
DIST_DIR = os.path.join(BASE_DIR, "dist", "audiobook")
DIST_DATA_DIR = os.path.join(DIST_DIR, "data")
DIST_AUDIO_JS_DIR = os.path.join(DIST_DATA_DIR, "audio_js")
DIST_IMAGES_DIR = os.path.join(DIST_DATA_DIR, "images")
READER_TEMPLATE_DIR = os.path.join(os.path.dirname(__file__), "reader")
READER_CONFIG_PATH = os.path.join(os.path.dirname(__file__), "data", "reader_config.json")


def write_audio_js_bundle(chapter_id: str, mp3_path: str) -> Tuple[str, str]:
    """
    file:// 直接起動時に Web Audio API でバイナリ音声を一括デコードできるよう、
    章単位のオンデマンド読み込み用 JS ラッパー (data/audio_js/<chapter_id>.js) を出力し、
    (相対パス, コンテンツハッシュ短縮版) を返す。
    """
    if not os.path.exists(mp3_path) or os.path.getsize(mp3_path) == 0:
        return "", ""

    os.makedirs(DIST_AUDIO_JS_DIR, exist_ok=True)
    with open(mp3_path, "rb") as f:
        mp3_bytes = f.read()

    audio_version = hashlib.sha1(mp3_bytes).hexdigest()[:10]
    b64_str = base64.b64encode(mp3_bytes).decode("ascii")
    out_js_name = f"{chapter_id}.js"
    out_js_path = os.path.join(DIST_AUDIO_JS_DIR, out_js_name)
    rel_js_path = f"data/audio_js/{out_js_name}"

    js_content = (
        "(window.__AUDIOBOOK_AUDIO_B64__=window.__AUDIOBOOK_AUDIO_B64__||{})"
        f"[{json.dumps(chapter_id)}]=\"{b64_str}\";\n"
    )
    with open(out_js_path, "w", encoding="ascii") as jf:
        jf.write(js_content)

    return rel_js_path, audio_version


def sync_reader_assets() -> int:
    """
    tools/audiobook_studio/reader/ のテンプレート正本（index.html, manifest.json, sw.js 等）を
    dist/audiobook/ へ同期する。新規または内容が更新されたファイルのみ書き出し、更新件数を返す。
    """
    if not os.path.isdir(READER_TEMPLATE_DIR):
        return 0

    os.makedirs(DIST_DIR, exist_ok=True)
    copied_count = 0

    for name in sorted(os.listdir(READER_TEMPLATE_DIR)):
        if name.startswith("."):
            continue
        src_path = os.path.join(READER_TEMPLATE_DIR, name)
        if not os.path.isfile(src_path):
            continue

        dst_path = os.path.join(DIST_DIR, name)
        needs_copy = not os.path.exists(dst_path)
        if not needs_copy:
            with open(src_path, "rb") as sf, open(dst_path, "rb") as df:
                if sf.read() != df.read():
                    needs_copy = True

        if needs_copy:
            shutil.copy2(src_path, dst_path)
            copied_count += 1

    return copied_count


def load_reader_config() -> Dict[str, Any]:
    """読者ビュー（PWAリーダー）用の設定ファイルを読み込む"""
    config: Dict[str, Any] = {"default_playback_rate": 1.2}
    if os.path.exists(READER_CONFIG_PATH):
        try:
            with open(READER_CONFIG_PATH, "r", encoding="utf-8") as f:
                loaded = json.load(f)
            if isinstance(loaded, dict):
                config.update(loaded)
        except Exception:
            pass
    return config

def sync_images() -> int:
    """
    src/images/ の表紙絵・挿絵を dist/audiobook/data/images/ へ同期する。
    新規または更新されたファイルのみコピーし、コピーした件数を返す。
    """
    if not os.path.isdir(SRC_IMAGES_DIR):
        return 0

    os.makedirs(DIST_IMAGES_DIR, exist_ok=True)
    copied_count = 0

    for name in os.listdir(SRC_IMAGES_DIR):
        if name.startswith("."):
            continue
        src_path = os.path.join(SRC_IMAGES_DIR, name)
        if not os.path.isfile(src_path):
            continue

        dst_path = os.path.join(DIST_IMAGES_DIR, name)
        needs_copy = not os.path.exists(dst_path)
        if not needs_copy:
            src_stat = os.stat(src_path)
            dst_stat = os.stat(dst_path)
            if src_stat.st_size != dst_stat.st_size or src_stat.st_mtime > dst_stat.st_mtime:
                needs_copy = True

        if needs_copy:
            shutil.copy2(src_path, dst_path)
            copied_count += 1

    return copied_count

def export_chapter(
    chapter_id: str,
    title: str,
    illustration: Optional[str],
    blocks: List[Dict[str, Any]],
    cache_dir: str,
    silence_ms: int = 300
) -> Dict[str, Any]:
    """
    指定された章の全ブロック音声を結合し、
    配布用の同期JSON、MP3、および file:// 直接起動用の book_bundle.js を dist/audiobook/data/ に出力する。
    """
    os.makedirs(DIST_DATA_DIR, exist_ok=True)
    sync_reader_assets()
    sync_images()
    out_mp3_name = f"{chapter_id}.mp3"
    out_mp3_path = os.path.join(DIST_DATA_DIR, out_mp3_name)
    out_json_path = os.path.join(DIST_DATA_DIR, f"{chapter_id}.json")
    rel_mp3_path = f"data/{out_mp3_name}"
    rel_illustration = (
        f"data/{illustration}"
        if illustration and not illustration.startswith("data/")
        else illustration
    )

    input_files = []
    for b in blocks:
        audio_file = b.get("audio_file")
        if audio_file:
            input_files.append(os.path.join(cache_dir, audio_file))
        else:
            input_files.append("")

    audio_timestamps = concatenate_mp3_files(input_files, out_mp3_path, silence_between_ms=silence_ms)
    rel_audio_js_path, audio_version = write_audio_js_bundle(chapter_id, out_mp3_path)

    sections = []
    for b, (start_ms, end_ms) in zip(blocks, audio_timestamps):
        sections.append({
            "id": b["id"],
            "index": b["index"],
            "type": b["type"],
            "text": b["raw_text"],
            "start_ms": start_ms,
            "end_ms": end_ms
        })

    total_duration_ms = audio_timestamps[-1][1] if audio_timestamps else 0

    manifest = {
        "id": chapter_id,
        "title": title,
        "illustration": rel_illustration,
        "audio_file": rel_mp3_path,
        "audio_js_file": rel_audio_js_path,
        "audio_version": audio_version,
        "duration_ms": total_duration_ms,
        "sections": sections
    }

    with open(out_json_path, "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)

    # book.json (全体目次) および data/book_bundle.js (ローカル直接起動用) の更新
    update_book_manifest(
        chapter_id,
        title,
        rel_mp3_path,
        total_duration_ms,
        rel_illustration,
        audio_js_file=rel_audio_js_path,
        audio_version=audio_version,
    )

    return manifest

def update_book_manifest(
    chapter_id: str,
    title: str,
    audio_file: str,
    duration_ms: int,
    illustration: Optional[str] = None,
    audio_js_file: Optional[str] = None,
    audio_version: Optional[str] = None,
) -> None:
    os.makedirs(DIST_DIR, exist_ok=True)
    book_json_path = os.path.join(DIST_DIR, "book.json")

    book_data = {
        "title": "オムニバス短編集 〜 観察者の記録",
        "description": "AIと人間の境界線に生じる摩擦と余韻を記録したオムニバス小説。",
        "chapters": []
    }

    if os.path.exists(book_json_path):
        try:
            with open(book_json_path, "r", encoding="utf-8") as f:
                book_data = json.load(f)
        except Exception:
            pass

    chapters = book_data.get("chapters", [])
    found = False
    for ch in chapters:
        if ch.get("id") == chapter_id:
            ch["title"] = title
            ch["audio_file"] = audio_file
            if audio_js_file:
                ch["audio_js_file"] = audio_js_file
            if audio_version:
                ch["audio_version"] = audio_version
            ch["data_file"] = f"data/{chapter_id}.json"
            ch["duration_ms"] = duration_ms
            if illustration:
                ch["illustration"] = illustration
            found = True
            break

    if not found:
        new_entry: Dict[str, Any] = {
            "id": chapter_id,
            "title": title,
            "audio_file": audio_file,
            "data_file": f"data/{chapter_id}.json",
            "duration_ms": duration_ms,
            "illustration": illustration
        }
        if audio_js_file:
            new_entry["audio_js_file"] = audio_js_file
        if audio_version:
            new_entry["audio_version"] = audio_version
        chapters.append(new_entry)

    stem_rank = {
        stem: idx for idx, stem in enumerate(get_ordered_episode_stems(SRC_DIR))
    }

    def _chapter_sort_key(ch_item: Dict[str, Any]) -> tuple[int, str]:
        cid = ch_item.get("id", "")
        ep_stem = re.sub(r"_(?:ch\d+|intro)$", "", cid)
        return (stem_rank.get(ep_stem, 10**6), cid)

    chapters.sort(key=_chapter_sort_key)
    book_data["chapters"] = chapters
    book_data["reader_config"] = load_reader_config()

    with open(book_json_path, "w", encoding="utf-8") as f:
        json.dump(book_data, f, ensure_ascii=False, indent=2)

    # file:// で直接 index.html を開いたときにも動作するよう book_bundle.js を生成
    generate_js_bundle(book_data)

def generate_js_bundle(book_data: Dict[str, Any]) -> None:
    """
    全チャプターのJSONデータを1つの JavaScript ファイル (book_bundle.js) にまとめる。
    これにより、Webサーバーを介さず index.html を直接ブラウザで開いても CORS エラーなしで動作する。
    """
    chapters_data = {}
    for ch in book_data.get("chapters", []):
        cid = ch.get("id")
        data_file = ch.get("data_file")
        if cid and data_file:
            ch_path = os.path.join(DIST_DIR, data_file)
            if os.path.exists(ch_path):
                try:
                    with open(ch_path, "r", encoding="utf-8") as f:
                        chapters_data[cid] = json.load(f)
                except Exception:
                    pass

    bundle = {
        "book": book_data,
        "chapters": chapters_data
    }

    os.makedirs(DIST_DATA_DIR, exist_ok=True)
    bundle_js_path = os.path.join(DIST_DATA_DIR, "book_bundle.js")
    js_content = f"window.__AUDIOBOOK_BUNDLE__ = {json.dumps(bundle, ensure_ascii=False)};\n"
    with open(bundle_js_path, "w", encoding="utf-8") as f:
        f.write(js_content)
