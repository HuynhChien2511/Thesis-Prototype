"""
Kiểm thử Unit Test cho Phân hệ Âm thanh: Microphone Recorder & Faster-Whisper STT (8 bài test).
Bao gồm:
  1. Chuẩn hóa biên độ âm lượng Peak Normalization & Auto-Gain.
  2. Bảo vệ chống bùng nổ nhiễu khi âm thanh quá nhỏ (dưới MIN_PEAK_THRESHOLD).
  3. Chèn đệm an toàn chống nuốt chữ Audio Padding (0.3s tại 16kHz).
  4. Xử lý an toàn mảng âm thanh rỗng.
  5. Xử lý đầu vào rỗng trong SpeechToText.transcribe().
  6. Áp đặt ngôn ngữ tiếng Việt (language='vi') trong Faster-Whisper.
  7. Nhúng từ vựng chuyên ngành hành chính công vào Initial Prompt.
  8. Chuẩn hóa chữ hoa đầu câu và làm sạch dấu chấm lửng thừa.
"""
import sys
import unittest
import numpy as np
from pathlib import Path
from unittest.mock import patch, MagicMock

PROTOTYPE_DIR = Path(__file__).resolve().parent.parent
if str(PROTOTYPE_DIR) not in sys.path:
    sys.path.append(str(PROTOTYPE_DIR))

from src.audio.recorder import AudioRecorder
from src.audio.stt import SpeechToText


