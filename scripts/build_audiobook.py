#!/usr/bin/env python3
"""
src/ の原稿からオーディオブック音声を一括生成（差分更新）し、
dist/audiobook/ 配下の配布用アセット（MP3・同期JSON・book.json・book_bundle.js・画像）を更新するスクリプト。

使い方:
  ./.venv/bin/python scripts/build_audiobook.py
  ./.venv/bin/python scripts/build_audiobook.py --dry-run
  ./.venv/bin/python scripts/build_audiobook.py --chapter 01_episode_ch01
  ./.venv/bin/python scripts/build_audiobook.py --reset-voices
"""

import os
import sys
import argparse
from difflib import SequenceMatcher
from typing import Dict, Any, List

BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from tools.audiobook_studio.core import (
    load_dictionary,
    load_voice_presets,
    apply_dictionary,
    clean_text_for_tts,
    compute_hash,
    classify_block_category,
    is_speakable_text,
)
from tools.audiobook_studio.tts_engine import get_engine
from tools.audiobook_studio.audio_utils import get_audio_duration_ms
from tools.audiobook_studio.exporter import export_chapter, sync_images, sync_reader_assets
from tools.audiobook_studio.state_manager import (
    load_project_state,
    save_project_state,
    update_block_state,
    CACHE_DIR,
)
from tools.audiobook_studio.server import get_all_chapters


def realign_chapter_states(
    chapter_id: str,
    blocks: List[Dict[str, Any]],
    dictionary: Dict[str, str],
    presets: Dict[str, Dict[str, Any]],
    dry_run: bool = False,
) -> Dict[str, Dict[str, Any]]:
    """
    段落の結合・分割・追加・削除で sec_XXX ID がずれた場合でも、
    audio_text の内容照合によって既存の音声設定・カスタムテキストを正しいブロックへ再配置する。
    """
    full_state = load_project_state()
    all_blocks = full_state.get("blocks", {})
    prefix = f"{chapter_id}:"
    old_states: Dict[str, Dict[str, Any]] = {
        k[len(prefix):]: dict(v)
        for k, v in all_blocks.items()
        if k.startswith(prefix)
    }
    if not old_states:
        return {}

    prepared = []
    for b in blocks:
        cleaned = clean_text_for_tts(b["raw_text"], block_type=b["type"])
        dict_applied = apply_dictionary(cleaned, dictionary)
        cat = classify_block_category(b["type"], b["raw_text"])
        prepared.append((b, dict_applied, cat))

    matched_old_ids = set()
    new_states: Dict[str, Dict[str, Any]] = {}

    def _voice_compatible(old_st: Dict[str, Any], cat: str) -> bool:
        """区分が変わった場合（例: セリフ→地の文）に古い別区分の音声を引き継がないための判定"""
        old_voice = old_st.get("voice")
        if not old_voice:
            return True
        if cat == "narration":
            return old_voice == presets["narration"]["voice"]
        if cat == "dialogue":
            return old_voice in (presets["dialogue"]["voice"], presets["dialogue_sub"]["voice"])
        return old_voice == presets.get(cat, presets["narration"])["voice"]

    # Pass 1: 同一IDまたは別IDでの audio_text 完全一致
    for idx, (b, dict_applied, cat) in enumerate(prepared):
        bid = b["id"]
        # まず同一IDで完全一致するか確認（変更がないため既存の明示設定をそのまま維持）
        if bid in old_states and bid not in matched_old_ids:
            st = old_states[bid]
            if st.get("audio_text") == dict_applied or (st.get("custom_text") and st.get("audio_text") == st.get("custom_text")):
                new_states[bid] = st
                matched_old_ids.add(bid)
                continue

        # 別IDにシフトしている場合、audio_text が完全一致する最も近い旧ブロックを探す
        best_oid = None
        best_dist = 10**9
        for oid, st in old_states.items():
            if oid in matched_old_ids:
                continue
            if st.get("audio_text") == dict_applied and _voice_compatible(st, cat):
                try:
                    o_num = int(oid.split("_")[-1]) if oid.startswith("sec_") and oid != "sec_ep" else -1
                except ValueError:
                    o_num = -1
                dist = abs(o_num - idx)
                if dist < best_dist:
                    best_dist = dist
                    best_oid = oid
        if best_oid is not None:
            new_states[bid] = old_states[best_oid]
            matched_old_ids.add(best_oid)

    # Pass 2: 部分編集されたブロックの類似度照合（0.75以上かつ区分互換）
    for b, dict_applied, cat in prepared:
        bid = b["id"]
        if bid in new_states:
            continue
        best_oid = None
        best_ratio = 0.75
        # 同一IDが未割り当てなら優先チェック
        candidates = ([bid] if bid in old_states and bid not in matched_old_ids else []) + [
            oid for oid in old_states if oid not in matched_old_ids and oid != bid
        ]
        for oid in candidates:
            st = old_states[oid]
            old_txt = st.get("audio_text") or ""
            if not old_txt or not _voice_compatible(st, cat):
                continue
            ratio = SequenceMatcher(None, old_txt, dict_applied).ratio()
            if ratio >= best_ratio:
                best_ratio = ratio
                best_oid = oid
        if best_oid is not None:
            new_states[bid] = old_states[best_oid]
            matched_old_ids.add(best_oid)
        else:
            new_states[bid] = {}

    # ずれや余剰キー（結合で減った末尾の sec_XXX など）を project_state.json に反映
    changed = (len(old_states) != len(new_states)) or any(
        old_states.get(bid) != new_states.get(bid) for bid in new_states
    )
    if changed and not dry_run:
        for k in [k for k in list(all_blocks.keys()) if k.startswith(prefix)]:
            del all_blocks[k]
        for bid, st in new_states.items():
            if st:
                all_blocks[f"{chapter_id}:{bid}"] = st
        full_state["blocks"] = all_blocks
        save_project_state(full_state)

    return new_states


