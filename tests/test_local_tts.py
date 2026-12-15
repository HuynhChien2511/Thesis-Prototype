"""
Bộ Kiểm Thử Tự Động cho Phân Hệ Local Offline TTS & Hybrid Dual-Engine (Sprint 4 - Khắc phục phụ thuộc Internet)
Kiểm tra:
  1. Khởi tạo LocalTTSEngine và báo cáo trạng thái.
  2. Tổng hợp giọng nói cục bộ (WAV PCM).
  3. Xử lý chuỗi rỗng và chuẩn hóa văn bản.
  4. Chế độ thuần Offline `engine_mode='local'`.
  5. Cơ chế chuyển mạch Hybrid Dual-Engine khi Edge-TTS rớt mạng.
  6. Âm báo dự phòng `generate_offline_chime()`.
"""
import os
import unittest
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch, MagicMock

os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

PROTOTYPE_DIR = Path(__file__).resolve().parent.parent
if str(PROTOTYPE_DIR) not in sys.path:
    sys.path.append(str(PROTOTYPE_DIR))

import src.audio.tts as tts_mod
from src.audio.local_tts import LocalTTSEngine, generate_offline_chime
from src.audio.tts import TextToSpeech


class TestLocalTTS(unittest.TestCase):
    def setUp(self):
        self._tmp_dir = tempfile.TemporaryDirectory(prefix="test_local_tts_")
        self.tmp_root = Path(self._tmp_dir.name)
        self.engine = LocalTTSEngine()
        self.tts = TextToSpeech(engine_mode="local")

    def tearDown(self):
        self._tmp_dir.cleanup()

    def test_local_tts_initialization(self):
        """TC-L01: Kiểm tra khởi tạo LocalTTSEngine và thông tin trạng thái các engine."""
        status = self.engine.get_status()
        self.assertIn("piper_onnx", status)
        self.assertIn("windows_sapi", status)
        self.assertIsInstance(status["piper_onnx"]["available"], bool)
        self.assertIsInstance(status["windows_sapi"]["available"], bool)

    def test_local_tts_synthesize_speech(self):
        """TC-L02: Kiểm tra luồng tổng hợp câu nói cục bộ bằng Piper giả lập cô lập (không chạm ONNX/COM live)."""
        text = "Thủ tục cấp thẻ căn cước tại bộ phận Một cửa."
        out_file = self.tmp_root / "test_unit_local.wav"

        def fake_piper(_txt, target_path, pre_normalized=False):
            Path(target_path).write_bytes(b"RIFF" + b"\x00" * 1024)
            return True

        with patch.object(self.engine, "_check_piper_availability", return_value=True), \
             patch.object(self.engine, "synthesize_piper", side_effect=fake_piper):
            res = self.engine.synthesize(text, output_path=out_file)
        self.assertIsNotNone(res["audio_path"])
        self.assertTrue(Path(res["audio_path"]).exists())
        self.assertGreater(Path(res["audio_path"]).stat().st_size, 500)
        self.assertEqual(res["engine"], "piper_onnx")
        self.assertFalse(res.get("is_fallback", True))

    def test_local_tts_empty_text(self):
        """TC-L03: Kiểm tra xử lý an toàn khi đầu vào rỗng."""
        res = self.engine.synthesize("   ")
        self.assertIsNone(res["audio_path"])
        self.assertEqual(res["cleaned_text"], "")
        self.assertEqual(res["engine"], "none")

    def test_text_to_speech_local_mode(self):
        """TC-L04: Kiểm tra TextToSpeech hoạt động ở chế độ thuần Offline trong thư mục tạm (cô lập)."""
        out_file = self.tmp_root / "test_unit_tts_local.wav"

        def fake_piper(_txt, target_path, pre_normalized=False):
            Path(target_path).write_bytes(b"RIFF" + b"\x00" * 1024)
            return True

        with patch.object(self.tts.local_engine, "_check_piper_availability", return_value=True), \
             patch.object(self.tts.local_engine, "synthesize_piper", side_effect=fake_piper):
            res = self.tts.synthesize("Xin chào công dân", output_path=out_file)
        self.assertIsNotNone(res["audio_path"])
        self.assertTrue(Path(res["audio_path"]).exists())
        self.assertEqual(res.get("engine"), "piper_onnx")

    def test_hybrid_auto_switch_on_edge_failure(self):
        """TC-L05: Kiểm tra cơ chế Hybrid gọi Edge thật (mock Communicate lỗi mạng) rồi tự chuyển sang Local TTS."""
        hybrid_tts = TextToSpeech(engine_mode="hybrid")
        out_file = self.tmp_root / "test_unit_hybrid_fallback.mp3"
        dummy_last = self.tmp_root / "last_tts.mp3"
        local_wav = self.tmp_root / "test_unit_hybrid_fallback.wav"
        local_wav.write_bytes(b"RIFF" + b"\x00" * 1000)

        edge_attempts = 0

        class BrokenCommunicate:
            def __init__(self, text, voice, rate, pitch):
                pass

            async def save(self, _path):
                nonlocal edge_attempts
                edge_attempts += 1
                raise ConnectionResetError("Simulated socket reset")

        mock_local_res = {
            "audio_path": local_wav,
            "cleaned_text": "Câu hỏi thử nghiệm chuyển mạch.",
            "latency_sec": 0.15,
            "engine": "piper_onnx",
        }

        with patch.object(tts_mod, "DEFAULT_TTS_AUDIO", dummy_last), \
             patch("edge_tts.Communicate", side_effect=BrokenCommunicate), \
             patch.object(hybrid_tts.local_engine, "synthesize", return_value=mock_local_res) as mock_local:
            res = hybrid_tts.synthesize("Câu hỏi thử nghiệm chuyển mạch.", output_path=out_file, fallback_on_error=True)

        self.assertGreaterEqual(edge_attempts, 1)
        mock_local.assert_called_once()
        self.assertTrue(res.get("is_fallback", False))
        self.assertEqual(res["audio_path"], local_wav)
        self.assertEqual(res["engine"], "piper_onnx")

    def test_offline_chime_generation(self):
        """TC-L06: Kiểm tra tạo âm báo Chime 24kHz bằng thư viện chuẩn wave + math."""
        out_file = self.tmp_root / "test_unit_chime.wav"
        chime_path = generate_offline_chime(out_file)
        self.assertTrue(chime_path.exists())
        self.assertGreater(chime_path.stat().st_size, 1000)

    def test_local_tts_chime_fallback_when_no_speech_engine(self):
        """TC-L07: Kiểm tra tiêm lỗi cả Piper và SAPI -> LocalTTSEngine mới hạ cấp về offline_chime."""
        engine = LocalTTSEngine()
        engine.sapi_available = False
        out_file = self.tmp_root / "fallback_only.wav"
        with patch.object(engine, "_check_piper_availability", return_value=False):
            res = engine.synthesize("Kiểm tra fallback khi mất cả hai engine.", output_path=out_file)
        self.assertEqual(res["engine"], "offline_chime")
        self.assertTrue(Path(res["audio_path"]).exists())
        self.assertGreater(Path(res["audio_path"]).stat().st_size, 1000)

    def test_local_tts_wav_cache_avoids_resynthesis(self):
        """TC-L08: Kiểm tra bộ nhớ đệm WAV LRU không gọi lại PiperVoice với câu lặp lại."""
        class FakePiperVoice:
            def __init__(self):
                self.calls = 0

            def synthesize_wav(self, text, wav_file):
                self.calls += 1
                wav_file.setnchannels(1)
                wav_file.setsampwidth(2)
                wav_file.setframerate(22050)
                wav_file.writeframes(b"\x00\x00" * 1000)

        engine = LocalTTSEngine()
        fake_voice = FakePiperVoice()
        engine._piper_voice = fake_voice

        out1 = self.tmp_root / "cache_1.wav"
        out2 = self.tmp_root / "cache_2.wav"
        self.assertTrue(engine.synthesize_piper("Xin chào công dân", out1))
        self.assertTrue(engine.synthesize_piper("Xin chào công dân", out2))
        self.assertEqual(fake_voice.calls, 1)
        self.assertEqual(out1.read_bytes(), out2.read_bytes())

    def test_local_tts_unique_paths_pre_normalized_and_long_cache(self):
        """TC-L09: Kiểm tra chống trùng tên file trong <1ms, cờ pre_normalized, và cache tới 512 ký tự."""
        import src.audio.local_tts as local_tts_mod

        class FakePiperVoice:
            def __init__(self):
                self.calls = 0

            def synthesize_wav(self, text, wav_file):
                self.calls += 1
                wav_file.setnchannels(1)
                wav_file.setsampwidth(2)
                wav_file.setframerate(22050)
                wav_file.writeframes(b"\x01\x00" * 800)

        engine = LocalTTSEngine()
        fake_voice = FakePiperVoice()
        engine._piper_voice = fake_voice
        long_text = (
            "Công dân từ đủ mười bốn tuổi trở lên thực hiện thủ tục cấp mới thẻ căn cước tại cơ quan công an "
            "hoặc nộp trực tuyến qua Cổng dịch vụ công quốc gia, thời hạn giải quyết bảy ngày làm việc."
        )
        self.assertGreater(len(long_text), 170)

        with patch.object(local_tts_mod, "DATA_DIR", self.tmp_root), \
             patch.object(engine, "_check_piper_availability", return_value=True), \
             patch.object(local_tts_mod, "cleanup_tts_cache", return_value=0):
            r1 = engine.synthesize(long_text, output_path=None, pre_normalized=True)
            r2 = engine.synthesize(long_text, output_path=None, pre_normalized=True)

            self.assertEqual(fake_voice.calls, 1)
            self.assertNotEqual(r1["audio_path"], r2["audio_path"])
            self.assertTrue(Path(r1["audio_path"]).exists())
            self.assertTrue(Path(r2["audio_path"]).exists())
            self.assertEqual(Path(r1["audio_path"]).parent, self.tmp_root)


if __name__ == "__main__":
    unittest.main()
