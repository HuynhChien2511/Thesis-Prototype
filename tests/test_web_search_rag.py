"""
Kiểm thử Unit Test cho Web Search Fallback (`src/rag/web_search.py`)
và Tích hợp Tra cứu Mạng Trong `AdministrativeRAG.query_web_search()` (`src/rag/retriever.py`).
Bao gồm:
  1. Kiểm tra is_configured() phân biệt key rỗng / placeholder / key hợp lệ.
  2. Ưu tiên domain chính thống (`TRUSTED_GOV_DOMAINS`) và tự mở rộng toàn mạng khi kết quả gov rỗng.
  3. Xử lý an toàn lỗi HTTP 401, HTTP 429 và requests.exceptions.Timeout.
  4. Kiểm tra query_web_search() phân loại câu hỏi hành chính vs đời sống/thời tiết & gắn hộp cảnh báo Internet.
"""
import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import requests

PROTOTYPE_DIR = Path(__file__).resolve().parent.parent
if str(PROTOTYPE_DIR) not in sys.path:
    sys.path.append(str(PROTOTYPE_DIR))

from src.rag.web_search import TRUSTED_GOV_DOMAINS, TavilyWebSearch
from src.rag.retriever import AdministrativeRAG


class TestWebSearchAndFallback(unittest.TestCase):
    """Kiểm thử đầy đủ logic TavilyWebSearch và AdministrativeRAG.query_web_search."""

    def test_1_is_configured_validation(self):
        self.assertFalse(TavilyWebSearch(api_key="").is_configured())
        self.assertFalse(TavilyWebSearch(api_key="your_tavily_api_key_here").is_configured())
        self.assertFalse(TavilyWebSearch(api_key="none").is_configured())
        self.assertTrue(TavilyWebSearch(api_key="tvly-valid-key-123").is_configured())

        res = TavilyWebSearch(api_key="").search("thủ tục visa")
        self.assertFalse(res["success"])
        self.assertIn("TAVILY_API_KEY", res["error"])

    def test_2_gov_domain_prioritization_and_broad_fallback(self):
        searcher = TavilyWebSearch(api_key="tvly-test-key")

        # 2A. Có kết quả từ domain chính thống -> chỉ gọi 1 lần có include_domains
        gov_resp = MagicMock(status_code=200)
        gov_resp.json.return_value = {
            "results": [
                {"title": "DVCQG", "url": "https://dichvucong.gov.vn/visa", "content": "Hướng dẫn visa điện tử."},
            ]
        }
        with patch("src.rag.web_search.requests.post", return_value=gov_resp) as mock_post:
            res = searcher.search("Thủ tục xin visa nhập cảnh", prioritize_gov=True)
            self.assertTrue(res["success"])
            self.assertEqual(mock_post.call_count, 1)
            payload1 = mock_post.call_args.kwargs["json"]
            self.assertEqual(payload1["include_domains"], TRUSTED_GOV_DOMAINS)
            self.assertEqual(res["sources"], ["https://dichvucong.gov.vn/visa"])

        # 2B. Lần 1 (gov) trả rỗng -> tự mở rộng sang tìm toàn mạng lần 2 (không include_domains)
        empty_gov = MagicMock(status_code=200)
        empty_gov.json.return_value = {"results": []}
        broad_resp = MagicMock(status_code=200)
        broad_resp.json.return_value = {
            "results": [{"title": "Weather", "url": "https://example.vn/w", "content": "28 độ C, nắng nhẹ."}]
        }
        with patch("src.rag.web_search.requests.post", side_effect=[empty_gov, broad_resp]) as mock_post:
            res2 = searcher.search("Thủ tục ngoại giao đặc biệt", prioritize_gov=True)
            self.assertTrue(res2["success"])
            self.assertEqual(mock_post.call_count, 2)
            self.assertNotIn("include_domains", mock_post.call_args_list[1].kwargs["json"])

    def test_3_http_401_429_and_timeout_error_handling(self):
        searcher = TavilyWebSearch(api_key="tvly-test-key")

        resp_401 = MagicMock(status_code=401)
        with patch("src.rag.web_search.requests.post", return_value=resp_401) as mock_401:
            r401 = searcher.search("thủ tục ngoại giao", prioritize_gov=True)
            self.assertFalse(r401["success"])
            self.assertIn("401", r401["error"])
            self.assertEqual(mock_401.call_count, 1)

        resp_429 = MagicMock(status_code=429)
        with patch("src.rag.web_search.requests.post", return_value=resp_429) as mock_429:
            r429 = searcher.search("thời tiết", prioritize_gov=False)
            self.assertFalse(r429["success"])
            self.assertIn("429", r429["error"])
            self.assertEqual(mock_429.call_count, 1)

        with patch("src.rag.web_search.requests.post", side_effect=requests.exceptions.Timeout("Timed out")) as mock_tmo:
            rtmo = searcher.search("thủ tục ngoài", prioritize_gov=True, timeout=2.5)
            self.assertFalse(rtmo["success"])
            self.assertIn("2.5s", rtmo["error"])
            self.assertEqual(mock_tmo.call_count, 1)

    def test_4_retriever_query_web_search_weather_vs_admin(self):
        with patch("src.rag.retriever.get_embedding_model"), \
             patch("src.rag.retriever.Chroma"), \
             patch("src.rag.retriever.get_llm_model"):
            rag = AdministrativeRAG()

        rag.web_chain = MagicMock()
        rag.web_chain.invoke.return_value = "Nhiệt độ TP.HCM hôm nay 31 độ C."

        with patch.object(
            rag.web_searcher,
            "search",
            return_value={
                "success": True,
                "results": [{"title": "TTKTTV", "url": "https://nchmf.gov.vn", "content": "31 độ C"}],
                "sources": ["https://nchmf.gov.vn"],
                "latency_sec": 0.4,
            },
        ) as mock_search:
            res_weather = rag.query_web_search("Thời tiết hôm nay?", start_total=0.0, retrieval_latency=0.05)

        called_query = mock_search.call_args[0][0]
        self.assertIn("Việt Nam", called_query)
        self.assertFalse(mock_search.call_args.kwargs["prioritize_gov"])
        self.assertEqual(res_weather["source_type"], "web")
        self.assertFalse(res_weather["warning_issued"])
        self.assertNotIn("⚠️ CẢNH BÁO TRA CỨU INTERNET", res_weather["answer"])
        self.assertIn("https://nchmf.gov.vn", res_weather["answer"])

        with patch.object(
            rag.web_searcher,
            "search",
            return_value={
                "success": True,
                "results": [{"title": "Bộ Ngoại giao", "url": "https://mofa.gov.vn", "content": "Hồ sơ visa"}],
                "sources": ["https://mofa.gov.vn"],
                "latency_sec": 0.4,
            },
        ) as mock_search_admin:
            res_admin = rag.query_web_search(
                "Thủ tục xin visa Nhật Bản năm 2026 thế nào?",
                start_total=0.0,
                retrieval_latency=0.05,
            )

        self.assertTrue(mock_search_admin.call_args.kwargs["prioritize_gov"])
        self.assertTrue(res_admin["warning_issued"])
        self.assertIn("⚠️ CẢNH BÁO TRA CỨU INTERNET", res_admin["answer"])
        self.assertIn("https://mofa.gov.vn", res_admin["answer"])

    def test_5_bm25_index_retries_after_initial_store_failure(self):
        with patch("src.rag.retriever.get_embedding_model"), \
             patch("src.rag.retriever.Chroma"), \
             patch("src.rag.retriever.get_llm_model"):
            rag = AdministrativeRAG()

        rag.vector_store.get = MagicMock(
            side_effect=[
                RuntimeError("Chroma temporary error"),
                {"documents": [], "metadatas": []},
                {
                    "documents": ["Thủ tục cấp thẻ căn cước theo Thông tư 73/2024/TT-BTC."],
                    "metadatas": [{"source_file": "can_cuoc.txt"}],
                },
            ]
        )

        self.assertIsNone(rag.load_bm25_index())
        self.assertFalse(rag._bm25_loaded)

        self.assertIsNone(rag.load_bm25_index())
        self.assertFalse(rag._bm25_loaded)

        bm25 = rag.load_bm25_index()
        self.assertIsNotNone(bm25)
        self.assertTrue(rag._bm25_loaded)

    def test_6_bm25_fusion_blocks_ood_query_with_legal_code_from_bypassing_web_fallback(self):
        from langchain_core.documents import Document

        doc_in_kb = Document(
            page_content="Nghị định 68/2020/NĐ-CP và hướng dẫn định danh điện tử VNeID mức 2 tại công an xã.",
            metadata={"source_file": "dinh_danh_vneid.txt"},
        )
        doc_other = Document(
            page_content="Thủ tục đăng ký khai sinh trực tuyến.",
            metadata={"source_file": "khai_sinh.txt"},
        )

        with patch("src.rag.retriever.get_embedding_model"), \
             patch("src.rag.retriever.Chroma"), \
             patch("src.rag.retriever.get_llm_model"):
            rag = AdministrativeRAG(similarity_threshold=0.70)

        rag.load_bm25_index([doc_in_kb, doc_other])
        # Dense top-k chỉ trả về doc_other với điểm rất thấp (< dense_context_floor)
        rag.vector_store.similarity_search_with_relevance_scores = MagicMock(
            return_value=[(doc_other, 0.28)]
        )
        rag.enable_web_search = True
        rag.web_searcher.is_configured = MagicMock(return_value=True)

        with patch.object(
            rag,
            "query_web_search",
            return_value={
                "question": "Lỗi app VNeID theo 68/2020 không đăng nhập được trên điện thoại xử lý sao?",
                "answer": "Thông tin từ web.",
                "sources": ["https://dichvucong.gov.vn"],
                "found_in_docs": False,
                "source_type": "web",
                "warning_issued": True,
                "latency": {"retrieval_sec": 0.05, "llm_sec": 0.2, "total_sec": 0.25},
            },
        ) as mock_web:
            res = rag.query("Lỗi app VNeID theo 68/2020 không đăng nhập được trên điện thoại xử lý sao?")

        mock_web.assert_called_once()
        self.assertEqual(res["source_type"], "web")

    def test_7_web_fallback_receives_anaphora_resolved_query(self):
        with patch("src.rag.retriever.get_embedding_model"), \
             patch("src.rag.retriever.Chroma"), \
             patch("src.rag.retriever.get_llm_model"):
            rag = AdministrativeRAG(similarity_threshold=0.70)

        rag.vector_store.similarity_search_with_relevance_scores = MagicMock(return_value=[])
        rag.enable_web_search = True
        rag.web_searcher.is_configured = MagicMock(return_value=True)

        mock_session = MagicMock()
        mock_session.slots.procedure_name = "cấp hộ chiếu phổ thông"

        with patch.object(
            rag,
            "query_web_search",
            return_value={
                "question": "cấp hộ chiếu phổ thông lệ phí bao nhiêu",
                "answer": "Lệ phí 200.000 đồng.",
                "sources": ["https://dichvucong.gov.vn"],
                "found_in_docs": False,
                "source_type": "web",
                "warning_issued": True,
                "latency": {"retrieval_sec": 0.01, "llm_sec": 0.2, "total_sec": 0.21},
            },
        ) as mock_web:
            rag.query("lệ phí bao nhiêu", session=mock_session)

        mock_web.assert_called_once()
        passed_query = mock_web.call_args[0][0]
        self.assertIn("cấp hộ chiếu phổ thông", passed_query)
        self.assertIn("lệ phí bao nhiêu", passed_query)

    def test_8_local_rag_found_in_docs_rejects_empty_and_polite_refusal(self):
        with patch("src.rag.retriever.get_embedding_model"), \
             patch("src.rag.retriever.Chroma"), \
             patch("src.rag.retriever.get_llm_model"):
            rag = AdministrativeRAG()

        res_empty = rag._build_local_rag_result(
            question="Hỏi thử",
            answer="   ",
            sources=["mau.txt"],
            api_error=False,
            start_total=0.0,
            retrieval_latency=0.05,
            generation_latency=0.1,
        )
        self.assertFalse(res_empty["found_in_docs"])

        res_polite = rag._build_local_rag_result(
            question="Hỏi thử",
            answer="Dạ, hiện tại trong cơ sở dữ liệu nội bộ chưa có quy định cụ thể về vấn đề này.",
            sources=["mau.txt"],
            api_error=False,
            start_total=0.0,
            retrieval_latency=0.05,
            generation_latency=0.1,
        )
        self.assertFalse(res_polite["found_in_docs"])

    def test_9_rag_caches_retrieval_and_response_for_real_backends(self):
        from langchain_core.documents import Document

        class FakeVectorStore:
            def __init__(self):
                self.calls = 0

            def get(self):
                return {
                    "documents": ["Cấp mới thẻ căn cước miễn lệ phí theo Thông tư 73/2024/TT-BTC."],
                    "metadatas": [{"source_file": "can_cuoc.txt"}],
                }

            def similarity_search_with_relevance_scores(self, query, k=3):
                self.calls += 1
                return [(Document(page_content="Cấp mới thẻ căn cước miễn lệ phí.", metadata={"source_file": "can_cuoc.txt"}), 0.91)]

        class FakeChain:
            def __init__(self):
                self.calls = 0

            def invoke(self, inputs):
                self.calls += 1
                return "Cấp mới thẻ căn cước miễn lệ phí."

            def stream(self, inputs):
                self.calls += 1
                yield "Cấp mới thẻ căn cước "
                yield "miễn lệ phí."

        fake_vs = FakeVectorStore()
        fake_chain = FakeChain()
        with patch("src.rag.retriever.get_embedding_model"), \
             patch("src.rag.retriever.Chroma", return_value=fake_vs), \
             patch("src.rag.retriever.get_llm_model"):
            rag = AdministrativeRAG(similarity_threshold=0.70)
        rag.chain = fake_chain

        r1 = rag.query("Thủ tục làm căn cước")
        r2 = rag.query("  thủ tục  làm căn cước ")
        self.assertTrue(r1["found_in_docs"])
        self.assertEqual(r2["answer"], r1["answer"])
        self.assertEqual(fake_vs.calls, 1)
        self.assertEqual(fake_chain.calls, 1)

        # query_stream cũng đọc từ response cache không gọi lại chain
        stream_ctx = rag.query_stream("Thủ tục làm căn cước")
        self.assertTrue(stream_ctx["is_stream"])
        streamed_text = "".join(stream_ctx["token_stream"]())
        final_res = stream_ctx["finalize"]()
        self.assertEqual(streamed_text, "Cấp mới thẻ căn cước miễn lệ phí.")
        self.assertTrue(final_res["found_in_docs"])
        self.assertEqual(fake_chain.calls, 1)

        # Sau clear_caches() phải truy xuất lại
        rag.clear_caches()
        rag.query("Thủ tục làm căn cước")
        self.assertEqual(fake_vs.calls, 2)
        self.assertEqual(fake_chain.calls, 2)

    def test_10_rag_warm_up_populates_bm25_and_embedding_cache(self):
        class FakeEmbed:
            def __init__(self):
                self.calls = 0

            def embed_query(self, text):
                self.calls += 1
                return [0.1, 0.2, 0.3]

        class FakeVS:
            def get(self):
                return {
                    "documents": ["Nội dung thử nghiệm"],
                    "metadatas": [{"source_file": "test.txt"}],
                }

        fake_emb = FakeEmbed()
        with patch("src.rag.retriever.get_embedding_model", return_value=fake_emb), \
             patch("src.rag.retriever.Chroma", return_value=FakeVS()), \
             patch("src.rag.retriever.get_llm_model"):
            rag = AdministrativeRAG()

        self.assertTrue(rag.warm_up(async_load=False))
        self.assertTrue(rag._bm25_loaded)
        self.assertEqual(fake_emb.calls, 1)
        # Gọi lại embed_query cùng câu phải trúng embedding LRU cache
        vec = rag.embedding_fn.embed_query("Thủ tục hành chính")
        self.assertEqual(vec, [0.1, 0.2, 0.3])
        self.assertEqual(fake_emb.calls, 1)

    def test_11_anaphora_skips_unrelated_weather_topic_in_web_fallback(self):
        with patch("src.rag.retriever.get_embedding_model"), \
             patch("src.rag.retriever.Chroma"), \
             patch("src.rag.retriever.get_llm_model"):
            rag = AdministrativeRAG(similarity_threshold=0.70)

        rag.vector_store.similarity_search_with_relevance_scores = MagicMock(return_value=[])
        rag.enable_web_search = True
        rag.web_searcher.is_configured = MagicMock(return_value=True)

        mock_session = MagicMock()
        mock_session.slots.procedure_name = "cấp hộ chiếu phổ thông"

        with patch.object(
            rag,
            "query_web_search",
            return_value={
                "question": "Thời tiết hôm nay thế nào?",
                "answer": "Trời nắng nhẹ.",
                "sources": ["https://nchmf.gov.vn"],
                "found_in_docs": False,
                "source_type": "web",
                "warning_issued": True,
                "latency": {"retrieval_sec": 0.01, "llm_sec": 0.2, "total_sec": 0.21},
            },
        ) as mock_web:
            rag.query("Thời tiết hôm nay thế nào?", session=mock_session)

        mock_web.assert_called_once()
        passed_query = mock_web.call_args[0][0]
        self.assertEqual(passed_query, "Thời tiết hôm nay thế nào?")

    def test_12_honest_abstention_local_response_hits_warm_cache_in_query_stream(self):
        """12. Kiểm tra câu trả lời từ chối trung thực (source_type='local', found_in_docs=False) vẫn được cache ở Warm-Cache."""
        from langchain_core.documents import Document

        class FakeVS:
            def get(self):
                return {"documents": ["Điều 5. Lệ phí căn cước."], "metadatas": [{"source_file": "thu_tuc_cap_the_can_cuoc.txt"}]}

            def similarity_search_with_relevance_scores(self, query, k=3):
                return [(Document(page_content="Điều 5. Lệ phí căn cước.", metadata={"source_file": "thu_tuc_cap_the_can_cuoc.txt"}), 0.85)]

        class FakeChain:
            def __init__(self):
                self.stream_calls = 0

            def stream(self, inputs):
                self.stream_calls += 1
                yield "Hiện tại trong cơ sở dữ liệu nội bộ chưa có quy định cụ thể về vấn đề này. "
                yield "Quý công dân vui lòng tra cứu thêm tại dichvucong.gov.vn."

        fake_vs = FakeVS()
        fake_chain = FakeChain()
        with patch("src.rag.retriever.get_embedding_model"), \
             patch("src.rag.retriever.Chroma", return_value=fake_vs), \
             patch("src.rag.retriever.get_llm_model"):
            rag = AdministrativeRAG(similarity_threshold=0.70)
        rag.chain = fake_chain

        q8 = "Thông tư 73/2024/TT-BTC quy định gì về lệ phí căn cước?"
        s1 = rag.query_stream(q8, k=3)
        "".join(s1["token_stream"]())
        r1 = s1["finalize"]()
        self.assertEqual(r1["source_type"], "local")
        self.assertFalse(r1["found_in_docs"])
        self.assertEqual(fake_chain.stream_calls, 1)

        s2 = rag.query_stream(q8, k=3)
        ans2 = "".join(s2["token_stream"]())
        r2 = s2["finalize"]()
        self.assertEqual(fake_chain.stream_calls, 1)
        self.assertEqual(r2["source_type"], "local")
        self.assertFalse(r2["found_in_docs"])
        self.assertIn("chưa có quy định cụ thể", ans2)

    def test_13_web_search_unanswered_clarification_skips_internet_warning(self):
        """13. Khi tầng Web Fallback chỉ hỏi lại vì không rõ nội dung, không được gắn cảnh báo tra cứu Internet."""
        with patch("src.rag.retriever.get_embedding_model"), \
             patch("src.rag.retriever.Chroma"), \
             patch("src.rag.retriever.get_llm_model"):
            rag = AdministrativeRAG(similarity_threshold=0.70)

        class ClarificationChain:
            def invoke(self, inputs):
                return (
                    "Dạ, hệ thống chưa nhận diện rõ nội dung câu hỏi của anh/chị. "
                    "Anh/chị vui lòng cung cấp cụ thể tên thủ tục hành chính cần tư vấn để tôi hỗ trợ chính xác nhé!"
                )

        rag.web_chain = ClarificationChain()
        with patch.object(
            rag.web_searcher,
            "search",
            return_value={
                "success": True,
                "results": [{"title": "Cổng DVC", "url": "https://dichvucong.gov.vn", "content": "..."}],
                "sources": ["https://dichvucong.gov.vn"],
                "latency_sec": 0.3,
            },
        ):
            res = rag.query_web_search("Alo một khởi bà thủ tục gì đó?", start_total=0.0, retrieval_latency=0.05)

        self.assertEqual(res["source_type"], "clarification")
        self.assertFalse(res["warning_issued"])
        self.assertEqual(res["sources"], [])
        self.assertNotIn("⚠️ CẢNH BÁO TRA CỨU INTERNET", res["answer"])
        self.assertNotIn("📚 NGUỒN TRA CỨU INTERNET", res["answer"])
        self.assertIn("chưa nhận diện rõ", res["answer"])


if __name__ == "__main__":
    unittest.main()
