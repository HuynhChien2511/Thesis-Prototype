"""
Kiểm thử Unit Test Chuyên sâu cho Phân hệ RAG & Quản lý Tri thức Pháp luật (8 bài test).
Bao gồm:
  1. Bộ lọc ngưỡng tương đồng nghiêm ngặt (Similarity Threshold = 0.55 Rejection).
  2. Tiếp nhận và trích dẫn tài liệu khi khoảng cách Cosine <= 0.55.
  3. Phân loại câu hỏi hành chính công vs câu hỏi đời thường (is_admin_procedure_query).
  4. Cơ chế gắn tiêu đề Contextual Header Prepension (Chống 'Lost in Chunking' - Điểm nghẽn 3).
  5. Khả năng nhận diện câu hỏi tiếng Việt không dấu (Accentless Vietnamese).
  6. Xử lý an toàn câu hỏi chứa ký tự đặc biệt, dấu ngoặc, dấu nháy.
  7. Ràng buộc các quy tắc đạo đức & chống bịa đặt trong ADMIN_RAG_SYSTEM_PROMPT.
  8. Kích hoạt Web Search Fallback khi tri thức nội bộ không tìm thấy dữ liệu.
"""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch, MagicMock

PROTOTYPE_DIR = Path(__file__).resolve().parent.parent
if str(PROTOTYPE_DIR) not in sys.path:
    sys.path.append(str(PROTOTYPE_DIR))

from langchain_core.documents import Document

from src.rag.ingest import split_administrative_documents
from src.rag.retriever import (
    AdministrativeRAG,
    is_admin_procedure_query,
    ADMIN_RAG_SYSTEM_PROMPT
)


