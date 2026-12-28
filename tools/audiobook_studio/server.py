import os
import sys
import json
import mimetypes
from http import HTTPStatus
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from urllib.parse import urlparse, parse_qs
from typing import Dict, Any, List

from .core import (
    parse_markdown_chapters,
    resolve_ordered_markdown_files,
    load_dictionary,
    save_dictionary,
    load_voice_presets,
    save_voice_presets,
    apply_dictionary,
    clean_text_for_tts,
    compute_hash,
    classify_block_category,
    is_speakable_text,
    is_pure_english_text
)
from .tts_engine import (
    get_engine,
    get_available_engines,
    AzureTTSEngine,
    resolve_edge_fallback_voice,
)
from .audio_utils import get_audio_duration_ms
from .exporter import export_chapter, sync_images, sync_reader_assets
from .state_manager import (
    load_project_state,
    get_block_state,
    update_block_state,
    clear_block_audio,
    clear_episode_audio,
    reset_block_custom_text,
    CACHE_DIR
)

BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
SRC_DIR = os.path.join(BASE_DIR, "src")
DIST_READER_DIR = os.path.join(BASE_DIR, "dist", "audiobook")
STATIC_DIR = os.path.join(os.path.dirname(__file__), "static")

# メモリ内チャプターキャッシュ
_ALL_CHAPTERS_CACHE: Dict[str, Dict[str, Any]] = {}


def _sanitize_voice_config(engine: str, voice: str) -> tuple[str, str]:
    """Azure TTS が利用できない環境や Edge-TTS 指定時に、非対応ボイスを Nanami / Keita へフォールバックする"""
    if engine == "azure-tts" and not AzureTTSEngine.is_available():
        return "edge-tts", resolve_edge_fallback_voice(voice)
    if engine == "edge-tts":
        return "edge-tts", resolve_edge_fallback_voice(voice)
    return engine, voice


