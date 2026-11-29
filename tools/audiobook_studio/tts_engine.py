import os
import sys
import json
import time
import asyncio
import urllib.request
import urllib.parse
import urllib.error
from xml.sax.saxutils import escape as xml_escape
from typing import List, Dict, Any, Optional

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
DOTENV_PATH = os.path.join(PROJECT_ROOT, ".env")


def _load_dotenv(path: Optional[str] = None) -> Dict[str, str]:
    """プロジェクトルートの .env ファイルを簡易パースして辞書で返す"""
    target_path = path or DOTENV_PATH
    env: Dict[str, str] = {}
    if not os.path.exists(target_path):
        return env
    try:
        with open(target_path, "r", encoding="utf-8") as f:
            for line in f:
                s = line.strip()
                if not s or s.startswith("#") or "=" not in s:
                    continue
                k, v = s.split("=", 1)
                k = k.strip()
                v = v.strip().strip('"').strip("'")
                if k:
                    env[k] = v
    except Exception:
        pass
    return env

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

        voice = resolve_edge_fallback_voice(voice)

        # 速度のフォーマット (+0%, +15%, -10% など)
        rate_percent = int(round((speed - 1.0) * 100))
        rate_str = f"{rate_percent:+d}%"

        async def _run():
            os.makedirs(os.path.dirname(output_path), exist_ok=True)
            tmp_path = f"{output_path}.tmp"
            max_retries = 3
            last_err = None
            for attempt in range(max_retries):
                try:
                    communicate = edge_tts.Communicate(text, voice, rate=rate_str)
                    await communicate.save(tmp_path)
                    if not os.path.exists(tmp_path) or os.path.getsize(tmp_path) == 0:
                        raise RuntimeError("生成された音声データが空です。")
                    os.replace(tmp_path, output_path)
                    return
                except Exception as e:
                    last_err = e
                    if os.path.exists(tmp_path):
                        try:
                            os.remove(tmp_path)
                        except OSError:
                            pass
                    if attempt < max_retries - 1:
                        await asyncio.sleep(1.5 * (attempt + 1))
            if last_err:
                raise last_err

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


