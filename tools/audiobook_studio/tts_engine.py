import os
import sys
import json
import asyncio
import urllib.request
import urllib.parse
from typing import List, Dict, Any, Optional

class BaseTTSEngine:
    def get_speakers(self) -> List[Dict[str, Any]]:
        raise NotImplementedError

    def synthesize(self, text: str, voice: str, speed: float, output_path: str) -> None:
        raise NotImplementedError

class EdgeTTSEngine(BaseTTSEngine):
    VOICES = [
        {"id": "ja-JP-NanamiNeural", "name": "Nanami (日本語・女性・ナレーション推奨)", "gender": "Female"},
        {"id": "ja-JP-KeitaNeural", "name": "Keita (日本語・男性・落ち着いた語り)", "gender": "Male"},
        {"id": "en-US-AvaMultilingualNeural", "name": "Ava (英語/多言語・女性・クリアな発音)", "gender": "Female"},
        {"id": "en-US-AndrewMultilingualNeural", "name": "Andrew (英語/多言語・男性・落ち着いた声)", "gender": "Male"},
        {"id": "en-US-AriaNeural", "name": "Aria (米国英語・女性・システム/アナウンス調)", "gender": "Female"},
        {"id": "en-US-GuyNeural", "name": "Guy (米国英語・男性・ナレーション調)", "gender": "Male"},
        {"id": "en-GB-SoniaNeural", "name": "Sonia (英国英語・女性・知的なシステム調)", "gender": "Female"},
        {"id": "en-GB-RyanNeural", "name": "Ryan (英国英語・男性・重厚な語り)", "gender": "Male"},
    ]

    def get_speakers(self) -> List[Dict[str, Any]]:
        return self.VOICES

    def synthesize(self, text: str, voice: str, speed: float, output_path: str) -> None:
        try:
            import edge_tts
        except ImportError:
            raise RuntimeError("edge-tts がインストールされていません。pip install edge-tts を実行してください。")

        # 速度のフォーマット (+0%, +15%, -10% など)
        rate_percent = int(round((speed - 1.0) * 100))
        rate_str = f"{rate_percent:+d}%"

        async def _run():
            communicate = edge_tts.Communicate(text, voice, rate=rate_str)
            await communicate.save(output_path)

        asyncio.run(_run())

class VoicevoxEngine(BaseTTSEngine):
    def __init__(self, base_url: Optional[str] = None):
        self._custom_url = base_url
        self._active_url = base_url

    def _get_base_url(self) -> str:
        if self._active_url:
            return self._active_url
        candidate_ports = [50021, 50022]
        for port in candidate_ports:
            url = f"http://127.0.0.1:{port}"
            try:
                req = urllib.request.Request(f"{url}/speakers", headers={"User-Agent": "AudiobookStudio/1.0"})
                with urllib.request.urlopen(req, timeout=0.8) as resp:
                    if resp.status == 200:
                        self._active_url = url
                        return self._active_url
            except Exception:
                continue
        return "http://127.0.0.1:50021"

    def get_speakers(self) -> List[Dict[str, Any]]:
        base = self._get_base_url()
        url = f"{base}/speakers"
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "AudiobookStudio/1.0"})
            with urllib.request.urlopen(req, timeout=3.0) as resp:
                speakers_data = json.loads(resp.read().decode("utf-8"))
            
            result = []
            for s in speakers_data:
                name = s.get("name", "")
                for style in s.get("styles", []):
                    style_id = style.get("id")
                    style_name = style.get("name", "")
                    result.append({
                        "id": str(style_id),
                        "name": f"{name} ({style_name})",
                        "gender": "Unknown"
                    })
            return result
        except Exception as e:
            return [{"id": "3", "name": f"ずんだもん (ノーマル・未接続 {base})", "gender": "Unknown"}]

    def synthesize(self, text: str, voice: str, speed: float, output_path: str) -> None:
        base = self._get_base_url()
        speaker_id = int(voice)
        query_url = f"{base}/audio_query?text={urllib.parse.quote(text)}&speaker={speaker_id}"
        
        req = urllib.request.Request(query_url, data=b"", method="POST")
        with urllib.request.urlopen(req, timeout=10.0) as resp:
            query_json = json.loads(resp.read().decode("utf-8"))
        
        # 速度調整
        query_json["speedScale"] = speed

        synth_url = f"{base}/synthesis?speaker={speaker_id}"
        post_data = json.dumps(query_json).encode("utf-8")
        req_synth = urllib.request.Request(synth_url, data=post_data, headers={"Content-Type": "application/json"}, method="POST")
        
        with urllib.request.urlopen(req_synth, timeout=30.0) as resp:
            audio_data = resp.read()
        
        os.makedirs(os.path.dirname(output_path), exist_ok=True)
        with open(output_path, "wb") as f:
            f.write(audio_data)