def _sanitize_presets(presets: Dict[str, Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    sanitized: Dict[str, Dict[str, Any]] = {}
    for k, v in presets.items():
        item = dict(v)
        eng, voc = _sanitize_voice_config(item.get("engine", "edge-tts"), item.get("voice", "ja-JP-NanamiNeural"))
        item["engine"] = eng
        item["voice"] = voc
        sanitized[k] = item
    return sanitized

def get_all_chapters() -> Dict[str, Dict[str, Any]]:
    global _ALL_CHAPTERS_CACHE
    if not os.path.exists(SRC_DIR):
        return {}

    chapters_map = {}
    files = resolve_ordered_markdown_files(SRC_DIR)
    for f in files:
        file_path = os.path.join(SRC_DIR, f)
        chs = parse_markdown_chapters(file_path)
        for ch in chs:
            chapters_map[ch["chapter_id"]] = ch
    _ALL_CHAPTERS_CACHE = chapters_map
    return _ALL_CHAPTERS_CACHE

class AudiobookStudioHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=STATIC_DIR, **kwargs)

    def end_headers(self):
        # ブラウザが古いHTML/JSをキャッシュしないように制御
        if not self.path.startswith("/audio/"):
            self.send_header("Cache-Control", "no-store, no-cache, must-revalidate, max-age=0")
        super().end_headers()

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path
        query = parse_qs(parsed.query)

        if path in ["/api/chapters", "/api/episodes"]:
            self.handle_list_chapters()
        elif path.startswith("/api/chapters/"):
            chapter_id = path[len("/api/chapters/"):]
            self.handle_get_chapter(chapter_id)
        elif path.startswith("/api/episodes/"):
            # 後方互換
            chapter_id = path[len("/api/episodes/"):]
            self.handle_get_chapter(chapter_id)
        elif path == "/api/dictionary":
            self.handle_get_dictionary()
        elif path == "/api/dictionary/affected":
            word = query.get("word", [""])[0]
            self.handle_get_dictionary_affected(word)
        elif path == "/api/voice_presets":
            self.handle_get_voice_presets()
        elif path == "/api/tts/engines":
            self.handle_get_engines()
        elif path == "/api/tts/speakers":
            engine_name = query.get("engine", ["edge-tts"])[0]
            self.handle_get_speakers(engine_name)
        elif path.startswith("/audio/"):
            filename = path[len("/audio/"):]
            self.handle_serve_audio(filename)
        elif path.startswith("/reader"):
            rel_path = path[len("/reader"):].lstrip("/")
            if not rel_path or rel_path == "":
                rel_path = "index.html"
            file_path = os.path.abspath(os.path.join(DIST_READER_DIR, rel_path))
            dist_root = os.path.abspath(DIST_READER_DIR)
            if os.path.isfile(file_path) and (file_path == dist_root or file_path.startswith(dist_root + os.sep)):
                mime_type, _ = mimetypes.guess_type(file_path)
                cache_ctrl = (
                    "public, max-age=3600"
                    if file_path.lower().endswith((".mp3", ".wav", ".m4a", ".png", ".jpg", ".jpeg"))
                    else "no-store, no-cache, must-revalidate, max-age=0"
                )
                self._serve_file_with_range(
                    file_path,
                    default_mime=mime_type or "text/html; charset=utf-8",
                    cache_control=cache_ctrl,
                )
                return
            self.send_error(HTTPStatus.NOT_FOUND, "Reader file not found")
        else:
            if path == "/" or not os.path.exists(os.path.join(STATIC_DIR, path.lstrip("/"))):
                self.path = "/index.html"
            super().do_GET()

    def do_POST(self):
        parsed = urlparse(self.path)
        path = parsed.path

        content_length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(content_length).decode("utf-8") if content_length > 0 else "{}"
        try:
            data = json.loads(body)
        except Exception:
            data = {}

        if path == "/api/dictionary":
            self.handle_save_dictionary(data)
        elif path == "/api/voice_presets":
            self.handle_save_voice_presets(data)
        elif path == "/api/synthesize":
            self.handle_synthesize(data)
        elif path == "/api/synthesize/all":
            self.handle_synthesize_all(data)
        elif path == "/api/export":
            self.handle_export(data)
        elif path == "/api/override":
            self.handle_save_override(data)
        elif path == "/api/audio/clear":
            self.handle_clear_audio(data)
        elif path in ["/api/audio/clear_episode", "/api/audio/clear_chapter"]:
            self.handle_clear_chapter_audio(data)
        else:
            self.send_error(HTTPStatus.NOT_FOUND, "Not Found")

    def send_json(self, data: Any, status: int = 200):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)

    def handle_list_chapters(self):
        chapters_map = get_all_chapters()
        res = []
        for ch_id, ch in chapters_map.items():
            res.append({
                "id": ch_id,
                "episode_id": ch["episode_id"],
                "episode_title": ch["episode_title"],
                "chapter_title": ch["chapter_title"],
                "display_title": ch["display_title"],
                "blocks_count": len(ch["blocks"])
            })
        self.send_json(res)

    def handle_get_chapter(self, chapter_id: str):
        chapters_map = get_all_chapters()
        ch = chapters_map.get(chapter_id)
        if not ch:
            self.send_json({"error": "Chapter not found"}, status=404)
            return

        dictionary = load_dictionary()
        presets = _sanitize_presets(load_voice_presets())
        enriched_blocks = []

        for b in ch["blocks"]:
            raw_text = b["raw_text"]
            cleaned = clean_text_for_tts(raw_text, block_type=b["type"])
            dict_applied = apply_dictionary(cleaned, dictionary)
            category = classify_block_category(b["type"], raw_text)
            preset = presets.get(category, presets["narration"])

            state = get_block_state(chapter_id, b["id"])
            custom_text = state.get("custom_text")
            tts_text = custom_text if custom_text else dict_applied
            audio_file = state.get("audio_file")
            audio_text = state.get("audio_text", "")
            duration_ms = state.get("duration_ms", 0)
            raw_engine = state.get("engine") or preset["engine"]
            raw_voice = state.get("voice") or preset["voice"]
            block_engine, block_voice = _sanitize_voice_config(raw_engine, raw_voice)
            block_speed = state.get("speed") if state.get("speed") is not None else preset["speed"]

            if audio_file:
                cached_p = os.path.join(CACHE_DIR, audio_file)
                if not os.path.exists(cached_p) or os.path.getsize(cached_p) == 0:
                    audio_file = None
                    duration_ms = 0

            if not audio_file:
                status = "unbuilt"
            elif audio_text and audio_text != tts_text:
                status = "outdated"
            else:
                status = "ready"

            enriched_blocks.append({
                "id": b["id"],
                "index": b["index"],
                "type": b["type"],
                "category": category,
                "raw_text": raw_text,
                "dict_applied": dict_applied,
                "custom_text": custom_text,
                "tts_text": tts_text,
                "is_overridden": bool(custom_text),
                "audio_file": audio_file,
                "audio_text": audio_text,
                "duration_ms": duration_ms,
                "engine": block_engine,
                "voice": block_voice,
                "speed": block_speed,
                "has_custom_voice": bool(state.get("voice")),
                "status": status
            })

        self.send_json({
            "id": chapter_id,
            "title": ch["display_title"],
            "illustration": ch["illustration"],
            "blocks": enriched_blocks
        })

    def handle_get_dictionary(self):
        d = load_dictionary()
        self.send_json(d)

    def handle_get_voice_presets(self):
        presets = _sanitize_presets(load_voice_presets())
        self.send_json(presets)

    def handle_save_voice_presets(self, data: Dict[str, Any]):
        presets = load_voice_presets()
        for k, v in data.items():
            if k in presets and isinstance(v, dict):
                presets[k].update({
                    "engine": v.get("engine", presets[k]["engine"]),
                    "voice": v.get("voice", presets[k]["voice"]),
                    "speed": float(v.get("speed", presets[k]["speed"]))
                })
        save_voice_presets(presets)
        self.send_json({"status": "success", "presets": presets})

    def handle_get_dictionary_affected(self, word: str):
        word = (word or "").strip()
        if not word:
            self.send_json([])
            return

        chapters_map = get_all_chapters()
        dictionary = load_dictionary()
        presets = load_voice_presets()
        affected = []

        for ch_id, ch in chapters_map.items():
            for b in ch["blocks"]:
                raw_text = b["raw_text"]
                cleaned = clean_text_for_tts(raw_text, block_type=b["type"])
                if is_pure_english_text(cleaned):
                    continue
                if word not in raw_text and word not in cleaned:
                    continue

                state = get_block_state(ch_id, b["id"])
                custom_text = state.get("custom_text")
                dict_applied = apply_dictionary(cleaned, dictionary)
                tts_text = custom_text if custom_text else dict_applied
                category = classify_block_category(b["type"], raw_text)
                preset = presets.get(category, presets["narration"])

                affected.append({
                    "chapter_id": ch_id,
                    "chapter_title": ch["display_title"],
                    "block_id": b["id"],
                    "category": category,
                    "tts_text": tts_text,
                    "raw_text": raw_text,
                    "engine": state.get("engine") or preset["engine"],
                    "voice": state.get("voice") or preset["voice"],
                    "speed": state.get("speed") if state.get("speed") is not None else preset["speed"],
                })

        self.send_json(affected)

    def handle_save_dictionary(self, data: Dict[str, Any]):
        dictionary = load_dictionary()
        if "word" in data and "reading" in data:
            word = data["word"].strip()
            reading = data["reading"].strip()
            if word and reading:
                dictionary[word] = reading
        elif "dictionary" in data:
            dictionary = data["dictionary"]
        save_dictionary(dictionary)
        self.send_json({"status": "success", "dictionary": dictionary})

    def handle_save_override(self, data: Dict[str, Any]):
        chapter_id = data.get("chapter_id") or data.get("episode_id")
        block_id = data.get("block_id")
        custom_text = data.get("custom_text")

        if not chapter_id or not block_id:
            self.send_json({"error": "Invalid parameters"}, status=400)
            return

        if custom_text is None or str(custom_text).strip() == "":
            reset_block_custom_text(chapter_id, block_id)
        else:
            update_block_state(chapter_id, block_id, {"custom_text": str(custom_text).strip()})
        self.send_json({"status": "success"})

    def handle_clear_audio(self, data: Dict[str, Any]):
        chapter_id = data.get("chapter_id") or data.get("episode_id")
        block_id = data.get("block_id")
        if not chapter_id or not block_id:
            self.send_json({"error": "Invalid parameters"}, status=400)
            return

        clear_block_audio(chapter_id, block_id)
        self.send_json({"status": "success"})

    def handle_clear_chapter_audio(self, data: Dict[str, Any]):
        chapter_id = data.get("chapter_id") or data.get("episode_id")
        if not chapter_id:
            self.send_json({"error": "Invalid chapter_id"}, status=400)
            return
        clear_episode_audio(chapter_id)
        self.send_json({"status": "success"})

    def handle_get_engines(self):
        self.send_json(get_available_engines())

    def handle_get_speakers(self, engine_name: str):
        try:
            engine = get_engine(engine_name)
            speakers = engine.get_speakers()
            self.send_json(speakers)
        except Exception as e:
            self.send_json({"error": str(e)}, status=500)

    def handle_synthesize(self, data: Dict[str, Any]):
        text = data.get("text", "").strip()
        engine_name = data.get("engine", "edge-tts")
        voice = data.get("voice", "ja-JP-NanamiNeural")
        speed = float(data.get("speed", 1.0))
        block_id = data.get("block_id")
        chapter_id = data.get("chapter_id") or data.get("episode_id")

        if not text or not block_id or not chapter_id:
            self.send_json({"error": "Invalid parameters"}, status=400)
            return

        if engine_name == "azure-tts" and not AzureTTSEngine.is_available():
            self.send_json({"error": "Azure TTS は現在の環境では利用できません"}, status=400)
            return

        engine_name, voice = _sanitize_voice_config(engine_name, voice)

        if not is_speakable_text(text):
            self.send_json({"error": "記号のみの段落は音声生成できません"}, status=400)
            return

        h = compute_hash(text, engine_name, voice, speed)
        filename = f"{chapter_id}_{block_id}_{h}.mp3"
        output_path = os.path.join(CACHE_DIR, filename)

        if not os.path.exists(output_path) or os.path.getsize(output_path) == 0:
            try:
                engine = get_engine(engine_name)
                engine.synthesize(text, voice, speed, output_path)
            except Exception as e:
                self.send_json({"error": f"音声生成に失敗しました: {str(e)}"}, status=500)
                return

        duration_ms = get_audio_duration_ms(output_path)
        update_block_state(chapter_id, block_id, {
            "audio_file": filename,
            "audio_text": text,
            "duration_ms": duration_ms,
            "engine": engine_name,
            "voice": voice,
            "speed": speed
        })

        self.send_json({
            "status": "success",
            "audio_file": filename,
            "audio_text": text,
            "duration_ms": duration_ms,
            "engine": engine_name,
            "voice": voice,
            "speed": speed
        })

    def handle_synthesize_all(self, data: Dict[str, Any]):
        chapter_id = data.get("chapter_id") or data.get("episode_id")
        blocks = data.get("blocks", [])
        engine_name = data.get("engine", "edge-tts")
        voice = data.get("voice", "ja-JP-NanamiNeural")
        speed = float(data.get("speed", 1.0))

        engine = get_engine(engine_name)
        results = []

        for b in blocks:
            text = b.get("tts_text", "").strip()
            block_id = b.get("id")
            if not text:
                continue

            h = compute_hash(text, engine_name, voice, speed)
            filename = f"{chapter_id}_{block_id}_{h}.mp3"
            output_path = os.path.join(CACHE_DIR, filename)

            if not os.path.exists(output_path) or os.path.getsize(output_path) == 0:
                try:
                    engine.synthesize(text, voice, speed, output_path)
                except Exception as e:
                    results.append({"id": block_id, "error": str(e)})
                    continue

            duration_ms = get_audio_duration_ms(output_path)
            update_block_state(chapter_id, block_id, {
                "audio_file": filename,
                "audio_text": text,
                "duration_ms": duration_ms,
                "engine": engine_name,
                "voice": voice,
                "speed": speed
            })

            results.append({
                "id": block_id,
                "audio_file": filename,
                "audio_text": text,
                "duration_ms": duration_ms
            })

        self.send_json({"status": "success", "results": results})

    def handle_export(self, data: Dict[str, Any]):
        chapter_id = data.get("chapter_id") or data.get("episode_id")
        title = data.get("title", chapter_id)
        illustration = data.get("illustration")
        blocks = data.get("blocks", [])
        silence_ms = int(data.get("silence_ms", 300))

        if not chapter_id or not blocks:
            self.send_json({"error": "エクスポート対象のデータが不足しています"}, status=400)
            return

        try:
            manifest = export_chapter(chapter_id, title, illustration, blocks, CACHE_DIR, silence_ms=silence_ms)
            self.send_json({"status": "success", "manifest": manifest})
        except Exception as e:
            self.send_json({"error": f"エクスポート失敗: {str(e)}"}, status=500)

    def _serve_file_with_range(self, filepath: str, default_mime: str, cache_control: str):
        if not os.path.isfile(filepath):
            self.send_error(HTTPStatus.NOT_FOUND, "File not found")
            return

        file_size = os.path.getsize(filepath)
        mime_type = default_mime
        with open(filepath, "rb") as f:
            magic = f.read(4)
        if magic == b"RIFF":
            mime_type = "audio/wav"

        range_header = self.headers.get("Range")
        if range_header and range_header.startswith("bytes=") and file_size > 0:
            range_spec = range_header[len("bytes="):].split(",")[0].strip()
            if "-" in range_spec:
                start_str, end_str = range_spec.split("-", 1)
                try:
                    if start_str == "":
                        suffix_len = int(end_str)
                        start = max(0, file_size - suffix_len)
                        end = file_size - 1
                    else:
                        start = int(start_str)
                        end = int(end_str) if end_str else file_size - 1
                    if 0 <= start <= end < file_size:
                        length = end - start + 1
                        with open(filepath, "rb") as f:
                            f.seek(start)
                            chunk = f.read(length)
                        self.send_response(HTTPStatus.PARTIAL_CONTENT)
                        self.send_header("Content-Type", mime_type)
                        self.send_header("Content-Length", str(len(chunk)))
                        self.send_header("Content-Range", f"bytes {start}-{end}/{file_size}")
                        self.send_header("Accept-Ranges", "bytes")
                        self.send_header("Cache-Control", cache_control)
                        self.end_headers()
                        self.wfile.write(chunk)
                        return
                    else:
                        self.send_response(HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE)
                        self.send_header("Content-Range", f"bytes */{file_size}")
                        self.end_headers()
                        return
                except ValueError:
                    pass

        with open(filepath, "rb") as f:
            data = f.read()

        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", mime_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Cache-Control", cache_control)
        self.end_headers()
        self.wfile.write(data)

    def handle_serve_audio(self, filename: str):
        filepath = os.path.abspath(os.path.join(CACHE_DIR, filename))
        cache_root = os.path.abspath(CACHE_DIR)
        if not os.path.isfile(filepath) or not filepath.startswith(cache_root + os.sep):
            self.send_error(HTTPStatus.NOT_FOUND, "Audio file not found")
            return

        mime_type, _ = mimetypes.guess_type(filepath)
        self._serve_file_with_range(
            filepath,
            default_mime=mime_type or "audio/mpeg",
            cache_control="public, max-age=3600",
        )

def run(host: str = "127.0.0.1", port: int = 8000):
    synced_reader = sync_reader_assets()
    if synced_reader > 0:
        print(f" [ASSETS] リーダーUIアセットを同期しました ({synced_reader} ファイル更新)")
    copied_images = sync_images()
    if copied_images > 0:
        print(f" [ASSETS] 画像アセットを同期しました ({copied_images} ファイル更新)")

    for p in range(port, port + 10):
        try:
            server = ThreadingHTTPServer((host, p), AudiobookStudioHandler)
            print(f"=====================================================")
            print(f" 観察者の記録 - Audiobook Studio が起動しました")
            print(f" ブラウザで以下のURLを開いてください:")
            print(f" http://{host}:{p}")
            if p != port:
                print(f" (※ポート {port} が使用中のため、ポート {p} で起動しました)")
            print(f"=====================================================")
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                print("\nサーバーを停止しました。")
                server.server_close()
            return
        except OSError as e:
            if getattr(e, "errno", None) == 48: # Address already in use
                continue
            raise e
    print(f"エラー: ポート {port}〜{port+9} がすべて使用中です。")

if __name__ == "__main__":
    port = 8000
    if len(sys.argv) > 1:
        port = int(sys.argv[1])
    run(port=port)