def process_chapter(
    chapter_id: str,
    ch: Dict[str, Any],
    dictionary: Dict[str, str],
    presets: Dict[str, Dict[str, Any]],
    args: argparse.Namespace,
) -> Dict[str, int]:
    """1チャプター分のブロック音声を差分生成し、dist/audiobook/ へエクスポートする"""
    stats = {"total": 0, "synthesized": 0, "skipped": 0, "unbuildable": 0, "errors": 0}
    export_blocks: List[Dict[str, Any]] = []
    engines_cache: Dict[str, Any] = {}

    chapter_states = realign_chapter_states(
        chapter_id, ch["blocks"], dictionary, presets, dry_run=args.dry_run
    )

    for b in ch["blocks"]:
        stats["total"] += 1
        raw_text = b["raw_text"]
        cleaned = clean_text_for_tts(raw_text, block_type=b["type"])
        dict_applied = apply_dictionary(cleaned, dictionary)
        category = classify_block_category(b["type"], raw_text)
        preset = presets.get(category, presets["narration"])

        state = chapter_states.get(b["id"], {})
        custom_text = state.get("custom_text")
        tts_text = custom_text if custom_text else dict_applied

        if args.reset_voices:
            engine_name = preset["engine"]
            voice = preset["voice"]
            speed = float(preset["speed"])
        else:
            engine_name = state.get("engine") or preset["engine"]
            voice = state.get("voice") or preset["voice"]
            speed = float(state.get("speed") if state.get("speed") is not None else preset["speed"])

        audio_file = state.get("audio_file")
        audio_text = state.get("audio_text", "")
        cached_path = os.path.join(CACHE_DIR, audio_file) if audio_file else ""
        has_valid_cache = bool(audio_file and os.path.exists(cached_path) and os.path.getsize(cached_path) > 0)

        if not is_speakable_text(tts_text):
            stats["unbuildable"] += 1
            export_blocks.append({
                "id": b["id"],
                "index": b["index"],
                "type": b["type"],
                "raw_text": raw_text,
                "audio_file": None,
            })
            continue

        h = compute_hash(tts_text, engine_name, voice, speed)
        expected_filename = f"{chapter_id}_{b['id']}_{h}.mp3"
        expected_path = os.path.join(CACHE_DIR, expected_filename)

        # 内容と設定（ハッシュ）が完全一致する既存の非空キャッシュファイル（旧ブロックID名を含む）があれば再利用
        if not args.force and has_valid_cache and audio_text == tts_text and audio_file.endswith(f"_{h}.mp3"):
            expected_filename = audio_file
            expected_path = cached_path

        needs_synth = (
            args.force
            or not has_valid_cache
            or audio_text != tts_text
            or audio_file != expected_filename
        )

        if args.export_only:
            needs_synth = False

        if needs_synth:
            if args.dry_run:
                stats["synthesized"] += 1
                print(f"  [DRY-RUN] {b['id']} ({category} -> {voice}): {tts_text[:30]}...")
            else:
                os.makedirs(CACHE_DIR, exist_ok=True)
                if args.force or not os.path.exists(expected_path) or os.path.getsize(expected_path) == 0:
                    try:
                        if engine_name not in engines_cache:
                            engines_cache[engine_name] = get_engine(engine_name)
                        engines_cache[engine_name].synthesize(tts_text, voice, speed, expected_path)
                    except Exception as e:
                        stats["errors"] += 1
                        print(f"  [ERROR] {b['id']} 合成失敗: {e}")
                        export_blocks.append({
                            "id": b["id"],
                            "index": b["index"],
                            "type": b["type"],
                            "raw_text": raw_text,
                            "audio_file": audio_file if has_valid_cache else None,
                        })
                        continue

                duration_ms = get_audio_duration_ms(expected_path)
                update_block_state(chapter_id, b["id"], {
                    "audio_file": expected_filename,
                    "audio_text": tts_text,
                    "duration_ms": duration_ms,
                    "engine": engine_name,
                    "voice": voice,
                    "speed": speed,
                })
                audio_file = expected_filename
                stats["synthesized"] += 1
                print(f"  [SYNTH] {b['id']} ({category} -> {voice})")
        else:
            stats["skipped"] += 1

        export_blocks.append({
            "id": b["id"],
            "index": b["index"],
            "type": b["type"],
            "raw_text": raw_text,
            "audio_file": audio_file if (audio_file and os.path.exists(os.path.join(CACHE_DIR, audio_file))) else None,
        })

    if not args.dry_run and export_blocks:
        manifest = export_chapter(
            chapter_id,
            ch["display_title"],
            ch["illustration"],
            export_blocks,
            CACHE_DIR,
            silence_ms=args.silence_ms,
        )
        print(f"  [EXPORT] {chapter_id} -> {manifest['audio_file']} ({manifest['duration_ms'] / 1000:.1f}s)")

    return stats


