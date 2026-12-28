import os
import struct
import subprocess
from typing import List, Tuple, Dict, Any

# MPEG ビットレートテーブル (kbps)
BITRATES = {
    # MPEG-1
    1: {
        1: [0, 32, 64, 96, 128, 160, 192, 224, 256, 288, 320, 352, 384, 416, 448],  # Layer I
        2: [0, 32, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320, 384],       # Layer II
        3: [0, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320],       # Layer III
    },
    # MPEG-2 & MPEG-2.5 (LSF)
    2: {
        1: [0, 32, 48, 56, 64, 80, 96, 112, 128, 144, 160, 176, 192, 224, 256],      # Layer I
        2: [0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160],           # Layer II
        3: [0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160],           # Layer III
    }
}
BITRATES[0] = BITRATES[2]  # MPEG-2.5 は MPEG-2 と同じテーブル

# サンプリングレートテーブル (Hz)
SAMPLERATES = {
    1: [44100, 48000, 32000],          # MPEG-1 (version bits = 3)
    2: [22050, 24000, 16000],          # MPEG-2 (version bits = 2)
    0: [11025, 12000, 8000],           # MPEG-2.5 (version bits = 0)
}

# 1フレームあたりのサンプル数
SAMPLES_PER_FRAME = {
    1: {1: 384, 2: 1152, 3: 1152},     # MPEG-1
    2: {1: 384, 2: 1152, 3: 576},      # MPEG-2
    0: {1: 384, 2: 1152, 3: 576},      # MPEG-2.5
}

def get_mp3_duration_ms(file_path: str) -> int:
    """
    MP3ファイルの正確な再生時間（ミリ秒）を取得する。
    MPEG-1, MPEG-2, MPEG-2.5 (Layer I, II, III) の全フレームを解析。
    """
    if not os.path.exists(file_path) or os.path.getsize(file_path) == 0:
        return 0

    try:
        with open(file_path, "rb") as f:
            data = f.read()

        total_samples = 0
        sampling_rate = 0
        idx = 0
        length = len(data)

        # ID3v2タグをスキップ
        if data.startswith(b"ID3"):
            tag_size = ((data[6] & 0x7f) << 21) | ((data[7] & 0x7f) << 14) | ((data[8] & 0x7f) << 7) | (data[9] & 0x7f)
            idx = 10 + tag_size

        while idx < length - 4:
            # Syncword: 1111 1111 111x (0xFFE0)
            if data[idx] == 0xFF and (data[idx+1] & 0xE0) == 0xE0:
                header = struct.unpack(">I", data[idx:idx+4])[0]
                version_bits = (header >> 19) & 3
                layer_bits = (header >> 17) & 3
                bitrate_idx = (header >> 12) & 0xF
                sr_idx = (header >> 10) & 3
                padding = (header >> 9) & 1

                # 無効なビット組み合わせの除外
                if version_bits == 1 or layer_bits == 0 or bitrate_idx == 0 or bitrate_idx == 15 or sr_idx == 3:
                    idx += 1
                    continue

                version = 1 if version_bits == 3 else (2 if version_bits == 2 else 0)
                layer = 4 - layer_bits  # 3=Layer I, 2=Layer II, 1=Layer III -> 1=Layer I, 2=Layer II, 3=Layer III

                sr_table = SAMPLERATES.get(version)
                if not sr_table or sr_idx >= len(sr_table):
                    idx += 1
                    continue
                sr = sr_table[sr_idx]
                sampling_rate = sr

                br_table = BITRATES.get(version, {}).get(layer)
                if not br_table or bitrate_idx >= len(br_table):
                    idx += 1
                    continue
                bitrate = br_table[bitrate_idx] * 1000

                samples = SAMPLES_PER_FRAME.get(version, {}).get(layer, 1152)

                # フレーム長計算
                if layer == 1:
                    frame_len = (12 * bitrate) // sr + padding * 4
                elif layer == 2 or (layer == 3 and version == 1):
                    frame_len = (144 * bitrate) // sr + padding
                else:  # layer == 3 and (version == 2 or version == 0)
                    frame_len = (72 * bitrate) // sr + padding

                if frame_len <= 0:
                    idx += 1
                    continue

                total_samples += samples
                idx += frame_len
                continue

            idx += 1

        if total_samples > 0 and sampling_rate > 0:
            return int(round((total_samples / float(sampling_rate)) * 1000))
    except Exception:
        pass

    # フォールバック: ファイルサイズと推定ビットレート (48kbps / 128kbps) から概算
    size_bytes = os.path.getsize(file_path)
    # Edge-TTSは48kbps
    return int(round((size_bytes * 8 / 48000) * 1000))

