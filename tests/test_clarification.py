"""
Bộ kiểm thử Tự động cho Giai đoạn 2: Phát hiện Mơ hồ & Hỏi lại Làm rõ (AmbiguityDetector).
Kiểm tra:
  1. Phát hiện câu hỏi thiếu thực thể thủ tục ("Làm cái này bao nhiêu tiền?").
  2. Phát hiện câu hỏi thủ tục đa nghĩa ("Thủ tục cấp đổi").
  3. Câu hỏi rõ ràng ("Làm thẻ căn cước") được cho qua ngay, không hỏi lại.
  4. Ngữ cảnh đã ghim trong SessionState miễn trừ việc hỏi lại cho các câu tiếp nối.
  5. Tái cấu trúc truy vấn hoàn chỉnh (Query Reconstruction) sau khi người dùng làm rõ.
  6. Phân tích độ phân tán vector (Vector Entropy Check).
"""
import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock

PROTOTYPE_DIR = Path(__file__).resolve().parent.parent
if str(PROTOTYPE_DIR) not in sys.path:
    sys.path.append(str(PROTOTYPE_DIR))

from src.rag.dialogue_manager import DialogueSession
from src.rag.ambiguity_detector import AmbiguityDetector, AmbiguityResult


class TestAmbiguityClarification(unittest.TestCase):

    def setUp(self):
        self.detector = AmbiguityDetector()
        self.session = DialogueSession(track_id=1)

    def test_1_detect_missing_procedure_fee(self):
        """Kiểm tra nhận diện câu hỏi chi phí chung chung không rõ thủ tục."""
        query = "Làm cái này bao nhiêu tiền?"
        res = self.detector.fast_rule_check(query, self.session)
        self.assertTrue(res.is_ambiguous)
        self.assertEqual(res.ambiguity_type, "missing_procedure")
        self.assertIn("procedure_name", res.missing_slots)
        self.assertIsNotNone(res.clarification_prompt)
        self.assertIn("Thẻ Căn cước", res.suggested_options)
        self.assertLessEqual(len(res.suggested_options), 3, "Chỉ gợi ý tối đa 3 lựa chọn theo Voice UI!")

    def test_2_detect_polysemous_procedure(self):
        """Kiểm tra nhận diện câu hỏi thủ tục cấp đổi chung chung."""
        query = "Thủ tục cấp đổi cần những gì?"
        res = self.detector.fast_rule_check(query, self.session)
        self.assertTrue(res.is_ambiguous)
        self.assertEqual(res.ambiguity_type, "polysemous")
        self.assertIn("Thẻ Căn cước", res.suggested_options)
        self.assertIn("Giấy phép lái xe", res.suggested_options)

    def test_3_clear_procedure_not_ambiguous(self):
        """Kiểm tra câu hỏi đã có tên thủ tục rõ ràng thì không bị chặn hỏi lại."""
        query = "Làm thẻ căn cước cho trẻ dưới 14 tuổi cần những giấy tờ gì?"
        res = self.detector.fast_rule_check(query, self.session)
        self.assertFalse(res.is_ambiguous, "Câu hỏi đầy đủ không được coi là mơ hồ!")
        self.assertEqual(self.session.slots.procedure_name, "Thẻ Căn cước")

    def test_4_session_context_exempts_ambiguity(self):
        """Kiểm tra nếu SessionState đã ghim thủ tục trước đó thì câu hỏi ngắn sau đó KHÔNG bị hỏi lại."""
        # Lượt 1: Đã xác định thủ tục Căn cước
        self.session.update_slots(procedure_name="Thẻ Căn cước")

        # Lượt 2: Người dân hỏi cộc lốc: "Hết bao nhiêu tiền?"
        query_2 = "Hết bao nhiêu tiền?"
        res = self.detector.fast_rule_check(query_2, self.session)
        
        # Vì đã có ngữ cảnh Căn cước ghim sẵn, câu này KHÔNG được coi là mơ hồ
        self.assertFalse(res.is_ambiguous, "Ngữ cảnh đã ghim phải miễn trừ việc hỏi lại!")

    def test_5_query_reconstruction(self):
        """Kiểm tra ghép câu hỏi gốc với câu trả lời làm rõ thành truy vấn RAG hoàn chỉnh."""
        original_q = "Làm cái này hết bao nhiêu tiền?"
        clarification_ans = "Căn cước công dân"

        reconstructed = self.detector.reconstruct_query(
            original_raw_query=original_q,
            clarification_answer=clarification_ans,
            session=self.session
        )

        self.assertIn("Thẻ Căn cước", reconstructed)
        self.assertIn("Lệ phí", reconstructed)
        self.assertEqual(self.session.slots.procedure_name, "Thẻ Căn cước")

    def test_6_vector_entropy_check(self):
        """Kiểm tra Lớp 2: Khi điểm vector phân tán sàn sàn nhau giữa nhiều tệp luật."""
        query = "Thời hạn giải quyết là mấy ngày?"
        
        # Giả lập 2 doc từ 2 file khác nhau có điểm sàn sàn nhau
        doc1 = MagicMock()
        doc1.metadata = {"source": "data/thu_tuc_cap_the_can_cuoc.txt"}
        doc2 = MagicMock()
        doc2.metadata = {"source": "data/thu_tuc_dang_ky_tam_tru.txt"}
        
        docs_with_scores = [(doc1, 0.48), (doc2, 0.46)]

        res = self.detector.vector_entropy_check(query, docs_with_scores, self.session)
        self.assertTrue(res.is_ambiguous)
        self.assertEqual(res.ambiguity_type, "polysemous")
        self.assertIn("Thẻ Căn cước", res.suggested_options)
        self.assertIn("Đăng ký Tạm trú", res.suggested_options)

        # Nếu điểm quá thấp (< 0.35 -> câu hỏi OOD như thời tiết/visa), KHÔNG được ép hỏi làm rõ
        res_ood = self.detector.vector_entropy_check(
            "Thời tiết hôm nay thế nào?",
            [(doc1, 0.25), (doc2, 0.24)],
            self.session,
        )
        self.assertFalse(res_ood.is_ambiguous)

    def test_7_dynamic_vector_entropy_and_entity_discovery(self):
        """Lớp 1 & Lớp 2 phải tự động nhận diện thủ tục mới từ KB/metadata mà không cần hard-code."""
        mock_store = MagicMock()
        mock_store.get.return_value = {
            "metadatas": [
                {
                    "source_file": "thu_tuc_cap_phep_xay_dung.txt",
                    "procedure_title": "CẤP GIẤY PHÉP XÂY DỰNG NHÀ Ở RIÊNG LẺ",
                },
                {
                    "source_file": "thu_tuc_cap_lai_the_bao_hiem_y_te.txt",
                    "procedure_title": "CẤP LẠI, CẤP ĐỔI THẺ BẢO HIỂM Y TẾ (BHYT)",
                },
            ]
        }
        dyn_detector = AmbiguityDetector(vector_store=mock_store)

        # Lớp 1 tự học tên thủ tục mới & từ viết tắt (BHYT)
        ent_xd = dyn_detector.extract_procedure_entity("Xin giấy phép xây dựng cần hồ sơ gì?")
        self.assertIsNotNone(ent_xd)
        self.assertIn("xây dựng", ent_xd.lower())

        ent_bhyt = dyn_detector.extract_procedure_entity("Cấp lại thẻ BHYT mất bao lâu?")
        self.assertIsNotNone(ent_bhyt)
        self.assertIn("bảo hiểm y tế", ent_bhyt.lower())

        res_l1 = dyn_detector.fast_rule_check("Xin giấy phép xây dựng mất bao lâu?", self.session)
        self.assertFalse(res_l1.is_ambiguous)
        self.assertIsNotNone(self.session.slots.procedure_name)

        # Lớp 2 tự động hiển thị đúng tên 2 thủ tục mới (không rơi về fallback Tạm trú/Căn cước)
        fresh_session = DialogueSession(track_id=88)
        doc_a = MagicMock()
        doc_a.metadata = {
            "source_file": "thu_tuc_cap_phep_xay_dung.txt",
            "procedure_title": "CẤP GIẤY PHÉP XÂY DỰNG NHÀ Ở RIÊNG LẺ",
        }
        doc_b = MagicMock()
        doc_b.metadata = {
            "source_file": "thu_tuc_dang_ky_ho_kinh_doanh.txt",
            "procedure_title": "ĐĂNG KÝ THÀNH LẬP HỘ KINH DOANH",
        }
        res_l2 = dyn_detector.vector_entropy_check(
            "Thủ tục này nộp hồ sơ mấy ngày?",
            [(doc_a, 0.50), (doc_b, 0.47)],
            fresh_session,
        )
        self.assertTrue(res_l2.is_ambiguous)
        opts_joined = " | ".join(res_l2.suggested_options).lower()
        self.assertIn("xây dựng", opts_joined)
        self.assertIn("hộ kinh doanh", opts_joined)
        self.assertNotIn("căn cước", opts_joined)


if __name__ == "__main__":
    unittest.main()
