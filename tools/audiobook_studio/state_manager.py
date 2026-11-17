import os
import json
from typing import Dict, Any, Optional

STATE_FILE = os.path.join(os.path.dirname(__file__), "data", "project_state.json")
CACHE_DIR = os.path.join(os.path.dirname(__file__), "data", "cache")

def load_project_state() -> Dict[str, Any]:
    if not os.path.exists(STATE_FILE):
        return {"blocks": {}}
    try:
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {"blocks": {}}

def save_project_state(state: Dict[str, Any]) -> None:
    os.makedirs(os.path.dirname(STATE_FILE), exist_ok=True)
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)

def get_block_state(episode_id: str, block_id: str) -> Dict[str, Any]:
    state = load_project_state()
    key = f"{episode_id}:{block_id}"
    return state.get("blocks", {}).get(key, {})

def update_block_state(episode_id: str, block_id: str, updates: Dict[str, Any]) -> Dict[str, Any]:
    state = load_project_state()
    if "blocks" not in state:
        state["blocks"] = {}
    key = f"{episode_id}:{block_id}"
    cur = state["blocks"].get(key, {})
    cur.update(updates)
    state["blocks"][key] = cur
    save_project_state(state)
    return cur

def clear_block_audio(episode_id: str, block_id: str) -> None:
    state = load_project_state()
    key = f"{episode_id}:{block_id}"
    if key in state.get("blocks", {}):
        audio_file = state["blocks"][key].get("audio_file")
        if audio_file:
            path = os.path.join(CACHE_DIR, audio_file)
            if os.path.exists(path):
                try:
                    os.remove(path)
                except Exception:
                    pass
        state["blocks"][key]["audio_file"] = None
        state["blocks"][key]["audio_text"] = None
        state["blocks"][key]["duration_ms"] = 0
        save_project_state(state)

def clear_episode_audio(episode_id: str) -> None:
    state = load_project_state()
    prefix = f"{episode_id}:"
    if "blocks" in state:
        for key in list(state["blocks"].keys()):
            if key.startswith(prefix):
                audio_file = state["blocks"][key].get("audio_file")
                if audio_file:
                    path = os.path.join(CACHE_DIR, audio_file)
                    if os.path.exists(path):
                        try:
                            os.remove(path)
                        except Exception:
                            pass
                state["blocks"][key]["audio_file"] = None
                state["blocks"][key]["audio_text"] = None
                state["blocks"][key]["duration_ms"] = 0
        save_project_state(state)

def reset_block_custom_text(episode_id: str, block_id: str) -> None:
    state = load_project_state()
    key = f"{episode_id}:{block_id}"
    if key in state.get("blocks", {}):
        state["blocks"][key]["custom_text"] = None
        save_project_state(state)

def migrate_existing_cache() -> None:
    """既存のキャッシュファイル（cache/）をスキャンして初期状態を作る"""
    state = load_project_state()
    if "blocks" not in state:
        state["blocks"] = {}

    if not os.path.exists(CACHE_DIR):
        return

    # 古い text_overrides.json があれば読み込み
    old_overrides_path = os.path.join(os.path.dirname(__file__), "data", "text_overrides.json")
    old_overrides = {}
    if os.path.exists(old_overrides_path):
        try:
            with open(old_overrides_path, "r", encoding="utf-8") as f:
                old_overrides = json.load(f)
        except Exception:
            pass

    from .audio_utils import get_audio_duration_ms

    for fname in os.listdir(CACHE_DIR):
        if not fname.endswith(".mp3"):
            continue
        # 例: 00_prologue_block_0003_f1986ab63e26046f.mp3
        parts = fname.rsplit("_", 1)[0].split("_")
        if len(parts) >= 3 and parts[-2] == "block":
            ep_id = "_".join(parts[:-2])
            b_id = f"block_{parts[-1]}"
            key = f"{ep_id}:{b_id}"
            if key not in state["blocks"] or not state["blocks"][key].get("audio_file"):
                fpath = os.path.join(CACHE_DIR, fname)
                dur = get_audio_duration_ms(fpath)
                state["blocks"][key] = {
                    "custom_text": old_overrides.get(key),
                    "audio_file": fname,
                    "audio_text": "", # 初期状態
                    "duration_ms": dur
                }

    save_project_state(state)