def get_wav_duration_ms(file_path: str) -> int:
    """WAVファイルの再生時間（ミリ秒）を取得する"""
    try:
        import wave
        with wave.open(file_path, "rb") as wf:
            frames = wf.getnframes()
            rate = wf.getframerate()
            if rate > 0:
                return int(round((frames / float(rate)) * 1000))
    except Exception:
        pass
    return 0

def get_audio_duration_ms(file_path: str) -> int:
    if not os.path.exists(file_path) or os.path.getsize(file_path) == 0:
        return 0
    try:
        with open(file_path, "rb") as f:
            magic = f.read(4)
        if magic == b"RIFF":
            return get_wav_duration_ms(file_path)
    except Exception:
        pass
    if file_path.lower().endswith(".wav"):
        return get_wav_duration_ms(file_path)
    return get_mp3_duration_ms(file_path)

def generate_silence_mp3_frames(duration_ms: int, version: int = 2, sampling_rate: int = 24000) -> bytes:
    """
    指定ミリ秒の無音MP3フレームバイナリを生成する。
    デフォルトは Edge-TTS 互換の MPEG-2 Layer III (24kHz, 48kbps, 1フレーム=144バイト, 24ms)。
    """
    if version == 2 and sampling_rate == 24000:
        # MPEG-2 Layer 3, 24kHz, 48kbps, mono: 144 bytes per frame, 24ms per frame
        # ヘッダ: 0xFFF364C4 -> FF F3 64 C4
        silence_frame = b"\xff\xf3\x64\xc4" + b"\x00" * 140
        num_frames = max(1, int(round(duration_ms / 24.0)))
        return silence_frame * num_frames
    else:
        # MPEG-1 Layer 3, 44.1kHz, 128kbps: 417 bytes, 26.12ms
        silence_frame = b"\xff\xfb\x90d\x00\x00\x00\x00" + b"\x00" * 409
        num_frames = max(1, int(round(duration_ms / 26.12)))
        return silence_frame * num_frames

def _is_wav_file(file_path: str) -> bool:
    if not file_path or not os.path.exists(file_path) or os.path.getsize(file_path) < 4:
        return False
    try:
        with open(file_path, "rb") as f:
            return f.read(4) == b"RIFF"
    except Exception:
        return False