class AivisSpeechEngine(BaseTTSEngine):
    """AivisSpeech Engine (VOICEVOX互換API・デフォルトポート 10101) による音声合成エンジン"""

    DEFAULT_PORT = 10101

    def __init__(self, base_url: Optional[str] = None):
        dotenv = _load_dotenv()
        env_url = os.environ.get("AIVISSPEECH_URL") or dotenv.get("AIVISSPEECH_URL", "")
        custom = (base_url or env_url).strip().rstrip("/") or None
        self._custom_url = custom
        self._active_url = custom

    def _get_base_url(self) -> str:
        if self._active_url:
            return self._active_url

        candidate_ports = [self.DEFAULT_PORT, 10102]
        for port in candidate_ports:
            url = f"http://127.0.0.1:{port}"
            try:
                req = urllib.request.Request(f"{url}/speakers", headers={"User-Agent": "AudiobookStudio/1.0"})
                with urllib.request.urlopen(req, timeout=1.5) as resp:
                    if resp.status == 200:
                        self._active_url = url
                        print(f"[AivisSpeech] ポート検出成功: {url}/speakers")
                        return self._active_url
            except Exception:
                continue

        return f"http://127.0.0.1:{self.DEFAULT_PORT}"

    def _fetch_speakers_raw(self, base: str) -> List[Dict[str, Any]]:
        url = f"{base}/speakers"
        req = urllib.request.Request(url, headers={"User-Agent": "AudiobookStudio/1.0"})
        with urllib.request.urlopen(req, timeout=5.0) as resp:
            speakers_data = json.loads(resp.read().decode("utf-8"))

        result: List[Dict[str, Any]] = []
        for s in speakers_data:
            name = s.get("name", "")
            for style in s.get("styles", []):
                style_id = style.get("id")
                style_name = style.get("name", "")
                result.append({
                    "id": str(style_id),
                    "name": f"{name} ({style_name})",
                    "gender": "Unknown",
                })
        return result

    def get_speakers(self) -> List[Dict[str, Any]]:
        base = self._get_base_url()
        try:
            result = self._fetch_speakers_raw(base)
            if result:
                return result
        except Exception as e:
            print(f"[AivisSpeech] /speakers 取得失敗 ({base}): {e}")
        return [{"id": "888753760", "name": f"AivisSpeech話者 (未接続 - {base})", "gender": "Unknown"}]

    def _resolve_speaker_id(self, base: str, voice: str) -> int:
        v = (voice or "").strip()
        if v and v.lstrip("-").isdigit():
            return int(v)
        speakers = self._fetch_speakers_raw(base)
        if speakers and speakers[0]["id"].lstrip("-").isdigit():
            return int(speakers[0]["id"])
        raise RuntimeError(f"AivisSpeech の有効な話者IDを解決できませんでした (指定値: '{voice}')")

    def synthesize(self, text: str, voice: str, speed: float, output_path: str) -> None:
        base = self._get_base_url()
        try:
            speaker_id = self._resolve_speaker_id(base, voice)
            query_url = f"{base}/audio_query?text={urllib.parse.quote(text)}&speaker={speaker_id}"
            req = urllib.request.Request(
                query_url,
                data=b"",
                headers={"User-Agent": "AudiobookStudio/1.0"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=30.0) as resp:
                query_json = json.loads(resp.read().decode("utf-8"))

            query_json["speedScale"] = speed

            synth_url = f"{base}/synthesis?speaker={speaker_id}"
            post_data = json.dumps(query_json).encode("utf-8")
            req_synth = urllib.request.Request(
                synth_url,
                data=post_data,
                headers={
                    "Content-Type": "application/json",
                    "User-Agent": "AudiobookStudio/1.0",
                },
                method="POST",
            )
            with urllib.request.urlopen(req_synth, timeout=120.0) as resp:
                audio_data = resp.read()
        except urllib.error.URLError as e:
            raise RuntimeError(
                f"AivisSpeech Engine ({base}) に接続できません。AivisSpeech が起動しているか確認してください: {e}"
            ) from e

        if not audio_data:
            raise RuntimeError("AivisSpeech から空の音声データが返されました。")

        os.makedirs(os.path.dirname(output_path), exist_ok=True)
        tmp_path = f"{output_path}.tmp"
        try:
            with open(tmp_path, "wb") as f:
                f.write(audio_data)
            os.replace(tmp_path, output_path)
        except Exception:
            if os.path.exists(tmp_path):
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass
            raise

class AzureTTSEngine(BaseTTSEngine):
    """Azure AI Speech Service (REST API + SSML) による音声合成エンジン"""

    DEFAULT_OUTPUT_FORMAT = "audio-24khz-48kbitrate-mono-mp3"

    VOICES = [
        {"id": "ja-JP-NanamiNeural", "name": "Nanami (日本語・女性・ナレーション推奨)", "gender": "Female"},
        {"id": "ja-JP-AoiNeural", "name": "Aoi (日本語・女性・明るく親しみやすい)", "gender": "Female"},
        {"id": "ja-JP-MayuNeural", "name": "Mayu (日本語・女性・落ち着いた声)", "gender": "Female"},
        {"id": "ja-JP-ShioriNeural", "name": "Shiori (日本語・女性・クリアな声)", "gender": "Female"},
        {"id": "ja-JP-KeitaNeural", "name": "Keita (日本語・男性・落ち着いた語り)", "gender": "Male"},
        {"id": "ja-JP-DaichiNeural", "name": "Daichi (日本語・男性・自然で柔らかい)", "gender": "Male"},
        {"id": "ja-JP-NaokiNeural", "name": "Naoki (日本語・男性・低く重厚な声)", "gender": "Male"},
        {"id": "en-US-AvaMultilingualNeural", "name": "Ava (英語/多言語・女性・クリアな発音)", "gender": "Female"},
        {"id": "en-US-AndrewMultilingualNeural", "name": "Andrew (英語/多言語・男性・落ち着いた声)", "gender": "Male"},
        {"id": "en-US-AriaNeural", "name": "Aria (米国英語・女性・システム/アナウンス調)", "gender": "Female"},
        {"id": "en-US-GuyNeural", "name": "Guy (米国英語・男性・ナレーション調)", "gender": "Male"},
        {"id": "en-GB-SoniaNeural", "name": "Sonia (英国英語・女性・知的なシステム調)", "gender": "Female"},
        {"id": "en-GB-RyanNeural", "name": "Ryan (英国英語・男性・重厚な語り)", "gender": "Male"},
    ]

    @classmethod
    def _get_config(cls) -> Dict[str, str]:
        dotenv = _load_dotenv()
        key = os.environ.get("AZURE_SPEECH_KEY") or dotenv.get("AZURE_SPEECH_KEY", "")
        region = os.environ.get("AZURE_SPEECH_REGION") or dotenv.get("AZURE_SPEECH_REGION", "")
        output_format = (
            os.environ.get("AZURE_SPEECH_OUTPUT_FORMAT")
            or dotenv.get("AZURE_SPEECH_OUTPUT_FORMAT")
            or cls.DEFAULT_OUTPUT_FORMAT
        )
        return {
            "key": key.strip(),
            "region": region.strip(),
            "output_format": output_format.strip(),
        }

    @classmethod
    def is_available(cls) -> bool:
        """認証情報（環境変数または .env）が揃っており利用可能かを返す"""
        cfg = cls._get_config()
        return bool(cfg["key"] and cfg["region"])

    def get_speakers(self) -> List[Dict[str, Any]]:
        if not self.is_available():
            return []
        return self.VOICES

    @staticmethod
    def _extract_lang(voice: str) -> str:
        parts = voice.split("-")
        if len(parts) >= 2:
            return f"{parts[0]}-{parts[1]}"
        return "ja-JP"

    def synthesize(self, text: str, voice: str, speed: float, output_path: str) -> None:
        cfg = self._get_config()
        key = cfg["key"]
        region = cfg["region"]
        output_format = cfg["output_format"]

        if not key or not region:
            raise RuntimeError(
                "Azure TTS の認証情報が未設定です。プロジェクトルートの .env に "
                "AZURE_SPEECH_KEY と AZURE_SPEECH_REGION を設定してください。"
            )

        lang = self._extract_lang(voice)
        rate_percent = int(round((speed - 1.0) * 100))
        rate_str = f"{rate_percent:+d}%"
        escaped_text = xml_escape(text)

        ssml = (
            f'<speak version="1.0" xmlns="http://www.w3.org/2001/10/synthesis" xml:lang="{lang}">'
            f'<voice name="{xml_escape(voice)}">'
            f'<prosody rate="{rate_str}">{escaped_text}</prosody>'
            f'</voice>'
            f'</speak>'
        ).encode("utf-8")

        url = f"https://{region}.tts.speech.microsoft.com/cognitiveservices/v1"
        headers = {
            "Ocp-Apim-Subscription-Key": key,
            "Content-Type": "application/ssml+xml",
            "X-Microsoft-OutputFormat": output_format,
            "User-Agent": "AudiobookStudio/1.0",
        }

        os.makedirs(os.path.dirname(output_path), exist_ok=True)
        tmp_path = f"{output_path}.tmp"
        max_retries = 3
        last_err: Optional[Exception] = None

        for attempt in range(max_retries):
            try:
                req = urllib.request.Request(url, data=ssml, headers=headers, method="POST")
                with urllib.request.urlopen(req, timeout=30.0) as resp:
                    audio_data = resp.read()
                if not audio_data:
                    raise RuntimeError("Azure TTS から空の音声データが返されました。")
                with open(tmp_path, "wb") as f:
                    f.write(audio_data)
                os.replace(tmp_path, output_path)
                return
            except urllib.error.HTTPError as e:
                last_err = e
                if os.path.exists(tmp_path):
                    try:
                        os.remove(tmp_path)
                    except OSError:
                        pass
                if e.code in (401, 403):
                    raise RuntimeError(
                        f"Azure TTS 認証エラー (HTTP {e.code}): "
                        f".env の AZURE_SPEECH_KEY または AZURE_SPEECH_REGION ({region}) を確認してください。"
                    ) from e
                if e.code == 400:
                    raise RuntimeError(f"Azure TTS リクエストエラー (HTTP 400): 話者 ({voice}) またはテキストを確認してください。") from e
                if attempt < max_retries - 1:
                    retry_after = e.headers.get("Retry-After") if e.headers else None
                    wait_sec = float(retry_after) if (retry_after and retry_after.isdigit()) else 1.5 * (attempt + 1)
                    time.sleep(wait_sec)
            except Exception as e:
                last_err = e
                if os.path.exists(tmp_path):
                    try:
                        os.remove(tmp_path)
                    except OSError:
                        pass
                if attempt < max_retries - 1:
                    time.sleep(1.5 * (attempt + 1))

        if last_err:
            raise RuntimeError(f"Azure TTS 音声生成に失敗しました: {last_err}") from last_err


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

def resolve_edge_fallback_voice(voice: str) -> str:
    """Edge-TTS で非対応の Azure 専用ボイスを性別に応じて Nanami / Keita へフォールバックする"""
    edge_voice_ids = {v["id"] for v in EdgeTTSEngine.VOICES}
    if voice in edge_voice_ids:
        return voice

    azure_gender_map = {v["id"]: v.get("gender") for v in AzureTTSEngine.VOICES}
    gender = azure_gender_map.get(voice)
    if gender == "Male":
        return "ja-JP-KeitaNeural"
    if gender == "Female":
        return "ja-JP-NanamiNeural"
    return "ja-JP-NanamiNeural"


def get_available_engines() -> List[Dict[str, Any]]:
    """利用可能なTTSエンジンの一覧を返す"""
    engines: List[Dict[str, Any]] = [
        {"id": "edge-tts", "name": "Edge-TTS", "available": True},
    ]
    if AzureTTSEngine.is_available():
        engines.append({"id": "azure-tts", "name": "Azure TTS", "available": True})
    engines.extend([
        {"id": "aivisspeech", "name": "AivisSpeech", "available": True},
        {"id": "voicevox", "name": "VOICEVOX", "available": True},
        {"id": "coeiroink", "name": "COEIROINK", "available": True},
    ])
    return engines


def get_engine(engine_name: str) -> BaseTTSEngine:
    if engine_name == "edge-tts":
        return EdgeTTSEngine()
    elif engine_name == "azure-tts":
        return AzureTTSEngine()
    elif engine_name == "aivisspeech":
        return AivisSpeechEngine()
    elif engine_name == "voicevox":
        return VoicevoxEngine()
    elif engine_name == "coeiroink":
        return CoeiroinkEngine()
    else:
        return MockTTSEngine()
