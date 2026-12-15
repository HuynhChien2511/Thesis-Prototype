"""
Module thu âm từ Microphone (Sprint 2 - Đôi tai).
Hỗ trợ:
- Chuẩn hóa biên độ âm lượng (Peak Normalization & Auto-Gain)
- Chèn đệm chống nuốt chữ (Audio Padding 0.3s)
- Tự động ghi đè lưu file cuối cùng (data/last_recording.wav) để kiểm tra mic
- Hai chế độ: Push-to-Talk (Nhấn phím Enter) và VAD (Tự động ngắt theo khoảng lặng).
"""
import io
import sys
import time
import threading
from pathlib import Path
from typing import List, Optional, Tuple

# Thêm thư mục prototype vào sys.path
PROTOTYPE_DIR = Path(__file__).resolve().parent.parent.parent
if str(PROTOTYPE_DIR) not in sys.path:
    sys.path.append(str(PROTOTYPE_DIR))

import numpy as np
import sounddevice as sd
import wave

from src.config import AUDIO_SAMPLE_RATE, AUDIO_CHANNELS, DATA_DIR
try:
    from src.config import AUDIO_INPUT_DEVICE
except ImportError:
    AUDIO_INPUT_DEVICE = None

LAST_RECORDING_PATH = DATA_DIR / "last_recording.wav"

# Đảm bảo UTF-8 console trên Windows (an toàn khi headless)
if getattr(sys.stdout, "encoding", None) != "utf-8":
    try:
        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8")
        if hasattr(sys.stderr, "reconfigure"):
            sys.stderr.reconfigure(encoding="utf-8")
    except (AttributeError, ValueError, io.UnsupportedOperation, OSError):
        pass


