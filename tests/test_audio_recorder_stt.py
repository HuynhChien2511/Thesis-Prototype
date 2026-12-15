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
        """7. Kiểm tra từ khóa hành chính công được truyền qua hotwords (không dùng initial_prompt dễ lặp vòng)."""
        with patch.object(SpeechToText, "_load_model"):
            stt = SpeechToText()
            stt.model = MagicMock()
            stt.model.transcribe.return_value = ([], MagicMock(duration=1.0))

            dummy_audio = np.ones(8000, dtype=np.float32) * 0.2
            stt.transcribe(dummy_audio)

            _, kwargs = stt.model.transcribe.call_args
            hotwords = kwargs.get("hotwords", "")
            self.assertIn("căn cước", hotwords)
            self.assertIn("VNeID", hotwords)
            self.assertIn("phòng một cửa", hotwords)
            self.assertNotIn("initial_prompt", kwargs)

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

    def test_14_stt_pads_short_hot_edge_audio_and_preserves_duration(self):
        """14. Clip ngắn (0.77s) chạm mép phải được đệm >= 1.35s với lề lặng 0.3s nhưng giữ nguyên duration_sec gốc."""
        with patch.object(SpeechToText, "_load_model"):
            stt = SpeechToText(model_name="small", beam_size=1)
            stt.model = MagicMock()
            seg = MagicMock(text="qua phòng một cửa", no_speech_prob=0.25, avg_logprob=-0.2)
            stt.model.transcribe.return_value = ([seg], MagicMock(language="vi", language_probability=0.99, duration=1.37))

            short_hot = np.ones(12261, dtype=np.float32) * 0.25
            res = stt.transcribe(short_hot)

            self.assertEqual(res["text"], "Qua phòng một cửa")
            self.assertEqual(res["duration_sec"], 0.77)
            passed_arr = stt.model.transcribe.call_args[0][0]
            self.assertGreaterEqual(len(passed_arr), int(16000 * 1.35))
            self.assertEqual(float(np.max(np.abs(passed_arr[:4800]))), 0.0)
            self.assertEqual(float(np.max(np.abs(passed_arr[-4800:]))), 0.0)

            # Clip dài (>= 2.0s) có sẵn lề lặng không bị đệm thừa
            long_clean = np.zeros(int(16000 * 2.5), dtype=np.float32)
            long_clean[8000:24000] = 0.2
            stt.transcribe(long_clean)
            passed_long = stt.model.transcribe.call_args[0][0]
            self.assertEqual(len(passed_long), len(long_clean))

    def test_15_stt_fast_decode_kwargs_and_short_clip_threshold(self):
        """15. Kiểm tra temperature=(0.0, 0.2), log_prob_threshold=-0.8, best_of=1, without_timestamps theo model và ngưỡng lọc clip ngắn."""
        with patch.object(SpeechToText, "_load_model"):
            stt_small = SpeechToText(model_name="small", beam_size=3)
            stt_small.model = MagicMock()
            # Clip ngắn có no_speech_prob=0.72 vẫn được giữ nếu có nội dung hợp lệ
            seg_short = MagicMock(text="qua phòng một cửa", no_speech_prob=0.72, avg_logprob=-0.7)
            stt_small.model.transcribe.return_value = ([seg_short], MagicMock(language="vi", language_probability=0.99, duration=1.35))
            res_small = stt_small.transcribe(np.ones(12000, dtype=np.float32) * 0.2)
            self.assertEqual(res_small["text"], "Qua phòng một cửa")
            _, kw_small = stt_small.model.transcribe.call_args
            self.assertEqual(kw_small.get("temperature"), (0.0, 0.2))
            self.assertEqual(kw_small.get("log_prob_threshold"), -0.8)
            self.assertEqual(kw_small.get("best_of"), 1)
            self.assertEqual(kw_small.get("beam_size"), 3)
            self.assertFalse(kw_small.get("condition_on_previous_text"))
            self.assertTrue(kw_small.get("without_timestamps"))
            self.assertIn("bàn hướng dẫn", kw_small.get("hotwords", ""))
            self.assertNotIn("initial_prompt", kw_small)
            self.assertGreater(kw_small.get("repetition_penalty", 1.0), 1.0)
            self.assertGreaterEqual(kw_small.get("no_repeat_ngram_size", 0), 3)

            # Trên medium cũng bật without_timestamps=True khi beam_size <= 3 để tăng tốc và tránh lặp vòng khoảng lặng
            stt_med = SpeechToText(model_name="medium", beam_size=2)
            stt_med.model = MagicMock()
            stt_med.model.transcribe.return_value = ([], MagicMock(language="vi", language_probability=0.99, duration=1.0))
            stt_med.transcribe(np.ones(16000, dtype=np.float32) * 0.2)
            _, kw_med = stt_med.model.transcribe.call_args
            self.assertTrue(kw_med.get("without_timestamps"))
            self.assertTrue(kw_med.get("vad_filter"))

    def test_16_stt_fast_wav_decoder(self):
        """16. Kiểm tra giải mã WAV PCM thuần sang 16kHz float32 không lỗi."""
        import tempfile
        import wave

        with tempfile.TemporaryDirectory() as tmpdir:
            wav_path = Path(tmpdir) / "tone_22k.wav"
            t = np.linspace(0.0, 0.5, 11025, endpoint=False, dtype=np.float32)
            pcm = (np.sin(2.0 * np.pi * 440.0 * t) * 16000.0).astype(np.int16)
            with wave.open(str(wav_path), "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(22050)
                wf.writeframes(pcm.tobytes())

            arr = SpeechToText._decode_audio_input(wav_path)
            self.assertIsInstance(arr, np.ndarray)
            self.assertEqual(arr.dtype, np.float32)
            self.assertAlmostEqual(len(arr), 8000, delta=5)

    def test_17_recorder_trims_excess_tail_silence_preserving_word_tail(self):
        """17. Kiểm tra record_until_event() cắt khoảng lặng dư ở đuôi nhưng giữ đủ 0.25s đuôi từ + 0.3s đệm."""
        import threading

        stop_ev = threading.Event()
        # 3 chunk hiệu chuẩn (0.0) + 4 chunk giọng nói (0.2) + 24 chunk im lặng (~1.2s) -> dừng
        chunks = (
            [np.zeros((800, 1), dtype=np.float32)] * 3
            + [np.ones((800, 1), dtype=np.float32) * 0.2] * 4
            + [np.zeros((800, 1), dtype=np.float32)] * 24
        )
        idx = {"i": 0}

        class _FakeTailStream:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self, n):
                i = idx["i"]
                idx["i"] += 1
                if i >= len(chunks) - 1:
                    stop_ev.set()
                return chunks[min(i, len(chunks) - 1)][:n], False

        with patch("src.audio.recorder.sd.InputStream", return_value=_FakeTailStream()), \
             patch("src.audio.recorder.AudioRecorder.save_wav"):
            audio = self.recorder.record_until_event(stop_ev, silence_duration=5.0, max_duration=5.0)

        # Tổng mẫu trước pad phải bị cắt bớt đáng kể so với 31*800 = 24800 (chỉ còn ~12 chunk + 9600 pad)
        self.assertGreater(len(audio), 9600 + 3200)
        self.assertLess(len(audio), 9600 + 16000)

    def test_18_recorder_trims_excess_leading_silence(self):
        """18. Kiểm tra record_until_event() cắt bớt khoảng lặng dài ở đầu trước khi cất tiếng nói."""
        import threading

        stop_ev = threading.Event()
        # 40 chunk im lặng ở đầu (2.0s) + 4 chunk giọng nói (0.2s) + 6 chunk đuôi (0.3s)
        chunks = (
            [np.zeros((800, 1), dtype=np.float32)] * 40
            + [np.ones((800, 1), dtype=np.float32) * 0.2] * 4
            + [np.zeros((800, 1), dtype=np.float32)] * 6
        )
        idx = {"i": 0}

        class _FakeLeadStream:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self, n):
                i = idx["i"]
                idx["i"] += 1
                if i >= len(chunks) - 1:
                    stop_ev.set()
                return chunks[min(i, len(chunks) - 1)][:n], False

        with patch("src.audio.recorder.sd.InputStream", return_value=_FakeLeadStream()), \
             patch("src.audio.recorder.AudioRecorder.save_wav"):
            audio = self.recorder.record_until_event(stop_ev, silence_duration=5.0, max_duration=5.0)

        # 40*800=32000 đầu phải bị cắt bớt còn <= 5 chunk (4000) + 4 chunk speech + 5 chunk tail + 9600 pad
        self.assertGreater(len(audio), 9600 + 3200)
        self.assertLess(len(audio), 9600 + 14000)


if __name__ == "__main__":
    unittest.main()
