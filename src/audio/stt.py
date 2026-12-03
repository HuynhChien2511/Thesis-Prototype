"""
Module Speech-to-Text (STT) nhận diện giọng nói tiếng Việt bằng Faster-Whisper (Sprint 2 - Đôi tai).
Chạy tăng tốc trên GPU NVIDIA (CUDA) với cơ chế tự động Fallback sang CPU nếu cần.
"""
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

# Đảm bảo UTF-8 console trên Windows
if sys.stdout.encoding != 'utf-8':
    try:
        sys.stdout.reconfigure(encoding='utf-8')
        sys.stderr.reconfigure(encoding='utf-8')
    except AttributeError:
        pass


class SpeechToText:
    DEFAULT_ADMIN_PROMPT = "Thủ tục hành chính tại UBND về căn cước, hộ chiếu, tạm trú, kết hôn, VNeID."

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
                        beam_size=1,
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
        try:
            model = WhisperModel(
                self.model_name,
                device=self.device,
                compute_type=self.compute_type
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
                    self.model_name,
                    device="cpu",
                    compute_type="int8"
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
        - beam_size=5
        """
        start_time = time.time()
        
        # Tính độ dài âm thanh nếu đầu vào là numpy array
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

        # Prompt từ khóa hành chính ngắn gọn (tránh prefix dễ bị Whisper lặp lại vào đầu câu)
        admin_prompt = self.DEFAULT_ADMIN_PROMPT

        # Gọi Faster-Whisper giải mã âm thanh (tắt condition_on_previous_text & bật ngưỡng chống hallucination)
        transcribe_kwargs: Dict[str, Any] = {
            "language": "vi",
            "task": "transcribe",
            "initial_prompt": admin_prompt,
            "beam_size": self.beam_size,
            "condition_on_previous_text": False,
            "hallucination_silence_threshold": 0.8,
            "vad_filter": self.vad_filter,
        }
        if self.vad_filter:
            transcribe_kwargs["vad_parameters"] = dict(
                threshold=0.5,
                min_silence_duration_ms=600,
                speech_pad_ms=300,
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
        prompt_lower = admin_prompt.lower().strip(" .,!?")
        text_segments = []
        with lock:
            segments, info = self.model.transcribe(audio_input, **transcribe_kwargs)
            for seg in segments:
                seg_text = (getattr(seg, "text", "") or "").strip()
                if not seg_text:
                    continue
                raw_no_speech = getattr(seg, "no_speech_prob", None)
                raw_logprob = getattr(seg, "avg_logprob", None)
                no_speech_prob = float(raw_no_speech) if isinstance(raw_no_speech, (int, float)) else 0.0
                avg_logprob = float(raw_logprob) if isinstance(raw_logprob, (int, float)) else 0.0
                if no_speech_prob > 0.65 or avg_logprob < -1.1:
                    continue
                lower_seg = seg_text.lower().strip(" .,!?")
                if lower_seg and lower_seg == prompt_lower:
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