class CoeiroinkEngine(BaseTTSEngine):
    def __init__(self, base_url: Optional[str] = None):
        self._custom_url = base_url
        self._active_url = base_url

    def _get_base_url(self) -> str:
        if self._active_url:
            return self._active_url

        # ポート候補を順次スキャン (COEIROINK v2 は 50032, v1 は 50031)
        candidate_ports = [50032, 50031, 50033]
        for port in candidate_ports:
            url = f"http://127.0.0.1:{port}"
            for endpoint in ["/v1/speakers", "/speakers"]:
                try:
                    req = urllib.request.Request(f"{url}{endpoint}", headers={"User-Agent": "AudiobookStudio/1.0"})
                    with urllib.request.urlopen(req, timeout=0.8) as resp:
                        if resp.status == 200:
                            self._active_url = url
                            print(f"[COEIROINK] ポート検出成功: {url}{endpoint}")
                            return self._active_url
                except Exception:
                    continue

        # デフォルトは 50032
        return "http://127.0.0.1:50032"

    def get_speakers(self) -> List[Dict[str, Any]]:
        base = self._get_base_url()
        # まず v1/speakers (COEIROINK v2 API) を試行
        try:
            url = f"{base}/v1/speakers"
            req = urllib.request.Request(url, headers={"User-Agent": "AudiobookStudio/1.0"})
            with urllib.request.urlopen(req, timeout=3.0) as resp:
                speakers_data = json.loads(resp.read().decode("utf-8"))
            
            result = []
            for s in speakers_data:
                name = s.get("speakerName", "")
                speaker_uuid = s.get("speakerUuid", "")
                for style in s.get("styles", []):
                    style_id = style.get("styleId")
                    style_name = style.get("styleName", "")
                    result.append({
                        "id": f"{speaker_uuid}:{style_id}",
                        "name": f"{name} ({style_name})",
                        "gender": "Unknown"
                    })
            if result:
                return result
        except Exception as e:
            print(f"[COEIROINK] /v1/speakers 取得失敗 ({base}): {e}")

        # 次に /speakers (VOICEVOX互換) を試行
        try:
            url_compat = f"{base}/speakers"
            req = urllib.request.Request(url_compat, headers={"User-Agent": "AudiobookStudio/1.0"})
            with urllib.request.urlopen(req, timeout=3.0) as resp:
                speakers_data = json.loads(resp.read().decode("utf-8"))
            result = []
            for s in speakers_data:
                name = s.get("name", "")
                for style in s.get("styles", []):
                    result.append({
                        "id": str(style.get("id")),
                        "name": f"{name} ({style.get('name')})",
                        "gender": "Unknown"
                    })
            if result:
                return result
        except Exception as e:
            print(f"[COEIROINK] /speakers 取得失敗 ({base}): {e}")

        return [{"id": "0", "name": f"COEIROINK話者 (未接続 - {base})", "gender": "Unknown"}]

    def synthesize(self, text: str, voice: str, speed: float, output_path: str) -> None:
        base = self._get_base_url()
        # COEIROINK v1 (VOICEVOX互換) または v2
        if ":" not in voice:
            speaker_id = int(voice)
            query_url = f"{base}/audio_query?text={urllib.parse.quote(text)}&speaker={speaker_id}"
            req = urllib.request.Request(query_url, data=b"", method="POST")
            with urllib.request.urlopen(req, timeout=10.0) as resp:
                query_json = json.loads(resp.read().decode("utf-8"))
            query_json["speedScale"] = speed

            synth_url = f"{base}/synthesis?speaker={speaker_id}"
            req_synth = urllib.request.Request(synth_url, data=json.dumps(query_json).encode("utf-8"), headers={"Content-Type": "application/json"}, method="POST")
            with urllib.request.urlopen(req_synth, timeout=30.0) as resp:
                audio_data = resp.read()
            with open(output_path, "wb") as f:
                f.write(audio_data)
        else:
            # v2 API
            speaker_uuid, style_id = voice.split(":", 1)
            synth_url = f"{base}/v1/predict"
            payload = {
                "speakerUuid": speaker_uuid,
                "styleId": int(style_id),
                "text": text,
                "speedScale": speed,
                "volumeScale": 1.0,
                "pitchScale": 0.0,
                "intonationScale": 1.0,
                "prePhonemeLength": 0.1,
                "postPhonemeLength": 0.1,
                "outputSamplingRate": 24000
            }
            req = urllib.request.Request(synth_url, data=json.dumps(payload).encode("utf-8"), headers={"Content-Type": "application/json"}, method="POST")
            with urllib.request.urlopen(req, timeout=30.0) as resp:
                audio_data = resp.read()
            with open(output_path, "wb") as f:
                f.write(audio_data)

class MockTTSEngine(BaseTTSEngine):
    """開発・オフライン用モック（空の音声ファイルまたはbeep）"""
    def get_speakers(self) -> List[Dict[str, Any]]:
        return [{"id": "mock_narrator", "name": "テスト話者 (モック)", "gender": "Neutral"}]

    def synthesize(self, text: str, voice: str, speed: float, output_path: str) -> None:
        # 1秒の無音MP3フレームを書き出す
        # MP3の無音フレームバイナリ (MPEG-1 Layer 3, 128kbps, 44.1kHz)
        silence_frame = b"\xff\xfb\x90d\x00\x00\x00\x00" + b"\x00" * 409
        os.makedirs(os.path.dirname(output_path), exist_ok=True)
        with open(output_path, "wb") as f:
            # 約1秒分 (約38フレーム)
            for _ in range(38):
                f.write(silence_frame)

def get_engine(engine_name: str) -> BaseTTSEngine:
    if engine_name == "edge-tts":
        return EdgeTTSEngine()
    elif engine_name == "voicevox":
        return VoicevoxEngine()
    elif engine_name == "coeiroink":
        return CoeiroinkEngine()
    else:
        return MockTTSEngine()
