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


if __name__ == "__main__":
    unittest.main()