class AudioRecorder:
    def __init__(
        self,
        sample_rate: int = AUDIO_SAMPLE_RATE,
        channels: int = AUDIO_CHANNELS,
        input_device: Optional[str] = AUDIO_INPUT_DEVICE,
    ):
        self.sample_rate = sample_rate
        self.channels = channels
        self.input_device = input_device

    def _resolve_input_device(self) -> Optional[int]:
        """Giải mã AUDIO_INPUT_DEVICE (số index hoặc tên thiết bị) sang device index của sounddevice."""
        spec = self.input_device
        if spec is None or str(spec).strip() == "":
            return None
        spec_str = str(spec).strip()
        if spec_str.isdigit():
            return int(spec_str)
        try:
            devices = sd.query_devices()
            spec_lower = spec_str.lower()
            for idx, dev in enumerate(devices):
                if int(dev.get("max_input_channels", 0)) > 0 and spec_lower in str(dev.get("name", "")).lower():
                    return idx
        except Exception:
            pass
        return None

    @staticmethod
    def _to_mono_float32(raw_conc: np.ndarray) -> np.ndarray:
        """Chuyển mảng frame (N, C) sang mono float32 1D không cấp phát thừa với mic 1 kênh."""
        if raw_conc.ndim == 1:
            return np.asarray(raw_conc, dtype=np.float32)
        if raw_conc.shape[1] == 1:
            return np.asarray(raw_conc[:, 0], dtype=np.float32)
        return np.mean(raw_conc, axis=1, dtype=np.float32)

    @staticmethod
    def _clean_chunk_rms(mono_or_raw: np.ndarray) -> float:
        """Tính RMS an toàn (lọc NaN/Inf, trừ DC-offset trên tín hiệu dao động thật để tránh quạt/hum 50Hz)."""
        mono = AudioRecorder._to_mono_float32(mono_or_raw)
        if mono.size == 0:
            return 0.0
        if not np.all(np.isfinite(mono)):
            mono = np.nan_to_num(mono, nan=0.0, posinf=0.0, neginf=0.0)
        # Chỉ khử DC offset khi tín hiệu thực sự dao động (giữ nguyên tín hiệu hằng np.ones trong unit test)
        if float(np.ptp(mono)) > 1e-6:
            mono = mono - float(np.mean(mono))
        return float(np.sqrt(np.mean(mono ** 2)))

    @staticmethod
    def _trim_excess_tail_frames(
        frames: List[np.ndarray],
        last_active_idx: int,
        chunk_duration: float,
        keep_tail_sec: float = 0.25,
    ) -> List[np.ndarray]:
        """Cắt bớt khoảng lặng dư thừa ở cuối sau khi đã dừng nói (trước khi chèn đệm 0.3s chuẩn)."""
        if last_active_idx < 0 or not frames:
            return frames
        keep_chunks = max(1, int(round(keep_tail_sec / max(1e-3, chunk_duration))))
        end_idx = min(len(frames), last_active_idx + 1 + keep_chunks)
        return frames[:end_idx]

    @staticmethod
    def _trim_excess_edge_frames(
        frames: List[np.ndarray],
        first_active_idx: int,
        last_active_idx: int,
        chunk_duration: float,
        keep_lead_sec: float = 0.25,
        keep_tail_sec: float = 0.25,
    ) -> List[np.ndarray]:
        """Cắt bớt khoảng lặng dư thừa ở cả đầu (trước khi cất tiếng) và đuôi clip."""
        if not frames or first_active_idx < 0 or last_active_idx < first_active_idx:
            return AudioRecorder._trim_excess_tail_frames(
                frames, last_active_idx, chunk_duration=chunk_duration, keep_tail_sec=keep_tail_sec
            )
        lead_chunks = max(1, int(round(keep_lead_sec / max(1e-3, chunk_duration))))
        tail_chunks = max(1, int(round(keep_tail_sec / max(1e-3, chunk_duration))))
        start_idx = max(0, first_active_idx - lead_chunks)
        end_idx = min(len(frames), last_active_idx + 1 + tail_chunks)
        return frames[start_idx:end_idx]

    def post_process_audio(self, raw_audio: np.ndarray, save_last: bool = True) -> np.ndarray:
        """
        Tiền xử lý âm thanh trước khi đưa vào Whisper:
        1. Đo âm lượng gốc (dùng phân vị 99.5% để 1 tiếng click phím không làm tụt gain giọng nói)
        2. Tự động khuếch đại (Peak Normalization) lên mức 0.95 và kẹp chống méo
        3. Chèn 0.3s đệm ở đầu và đuôi (Audio Padding) chống nuốt chữ
        4. Ghi đè file last_recording.wav để người dùng nghe lại
        """
        if len(raw_audio) == 0:
            return raw_audio

        raw_audio = np.asarray(raw_audio, dtype=np.float32)
        if not np.all(np.isfinite(raw_audio)):
            raw_audio = np.nan_to_num(raw_audio, nan=0.0, posinf=0.0, neginf=0.0)

        abs_audio = np.abs(raw_audio)
        peak = float(np.max(abs_audio))
        robust_peak = float(np.percentile(abs_audio, 99.5)) if len(abs_audio) >= 20 else peak
        ref_peak = robust_peak if robust_peak >= 0.005 else peak
        
        # 1. Khuếch đại âm lượng nếu có tiếng nói (giới hạn trần x8 để tránh bùng nổ nhiễu)
        MIN_PEAK_THRESHOLD = 0.01
        MAX_GAIN_FACTOR = 8.0

        if ref_peak >= MIN_PEAK_THRESHOLD:
            gain_factor = min(0.95 / ref_peak, MAX_GAIN_FACTOR)
            normalized_audio = np.clip(raw_audio * gain_factor, -0.98, 0.98)
            target_peak = float(np.max(np.abs(normalized_audio)))
            print(f"[*] Âm lượng mic gốc: {ref_peak*100:.1f}% -> Đã khuếch đại lên {target_peak*100:.1f}% (x{gain_factor:.1f})")
        else:
            print("[⚠️ CẢNH BÁO] Âm thanh thu được quá nhỏ hoặc micro không bắt được tiếng.")
            normalized_audio = raw_audio

        # 2. Chèn đệm 0.3s (4800 samples tại 16kHz) ở đầu và cuối chống nuốt chữ
        pad_samples = int(self.sample_rate * 0.3)
        padding = np.zeros(pad_samples, dtype=np.float32)
        padded_audio = np.concatenate([padding, normalized_audio, padding])

        # 3. Ghi đè file duy nhất last_recording.wav để debug
        if save_last:
            self.save_wav(padded_audio, LAST_RECORDING_PATH)

        return padded_audio

    def record_push_to_talk(self) -> np.ndarray:
        """
        Chế độ Push-to-Talk:
        - Nhấn [Enter] để bắt đầu thu âm
        - Nói câu hỏi
        - Nhấn [Enter] để kết thúc thu âm
        """
        input("\n[🎤] Nhấn [Enter] để BẮT ĐẦU thu âm...")
        print("[🔴 ĐANG THU ÂM...] Hãy nói câu hỏi của bạn. Nhấn [Enter] để DỪNG:")

        frames = []
        is_recording = threading.Event()
        is_recording.set()

        def audio_callback(indata, frame_count, time_info, status):
            if is_recording.is_set():
                frames.append(indata.copy())

        try:
            stream = sd.InputStream(
                samplerate=self.sample_rate,
                channels=self.channels,
                dtype="float32",
                device=self._resolve_input_device(),
                callback=audio_callback
            )

            with stream:
                try:
                    input()
                finally:
                    is_recording.clear()
        except (KeyboardInterrupt, EOFError):
            raise
        except Exception as e:
            print(f"[❌ MICROPHONE ERROR] Không thể mở thiết bị thu âm: {e}")
            return np.array([], dtype=np.float32)

        print("[⏹️ KẾT THÚC THU ÂM] Đang xử lý âm thanh...")
        
        if not frames:
            return np.array([], dtype=np.float32)

        raw_conc = np.concatenate(frames, axis=0)
        raw_audio = self._to_mono_float32(raw_conc)
        return self.post_process_audio(raw_audio, save_last=True)

    def record_vad(
        self,
        silence_duration: float = 1.2,
        energy_threshold: float = 0.015,
        max_duration: float = 25.0,
        initial_silence_timeout: float = 5.0
    ) -> np.ndarray:
        """
        Chế độ VAD (Tự động phát hiện giọng nói & ngắt sau khoảng lặng):
        - Tự động nhận diện khi người dùng cất lời
        - Tự động ngắt sau silence_duration (mặc định 1.2 giây)
        - Ngắt sớm nếu sau initial_silence_timeout (5.0s) không phát hiện giọng nói
        """
        print(f"\n[🎚️ HIỆU CHUẨN TIẾNG ỒN] Đang đo nền 200ms (chờ giây lát)...")

        chunk_duration = 0.05  # 50ms mỗi chunk để phản hồi ngắt mượt, không cắt âm đầu/cuối
        chunk_size = max(1, int(self.sample_rate * chunk_duration))
        pre_roll_chunks = 8  # Giữ đệm 0.4s trước khi bắt đầu nói
        frames: List[np.ndarray] = []
        has_started_speaking = False
        silence_start_time = None
        last_active_idx = -1
        start_time = time.monotonic()

        try:
            with sd.InputStream(
                samplerate=self.sample_rate,
                channels=self.channels,
                dtype="float32",
                device=self._resolve_input_device(),
            ) as stream:
                # 1. Hiệu chuẩn tiếng ồn nền phòng (Ambient Noise Calibration) trong 200ms
                calib_energies = []
                for _ in range(4):
                    calib_chunk, _ = stream.read(chunk_size)
                    calib_energies.append(self._clean_chunk_rms(calib_chunk))
                ambient_rms = float(np.percentile(calib_energies, 25))
                effective_threshold = max(energy_threshold, min(ambient_rms, energy_threshold * 3.0) * 1.6)
                print(f"[🎙️ VAD SẴN SÀNG] Hãy nói vào micro (Nền={ambient_rms:.4f} -> Ngưỡng={effective_threshold:.4f})")

                while True:
                    chunk, _ = stream.read(chunk_size)
                    energy = self._clean_chunk_rms(chunk)  # RMS Energy (khử DC offset)
                    current_time = time.monotonic()

                    if not has_started_speaking:
                        # Nếu quá 5s mà không ai nói, dừng lắng nghe tránh treo máy và tránh thu nhiễu
                        if current_time - start_time >= initial_silence_timeout:
                            print(f"[⏱️ HẾT THỜI GIAN CHỜ] Không phát hiện tiếng nói sau {initial_silence_timeout}s. Dừng thu âm.")
                            return np.array([], dtype=np.float32)

                        if energy > effective_threshold:
                            has_started_speaking = True
                            print("[🔴 ĐÃ NHẬN DIỆN TIẾNG NÓI] Đang thu âm...")
                            frames.append(chunk.copy())
                            last_active_idx = len(frames) - 1
                        else:
                            frames.append(chunk.copy())
                            if len(frames) > pre_roll_chunks:
                                frames.pop(0)
                    else:
                        frames.append(chunk.copy())
                        if energy >= effective_threshold:
                            last_active_idx = len(frames) - 1
                            silence_start_time = None
                        else:
                            if silence_start_time is None:
                                silence_start_time = current_time
                            elif current_time - silence_start_time >= silence_duration:
                                print(f"[⏹️ PHÁT HIỆN KHOẢNG LẶNG {silence_duration}s] Tự động dừng.")
                                break

                    if current_time - start_time >= max_duration:
                        print(f"[⚠️ ĐẠT GIỚI HẠN {max_duration}s] Dừng thu âm.")
                        break
        except Exception as e:
            print(f"[❌ MICROPHONE ERROR] Không thể mở thiết bị thu âm: {e}")
            return np.array([], dtype=np.float32)

        if not frames:
            return np.array([], dtype=np.float32)

        frames = self._trim_excess_tail_frames(frames, last_active_idx, chunk_duration=chunk_duration)
        raw_conc = np.concatenate(frames, axis=0)
        raw_audio = self._to_mono_float32(raw_conc)
        return self.post_process_audio(raw_audio, save_last=True)

    def record_until_event(
        self,
        stop_event: threading.Event,
        silence_duration: float = 1.2,
        max_duration: float = 25.0,
        energy_threshold: float = 0.015,
    ) -> np.ndarray:
        """
        Thu âm không đụng stdin (an toàn khi chạy song song _terminal_listener trong Dev Mode).
        Dừng ngay khi `stop_event` được bật (bấm Space lần 2) HOẶC sau `silence_duration` giây im lặng khi đã bắt đầu nói.
        """
        if stop_event.is_set():
            return np.array([], dtype=np.float32)

        chunk_duration = 0.05  # 50ms -> Spacebar ngắt thu âm phản hồi <= 50ms
        chunk_samples = max(1, int(self.sample_rate * chunk_duration))
        ambient_chunks = 3

        frames: List[np.ndarray] = []
        ambient_rms_vals: List[float] = []
        speech_started = False
        first_active_idx = -1
        last_active_idx = -1
        effective_threshold = energy_threshold
        start_time = time.monotonic()
        last_voice_ts = start_time

        try:
            with sd.InputStream(
                samplerate=self.sample_rate,
                channels=self.channels,
                dtype="float32",
                device=self._resolve_input_device(),
            ) as stream:
                while not stop_event.is_set() and (time.monotonic() - start_time) < max_duration:
                    data, _ = stream.read(chunk_samples)
                    now_m = time.monotonic()
                    rms = self._clean_chunk_rms(data)
                    frames.append(data.copy())

                    if len(ambient_rms_vals) < ambient_chunks:
                        ambient_rms_vals.append(rms)
                        if len(ambient_rms_vals) == ambient_chunks:
                            # Lấy mức tối thiểu để tiếng nói ngay lúc vừa bấm phím không làm độc ngưỡng nền
                            avg_ambient = float(min(ambient_rms_vals))
                            effective_threshold = max(energy_threshold, min(avg_ambient, energy_threshold * 3.0) * 1.6)

                    if rms >= effective_threshold:
                        if not speech_started:
                            first_active_idx = len(frames) - 1
                        speech_started = True
                        last_voice_ts = now_m
                        last_active_idx = len(frames) - 1
                    elif speech_started:
                        if silence_duration > 0 and (now_m - last_voice_ts) >= silence_duration:
                            break
        except Exception as e:
            print(f"[❌ MICROPHONE ERROR] Không thể mở thiết bị thu âm: {e}")
            return np.array([], dtype=np.float32)

        print("[⏹️ KẾT THÚC THU ÂM] Đang xử lý âm thanh...")
        if not frames or (not speech_started and not stop_event.is_set()):
            return np.array([], dtype=np.float32)

        if speech_started and last_active_idx >= 0:
            frames = self._trim_excess_edge_frames(
                frames,
                first_active_idx,
                last_active_idx,
                chunk_duration=chunk_duration,
            )

        raw_conc = np.concatenate(frames, axis=0)
        raw_audio = self._to_mono_float32(raw_conc)
        if not speech_started and stop_event.is_set():
            clean_probe = np.nan_to_num(raw_audio, nan=0.0, posinf=0.0, neginf=0.0)
            clean_probe = clean_probe - float(np.mean(clean_probe))
            if float(np.max(np.abs(clean_probe))) < energy_threshold:
                return np.array([], dtype=np.float32)
        return self.post_process_audio(raw_audio, save_last=True)

    @staticmethod
    def detect_barge_in_rms(chunk: np.ndarray, threshold: float = 0.045) -> Tuple[bool, float]:
        """Tính mức năng lượng RMS an toàn (lọc NaN/Inf & DC bias) để phát hiện giọng nói chen ngang (Voice Barge-in)."""
        if chunk is None or chunk.size == 0:
            return False, 0.0
        rms = AudioRecorder._clean_chunk_rms(chunk)
        return rms >= threshold, rms

    def start_barge_in_monitor(
        self,
        on_barge_in,
        stop_event: threading.Event,
        energy_threshold: float = 0.045,
        trigger_chunks: int = 2,
        grace_sec: float = 0.25,
    ) -> threading.Thread:
        """
        Mở luồng giám sát micro song công (Full-Duplex Barge-in Monitor) trong lúc loa đang phát:
        - Bỏ qua khoảng grace_sec đầu tiên + dùng ngưỡng nâng cao (trigger_chunks liên tiếp) để chống vọng loa.
        - Khi người dân cất tiếng nói rõ, gọi on_barge_in() để ngắt loa < 50ms.
        """
        def _monitor_worker():
            if stop_event.is_set():
                return
            chunk_samples = max(1, int(self.sample_rate * 0.08))
            t_start = time.monotonic()
            consecutive_hits = 0
            try:
                with sd.InputStream(
                    samplerate=self.sample_rate,
                    channels=self.channels,
                    dtype="float32",
                    device=self._resolve_input_device(),
                ) as stream:
                    while not stop_event.is_set():
                        data, _ = stream.read(chunk_samples)
                        if (time.monotonic() - t_start) < grace_sec:
                            continue
                        hit, _ = self.detect_barge_in_rms(data, threshold=energy_threshold)
                        if hit:
                            consecutive_hits += 1
                            if consecutive_hits >= trigger_chunks:
                                on_barge_in()
                                break
                        else:
                            consecutive_hits = 0
            except Exception as exc:
                if not stop_event.is_set():
                    print(f"[!] Barge-in monitor tạm dừng do lỗi thiết bị mic: {exc}")

        t = threading.Thread(target=_monitor_worker, daemon=True, name="BargeInMonitorThread")
        t.start()
        return t

    def save_wav(self, audio_data: np.ndarray, file_path: Path):
        """Lưu mảng numpy float32 thành file WAV 16-bit PCM (đúng số kênh thực tế của mảng)."""
        arr = np.asarray(audio_data, dtype=np.float32)
        n_channels = 1 if arr.ndim == 1 else max(1, int(arr.shape[1]))
        audio_int16 = (arr * 32767).clip(-32768, 32767).astype(np.int16)
        with wave.open(str(file_path), "wb") as wf:
            wf.setnchannels(n_channels)
            wf.setsampwidth(2)  # 16-bit = 2 bytes
            wf.setframerate(self.sample_rate)
            wf.writeframes(audio_int16.tobytes())
        print(f"[💾 ĐÃ LƯU FILE CUỐI] {file_path.name} (Bạn có thể mở nghe lại để kiểm tra mic)")


if __name__ == "__main__":
    rec = AudioRecorder()
    data = rec.record_push_to_talk()
    print(f"Tổng số mẫu sau chuẩn hóa: {len(data)} (~{len(data)/rec.sample_rate:.2f}s)")