class TestRAGAdvanced(unittest.TestCase):
    """Bộ kiểm thử nâng cao cho Não bộ RAG và Vector Store (cô lập khỏi .env và vector_db/ trên đĩa)."""

    @staticmethod
    def _make_isolated_rag(**kwargs) -> AdministrativeRAG:
        with patch("src.rag.retriever.get_embedding_model"), \
             patch("src.rag.retriever.Chroma"), \
             patch("src.rag.retriever.get_llm_model"):
            return AdministrativeRAG(**kwargs)

    def test_1_similarity_threshold_rejection(self):
        """1. Kiểm tra tài liệu có điểm tương đồng < 0.55 bị từ chối (không nhận vơ)."""
        rag = self._make_isolated_rag(similarity_threshold=0.55)
        mock_doc = MagicMock()
        mock_doc.page_content = "Nội dung không liên quan"
        mock_doc.metadata = {"source_file": "Luật Hôn nhân.txt"}

        # Điểm relevance score 0.35 < 0.55 -> Bị từ chối
        with patch.object(rag.vector_store, "similarity_search_with_relevance_scores", return_value=[(mock_doc, 0.35)]), \
             patch.object(rag, "enable_web_search", False):
            res = rag.query("Làm thẻ căn cước ở đâu?")
            self.assertFalse(res["found_in_docs"])
            self.assertIn("chưa có quy định cụ thể", res["answer"].lower())

    def test_2_similarity_threshold_acceptance(self):
        """2. Kiểm tra giữ tài liệu >= 0.55 và loại bỏ triệt để tài liệu nhiễu < 0.55 khỏi nguồn lẫn context LLM."""
        rag = self._make_isolated_rag(similarity_threshold=0.55)
        mock_doc = MagicMock()
        mock_doc.page_content = "Điều 10. Lệ phí cấp mới căn cước được miễn hoàn toàn."
        mock_doc.metadata = {"source_file": "Thông tư 73/2024/TT-BTC.txt"}

        noise_doc = MagicMock()
        noise_doc.page_content = "ĐOẠN NHIỄU ĐIỂM THẤP KHÔNG ĐƯỢC LỌT VÀO PROMPT."
        noise_doc.metadata = {"source_file": "Tai_lieu_nhieu.txt"}

        rag.chain = MagicMock()
        rag.chain.invoke.return_value = "Cấp mới căn cước được miễn phí. Căn cứ: Thông tư 73/2024/TT-BTC"

        with patch.object(rag.vector_store, "similarity_search_with_relevance_scores", return_value=[(mock_doc, 0.85), (noise_doc, 0.35)]):
            res = rag.query("Lệ phí làm căn cước?")
            self.assertTrue(res["found_in_docs"])
            self.assertEqual(res["source_type"], "local")
            self.assertEqual(res["sources"], ["Thông tư 73/2024/TT-BTC.txt"])
            ctx_sent = rag.chain.invoke.call_args[0][0]["context"]
            self.assertIn("Điều 10.", ctx_sent)
            self.assertNotIn("ĐOẠN NHIỄU ĐIỂM THẤP", ctx_sent)

    def test_3_is_admin_procedure_query_detection(self):
        """3. Kiểm tra hàm phân loại câu hỏi thủ tục hành chính vs câu hỏi đời thường."""
        self.assertTrue(is_admin_procedure_query("Thủ tục làm hộ chiếu"))
        self.assertTrue(is_admin_procedure_query("Lệ phí trước bạ xe máy"))
        self.assertTrue(is_admin_procedure_query("Đăng ký thường trú cần giấy tờ gì"))
        self.assertFalse(is_admin_procedure_query("Hôm nay ăn cơm với gì ngon?"))
        self.assertFalse(is_admin_procedure_query("Cách nấu bún bò Huế thơm ngon"))

    def test_4_hierarchical_header_prepension_in_chunking(self):
        """4. Kiểm tra split_administrative_documents gắn tiêu đề thủ tục vào từng chunk Điều luật (Điểm nghẽn 3)."""
        raw_doc = Document(
            page_content=(
                "QUY ĐỊNH THỦ TỤC HÀNH CHÍNH: Cấp đổi Giấy phép lái xe\n"
                "Điều 1. Phạm vi điều chỉnh.\nNghị định này quy định về cấp đổi giấy phép lái xe cơ giới.\n"
                "Điều 2. Đối tượng áp dụng.\nÁp dụng cho mọi công dân có giấy phép lái xe còn hoặc hết hạn."
            ),
            metadata={"source_file": "thu_tuc_cap_doi_giay_phep_lai_xe.txt"},
        )
        with patch("src.rag.ingest.CHUNK_SIZE", 160), patch("src.rag.ingest.CHUNK_OVERLAP", 0):
            chunks = split_administrative_documents([raw_doc])
        self.assertEqual(len(chunks), 2)
        for chunk in chunks:
            self.assertEqual(chunk.metadata.get("procedure_title"), "Cấp đổi Giấy phép lái xe")
        self.assertIn("Cấp đổi Giấy phép lái xe", chunks[0].page_content)
        self.assertTrue(chunks[1].page_content.startswith("[THỦ TỤC: Cấp đổi Giấy phép lái xe]\nĐiều 2."))

        # Kiểm tra file thật có dòng 2 "(Ban hành kèm theo ...)" và đánh số "1. " / "2. " -> giữ căn cứ pháp lý trên mọi chunk
        law_doc = Document(
            page_content=(
                "QUY ĐỊNH THỦ TỤC HÀNH CHÍNH: ĐĂNG KÝ TẠM TRÚ\n"
                "(Ban hành kèm theo Luật Cư trú số 68/2020/QH14)\n"
                "1. Người dân cần nộp bản sao giấy tờ chứng minh chỗ ở hợp pháp tại công an cấp xã.\n"
                "2. Thời hạn giải quyết trong 03 ngày làm việc kể từ ngày nhận đủ hồ sơ hợp lệ."
            ),
            metadata={"source_file": "thu_tuc_dang_ky_tam_tru.txt"},
        )
        with patch("src.rag.ingest.CHUNK_SIZE", 170), patch("src.rag.ingest.CHUNK_OVERLAP", 0):
            law_chunks = split_administrative_documents([law_doc])
        self.assertGreaterEqual(len(law_chunks), 2)
        for ch in law_chunks:
            self.assertEqual(ch.metadata.get("legal_basis"), "(Ban hành kèm theo Luật Cư trú số 68/2020/QH14)")
            self.assertIn("Luật Cư trú số 68/2020/QH14", ch.page_content)

    def test_5_accentless_vietnamese_query_handling(self):
        """5. Kiểm tra câu hỏi thủ tục tiếng Việt không dấu vẫn trích xuất chính xác tên thủ tục vào SessionSlots."""
        from src.rag.dialogue_manager import SessionSlots
        slots = SessionSlots()
        # Câu hỏi hoàn toàn không dấu
        slots.update_from_query("cap doi giay phep lai xe het bao nhieu tien")
        self.assertEqual(slots.procedure_name, "cấp đổi giấy phép lái xe")

    def test_6_query_with_special_characters_and_punctuation(self):
        """6. Kiểm tra xử lý an toàn câu hỏi chứa dấu nháy, ngoặc đơn, gạch chéo không bị lỗi SQL/Regex."""
        rag = self._make_isolated_rag()
        complex_query = "Thủ tục cấp hộ chiếu (online) qua cổng 'dichvucong.gov.vn' & 'bocongan.gov.vn'?"
        # Mock vector search
        with patch.object(rag.vector_store, "similarity_search_with_relevance_scores", return_value=[]), \
             patch.object(rag, "enable_web_search", False):
            res = rag.query(complex_query)
            self.assertIsNotNone(res["answer"])
            self.assertFalse(res["found_in_docs"])

    def test_7_rag_system_prompt_core_rules(self):
        """7. Kiểm tra System Prompt chứa đầy đủ 4 nguyên tắc cốt lõi: không bịa đặt, súc tích, trích dẫn."""
        self.assertIn("CHỈ ĐƯỢC PHÉP TRẢ LỜI DỰA TRÊN [NGỮ CẢNH TÀI LIỆU]", ADMIN_RAG_SYSTEM_PROMPT)
        self.assertIn("Tuyệt đối không tự bịa đặt", ADMIN_RAG_SYSTEM_PROMPT)
        self.assertIn("dichvucong.gov.vn", ADMIN_RAG_SYSTEM_PROMPT)
        self.assertIn("TRÍCH DẪN NGUỒN", ADMIN_RAG_SYSTEM_PROMPT)

    def test_8_web_search_fallback_trigger_on_empty_docs(self):
        """8. Kiểm tra khi CSDL nội bộ không có thì tự động kích hoạt Web Search Fallback."""
        rag = self._make_isolated_rag()
        rag.enable_web_search = True
        mock_results = [{"url": "https://nchmf.gov.vn", "title": "Thời tiết", "content": "Thời tiết hôm nay 28 độ C"}]
        mock_web_chain = MagicMock()
        mock_web_chain.invoke.return_value = "Dự báo thời tiết hôm nay là 28 độ C tại khu vực miền Trung."
        rag.web_chain = mock_web_chain

        with patch.object(rag.vector_store, "similarity_search_with_relevance_scores", return_value=[]), \
             patch.object(rag.web_searcher, "is_configured", return_value=True), \
             patch.object(rag.web_searcher, "search", return_value={"success": True, "results": mock_results, "sources": ["https://dichvucong.gov.vn"]}):
            res = rag.query("Quy định thủ tục cấp hộ chiếu cho người định cư nước ngoài?")
            self.assertEqual(res["source_type"], "web")
            self.assertTrue(res["warning_issued"])

    def test_9_query_stream_yields_tokens_and_finalizes_metadata(self):
        """9. Kiểm tra query_stream dùng chain.stream trả về token tăng dần và tổng hợp metadata chuẩn."""
        rag = self._make_isolated_rag(similarity_threshold=0.55)
        mock_doc = MagicMock()
        mock_doc.page_content = "Điều 5. Lệ phí cấp mới căn cước được miễn hoàn toàn."
        mock_doc.metadata = {"source_file": "Thông tư 73/2024/TT-BTC.txt"}

        rag.chain = MagicMock()
        rag.chain.stream.return_value = iter([
            "Cấp mới thẻ căn cước ",
            "lần đầu được miễn lệ phí. ",
            "Căn cứ Thông tư 73/2024/TT-BTC.",
        ])

        with patch.object(rag.vector_store, "similarity_search_with_relevance_scores", return_value=[(mock_doc, 0.88)]):
            prep = rag.query_stream("Lệ phí cấp mới căn cước là bao nhiêu?")
            self.assertTrue(prep["is_stream"])
            tokens = list(prep["token_stream"]())
            self.assertEqual(len(tokens), 3)
            final_res = prep["finalize"]()
            self.assertTrue(final_res["found_in_docs"])
            self.assertEqual(final_res["source_type"], "local")
            self.assertIn("Thông tư 73/2024/TT-BTC.txt", final_res["sources"])
            self.assertIn("miễn lệ phí", final_res["answer"])

    def test_10_chroma_uses_explicit_cosine_space(self):
        """10. Kiểm tra cả ingest.build_vector_store() và AdministrativeRAG() đều cấu hình tường minh hnsw:space=cosine."""
        from src.rag import ingest as ingest_mod

        with patch("src.rag.retriever.get_embedding_model"), \
             patch("src.rag.retriever.Chroma") as mock_ret_chroma, \
             patch("src.rag.retriever.get_llm_model"):
            AdministrativeRAG(similarity_threshold=0.70)
            self.assertEqual(
                mock_ret_chroma.call_args.kwargs.get("collection_metadata"),
                {"hnsw:space": "cosine"},
            )

        sample_doc = Document(
            page_content="QUY ĐỊNH THỦ TỤC HÀNH CHÍNH: TEST\nĐiều 1. Nội dung.",
            metadata={"source_file": "thu_tuc_test.txt"},
        )
        with patch.object(ingest_mod, "load_all_documents", return_value=[sample_doc]), \
             patch.object(ingest_mod, "get_embedding_model"), \
             patch.object(ingest_mod.Chroma, "from_documents") as mock_from_docs, \
             patch.object(ingest_mod, "VECTOR_DB_DIR", Path("nonexistent_test_vec_db_dir")):
            ingest_mod.build_vector_store()
            self.assertEqual(
                mock_from_docs.call_args.kwargs.get("collection_metadata"),
                {"hnsw:space": "cosine"},
            )

    def test_11_local_fast_path_hits_indomain_and_defers_ood_and_unseen_codes(self):
        """11. Kiểm tra Local Fast-Path tăng tốc câu hỏi rõ ràng nhưng vẫn đẩy OOD/mã lạ về Dense Retrieval."""
        from src.rag.retriever import BM25Lite, _LocalFastIndex

        docs = [
            Document(
                page_content="[THỦ TỤC: CẤP THẺ CĂN CƯỚC]\n(Ban hành kèm theo Luật Căn cước số 26/2023/QH15)\nĐiều 1. Đối tượng.\nCông dân từ đủ 14 tuổi trở lên bắt buộc làm thẻ căn cước.",
                metadata={"source_file": "thu_tuc_cap_the_can_cuoc.txt"},
            ),
            Document(
                page_content="[THỦ TỤC: CẤP THẺ CĂN CƯỚC]\n(Ban hành kèm theo Luật Căn cước số 26/2023/QH15)\nĐiều 5. Lệ phí thực hiện.\nMiễn lệ phí cấp lần đầu; thu lệ phí theo biểu mức Bộ Tài chính khi cấp lại.",
                metadata={"source_file": "thu_tuc_cap_the_can_cuoc.txt"},
            ),
            Document(
                page_content="[THỦ TỤC: ĐĂNG KÝ TẠM TRÚ]\n(Ban hành kèm theo Luật Cư trú số 68/2020/QH14)\nĐiều 4. Thời hạn giải quyết.\nTrong thời hạn 03 ngày làm việc kể từ ngày nhận đủ hồ sơ hợp lệ.",
                metadata={"source_file": "thu_tuc_dang_ky_tam_tru.txt"},
            ),
            Document(
                page_content="[THỦ TỤC: ĐĂNG KÝ KẾT HÔN TRONG NƯỚC]\n(Ban hành kèm theo Luật Hộ tịch số 60/2014/QH13)\nĐiều 2. Giấy tờ phải nộp.\nTờ khai đăng ký kết hôn và Giấy xác nhận tình trạng hôn nhân.",
                metadata={"source_file": "thu_tuc_dang_ky_ket_hon.txt"},
            ),
            Document(
                page_content="[THỦ TỤC: CẤP HỘ CHIẾU PHỔ THÔNG TRONG NƯỚC]\n(Ban hành kèm theo Luật Xuất cảnh số 49/2019/QH14)\nĐiều 5. Lệ phí.\nNộp trực tuyến là 160.000 đồng/cuốn.",
                metadata={"source_file": "thu_tuc_cap_ho_chieu.txt"},
            ),
        ]
        # Bổ sung đủ >= 10 chunks giả lập CSDL thực tế
        for i in range(6):
            docs.append(
                Document(
                    page_content=f"[THỦ TỤC: ĐĂNG KÝ KHAI SINH]\nĐiều {i+1}. Nội dung bổ sung {i}.",
                    metadata={"source_file": "thu_tuc_dang_ky_khai_sinh.txt"},
                )
            )

        bm25 = BM25Lite(docs)
        fast_idx = _LocalFastIndex(docs)

        # In-domain rõ ràng -> fast-path khớp đúng chunk Điều luật
        hit_fee = fast_idx.try_retrieve("Lệ phí cấp lại thẻ căn cước là bao nhiêu?", bm25=bm25, k=3)
        self.assertIsNotNone(hit_fee)
        top_doc, top_score = hit_fee[0][0]
        self.assertIn("Điều 5.", top_doc.page_content)
        self.assertGreaterEqual(top_score, 0.80)

        # Chịu lỗi STT 1 chữ ('gìn' ~ 'gì') và đồng âm Bắc Bộ ('tạm chú mít' ~ 'tạm trú mất')
        hit_stt = fast_idx.try_retrieve("Hồ sơ đăng ký kết hôn gồm những giấy tờ gìn.", bm25=bm25, k=3)
        self.assertIsNotNone(hit_stt)
        self.assertEqual(hit_stt[0][0][0].metadata["source_file"], "thu_tuc_dang_ky_ket_hon.txt")

        hit_tam_chu = fast_idx.try_retrieve("Đăng ký tạm chú mít bao lâu?", bm25=bm25, k=3)
        self.assertIsNotNone(hit_tam_chu)
        self.assertEqual(hit_tam_chu[0][0][0].metadata["source_file"], "thu_tuc_dang_ky_tam_tru.txt")
        self.assertIn("03 ngày", hit_tam_chu[0][0][0].page_content)

        # Mã văn bản lạ -> phải trả None để fallback về Dense Retrieval
        self.assertIsNone(
            fast_idx.try_retrieve("Thông tư 73/2024/TT-BTC quy định gì về lệ phí căn cước?", bm25=bm25, k=3)
        )
        # Câu hỏi OOD hoặc đối tượng ngoài phạm vi -> phải trả None
        self.assertIsNone(fast_idx.try_retrieve("Làm thẻ căn cước cho chó được không?", bm25=bm25, k=3))
        self.assertIsNone(fast_idx.try_retrieve("Thủ tục ly hôn đơn phương cần giấy tờ gì?", bm25=bm25, k=3))
        self.assertIsNone(fast_idx.try_retrieve("Quy định thủ tục cấp hộ chiếu cho người định cư nước ngoài?", bm25=bm25, k=3))

    def test_12_thinking_config_error_triggers_clean_stream_retry(self):
        """12. Kiểm tra lỗi tham số thinking ở chunk đầu stream tự hạ cấu hình an toàn và thử lại không mất câu trả lời."""
        rag = self._make_isolated_rag(similarity_threshold=0.55)
        mock_doc = Document(
            page_content="Điều 4. Thời hạn giải quyết đăng ký tạm trú là 03 ngày làm việc.",
            metadata={"source_file": "thu_tuc_dang_ky_tam_tru.txt"},
        )
        rag.llm = type("DummyLLM", (), {"thinking_budget": 0, "reasoning_effort": None})()

        class FlakyChain:
            def __init__(self):
                self.calls = 0

            def stream(self, inputs):
                self.calls += 1
                if self.calls == 1:
                    raise ValueError("400 INVALID_ARGUMENT: thinking_budget is not supported for this model")
                yield "Thời hạn là 03 ngày làm việc. "
                yield "Căn cứ Luật Cư trú, Điều 4."

        rag.chain = FlakyChain()
        with patch.object(rag.vector_store, "similarity_search_with_relevance_scores", return_value=[(mock_doc, 0.90)]):
            prep = rag.query_stream("Đăng ký tạm trú mất bao lâu?")
            text = "".join(prep["token_stream"]())
            res = prep["finalize"]()

        self.assertIn("03 ngày làm việc", text)
        self.assertTrue(res["found_in_docs"])
        self.assertIsNone(rag.llm.thinking_budget)
        self.assertEqual(rag.chain.calls, 2)

    def test_13_local_fast_index_auto_discovers_new_procedures_and_unblocks_ood(self):
        """13. _LocalFastIndex tự học thủ tục mới từ KB và tự gỡ các cụm từ đã được phủ khỏi OOD guard."""
        from src.rag.retriever import BM25Lite, _LocalFastIndex

        docs = [
            Document(
                page_content=(
                    "[THỦ TỤC: ĐĂNG KÝ THÀNH LẬP HỘ KINH DOANH]\n"
                    "Điều 4. Thời hạn giải quyết là 03 ngày làm việc kể từ ngày nhận đủ hồ sơ hợp lệ."
                ),
                metadata={
                    "source_file": "thu_tuc_dang_ky_ho_kinh_doanh.txt",
                    "procedure_title": "ĐĂNG KÝ THÀNH LẬP HỘ KINH DOANH",
                },
            ),
            Document(
                page_content=(
                    "[THỦ TỤC: CẤP LẠI, CẤP ĐỔI THẺ BẢO HIỂM Y TẾ (BHYT)]\n"
                    "Điều 5. Lệ phí cấp lại, cấp đổi thẻ BHYT được miễn lệ phí hoàn toàn (0 đồng)."
                ),
                metadata={
                    "source_file": "thu_tuc_cap_lai_the_bao_hiem_y_te.txt",
                    "procedure_title": "CẤP LẠI, CẤP ĐỔI THẺ BẢO HIỂM Y TẾ (BHYT)",
                },
            ),
        ]
        bm25 = BM25Lite(docs)
        fast_idx = _LocalFastIndex(docs)

        # Trước đây 'hộ kinh doanh' & 'bảo hiểm' nằm trong _OOD_GUARD_PHRASES; khi đã ingest KB -> phải tự gỡ
        hit_hkd = fast_idx.try_retrieve("Đăng ký hộ kinh doanh giải quyết bao lâu?", bm25=bm25, k=2)
        self.assertIsNotNone(hit_hkd)
        self.assertEqual(hit_hkd[0][0][0].metadata["source_file"], "thu_tuc_dang_ky_ho_kinh_doanh.txt")

        hit_bhyt = fast_idx.try_retrieve("Lệ phí cấp lại thẻ bảo hiểm y tế bao nhiêu tiền?", bm25=bm25, k=2)
        self.assertIsNotNone(hit_bhyt)
        self.assertEqual(hit_bhyt[0][0][0].metadata["source_file"], "thu_tuc_cap_lai_the_bao_hiem_y_te.txt")

        # Chủ đề chưa hề có trong KB (vd: thời tiết, đăng ký xe) vẫn bị OOD guard chặn bình thường
        self.assertIsNone(fast_idx.try_retrieve("Thủ tục đăng ký xe máy hết bao nhiêu tiền?", bm25=bm25, k=2))
        self.assertIsNone(fast_idx.try_retrieve("Thời tiết hôm nay thế nào?", bm25=bm25, k=2))


if __name__ == "__main__":
    unittest.main()
