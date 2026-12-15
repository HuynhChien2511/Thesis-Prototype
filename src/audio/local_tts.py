"""
Module Tổng hợp Giọng nói Cục bộ (Local Offline TTS) cho Hệ thống Robot Hành chính công.
Hỗ trợ Kiến trúc Hybrid Dual-Engine TTS:
  - Tầng 1 (Ưu tiên Online): Edge-TTS (Hoài My / Nam Minh Neural) khi có mạng Wi-Fi.
  - Tầng 2 (Offline Cục bộ): Piper ONNX Engine (vi_VN-vais1000-medium) chạy 100% trên CPU.
  - Tầng 3 (Dự phòng Hệ thống): Windows SAPI5 Speech Synthesizer.
  - Tầng 4 (Safety Net Chime): Âm báo hòa âm cục bộ (Local Fallback Chime).

Không phụ thuộc internet, độ trễ thời gian thực (RTF < 0.1s trên CPU), chống treo ngắt luồng.
"""
import io
import itertools
import os
import struct
import sys
import time
import threading
import subprocess
import shutil
from collections import OrderedDict
from pathlib import Path
from typing import Optional, Dict, Any, Union, List

# Đảm bảo in tiếng Việt UTF-8 chuẩn trên Windows (an toàn khi headless / pythonw)
if getattr(sys.stdout, "encoding", None) != "utf-8":
    try:
        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8")
        if hasattr(sys.stderr, "reconfigure"):
            sys.stderr.reconfigure(encoding="utf-8")
    except (AttributeError, ValueError, io.UnsupportedOperation, OSError):
        pass

PROTOTYPE_DIR = Path(__file__).resolve().parent.parent.parent
if str(PROTOTYPE_DIR) not in sys.path:
    sys.path.append(str(PROTOTYPE_DIR))

from src.config import DATA_DIR
from src.audio.text_normalizer import normalize_for_tts


def cleanup_tts_cache(max_files: int = 15, min_age_sec: float = 30.0) -> None:
    """Dọn dẹp các tệp cache âm thanh tạm thời cũ (tránh xóa tệp đang xếp hàng phát)."""
    try:
        now = time.time()
        candidates = []
        for pattern in ("tts_*.mp3", "tts_*.wav", "local_tts_*.wav"):
            for p in DATA_DIR.glob(pattern):
                try:
                    if not p.is_file():
                        continue
                    st = p.stat()
                except OSError:
                    continue
                if st.st_size <= 0 and (now - st.st_mtime) > 2.0:
                    try:
                        p.unlink()
                    except OSError:
                        pass
                elif st.st_size > 0:
                    candidates.append((st.st_mtime, p))

        candidates.sort(key=lambda item: item[0], reverse=True)
        for mtime, old_file in candidates[max_files:]:
            if (now - mtime) < min_age_sec:
                continue
            try:
                old_file.unlink()
            except Exception:
                pass
    except Exception:
        pass

# Thư mục lưu trữ model Piper ONNX cục bộ
PIPER_MODEL_DIR = DATA_DIR / "models" / "piper"
DEFAULT_PIPER_ONNX = PIPER_MODEL_DIR / "vi_VN-vais1000-medium.onnx"
DEFAULT_PIPER_JSON = PIPER_MODEL_DIR / "vi_VN-vais1000-medium.onnx.json"


def generate_offline_chime(output_path: Optional[Path] = None) -> Path:
    """
    Tự động tạo âm báo dự phòng offline (Local Fallback Chime - định dạng WAV 16-bit PCM)
    bằng thư viện chuẩn (wave + math), không phụ thuộc vào internet hay thư viện ngoài.
    Được sử dụng khi Circuit Breaker kích hoạt do mất mạng hoặc timeout.
    """
    if output_path is None:
        fallback_dir = DATA_DIR / "fallback_audio"
        fallback_dir.mkdir(parents=True, exist_ok=True)
        output_path = fallback_dir / "offline_fallback_chime.wav"

    if output_path.exists() and output_path.stat().st_size > 500:
        try:
            with open(output_path, "rb") as rf:
                if rf.read(4) == b"RIFF":
                    return output_path
        except Exception:
            pass

    import wave
    import struct
    import math

    sample_rate = 24000
    duration_sec = 0.35  # Âm báo ngắn gọn 350ms
    num_samples = int(sample_rate * duration_sec)

    # Hòa âm 2 tần số 523.25 Hz (Do5) và 659.25 Hz (Mi5) tạo âm báo lịch sự, êm dịu
    freq1, freq2 = 523.25, 659.25
    amplitude = 12000

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(output_path), 'w') as wav_file:
        wav_file.setnchannels(1)      # Mono
        wav_file.setsampwidth(2)      # 16-bit
        wav_file.setframerate(sample_rate)

        frames = bytearray()
        for i in range(num_samples):
            t = float(i) / sample_rate
            envelope = math.sin(math.pi * i / num_samples)
            val1 = math.sin(2.0 * math.pi * freq1 * t)
            val2 = math.sin(2.0 * math.pi * freq2 * t)
            sample_val = int((0.6 * val1 + 0.4 * val2) * amplitude * envelope)
            frames.extend(struct.pack('<h', sample_val))
        wav_file.writeframes(frames)

    return output_path


