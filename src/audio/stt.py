"""
Module Speech-to-Text (STT) nhận diện giọng nói tiếng Việt bằng Faster-Whisper (Sprint 2 - Đôi tai).
Chạy tăng tốc trên GPU NVIDIA (CUDA) với cơ chế tự động Fallback sang CPU nếu cần.
"""
import io
import sys
import time
from pathlib import Path
from typing import Union, Dict, Any, Optional

# Thêm thư mục prototype vào sys.path
PROTOTYPE_DIR = Path(__file__).resolve().parent.parent.parent
if str(PROTOTYPE_DIR) not in sys.path:
    sys.path.append(str(PROTOTYPE_DIR))

import os
import site
import threading
import wave
from math import gcd

# Tự động nạp các thư viện NVIDIA CUDA DLL trên Windows nếu có
for sp in site.getsitepackages():
    nvidia_dir = Path(sp) / "nvidia"
    if nvidia_dir.exists():
        for bin_dir in nvidia_dir.glob("*/bin"):
            if bin_dir.is_dir():
                try:
                    os.add_dll_directory(str(bin_dir))
                    os.environ["PATH"] = str(bin_dir) + os.pathsep + os.environ.get("PATH", "")
                except Exception:
                    pass

import numpy as np
from faster_whisper import WhisperModel

from src.config import (
    WHISPER_MODEL,
    WHISPER_DEVICE,
    WHISPER_COMPUTE_TYPE,
    WHISPER_BEAM_SIZE,
    WHISPER_VAD_FILTER,
    AUDIO_SAMPLE_RATE
)

# Đảm bảo UTF-8 console trên Windows (an toàn khi headless)
if getattr(sys.stdout, "encoding", None) != "utf-8":
    try:
        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8")
        if hasattr(sys.stderr, "reconfigure"):
            sys.stderr.reconfigure(encoding="utf-8")
    except (AttributeError, ValueError, io.UnsupportedOperation, OSError):
        pass