def main() -> int:
    parser = argparse.ArgumentParser(description="オーディオブック一括生成・配布データ更新スクリプト")
    parser.add_argument("--chapter", help="対象のチャプターID（例: 01_episode_ch01）。省略時は全チャプター。")
    parser.add_argument("--reset-voices", action="store_true", help="各ブロックの保存済みボイス設定を無視し、現在の区分プリセットで再生成する")
    parser.add_argument("--force", action="store_true", help="既存キャッシュを無視して強制的に再合成する")
    parser.add_argument("--export-only", action="store_true", help="音声合成を行わず、配布用アセットのエクスポートのみ実行する")
    parser.add_argument("--ui-only", action="store_true", help="音声・章データは再生成せず、リーダーUIテンプレートと画像アセットのみ dist/audiobook/ へ同期する")
    parser.add_argument("--dry-run", action="store_true", help="実際には合成・出力せず、更新対象のみ確認する")
    parser.add_argument("--silence-ms", type=int, default=300, help="段落間の無音時間(ms)（デフォルト: 300）")
    args = parser.parse_args()

    if args.ui_only:
        if args.dry_run:
            print("[DRY-RUN] リーダーUIテンプレートと画像アセットの同期を確認します。")
            return 0
        synced_reader = sync_reader_assets()
        copied = sync_images()
        print(f"=== アセット同期完了 (リーダーUI: {synced_reader} 件 / 画像: {copied} 件) ===")
        return 0

    chapters_map = get_all_chapters()
    if not chapters_map:
        print("[ERROR] src/ にチャプターが見つかりません。")
        return 1

    if args.chapter:
        if args.chapter not in chapters_map:
            print(f"[ERROR] チャプター '{args.chapter}' が見つかりません。")
            return 1
        target_ids = [args.chapter]
    else:
        target_ids = list(chapters_map.keys())

    dictionary = load_dictionary()
    presets = load_voice_presets()

    print(f"=== オーディオブック一括更新開始 (対象: {len(target_ids)} チャプター) ===")
    if not args.dry_run:
        synced_reader = sync_reader_assets()
        if synced_reader:
            print(f"[ASSETS] リーダーUIアセットを同期しました ({synced_reader} 件)")
        copied = sync_images()
        if copied:
            print(f"[ASSETS] 挿絵画像を同期しました ({copied} 件)")

    total_stats = {"total": 0, "synthesized": 0, "skipped": 0, "unbuildable": 0, "errors": 0}
    for cid in target_ids:
        ch = chapters_map[cid]
        print(f"\n[{cid}] {ch['display_title']}")
        st = process_chapter(cid, ch, dictionary, presets, args)
        for k in total_stats:
            total_stats[k] += st[k]

    print("\n=== 完了サマリ ===")
    print(
        f"総ブロック: {total_stats['total']} / "
        f"新規・再合成: {total_stats['synthesized']} / "
        f"キャッシュ流用: {total_stats['skipped']} / "
        f"記号等スキップ: {total_stats['unbuildable']} / "
        f"エラー: {total_stats['errors']}"
    )
    return 1 if total_stats["errors"] > 0 else 0


if __name__ == "__main__":
    raise SystemExit(main())