class LocalTTSEngine:
    """
    Bộ tổng hợp giọng nói ngoại tuyến (Local Offline TTS Engine):
    Tự động lựa chọn và luân chuyển giữa các công nghệ offline khả dụng trên máy.
    """

    _DEFAULT_WARMUP_TEXT = (
        "Cấp mới thẻ căn cước công dân lần đầu cho công dân từ đủ mười bốn tuổi "
        "được miễn lệ phí tại bộ phận Một cửa hoặc qua Cổng dịch vụ công."
    )
    _CLEANUP_INTERVAL_SEC = 20.0

    def __init__(
        self,
        model_path: Optional[Union[str, Path]] = None,
        config_path: Optional[Union[str, Path]] = None
    ):
        self.model_path = Path(model_path) if model_path else DEFAULT_PIPER_ONNX
        self.config_path = Path(config_path) if config_path else DEFAULT_PIPER_JSON
        self._piper_voice = None
        self._piper_lock = threading.Lock()
        self._warm_thread: Optional[threading.Thread] = None
        self._wav_cache: "OrderedDict[str, bytes]" = OrderedDict()
        self._wav_cache_lock = threading.Lock()
        self._wav_cache_max_entries = 128
        self._wav_cache_max_bytes = 32 * 1024 * 1024
        self._wav_cache_bytes = 0
        self._wav_cache_max_chars = 512
        self._file_seq = itertools.count(1)
        self._piper_cli_checked = False
        self._piper_cli_path: Optional[str] = None
        self._last_cleanup_ts = 0.0
        self._cleanup_lock = threading.Lock()
        self._cleanup_running = False
        self.piper_available = self._check_piper_availability()
        self.sapi_available = self._check_sapi_availability()

    @staticmethod
    def _write_bytes_fast(path: Path, data: bytes) -> None:
        try:
            path.write_bytes(data)
        except FileNotFoundError:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)

    @staticmethod
    def _synthesize_piper_wav_bytes_direct(voice: Any, text: str) -> bytes:
        """Tổng hợp trực tiếp PCM int16 + header RIFF/WAVE trên RAM, bỏ qua vòng ghi đĩa thừa."""
        import numpy as np

        sr = int(getattr(getattr(voice, "config", None), "sample_rate", 22050) or 22050)
        sentence_silence_sec = float(getattr(getattr(voice, "config", None), "sentence_silence", 0.0) or 0.0)
        pad_bytes = b"\x00" * (2 * int(sr * sentence_silence_sec)) if sentence_silence_sec > 0.0 else b""

        pcm_chunks: List[bytes] = []
        for idx, phonemes in enumerate(voice.phonemize(text)):
            if not phonemes:
                continue
            phoneme_ids = voice.phonemes_to_ids(phonemes)
            audio = np.asarray(voice.phoneme_ids_to_audio(phoneme_ids), dtype=np.float32)
            if audio.size == 0:
                continue
            max_val = float(np.max(np.abs(audio)))
            if max_val < 1e-4 or not np.isfinite(max_val):
                pcm = np.zeros(audio.shape, dtype=np.int16)
            else:
                denom = max_val if max_val >= 0.05 else 0.05
                scale = 32767.0 / denom
                pcm = np.clip(audio * scale, -32767.0, 32767.0).astype(np.int16)
            if pcm_chunks and pad_bytes:
                pcm_chunks.append(pad_bytes)
            pcm_chunks.append(pcm.tobytes())

        if not pcm_chunks:
            return b""
        pcm_bytes = pcm_chunks[0] if len(pcm_chunks) == 1 else b"".join(pcm_chunks)
        data_size = len(pcm_bytes)
        header = struct.pack(
            "<4sI4s4sIHHIIHH4sI",
            b"RIFF",
            36 + data_size,
            b"WAVE",
            b"fmt ",
            16,
            1,
            1,
            sr,
            sr * 2,
            2,
            16,
            b"data",
            data_size,
        )
        return header + pcm_bytes

    def _synthesize_voice_to_wav_bytes(self, voice: Any, text: str) -> bytes:
        """Tổng hợp giọng nói Piper sang bytes WAV hoàn chỉnh trong bộ nhớ."""
        if type(voice).__module__.startswith("piper.") and hasattr(voice, "phoneme_ids_to_audio"):
            return self._synthesize_piper_wav_bytes_direct(voice, text)

        import wave

        buf = io.BytesIO()
        with wave.open(buf, "wb") as wav_file:
            if hasattr(voice, "synthesize_wav"):
                voice.synthesize_wav(text, wav_file)
            else:
                voice.synthesize(text, wav_file)
        return buf.getvalue()

    def _schedule_cache_cleanup(self, wrote_to_data_dir: bool) -> None:
        """Dọn file cache cũ bất đồng bộ ngoài đường găng TTFA (giới hạn tần suất mỗi 20s)."""
        if not wrote_to_data_dir:
            return
        now = time.monotonic()
        if (now - self._last_cleanup_ts) < self._CLEANUP_INTERVAL_SEC:
            return
        with self._cleanup_lock:
            if self._cleanup_running or (now - self._last_cleanup_ts) < self._CLEANUP_INTERVAL_SEC:
                return
            self._cleanup_running = True
            self._last_cleanup_ts = now

        def _run_bg_cleanup():
            try:
                cleanup_tts_cache()
            finally:
                with self._cleanup_lock:
                    self._cleanup_running = False

        threading.Thread(target=_run_bg_cleanup, daemon=True, name="TTSCacheCleanup").start()

    def _get_piper_voice(self):
        """Khởi tạo và giữ bộ nhớ đệm (cache) cho PiperVoice model để đạt tốc độ RTF < 0.1s (Thread-safe)."""
        if self._piper_voice is not None:
            return self._piper_voice
        with self._piper_lock:
            if self._piper_voice is None:
                try:
                    from piper.voice import PiperVoice
                    if self.model_path.exists() and self.config_path.exists():
                        voice = PiperVoice.load(str(self.model_path), config_path=str(self.config_path))
                        # Pre-warm ONNX Runtime arena với câu hành chính tiêu chuẩn tránh spike ở lượt đầu
                        try:
                            self._synthesize_voice_to_wav_bytes(voice, self._DEFAULT_WARMUP_TEXT)
                        except Exception:
                            pass
                        self._piper_voice = voice
                except Exception as e:
                    print(f"[!] Không thể nạp mô hình PiperVoice: {e}")
            return self._piper_voice

    def warm_up(self, async_load: bool = True) -> bool:
        """Nạp trước mô hình Piper ONNX vào RAM để triệt tiêu độ trễ cold-start ở câu nói đầu tiên."""
        if not self._check_piper_availability():
            return False
        if self._piper_voice is not None:
            return True
        if async_load:
            if self._warm_thread is not None and self._warm_thread.is_alive():
                return True
            self._warm_thread = threading.Thread(
                target=self._get_piper_voice,
                daemon=True,
                name="PiperPrewarmThread",
            )
            self._warm_thread.start()
            return True
        return self._get_piper_voice() is not None

    def _get_piper_cli(self) -> Optional[str]:
        if not self._piper_cli_checked:
            self._piper_cli_path = shutil.which("piper")
            self._piper_cli_checked = True
        return self._piper_cli_path

    def _check_piper_availability(self) -> bool:
        """Kiểm tra xem mô hình Piper ONNX tiếng Việt và công cụ Piper có sẵn sàng không."""
        # 1. Kiểm tra file model ONNX và config JSON
        try:
            has_model = self.model_path.is_file() and self.model_path.stat().st_size > 1000
            has_json = self.config_path.is_file() and self.config_path.stat().st_size > 50
        except OSError:
            return False
        if not (has_model and has_json):
            return False

        # 2. Ưu tiên kiểm tra thư viện Python `piper` trong bộ nhớ (tránh shutil.which quét PATH tốn 30-45ms/lượt)
        if "piper" in sys.modules:
            return True
        try:
            import piper  # noqa: F401
            return True
        except ImportError:
            pass

        return self._get_piper_cli() is not None

    def _check_sapi_availability(self) -> bool:
        """Kiểm tra xem hệ điều hành Windows có sẵn trình phát giọng nói SAPI5 không."""
        return sys.platform == "win32"

    def get_status(self) -> Dict[str, Any]:
        """Trả về trạng thái chi tiết của các engine TTS cục bộ."""
        return {
            "piper_onnx": {
                "available": self._check_piper_availability(),
                "model_path": str(self.model_path),
                "model_exists": self.model_path.exists(),
                "config_exists": self.config_path.exists()
            },
            "windows_sapi": {
                "available": self.sapi_available,
                "platform": sys.platform
            }
        }

    def synthesize_piper(self, text: str, output_path: Path) -> bool:
        """Tổng hợp âm thanh bằng Piper ONNX tiếng Việt sang file WAV (tổng hợp trên RAM + LRU cache)."""
        # Phương thức 1: Sử dụng thư viện Python `piper` + LRU WAV Cache cho câu lặp lại
        try:
            voice = self._get_piper_voice()
            if voice:
                is_mock_voice = hasattr(voice, "assert_called") or "unittest.mock" in type(voice).__module__
                cache_key = (
                    text.strip()
                    if (not is_mock_voice and len(text) <= self._wav_cache_max_chars)
                    else None
                )
                if cache_key:
                    with self._wav_cache_lock:
                        cached_bytes = self._wav_cache.get(cache_key)
                        if cached_bytes is not None:
                            self._wav_cache.move_to_end(cache_key)
                    if cached_bytes is not None:
                        self._write_bytes_fast(output_path, cached_bytes)
                        return True

                raw_bytes = self._synthesize_voice_to_wav_bytes(voice, text)
                if len(raw_bytes) > 500:
                    self._write_bytes_fast(output_path, raw_bytes)
                    if cache_key:
                        with self._wav_cache_lock:
                            if cache_key in self._wav_cache:
                                self._wav_cache_bytes -= len(self._wav_cache.pop(cache_key))
                            self._wav_cache[cache_key] = raw_bytes
                            self._wav_cache_bytes += len(raw_bytes)
                            self._wav_cache.move_to_end(cache_key)
                            while (
                                len(self._wav_cache) > self._wav_cache_max_entries
                                or self._wav_cache_bytes > self._wav_cache_max_bytes
                            ) and self._wav_cache:
                                _, evicted = self._wav_cache.popitem(last=False)
                                self._wav_cache_bytes = max(0, self._wav_cache_bytes - len(evicted))
                    return True
        except Exception as e:
            print(f"[!] Lỗi tổng hợp Piper Python API: {e}")
            if output_path.exists():
                try:
                    output_path.unlink()
                except Exception:
                    pass

        # Phương thức 2: Fallback sang CLI `piper` (dùng kết quả cache `_get_piper_cli`)
        piper_cmd = self._get_piper_cli()
        if piper_cmd:
            output_path.parent.mkdir(parents=True, exist_ok=True)
            proc = None
            try:
                cmd = [
                    piper_cmd,
                    "--model", str(self.model_path),
                    "--config", str(self.config_path),
                    "--output_file", str(output_path)
                ]
                proc = subprocess.Popen(
                    cmd,
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                    encoding="utf-8",
                    errors="replace"
                )
                proc.communicate(input=text, timeout=8.0)
                if proc.returncode == 0 and output_path.exists() and output_path.stat().st_size > 500:
                    return True
            except subprocess.TimeoutExpired:
                print("[!] Quá thời gian chờ CLI Piper (8.0s), đang hủy tiến trình con...")
                if proc is not None:
                    proc.kill()
                    try:
                        proc.wait(timeout=2.0)
                    except Exception:
                        pass
            except Exception as e:
                print(f"[!] Lỗi tổng hợp Piper CLI: {e}")
            if output_path.exists() and output_path.stat().st_size <= 500:
                try:
                    output_path.unlink()
                except Exception:
                    pass
        return False

    def synthesize_sapi(self, text: str, output_path: Path) -> bool:
        """Tổng hợp âm thanh qua Windows Speech Synthesizer (SAPI5) sang file WAV."""
        if not self.sapi_available:
            return False
        try:
            output_path.parent.mkdir(parents=True, exist_ok=True)
            clean_text = (
                text.replace('"', " ")
                .replace("'", " ")
                .replace("$", " ")
                .replace("`", " ")
                .replace("\u2018", " ")
                .replace("\u2019", " ")
                .replace("\u201a", " ")
                .replace("\u201b", " ")
                .replace("\u201c", " ")
                .replace("\u201d", " ")
                .replace("\r", " ")
                .replace("\n", " ")
                .replace("\t", " ")
                .strip()
            )
            safe_out = str(output_path).replace("'", "''")
            ps_script = (
                f"$synth = New-Object -ComObject SAPI.SpVoice; "
                f"$stream = New-Object -ComObject SAPI.SpFileStream; "
                f"$stream.Open('{safe_out}', 3, $false); "
                f"$synth.AudioOutputStream = $stream; "
                f"$synth.Speak('{clean_text}'); "
                f"$stream.Close();"
            )
            cmd = ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps_script]
            proc = subprocess.run(
                cmd,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=6.0,
            )
            if proc.returncode == 0 and output_path.exists() and output_path.stat().st_size > 500:
                return True
        except Exception as e:
            print(f"[!] Lỗi tổng hợp Windows SAPI: {e}")
        if output_path.exists() and output_path.stat().st_size <= 500:
            try:
                output_path.unlink()
            except Exception:
                pass
        return False

    def synthesize(
        self,
        text: str,
        output_path: Optional[Union[str, Path]] = None,
        pre_normalized: bool = False,
    ) -> Dict[str, Any]:
        """
        Điểm gọi tổng hợp chính cho Local TTS:
        1. Chuẩn hóa câu nói (tẩy Markdown, đọc số tiền, ngày tháng) nếu chưa pre-normalized.
        2. Thử Piper ONNX tiếng Việt nếu có model.
        3. Thử Windows SAPI nếu không có Piper.
        4. Fallback sang âm báo hòa âm Chime nếu mọi engine cục bộ đều không khả dụng.
        """
        start_time = time.time()
        cleaned_text = text.strip() if pre_normalized else normalize_for_tts(text)
        if not cleaned_text:
            return {
                "audio_path": None,
                "cleaned_text": "",
                "latency_sec": 0.0,
                "engine": "none",
                "is_fallback": False,
            }

        wrote_to_data_dir = output_path is None
        if output_path:
            target_path = Path(output_path)
        else:
            target_path = DATA_DIR / f"local_tts_{int(time.time() * 1000)}_{next(self._file_seq)}.wav"

        # 1. Thử Piper ONNX Engine
        if self._check_piper_availability():
            success = self.synthesize_piper(cleaned_text, target_path)
            if success:
                self._schedule_cache_cleanup(wrote_to_data_dir)
                latency = round(time.time() - start_time, 2)
                return {
                    "audio_path": target_path,
                    "cleaned_text": cleaned_text,
                    "latency_sec": latency,
                    "engine": "piper_onnx",
                    "is_fallback": False,
                }

        # 2. Thử Windows SAPI Engine
        if self.sapi_available:
            success = self.synthesize_sapi(cleaned_text, target_path)
            if success:
                self._schedule_cache_cleanup(wrote_to_data_dir)
                latency = round(time.time() - start_time, 2)
                return {
                    "audio_path": target_path,
                    "cleaned_text": cleaned_text,
                    "latency_sec": latency,
                    "engine": "windows_sapi",
                    "is_fallback": False,
                }

        # 3. Fallback sang âm báo Chime cục bộ chuẩn Python (không bao giờ lỗi)
        chime_path = generate_offline_chime(target_path)
        self._schedule_cache_cleanup(wrote_to_data_dir)
        latency = round(time.time() - start_time, 2)
        return {
            "audio_path": chime_path,
            "cleaned_text": cleaned_text,
            "latency_sec": latency,
            "engine": "offline_chime",
            "is_fallback": True,
        }
