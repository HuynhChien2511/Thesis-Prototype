"""
Kiểm thử Tích hợp Pipeline với Hàng rào An toàn Guardrail (Pipeline + Guardrail Integration Tests).
Được tích hợp vào unittest framework để tự động phát hiện và chạy qua 'unittest discover'.

Xác nhận rằng:
1. Khi gặp câu trêu đùa/nói nhảm/lạc đề, Pipeline chặn ngay ở tầng Guardrail (< 5ms),
   hoàn toàn KHÔNG gọi RAG hay Web Search, tiết kiệm 100% tài nguyên mạng.
2. Khi gặp câu hỏi thủ tục hoặc tiện ích, Pipeline chuyển tiếp đầy đủ vào RAG.
3. Không làm rò rỉ bộ nhớ hoặc xung đột với bộ quản lý phiên đa lượt.
"""

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, MagicMock

# Thêm prototype vào sys.path
PROTOTYPE_DIR = Path(__file__).resolve().parent.parent
if str(PROTOTYPE_DIR) not in sys.path:
    sys.path.append(str(PROTOTYPE_DIR))

from src.pipeline import VoiceAgentPipeline


class TestPipelineGuardrailIntegration(unittest.TestCase):
    """Bộ kiểm thử tích hợp Pipeline với Hàng rào An toàn Guardrail."""

    def setUp(self):
        self._tmp_dir = tempfile.TemporaryDirectory(prefix="test_pipe_guard_")
        # Khởi tạo Pipeline ở chế độ cô lập khỏi phần cứng, LLM API & ChromaDB trên đĩa
        with patch("src.pipeline.AudioRecorder"), \
             patch("src.pipeline.SpeechToText"), \
             patch("src.pipeline.VideoCaptureThread"), \
             patch("src.pipeline.ObjectDetector"), \
             patch("src.pipeline.TextToSpeech"), \
             patch("src.rag.retriever.get_embedding_model"), \
             patch("src.rag.retriever.Chroma"), \
             patch("src.rag.retriever.get_llm_model"):
            self.pipeline = VoiceAgentPipeline(
                record_mode="ptt",
                tts_enabled=False,
                vision_enabled=False,
                ros_enabled=False,
                session_db_path=Path(self._tmp_dir.name) / "sessions.sqlite3",
            )

    def tearDown(self):
        self.pipeline.cleanup()
        self._tmp_dir.cleanup()

    def test_1_guardrail_chitchat_bypasses_rag(self):
        """Xác nhận câu hỏi tán gẫu dừng ngay ở Guardrail, không kích hoạt RAG."""
        with patch.object(self.pipeline.rag, "query") as mock_rag:
            res = self.pipeline.process_text("bạn có người yêu chưa", speak=False)
            self.assertEqual(res["source_type"], "guardrail_chitchat")
            self.assertIn("robot", res["answer"].lower())
            mock_rag.assert_not_called()

    def test_2_guardrail_deflection_bypasses_rag(self):
        """Xác nhận câu hỏi ngoài phạm vi (nấu ăn, giải trí) bị từ chối khéo léo, không gọi RAG."""
        with patch.object(self.pipeline.rag, "query") as mock_rag:
            res = self.pipeline.process_text("chỉ tôi cách nấu bún bò Huế", speak=False)
            self.assertEqual(res["source_type"], "guardrail_deflect")
            self.assertIn("chuyên trách", res["answer"].lower())
            mock_rag.assert_not_called()

    def test_3_guardrail_noise_handling(self):
        """Xác nhận tiếng đệm test mic được xử lý bởi Guardrail."""
        with patch.object(self.pipeline.rag, "query") as mock_rag:
            res = self.pipeline.process_text("alo 123", speak=False)
            self.assertEqual(res["source_type"], "guardrail_noise")
            mock_rag.assert_not_called()

    def test_4_guardrail_profanity_blocking(self):
        """Xác nhận ngôn từ xúc phạm bị chặn lập tức với phản hồi cảnh báo văn minh."""
        with patch.object(self.pipeline.rag, "query") as mock_rag:
            res = self.pipeline.process_text("đồ ngu ngốc", speak=False)
            self.assertEqual(res["source_type"], "guardrail_profanity")
            self.assertIn("văn minh", res["answer"].lower())
            mock_rag.assert_not_called()

    def test_5_valid_administrative_query_reaches_rag(self):
        """Xác nhận câu hỏi thủ tục công dân đi xuyên qua Guardrail đến Não bộ RAG."""
        mock_response = {
            "answer": "Để làm căn cước công dân cần mang theo giấy hẹn hoặc mã định danh...",
            "sources": ["Luật Căn cước 2023"],
            "source_type": "local",
            "found_in_docs": True,
            "warning_issued": False,
            "latency": {"total_sec": 0.05, "search_sec": 0.02, "llm_sec": 0.03}
        }
        with patch.object(self.pipeline.rag, "query", return_value=mock_response) as mock_rag:
            res = self.pipeline.process_text("Làm căn cước công dân cần những giấy tờ gì?", speak=False)
            self.assertEqual(res["source_type"], "local")
            mock_rag.assert_called_once()

    def test_6_refusal_and_unclear_turns_do_not_pollute_session_memory(self):
        """Câu hỏi nhảm/từ chối/chưa rõ nội dung không được ghi vào sliding window hoặc phá slot đã ghim."""
        sess = self.pipeline.dialogue_mgr.get_session(0)
        sess.turns.clear()
        sess.slots.procedure_name = None

        # Lượt 1: câu hỏi hợp lệ -> được ghi vào khung nhớ & ghim thủ tục
        valid_res = {
            "answer": "Lệ phí cấp mới thẻ căn cước được miễn hoàn toàn.",
            "sources": ["thu_tuc_cap_the_can_cuoc.txt"],
            "source_type": "local",
            "found_in_docs": True,
            "warning_issued": False,
            "primary_procedure": "Thẻ Căn cước",
            "latency": {"total_sec": 0.05},
        }
        with patch.object(self.pipeline.rag, "query", return_value=valid_res):
            self.pipeline.process_text("Làm căn cước công dân hết bao nhiêu tiền?", speak=False)

        self.assertEqual(len(sess.turns), 1)
        pinned_before = sess.slots.procedure_name

        # Lượt 2: câu test mic mở rộng -> chặn ngay ở Guardrail, không gọi RAG & không ghi memory
        with patch.object(self.pipeline.rag, "query") as mock_rag:
            r_noise = self.pipeline.process_text("alo alo 123456", speak=False)
            self.assertEqual(r_noise["source_type"], "guardrail_noise")
            mock_rag.assert_not_called()
        self.assertEqual(len(sess.turns), 1)

        # Lượt 3–5: refusal, clarification từ web fallback, và local abstention -> KHÔNG đẩy vào sess.turns
        for resp_override, q_bad in [
            (
                {
                    "answer": "Hiện tại trong cơ sở dữ liệu nội bộ chưa có quy định cụ thể về vấn đề này.",
                    "sources": [],
                    "source_type": "refusal",
                    "found_in_docs": False,
                    "warning_issued": False,
                    "latency": {"total_sec": 0.05},
                },
                "Thủ tục xin visa sao Hỏa?",
            ),
            (
                {
                    "answer": "Dạ, hệ thống chưa nhận diện rõ nội dung câu hỏi của anh/chị. Anh/chị vui lòng cung cấp cụ thể tên thủ tục.",
                    "sources": [],
                    "source_type": "clarification",
                    "found_in_docs": False,
                    "warning_issued": False,
                    "latency": {"total_sec": 0.05},
                },
                "xyz abc gì đó không rõ",
            ),
            (
                {
                    "answer": "Hiện tại trong cơ sở dữ liệu nội bộ chưa có quy định cụ thể về vấn đề này.",
                    "sources": ["thu_tuc_cap_the_can_cuoc.txt"],
                    "source_type": "local",
                    "found_in_docs": False,
                    "warning_issued": False,
                    "latency": {"total_sec": 0.05},
                },
                "Làm thẻ căn cước cho chó được không?",
            ),
        ]:
            with patch.object(self.pipeline.rag, "query", return_value=resp_override):
                out = self.pipeline.process_text(q_bad, speak=False)
            self.assertEqual(out["suggested_questions"], [])
            self.assertEqual(len(sess.turns), 1)
            self.assertEqual(sess.slots.procedure_name, pinned_before)

        # Lượt 6: Đổi sang thủ tục khác nhưng bị từ chối -> KHÔNG ghi đè slot đã ghim trước đó
        switch_refusal = {
            "answer": "Hiện tại trong cơ sở dữ liệu nội bộ chưa có quy định cụ thể về vấn đề này.",
            "sources": [],
            "source_type": "refusal",
            "found_in_docs": False,
            "warning_issued": False,
            "latency": {"total_sec": 0.05},
        }
        with patch.object(self.pipeline.rag, "query", return_value=switch_refusal):
            out_switch = self.pipeline.process_text("Đăng ký hộ khẩu mới ở đâu nếu chưa có giấy phép?", speak=False)
        self.assertEqual(out_switch["suggested_questions"], [])
        self.assertEqual(len(sess.turns), 1)
        self.assertEqual(sess.slots.procedure_name, pinned_before)


if __name__ == "__main__":
    unittest.main()