class SpeechToText:
    DEFAULT_ADMIN_HOTWORDS = (
        "căn cước, hộ chiếu, tạm trú, kết hôn, khai sinh, VNeID, BHYT, "
        "hộ kinh doanh, chứng thực, phòng một cửa, bàn hướng dẫn, phòng công chứng, "
        "trạm sạc pin, dừng lại"
    )
    DEFAULT_ADMIN_PROMPT = DEFAULT_ADMIN_HOTWORDS
    _MIN_AUDIO_SEC = 1.35
    _EDGE_CHECK_SEC = 2.0
    _EDGE_PAD_SEC = 0.30
    _EDGE_PROBE_SEC = 0.05
    _EDGE_ACTIVE_AMP = 0.015

    def __init__(
        self,
        model_name: str = WHISPER_MODEL,
        device: str = WHISPER_DEVICE,
        compute_type: str = WHISPER_COMPUTE_TYPE,
        beam_size: int = WHISPER_BEAM_SIZE,
        vad_filter: bool = WHISPER_VAD_FILTER,
    ):
        """Khởi tạo mô hình Faster-Whisper."""
        self.model_name = model_name
        self.device = device
        self.compute_type = compute_type
        self.beam_size = max(1, int(beam_size))
        self.vad_filter = bool(vad_filter)
        self._transcribe_lock = threading.Lock()
        self.model = self._load_model()

    def _use_without_timestamps(self) -> bool:
        """Tắt sinh token timestamp khi beam_size <= 3 (gồm cả medium) để tăng tốc và giảm lặp ở khoảng lặng."""
        name_low = str(self.model_name or "").lower()
        return self.beam_size <= 3 and "large" not in name_low

    def _resolve_model_source(self) -> str:
        """Ưu tiên đường dẫn snapshot cục bộ trong cache HF để tránh kiểm tra mạng khi khởi động."""
        if os.path.isdir(self.model_name):
            return self.model_name
        try:
            from faster_whisper.utils import download_model
            local_dir = download_model(self.model_name, local_files_only=True)
            if local_dir and os.path.isdir(local_dir):
                return local_dir
        except Exception:
            pass
        return self.model_name

    @staticmethod
    def _decode_audio_input(audio_input: Union[str, Path]) -> Union[str, Path, np.ndarray]:
        """Giải mã tệp âm thanh sang mảng float32 16kHz (ưu tiên đọc WAV PCM thuần để tiết kiệm ~15ms)."""
        audio_path = Path(audio_input)
        if not audio_path.is_file():
            return audio_input

        if audio_path.suffix.lower() == ".wav":
            try:
                with wave.open(str(audio_path), "rb") as wf:
                    channels = wf.getnchannels()
                    sampwidth = wf.getsampwidth()
                    framerate = wf.getframerate()
                    n_frames = wf.getnframes()
                    if sampwidth == 2 and n_frames > 0 and framerate > 0:
                        raw = wf.readframes(n_frames)
                        arr = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
                        if channels > 1:
                            arr = arr.reshape(-1, channels).mean(axis=1, dtype=np.float32)
                        if framerate != AUDIO_SAMPLE_RATE and len(arr) > 0:
                            try:
                                from scipy.signal import resample_poly
                                g = gcd(AUDIO_SAMPLE_RATE, framerate)
                                arr = resample_poly(
                                    arr, AUDIO_SAMPLE_RATE // g, framerate // g
                                ).astype(np.float32, copy=False)
                            except Exception:
                                n_out = max(1, int(round(len(arr) * AUDIO_SAMPLE_RATE / framerate)))
                                arr = np.interp(
                                    np.linspace(0.0, len(arr) - 1, n_out, dtype=np.float32),
                                    np.arange(len(arr), dtype=np.float32),
                                    arr,
                                ).astype(np.float32)
                        return np.ascontiguousarray(arr, dtype=np.float32)
            except Exception:
                pass

        from faster_whisper.audio import decode_audio
        decoded = decode_audio(str(audio_path), sampling_rate=AUDIO_SAMPLE_RATE)
        return np.ascontiguousarray(decoded, dtype=np.float32)

    @classmethod
    def _prepare_audio_array(cls, audio: np.ndarray) -> np.ndarray:
        """Chuẩn hóa mảng 16kHz float32 và tự động chèn đệm lặng nếu clip quá ngắn hoặc bị cắt sát mép."""
        arr = np.asarray(audio, dtype=np.float32)
        if arr.ndim > 1:
            arr = arr[:, 0] if arr.shape[1] == 1 else np.mean(arr, axis=1, dtype=np.float32)
        if not np.all(np.isfinite(arr)):
            arr = np.nan_to_num(arr, nan=0.0, posinf=0.0, neginf=0.0)

        n = len(arr)
        min_samples = int(AUDIO_SAMPLE_RATE * cls._MIN_AUDIO_SEC)
        edge_check_samples = int(AUDIO_SAMPLE_RATE * cls._EDGE_CHECK_SEC)
        if n < edge_check_samples:
            edge_n = min(n, max(1, int(AUDIO_SAMPLE_RATE * cls._EDGE_PROBE_SEC)))
            edge_pad = int(AUDIO_SAMPLE_RATE * cls._EDGE_PAD_SEC)
            lead_hot = float(np.max(np.abs(arr[:edge_n]))) > cls._EDGE_ACTIVE_AMP
            trail_hot = float(np.max(np.abs(arr[-edge_n:]))) > cls._EDGE_ACTIVE_AMP
            lead_pad = edge_pad if lead_hot else 0
            trail_pad = edge_pad if trail_hot else 0
            if n + lead_pad + trail_pad < min_samples:
                extra = min_samples - (n + lead_pad + trail_pad)
                half = extra // 2
                lead_pad += half
                trail_pad += extra - half
            if lead_pad > 0 or trail_pad > 0:
                return np.concatenate([
                    np.zeros(lead_pad, dtype=np.float32),
                    arr,
                    np.zeros(trail_pad, dtype=np.float32),
                ])

        return np.ascontiguousarray(arr, dtype=np.float32)

    def warm_up(self, async_load: bool = False) -> bool:
        """Làm nóng kernel CTranslate2/CUDA trước khi khách hỏi lượt đầu."""
        if self.model is None:
            return False

        def _run_warmup():
            lock = getattr(self, "_transcribe_lock", None) or threading.Lock()
            try:
                dummy = np.zeros(int(AUDIO_SAMPLE_RATE * 0.25), dtype=np.float32)
                with lock:
                    if self.model is None:
                        return
                    segs, _ = self.model.transcribe(
                        dummy,
                        language="vi",
                        task="transcribe",
                        hotwords=self.DEFAULT_ADMIN_HOTWORDS,
                        beam_size=self.beam_size,
                        best_of=1,
                        temperature=0.0,
                        without_timestamps=self._use_without_timestamps(),
                        vad_filter=False,
                        condition_on_previous_text=False,
                    )
                    for _ in segs:
                        break
            except Exception:
                pass

        if async_load:
            threading.Thread(target=_run_warmup, daemon=True, name="STTKernelWarmup").start()
            return True
        _run_warmup()
        return True

    def _load_model(self) -> Optional[WhisperModel]:
        """Tải mô hình Faster-Whisper với cơ chế Fallback an toàn."""
        print(f"[*] Đang nạp mô hình Whisper '{self.model_name}' trên thiết bị '{self.device}' ({self.compute_type})...")
        model_source = self._resolve_model_source()
        local_only_only = bool(os.getenv("HF_HUB_OFFLINE", "").lower() in ("1", "true", "yes"))
        load_kwargs = {"local_files_only": True} if (local_only_only or os.path.isdir(model_source)) else {}
        try:
            model = WhisperModel(
                model_source,
                device=self.device,
                compute_type=self.compute_type,
                **load_kwargs,
            )
            dev_label = f"GPU {self.device.upper()}" if self.device.lower() != "cpu" else "CPU"
            print(f"[SUCCESS] Đã nạp thành công mô hình Whisper trên {dev_label}.")
            return model
        except Exception as e:
            print(f"[!] Không thể khởi chạy trên {self.device}: {e}")
            print("[*] Đang tự động chuyển sang chế độ CPU (compute_type='int8')...")
            self.device = "cpu"
            self.compute_type = "int8"
            try:
                model = WhisperModel(
                    model_source,
                    device="cpu",
                    compute_type="int8",
                    local_files_only=bool(os.path.isdir(model_source) or local_only_only),
                )
                print("[SUCCESS] Đã nạp thành công mô hình Whisper trên CPU.")
                return model
            except Exception as cpu_err:
                print(f"[❌ STT ERROR] Không thể nạp mô hình Whisper kể cả trên CPU: {cpu_err}")
                print("[⚠️ STT] Hệ thống vẫn khởi động ở chế độ Văn bản / Điều khiển; vui lòng kiểm tra model Whisper nếu cần thu âm.")
                return None

    def transcribe(self, audio_input: Union[str, Path, np.ndarray]) -> Dict[str, Any]:
        """
        Nhận diện giọng nói từ file âm thanh hoặc mảng numpy (16kHz float32):
        - language='vi' (cố định tiếng Việt)
        - task='transcribe'
        - Giới hạn fallback nhiệt độ (0.0, 0.2) với log_prob_threshold=-0.8 và đệm an toàn clip ngắn
        """
        start_time = time.time()

        # Tính độ dài âm thanh gốc trước khi chèn đệm
        duration_sec = 0.0
        if isinstance(audio_input, np.ndarray):
            duration_sec = round(len(audio_input) / AUDIO_SAMPLE_RATE, 2)
            if len(audio_input) == 0:
                return {
                    "text": "",
                    "language": "vi",
                    "probability": 0.0,
                    "latency_sec": 0.0,
                    "duration_sec": 0.0
                }

        if self.model is None:
            print("[❌ STT ERROR] Mô hình Whisper chưa được nạp, không thể nhận diện giọng nói.")
            return {
                "text": "",
                "language": "vi",
                "probability": 0.0,
                "latency_sec": 0.0,
                "duration_sec": duration_sec
            }

        prepared_input: Union[str, Path, np.ndarray] = audio_input
        if isinstance(audio_input, (str, Path)):
            try:
                prepared_input = self._decode_audio_input(audio_input)
            except Exception:
                prepared_input = audio_input

        if isinstance(prepared_input, np.ndarray):
            if duration_sec == 0.0:
                duration_sec = round(len(prepared_input) / AUDIO_SAMPLE_RATE, 2)
            if len(prepared_input) == 0:
                return {
                    "text": "",
                    "language": "vi",
                    "probability": 0.0,
                    "latency_sec": 0.0,
                    "duration_sec": 0.0
                }
            prepared_input = self._prepare_audio_array(prepared_input)

        # Dùng hotwords thay cho initial_prompt liệt kê để tránh decoder lặp từ trong khoảng lặng
        admin_hotwords = self.DEFAULT_ADMIN_HOTWORDS
        without_timestamps = self._use_without_timestamps()

        transcribe_kwargs: Dict[str, Any] = {
            "language": "vi",
            "task": "transcribe",
            "hotwords": admin_hotwords,
            "beam_size": self.beam_size,
            "best_of": 1,
            "temperature": (0.0, 0.2),
            "without_timestamps": without_timestamps,
            "condition_on_previous_text": False,
            "repetition_penalty": 1.15,
            "no_repeat_ngram_size": 3,
            "compression_ratio_threshold": 2.0,
            "no_speech_threshold": 0.85,
            "log_prob_threshold": -0.8,
            "vad_filter": self.vad_filter,
        }
        if self.vad_filter:
            transcribe_kwargs["vad_parameters"] = dict(
                threshold=0.5,
                min_silence_duration_ms=300,
                speech_pad_ms=250,
            )
        lock = getattr(self, "_transcribe_lock", None) or threading.Lock()
        hallucination_markers = (
            "subscribe",
            "đăng ký kênh",
            "đăng kí kênh",
            "đăng kí cho kênh",
            "đăng ký cho kênh",
            "ủng hộ kênh",
            "cảm ơn các bạn đã theo dõi",
            "lalaschool",
            "ghiền mì gõ",
        )
        prompt_lower = admin_hotwords.lower().strip(" .,!?")
        is_short_clip = 0.0 < duration_sec <= 2.5
        max_no_speech = 0.82 if is_short_clip else 0.70
        min_avg_logprob = -1.35 if is_short_clip else -1.15
        text_segments = []
        with lock:
            segments, info = self.model.transcribe(prepared_input, **transcribe_kwargs)
            for seg in segments:
                seg_text = (getattr(seg, "text", "") or "").strip()
                if not seg_text:
                    continue
                raw_no_speech = getattr(seg, "no_speech_prob", None)
                raw_logprob = getattr(seg, "avg_logprob", None)
                no_speech_prob = float(raw_no_speech) if isinstance(raw_no_speech, (int, float)) else 0.0
                avg_logprob = float(raw_logprob) if isinstance(raw_logprob, (int, float)) else 0.0
                if no_speech_prob > max_no_speech or avg_logprob < min_avg_logprob:
                    continue
                lower_seg = seg_text.lower().strip(" .,!?")
                if lower_seg and (
                    lower_seg == prompt_lower
                    or (len(lower_seg.split()) >= 6 and lower_seg in prompt_lower)
                ):
                    continue
                if any(m in lower_seg for m in hallucination_markers):
                    continue
                text_segments.append(seg_text)
        full_text = " ".join(text_segments).strip()

        # Chuẩn hóa viết hoa chữ cái đầu và xóa dấu chấm thừa ở cuối
        if full_text:
            full_text = full_text[0].upper() + full_text[1:]
            # Xóa các ký tự lặp rác do khoảng lặng nếu có
            if full_text.endswith("..."):
                full_text = full_text[:-3].strip()

        latency_sec = round(time.time() - start_time, 2)
        if duration_sec == 0.0 and hasattr(info, "duration") and info.duration:
            duration_sec = round(info.duration, 2)

        return {
            "text": full_text,
            "language": info.language,
            "probability": round(info.language_probability, 2),
            "latency_sec": latency_sec,
            "duration_sec": duration_sec
        }


if __name__ == "__main__":
    stt = SpeechToText()
    print("[+] Khởi tạo STT thành công. Sẵn sàng nhận diện giọng nói.")