def _resample_wav_16bit_fallback(file_path: str, target_rate: int = 24000) -> bytes:
    """afconvert が利用できない環境向けの 16bit PCM WAV 簡易リサンプラ（モノラル化＋線形補間）"""
    import wave
    import array

    with wave.open(file_path, "rb") as wf:
        nch = wf.getnchannels()
        sampwidth = wf.getsampwidth()
        src_rate = wf.getframerate()
        raw = wf.readframes(wf.getnframes())

    if sampwidth != 2 or src_rate <= 0 or not raw:
        return b""

    samples = array.array("h")
    samples.frombytes(raw)
    if sys_byteorder := (struct.pack("=h", 1) != struct.pack("<h", 1)):
        samples.byteswap()

    # ステレオ等の場合はチャンネル平均でモノラル化
    if nch > 1:
        mono = array.array("h", (
            int(sum(samples[i + c] for c in range(nch)) // nch)
            for i in range(0, len(samples) - nch + 1, nch)
        ))
    else:
        mono = samples

    if src_rate == target_rate:
        if sys_byteorder:
            mono.byteswap()
        return mono.tobytes()

    in_len = len(mono)
    out_len = int(round(in_len * (target_rate / float(src_rate))))
    if out_len <= 0:
        return b""

    ratio = src_rate / float(target_rate)
    out = array.array("h", [0] * out_len)
    last_idx = in_len - 1
    for i in range(out_len):
        pos = i * ratio
        idx = int(pos)
        if idx >= last_idx:
            out[i] = mono[last_idx]
        else:
            frac = pos - idx
            out[i] = int(mono[idx] * (1.0 - frac) + mono[idx + 1] * frac)

    if sys_byteorder:
        out.byteswap()
    return out.tobytes()


def _extract_pcm_mono(file_path: str, target_rate: int = 24000) -> bytes:
    """
    任意の音声ファイル（MP3 または WAV）から target_rate Hz / 16bit / Mono の PCM バイト列を取り出す。
    macOS 標準の /usr/bin/afconvert を優先利用する。
    """
    import wave
    import shutil
    import tempfile

    is_wav = _is_wav_file(file_path)

    # すでに target_rate / 16bit / Mono の WAV ならそのまま読み出す
    if is_wav:
        try:
            with wave.open(file_path, "rb") as wf:
                if wf.getnchannels() == 1 and wf.getsampwidth() == 2 and wf.getframerate() == target_rate:
                    return wf.readframes(wf.getnframes())
        except Exception:
            pass

    # macOS afconvert で target_rate 16bit Mono WAVE に変換
    # ※キャッシュ拡張子が .mp3 のまま中身が RIFF WAV (44.1kHz 等) の場合、
    #   afconvert が拡張子から MP3 と誤認して失敗するため一時 .wav 経由で渡す
    if os.path.exists("/usr/bin/afconvert"):
        fd, tmp_wav = tempfile.mkstemp(suffix=".wav")
        os.close(fd)
        tmp_in_wav = None
        try:
            src_for_afconvert = file_path
            if is_wav and not file_path.lower().endswith(".wav"):
                fd_in, tmp_in_wav = tempfile.mkstemp(suffix=".wav")
                os.close(fd_in)
                shutil.copyfile(file_path, tmp_in_wav)
                src_for_afconvert = tmp_in_wav

            subprocess.run(
                ["/usr/bin/afconvert", "-f", "WAVE", "-d", f"LEI16@{target_rate}", "-c", "1", src_for_afconvert, tmp_wav],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL
            )
            with wave.open(tmp_wav, "rb") as wf:
                return wf.readframes(wf.getnframes())
        except Exception:
            pass
        finally:
            for p in (tmp_wav, tmp_in_wav):
                if p and os.path.exists(p):
                    try:
                        os.remove(p)
                    except Exception:
                        pass

    if is_wav:
        try:
            return _resample_wav_16bit_fallback(file_path, target_rate=target_rate)
        except Exception:
            pass

    return b""


def _extract_pcm_24k_mono(file_path: str) -> bytes:
    """後方互換ラッパー: 24kHz / 16bit / Mono の PCM バイト列を取り出す。"""
    return _extract_pcm_mono(file_path, target_rate=24000)


def _find_lame_bin() -> str:
    """lame エンコーダのパスを返す（見つからない場合は空文字）。"""
    import shutil
    found = shutil.which("lame")
    if found:
        return found
    for candidate in ("/opt/homebrew/bin/lame", "/usr/local/bin/lame"):
        if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    return ""


def _concat_mp3_via_pcm_and_lame(
    input_files: List[str],
    output_path: str,
    silence_between_ms: int,
    lame_bin: str,
    target_rate: int = 44100,
    bitrate_kbps: int = 48,
) -> Tuple[bool, List[Tuple[int, int]]]:
    """
    全段落を 44.1kHz/16bit/Mono PCM にデコードし、正規の無音PCMを挟んでから
    LAME で単一の標準 CBR MP3 (MPEG-1 Layer III) としてエンコードする。
    """
    import wave
    import tempfile

    timestamps: List[Tuple[int, int]] = []
    current_ms = 0
    silence_samples = int(round((silence_between_ms / 1000.0) * target_rate))
    silence_pcm = b"\x00\x00" * silence_samples

    fd_wav, tmp_wav = tempfile.mkstemp(suffix=".wav")
    os.close(fd_wav)
    tmp_mp3 = f"{output_path}.tmp"

    try:
        with wave.open(tmp_wav, "wb") as out_wf:
            out_wf.setnchannels(1)
            out_wf.setsampwidth(2)
            out_wf.setframerate(target_rate)

            for i, in_file in enumerate(input_files):
                if not in_file or not os.path.exists(in_file) or os.path.getsize(in_file) == 0:
                    timestamps.append((current_ms, current_ms))
                    continue

                pcm = _extract_pcm_mono(in_file, target_rate=target_rate)
                if not pcm:
                    return False, []

                num_samples = len(pcm) // 2
                duration = int(round((num_samples / float(target_rate)) * 1000))
                start_ms = current_ms
                end_ms = current_ms + duration
                timestamps.append((start_ms, end_ms))

                out_wf.writeframes(pcm)
                current_ms = end_ms

                if i < len(input_files) - 1 and silence_between_ms > 0:
                    out_wf.writeframes(silence_pcm)
                    current_ms += silence_between_ms

        resample_khz = f"{target_rate / 1000.0:g}"
        subprocess.run(
            [
                lame_bin,
                "--cbr",
                "-b", str(bitrate_kbps),
                "--resample", resample_khz,
                "-m", "m",
                "--silent",
                tmp_wav,
                tmp_mp3,
            ],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        if not os.path.exists(tmp_mp3) or os.path.getsize(tmp_mp3) == 0:
            return False, []
        os.replace(tmp_mp3, output_path)
        return True, timestamps
    except Exception:
        if os.path.exists(tmp_mp3):
            try:
                os.remove(tmp_mp3)
            except OSError:
                pass
        return False, []
    finally:
        if os.path.exists(tmp_wav):
            try:
                os.remove(tmp_wav)
            except OSError:
                pass

def concatenate_mp3_files(input_files: List[str], output_path: str, silence_between_ms: int = 300) -> List[Tuple[int, int]]:
    """
    複数の音声ファイルを自然な無音間隔を挟んで結合し、
    各ファイルの (開始ミリ秒, 終了ミリ秒) のリストを返す。
    Edge-TTS (MP3) と VOICEVOX / COEIROINK (WAV) が同一章内に混在している場合は、
    自動的に 24kHz 16bit Mono स्ट्रीमに統一して結合する。
    """
    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    valid_files = [f for f in input_files if f and os.path.exists(f) and os.path.getsize(f) > 0]
    has_wav = any(_is_wav_file(f) for f in valid_files)

    if has_wav:
        import wave
        timestamps = []
        current_ms = 0
        sample_rate = 24000
        silence_samples = int(round((silence_between_ms / 1000.0) * sample_rate))
        silence_pcm = b"\x00\x00" * silence_samples

        with wave.open(output_path, "wb") as out_wf:
            out_wf.setnchannels(1)
            out_wf.setsampwidth(2)
            out_wf.setframerate(sample_rate)

            for i, in_file in enumerate(input_files):
                if not in_file or not os.path.exists(in_file) or os.path.getsize(in_file) == 0:
                    timestamps.append((current_ms, current_ms))
                    continue

                pcm = _extract_pcm_24k_mono(in_file)
                num_samples = len(pcm) // 2
                duration = int(round((num_samples / float(sample_rate)) * 1000)) if num_samples > 0 else get_audio_duration_ms(in_file)

                start_ms = current_ms
                end_ms = current_ms + duration
                timestamps.append((start_ms, end_ms))

                if pcm:
                    out_wf.writeframes(pcm)

                current_ms = end_ms

                if i < len(input_files) - 1 and silence_between_ms > 0:
                    out_wf.writeframes(silence_pcm)
                    current_ms += silence_between_ms

        return timestamps

    lame_bin = _find_lame_bin()
    if lame_bin and os.path.exists("/usr/bin/afconvert") and valid_files:
        ok, norm_timestamps = _concat_mp3_via_pcm_and_lame(
            input_files,
            output_path,
            silence_between_ms,
            lame_bin=lame_bin,
            target_rate=44100,
            bitrate_kbps=48,
        )
        if ok:
            return norm_timestamps

    timestamps = []
    current_ms = 0
    silence_bytes = generate_silence_mp3_frames(silence_between_ms) if silence_between_ms > 0 else b""

    with open(output_path, "wb") as out_f:
        for i, in_file in enumerate(input_files):
            if not in_file or not os.path.exists(in_file) or os.path.getsize(in_file) == 0:
                timestamps.append((current_ms, current_ms))
                continue

            duration = get_audio_duration_ms(in_file)
            start_ms = current_ms
            end_ms = current_ms + duration
            timestamps.append((start_ms, end_ms))

            with open(in_file, "rb") as in_f:
                audio_data = in_f.read()
                # ID3v2ヘッダが付いている場合はスキップしてオーディオフレームのみ抽出
                if audio_data.startswith(b"ID3"):
                    tag_size = ((audio_data[6] & 0x7f) << 21) | ((audio_data[7] & 0x7f) << 14) | ((audio_data[8] & 0x7f) << 7) | (audio_data[9] & 0x7f)
                    audio_data = audio_data[10 + tag_size:]
                out_f.write(audio_data)

            current_ms = end_ms

            # 最後のファイル以外には無音を挟む
            if i < len(input_files) - 1 and silence_between_ms > 0:
                out_f.write(silence_bytes)
                current_ms += silence_between_ms

    return timestamps