class TestAudioRecorderAndSTT(unittest.TestCase):
    """Bộ kiểm thử phân hệ Thu âm và Nhận dạng Giọng nói."""

    def setUp(self):
        self.recorder = AudioRecorder(sample_rate=16000, channels=1)

    def test_1_audio_peak_normalization_and_autogain(self):
        """1. Kiểm tra Peak Normalization khuếch đại tín hiệu nhỏ về mức chuẩn 0.95."""
        # Tạo tín hiệu có đỉnh biên độ 0.2 (nằm trong ngưỡng khuếch đại trần x8)
        raw_audio = np.array([0.1, -0.2, 0.15, -0.05], dtype=np.float32)
        padded_audio = self.recorder.post_process_audio(raw_audio, save_last=False)

        # Biên độ đỉnh sau khuếch đại phải đạt chuẩn 0.95
        max_peak = float(np.max(np.abs(padded_audio)))
        self.assertAlmostEqual(max_peak, 0.95, delta=0.01)

    def test_2_audio_silence_protection_below_threshold(self):
        """2. Kiểm tra tín hiệu cực nhỏ (<0.01) không bị khuếch đại quá đà gây nổ nhiễu nền."""
        # Tín hiệu nhiễu cực nhỏ peak = 0.005 (< MIN_PEAK_THRESHOLD 0.01)
        raw_noise = np.array([0.002, -0.005, 0.003], dtype=np.float32)
        processed = self.recorder.post_process_audio(raw_noise, save_last=False)

        # Biên độ không bị thổi phồng lên 0.95 mà giữ nguyên
        max_peak = float(np.max(np.abs(processed)))
        self.assertLess(max_peak, 0.01)

    def test_3_audio_padding_prevents_clipping(self):
        """3. Kiểm tra chèn 0.3s (4800 mẫu tại 16kHz) đệm ở đầu và đuôi chống nuốt từ."""
        raw_audio = np.array([0.5, 0.5, 0.5], dtype=np.float32)
        processed = self.recorder.post_process_audio(raw_audio, save_last=False)

        expected_padding_samples = int(16000 * 0.3)  # 4800 mẫu
        expected_total_len = len(raw_audio) + 2 * expected_padding_samples
        self.assertEqual(len(processed), expected_total_len)
        # Các mẫu ở đầu và đuôi phải là 0
        self.assertEqual(processed[0], 0.0)
        self.assertEqual(processed[-1], 0.0)

    def test_4_empty_audio_array_handling(self):
        """4. Kiểm tra xử lý an toàn mảng âm thanh rỗng không gây crash."""
        empty_audio = np.array([], dtype=np.float32)
        processed = self.recorder.post_process_audio(empty_audio, save_last=False)
        self.assertEqual(len(processed), 0)

    def test_5_stt_transcribe_empty_audio_returns_empty(self):
        """5. Kiểm tra STT nhận diện mảng rỗng trả về kết quả rỗng tức thì (0.0s)."""
        with patch.object(SpeechToText, "_load_model"):
            stt = SpeechToText()
            stt.model = MagicMock()
            res = stt.transcribe(np.array([], dtype=np.float32))

            self.assertEqual(res["text"], "")
            self.assertEqual(res["duration_sec"], 0.0)
            self.assertEqual(res["latency_sec"], 0.0)
            stt.model.transcribe.assert_not_called()

    def test_6_stt_vietnamese_language_enforcement(self):
        """6. Kiểm tra Faster-Whisper được cấu hình cố định tiếng Việt (language='vi')."""
        with patch.object(SpeechToText, "_load_model"):
            stt = SpeechToText()
            mock_segment = MagicMock()
            mock_segment.text = "làm căn cước công dân"
            stt.model = MagicMock()
            stt.model.transcribe.return_value = ([mock_segment], MagicMock(duration=1.5))

            dummy_audio = np.ones(16000, dtype=np.float32) * 0.5
            res = stt.transcribe(dummy_audio)

            # Khẳng định tham số language='vi' được truyền vào mô hình
            _, kwargs = stt.model.transcribe.call_args
            self.assertEqual(kwargs.get("language"), "vi")
            self.assertEqual(kwargs.get("task"), "transcribe")
            self.assertIn("Làm căn cước", res["text"])

    def test_7_stt_admin_initial_prompt_injection(self):
        """7. Kiểm tra từ khóa hành chính công được truyền vào initial_prompt của Whisper."""
        with patch.object(SpeechToText, "_load_model"):
            stt = SpeechToText()
            stt.model = MagicMock()
            stt.model.transcribe.return_value = ([], MagicMock(duration=1.0))

            dummy_audio = np.ones(8000, dtype=np.float32) * 0.2
            stt.transcribe(dummy_audio)

            _, kwargs = stt.model.transcribe.call_args
            prompt = kwargs.get("initial_prompt", "")
            self.assertIn("căn cước", prompt)
            self.assertIn("VNeID", prompt)
            self.assertIn("UBND", prompt)

    def test_8_stt_capitalization_and_ellipsis_cleanup(self):
        """8. Kiểm tra văn bản sau giải mã được viết hoa chữ đầu và xóa dấu chấm lửng rác."""
        with patch.object(SpeechToText, "_load_model"):
            stt = SpeechToText()
            mock_segment = MagicMock()
            mock_segment.text = "hồ sơ đăng ký kết hôn..."
            stt.model = MagicMock()
            stt.model.transcribe.return_value = ([mock_segment], MagicMock(duration=2.0))

            dummy_audio = np.ones(16000, dtype=np.float32) * 0.3
            res = stt.transcribe(dummy_audio)

            # Chữ đầu 'h' phải thành 'H', dấu '...' phải bị tẩy sạch
            self.assertTrue(res["text"].startswith("H"))
            self.assertFalse(res["text"].endswith("..."))
            self.assertEqual(res["text"], "Hồ sơ đăng ký kết hôn")

    def test_9_record_until_event_stops_without_stdin(self):
        """9. Kiểm tra record_until_event() thu âm và dừng tức thì qua stop_event mà không chạm stdin."""
        import threading

        stop_ev = threading.Event()
        chunk_counter = {"n": 0}
        sample_chunk = np.ones((1600, 1), dtype=np.float32) * 0.12

        class _FakeStream:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self, n_samples):
                chunk_counter["n"] += 1
                if chunk_counter["n"] >= 5:
                    stop_ev.set()
                return sample_chunk[:n_samples], False

        with patch("src.audio.recorder.sd.InputStream", return_value=_FakeStream()), \
             patch("src.audio.recorder.AudioRecorder.save_wav"):
            audio = self.recorder.record_until_event(stop_ev, silence_duration=5.0, max_duration=5.0)

        self.assertGreater(len(audio), 0)
        self.assertGreaterEqual(chunk_counter["n"], 5)

    def test_10_stt_preserves_short_keywords_and_filters_prompt_echo(self):
        """10. Không xóa nhầm từ khóa ngắn ('Căn cước', 'VNeID', 'UBND') nhưng lọc echo nguyên prompt và câu rác."""
        with patch.object(SpeechToText, "_load_model"):
            stt = SpeechToText()
            stt.model = MagicMock()

            for kw in ("Căn cước", "VNeID", "UBND"):
                seg = MagicMock(text=f" {kw} ", no_speech_prob=0.05, avg_logprob=-0.2)
                stt.model.transcribe.return_value = ([seg], MagicMock(duration=1.0))
                res = stt.transcribe(np.ones(16000, dtype=np.float32) * 0.2)
                self.assertEqual(res["text"], kw)

            echo_seg = MagicMock(
                text=SpeechToText.DEFAULT_ADMIN_PROMPT,
                no_speech_prob=0.1,
                avg_logprob=-0.3,
            )
            spam_seg = MagicMock(
                text="Hãy đăng ký kênh để ủng hộ kênh của chúng tôi.",
                no_speech_prob=0.2,
                avg_logprob=-0.4,
            )
            stt.model.transcribe.return_value = ([echo_seg, spam_seg], MagicMock(duration=2.0))
            res_filtered = stt.transcribe(np.ones(16000, dtype=np.float32) * 0.2)
            self.assertEqual(res_filtered["text"], "")

    def test_11_audio_input_device_resolution_and_995_percentile_gain(self):
        """11. Giải mã AUDIO_INPUT_DEVICE theo index/tên và chống 1 xung click làm tụt Auto-Gain."""
        rec_idx = AudioRecorder(input_device="1")
        self.assertEqual(rec_idx._resolve_input_device(), 1)

        fake_devices = [
            {"name": "Speakers (Realtek)", "max_input_channels": 0},
            {"name": "Microphone Array (Intel)", "max_input_channels": 2},
        ]
        with patch("src.audio.recorder.sd.query_devices", return_value=fake_devices):
            rec_name = AudioRecorder(input_device="Microphone Array")
            self.assertEqual(rec_name._resolve_input_device(), 1)

        # 1 xung click phím 0.90 trong mảng giọng nói 0.15 không được làm tụt hệ số khuếch đại
        speech = np.ones(1600, dtype=np.float32) * 0.15
        speech[10] = 0.90
        processed = rec_idx.post_process_audio(speech, save_last=False)
        body = processed[4800:-4800]
        self.assertGreater(float(np.median(np.abs(body))), 0.85)

    def test_12_stt_beam_size_vad_config_and_warmup(self):
        """12. Kiểm tra cấu hình beam_size/vad_filter và hàm warm_up kernel."""
        with patch.object(SpeechToText, "_load_model"):
            stt = SpeechToText(beam_size=2, vad_filter=False)
            stt.model = MagicMock()
            seg = MagicMock(text="làm thẻ căn cước", no_speech_prob=0.02, avg_logprob=-0.1)
            stt.model.transcribe.return_value = ([seg], MagicMock(language="vi", language_probability=0.99, duration=1.5))

            self.assertTrue(stt.warm_up(async_load=False))
            res = stt.transcribe(np.ones(16000, dtype=np.float32) * 0.2)
            self.assertEqual(res["text"], "Làm thẻ căn cước")
            _, kwargs = stt.model.transcribe.call_args
            self.assertEqual(kwargs.get("beam_size"), 2)
            self.assertFalse(kwargs.get("vad_filter"))

    def test_13_stt_serializes_concurrent_warmup_and_transcribe(self):
        """13. Kiểm tra warm_up() và transcribe() không chạy đè đồng thời lên WhisperModel."""
        import threading
        import time as _time

        active = {"count": 0, "max_overlap": 0}
        count_lock = threading.Lock()

        def slow_transcribe(*args, **kwargs):
            with count_lock:
                active["count"] += 1
                active["max_overlap"] = max(active["max_overlap"], active["count"])
            _time.sleep(0.05)
            with count_lock:
                active["count"] -= 1
            seg = MagicMock(text="xin chào", no_speech_prob=0.01, avg_logprob=-0.1)
            return ([seg], MagicMock(language="vi", language_probability=0.99, duration=0.5))

        with patch.object(SpeechToText, "_load_model"):
            stt = SpeechToText()
            stt.model = MagicMock()
            stt.model.transcribe.side_effect = slow_transcribe

            stt.warm_up(async_load=True)
            res = stt.transcribe(np.ones(8000, dtype=np.float32) * 0.2)
            _time.sleep(0.08)
            self.assertEqual(active["max_overlap"], 1)
            self.assertEqual(res["text"], "Xin chào")


if __name__ == "__main__":
    unittest.main()
