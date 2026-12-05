"""
Bộ kiểm thử Tự động cho Giai đoạn 3: Tách câu Streaming TTS & Circuit Breaker (Timeout cứng).
Kiểm tra:
  1. Tách câu chuẩn ngữ âm tiếng Việt (SentenceSplitter).
  2. Bảo vệ số tiền (50.000 đồng), số thập phân (1.5 ngày), ngày tháng (15/10/2024).
  3. Gom các câu quá ngắn (< 30 ký tự) để giọng đọc liền mạch.
  4. Cơ chế Circuit Breaker & Fallback an toàn khi mạng lỗi hoặc timeout.
  5. Luồng Sentence-Boundary Streaming TTS (Pipelined Synthesis & First Audio Latency).
"""
import os
import sys
import time
import unittest
import warnings
from pathlib import Path
from unittest.mock import patch, MagicMock

os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

PROTOTYPE_DIR = Path(__file__).resolve().parent.parent
if str(PROTOTYPE_DIR) not in sys.path:
    sys.path.append(str(PROTOTYPE_DIR))

from src.audio.tts import split_sentences, iter_stream_sentences, TextToSpeech


class TestStreamingTTS(unittest.TestCase):

    def test_1_split_standard_sentences(self):
        """Kiểm tra tách câu thông thường theo dấu chấm, than, hỏi."""
        text = "Xin chào Quý công dân. Tôi là robot trợ lý hành chính công! Bạn cần hỗ trợ thủ tục gì hôm nay?"
        sentences = split_sentences(text, min_chars=20)
        self.assertEqual(len(sentences), 3)
        self.assertEqual(sentences[0], "Xin chào Quý công dân.")
        self.assertEqual(sentences[1], "Tôi là robot trợ lý hành chính công!")
        self.assertEqual(sentences[2], "Bạn cần hỗ trợ thủ tục gì hôm nay?")

    def test_2_protect_money_and_decimals(self):
        """Kiểm tra dấu chấm trong số tiền (50.000 đồng) và số thập phân (1.5 ngày) KHÔNG bị ngắt câu nhầm."""
        text = "Lệ phí cấp thẻ căn cước là 50.000 đồng. Thời hạn giải quy định là 1.5 ngày làm việc."
        sentences = split_sentences(text, min_chars=20)
        self.assertEqual(len(sentences), 2)
        self.assertIn("50.000 đồng.", sentences[0])
        self.assertIn("1.5 ngày làm việc.", sentences[1])

    def test_3_merge_short_clauses(self):
        """Kiểm tra các câu quá ngắn được gom vào câu tiếp theo để tránh đọc giật cục."""
        text = "Dạ. Vâng ạ. Thủ tục này được thực hiện tại bộ phận Một cửa cấp huyện."
        sentences = split_sentences(text, min_chars=25)
        # "Dạ." và "Vâng ạ." quá ngắn (< 25 ký tự) nên được gom lại
        self.assertLessEqual(len(sentences), 2)
        self.assertIn("Một cửa cấp huyện.", sentences[-1])

    def test_4_synthesize_error_fallback(self):
        """Kiểm tra synthesize xử lý ngoại lệ mượt mà, trả về audio_path=None thay vì làm sập luồng (Edge-only mode)."""
        tts = TextToSpeech(engine_mode="edge")
        with patch("asyncio.run", side_effect=Exception("Network error")):
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                result = tts.synthesize("Xin chào quý khách")
            self.assertIsNone(result["audio_path"])
            self.assertEqual(result["cleaned_text"], "Xin chào quý khách")
            self.assertGreaterEqual(result["latency_sec"], 0.0)

    def test_5_speak_streaming_pipeline(self):
        """Kiểm tra cơ chế Sentence-Boundary Streaming TTS gối đầu."""
        tts = TextToSpeech(engine_mode="hybrid")
        text = "Thủ tục này được tiếp nhận tại bộ phận Một cửa huyện. Công dân vui lòng mang theo giấy tờ tùy thân hợp lệ. Kết quả sẽ được trả sau khoảng ba ngày làm việc."
        
        callback_mock = MagicMock()
        dummy_file = PROTOTYPE_DIR / "tests" / "test_dummy.mp3"
        dummy_file.write_bytes(b"dummy")

        try:
            with patch.object(tts, "synthesize", return_value={"audio_path": dummy_file, "cleaned_text": "text", "latency_sec": 0.1}) as mock_synth, \
                 patch.object(tts, "play") as mock_play:
                res = tts.speak_streaming(text, on_first_audio_callback=callback_mock, block=True)
                
                # Callback báo TTFA phải được gọi cho câu đầu tiên
                callback_mock.assert_called_once()
                # Phải gọi synthesize cho cả 3 câu
                self.assertEqual(mock_synth.call_count, 3)
                # Phải gọi play 3 lần (câu 1 + 2 câu kế tiếp)
                self.assertEqual(mock_play.call_count, 3)
                self.assertIsNotNone(res["ttfa_sec"])
        finally:
            if dummy_file.exists():
                dummy_file.unlink()

    def test_6_speak_streaming_silent_mode(self):
        """Kiểm tra khi play_audio=False thì speak_streaming không phát âm thanh ra loa ngoài."""
        tts = TextToSpeech(engine_mode="hybrid")
        text = "Câu thứ nhất để thử nghiệm phát âm. Câu thứ hai để thử nghiệm tiếp luồng không tiếng."
        dummy_file = PROTOTYPE_DIR / "tests" / "test_dummy_silent.mp3"
        dummy_file.write_bytes(b"dummy")

        try:
            with patch.object(tts, "synthesize", return_value={"audio_path": dummy_file, "cleaned_text": "text", "latency_sec": 0.1}), \
                 patch.object(tts, "play") as mock_play:
                res = tts.speak_streaming(text, play_audio=False)
                mock_play.assert_not_called()
                self.assertIsNotNone(res["ttfa_sec"])
        finally:
            if dummy_file.exists():
                dummy_file.unlink()

    def test_7_iter_stream_sentences_protects_vietnamese_dots_across_tokens(self):
        """Kiểm tra bóc tách ranh giới câu trực tiếp trên token LLM cắt ngang số tiền/thập phân/TP.HCM."""
        tokens = [
            "Lệ phí tại ",
            "TP.",
            " HCM là 50.",
            "000 đồng (v.",
            "v.). ",
            "Thời gian xử lý là 1.",
            "5 ngày làm việc qua dichvucong.",
            "gov.vn! ",
            "Xin cảm ơn...",
            " Quý khách cần thêm gì không?",
        ]
        sentences = list(iter_stream_sentences(iter(tokens), min_chars=25))
        self.assertEqual(len(sentences), 3)
        self.assertEqual(sentences[0], "Lệ phí tại TP. HCM là 50.000 đồng (v.v.).")
        self.assertNotIn("\\", sentences[0])
        self.assertEqual(sentences[1], "Thời gian xử lý là 1.5 ngày làm việc qua dichvucong.gov.vn!")
        self.assertEqual(sentences[2], "Xin cảm ơn... Quý khách cần thêm gì không?")

    def test_8_speak_from_token_stream_overlap_and_fifo_playback(self):
        """Kiểm tra Token-to-Speech phát câu đầu TRƯỚC khi LLM sinh xong câu cuối và giữ FIFO."""
        tts = TextToSpeech(engine_mode="hybrid")
        dummy_file = PROTOTYPE_DIR / "tests" / "test_dummy_tok_stream.mp3"
        dummy_file.write_bytes(b"dummy")
        stream_done = {"finished": False}
        first_audio_before_end = {"value": False}

        def slow_token_gen():
            chunks = [
                "Thủ tục cấp thẻ căn cước công dân thực hiện tại Một cửa. ",
                "Quý khách vui lòng chuẩn bị bản chính giấy tờ tùy thân. ",
                "Thời gian giải quyết tối đa là bảy ngày làm việc.",
            ]
            for idx, part in enumerate(chunks):
                for tok in part.split(" "):
                    yield tok + " "
                if idx < len(chunks) - 1:
                    time.sleep(0.08)
            stream_done["finished"] = True

        def on_ttfa(val):
            first_audio_before_end["value"] = not stream_done["finished"]

        synthesized_order = []

        def fake_synth(text_clause, *args, **kwargs):
            synthesized_order.append(text_clause)
            return {
                "audio_path": dummy_file,
                "cleaned_text": text_clause,
                "latency_sec": 0.01,
                "is_fallback": False,
            }

        try:
            with patch.object(tts, "synthesize", side_effect=fake_synth), \
                 patch.object(tts, "play") as mock_play:
                res = tts.speak_from_token_stream(
                    slow_token_gen(),
                    on_first_audio_callback=on_ttfa,
                    block=True,
                    play_audio=True,
                )
            self.assertTrue(stream_done["finished"])
            self.assertTrue(first_audio_before_end["value"], "TTFA phải kích hoạt trước khi token cuối cùng sinh xong!")
            self.assertEqual(res["sentences_count"], 3)
            self.assertEqual(mock_play.call_count, 3)
            self.assertFalse(res["is_fallback"])
            self.assertIn("Một cửa.", synthesized_order[0])
            self.assertIn("bảy ngày làm việc.", res["text"])
        finally:
            if dummy_file.exists():
                dummy_file.unlink()

    def test_9_iter_stream_sentences_first_clause_split_and_guards(self):
        """Kiểm tra tách sớm mệnh đề đầu tiên ở dấu phẩy tự nhiên đồng thời bảo vệ danh sách/số/ngoặc."""
        # 1. Tách sớm câu dài tại ranh giới mệnh đề tự nhiên (>= 40 ký tự), không tách ở 'xã,' hay '(...)'
        tokens = [
            "Bạn có thể nộp hồ sơ tại Ủy ban nhân dân cấp xã, phường, ",
            "hoặc nộp trực tuyến qua Cổng dịch vụ công Quốc gia, ",
            "nếu tài khoản VNeID đã định danh mức hai (bao gồm 50,000 đồng nếu có). ",
            "Thời gian xử lý là ba ngày làm việc.",
        ]
        clauses = list(iter_stream_sentences(iter(tokens), min_chars=25, first_clause_min_chars=40))
        self.assertGreaterEqual(len(clauses), 3)
        self.assertTrue(clauses[0].endswith("cấp xã, phường,") is False)
        self.assertIn("Quốc gia,", clauses[0])
        self.assertEqual(clauses[-1], "Thời gian xử lý là ba ngày làm việc.")

        # 2. Không tách ở dấu phẩy trong số có dấu phẩy hoặc trong ngoặc đơn
        paren_tokens = [
            "Thủ tục cấp đổi (áp dụng cho thẻ hỏng, rách, mờ thông tin) hoàn toàn miễn phí. ",
            "Quý khách liên hệ quầy một cửa.",
        ]
        paren_clauses = list(iter_stream_sentences(iter(paren_tokens), min_chars=25, first_clause_min_chars=25))
        self.assertEqual(len(paren_clauses), 2)
        self.assertIn("miễn phí.", paren_clauses[0])

    def test_10_speak_from_token_stream_local_direct_fast_path(self):
        """Kiểm tra chế độ engine_mode='local' gọi thẳng local_engine.synthesize cho cả câu đầu và bỏ qua play khi silent."""
        tts = TextToSpeech(engine_mode="local")
        dummy_wav = PROTOTYPE_DIR / "tests" / "test_dummy_local_fast.wav"
        dummy_wav.write_bytes(b"RIFF" + b"\x00" * 600)
        try:
            def tok_gen():
                yield "Thủ tục này được miễn lệ phí hoàn toàn. Căn cứ Luật Căn cước năm 2023."

            local_res = {
                "audio_path": dummy_wav,
                "cleaned_text": "ok",
                "latency_sec": 0.01,
                "engine": "piper_onnx",
            }
            with patch.object(tts.local_engine, "synthesize", return_value=local_res) as mock_local, \
                 patch.object(tts, "play") as mock_play:
                res = tts.speak_from_token_stream(tok_gen(), play_audio=False)
            self.assertEqual(mock_local.call_count, 2)
            mock_play.assert_not_called()
            self.assertFalse(res["is_fallback"])
            self.assertEqual(res["audio_path"], dummy_wav)
        finally:
            if dummy_wav.exists():
                dummy_wav.unlink()


if __name__ == "__main__":
    unittest.main()
