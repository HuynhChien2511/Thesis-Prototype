"""
Module truy vấn RAG và kiểm soát câu trả lời (Sprint 1 - Não bộ).
"""
import math
import re
import sys
import threading
import time
from collections import Counter, OrderedDict
from pathlib import Path
from typing import Dict, Any, List, Optional, Tuple

# Thêm thư mục prototype vào sys.path
PROTOTYPE_DIR = Path(__file__).resolve().parent.parent.parent
if str(PROTOTYPE_DIR) not in sys.path:
    sys.path.append(str(PROTOTYPE_DIR))

from langchain_chroma import Chroma
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.output_parsers import StrOutputParser

from src.config import (
    VECTOR_DB_DIR,
    SIMILARITY_THRESHOLD,
    ENABLE_WEB_SEARCH_FALLBACK,
    RAG_RETRIEVAL_CACHE_SIZE,
    RAG_RETRIEVAL_CACHE_TTL_SEC,
    RAG_RESPONSE_CACHE_SIZE,
    RAG_RESPONSE_CACHE_TTL_SEC,
    get_embedding_model,
    get_llm_model,
)
from src.rag.web_search import TavilyWebSearch


def _is_mock_obj(obj: Any) -> bool:
    """Tránh kích hoạt cache khi đối tượng đang được unittest.mock giả lập."""
    if obj is None:
        return True
    return hasattr(obj, "assert_called") or "unittest.mock" in type(obj).__module__


class _TTLLRUCache:
    """Bộ nhớ đệm LRU kèm TTL an toàn đa luồng cho Embedding / Retrieval / FAQ."""

    def __init__(self, max_size: int = 128, ttl_sec: float = 3600.0):
        self.max_size = max(1, int(max_size))
        self.ttl_sec = max(1.0, float(ttl_sec))
        self._data: "OrderedDict[Any, Tuple[float, Any]]" = OrderedDict()
        self._lock = threading.Lock()

    def get(self, key: Any) -> Optional[Any]:
        now = time.monotonic()
        with self._lock:
            item = self._data.get(key)
            if item is None:
                return None
            ts, value = item
            if (now - ts) > self.ttl_sec:
                del self._data[key]
                return None
            self._data.move_to_end(key)
            return value

    def set(self, key: Any, value: Any) -> None:
        now = time.monotonic()
        with self._lock:
            self._data[key] = (now, value)
            self._data.move_to_end(key)
            while len(self._data) > self.max_size:
                self._data.popitem(last=False)

    def clear(self) -> None:
        with self._lock:
            self._data.clear()

# System Prompt nghiêm ngặt cho dịch vụ hành chính công (tối ưu cho Robot phát âm thanh)
ADMIN_RAG_SYSTEM_PROMPT = """Bạn là Trợ lý AI thông minh hỗ trợ tư vấn dịch vụ hành chính công tại Việt Nam.
Nhiệm vụ của bạn là giải đáp thắc mắc của người dân một cách chính xác, lịch sự, rõ ràng và chuẩn mực.

QUY TẮC CỐT LÕI (BẮT BUỘC TUÂN THỦ):
1. CHỈ ĐƯỢC PHÉP TRẢ LỜI DỰA TRÊN [NGỮ CẢNH TÀI LIỆU] VÀ [LỊCH SỬ HỘI THOẠI TRƯỚC ĐÓ] ĐƯỢC CUNG CẤP DƯỚI ĐÂY. Tuyệt đối không tự bịa đặt hoặc suy đoán thông tin ngoài tài liệu.
2. NẾU TÀI LIỆU KHÔNG CHỨA ĐỦ THÔNG TIN: Hãy trả lời chính xác:
   "Hiện tại trong cơ sở dữ liệu nội bộ chưa có quy định cụ thể về vấn đề này. Quý công dân vui lòng tra cứu thêm tại Cổng Dịch vụ công Quốc gia (dichvucong.gov.vn) hoặc liên hệ trực tiếp Bộ phận một cửa của cơ quan có thẩm quyền để được hướng dẫn chi tiết."
3. NẾU TÀI LIỆU CÓ THÔNG TIN: Trình bày câu trả lời thật ngắn gọn, tự nhiên và đi thẳng vào trọng tâm để phát qua loa ngoài cho người dân nghe (tối đa 2-4 câu ngắn):
   - Chỉ trả lời đúng phần thông tin người dân đang hỏi (ví dụ: chỉ hỏi lệ phí thì chỉ nêu lệ phí, không liệt kê lan man các mục khác).
   - Nếu người dân hỏi chung về một thủ tục (ví dụ "tôi muốn làm thẻ căn cước"), chỉ tóm tắt ngắn gọn điều kiện/giấy tờ cốt lõi và nơi thực hiện; không liệt kê dài dòng toàn bộ mọi mục nếu chưa được hỏi.
   - Không dùng định dạng markdown rườm rà hay câu mở đầu/kết thúc dài dòng.
4. TRÍCH DẪN NGUỒN: Cuối câu trả lời, ghi ngắn gọn 1 căn cứ pháp lý chính (Tên văn bản, Điều, Khoản) tìm thấy trong tài liệu.

[LỊCH SỬ HỘI THOẠI TRƯỚC ĐÓ]:
{conversation_context}

[NGỮ CẢNH TÀI LIỆU]:
{context}
"""

# System Prompt cho tầng tìm kiếm mạng (Web Search Fallback)
WEB_SEARCH_SYSTEM_PROMPT = """Bạn là Trợ lý AI thông minh tư vấn dịch vụ hành chính công và hỗ trợ công dân tại Việt Nam.
Thời gian thực của hệ thống: {current_date}.
Cơ sở dữ liệu nội bộ chưa có thông tin này nên hệ thống đã tra cứu từ Internet.

NHIỆM VỤ CỦA BẠN:
1. Dựa trên [KẾT QUẢ TÌM KIẾM INTERNET] dưới đây, hãy tổng hợp câu trả lời ngắn gọn, lịch sự, đúng trọng tâm (tối đa 2-3 câu vì câu trả lời sẽ được đọc ra loa ngoài).
2. Đối với câu hỏi thủ tục hành chính / pháp lý: Nêu trực diện các điều kiện, giấy tờ cần thiết, nơi nộp hoặc thời hạn nếu thông tin có đề cập.
3. Đối với câu hỏi đời sống, thời tiết, tin tức hoặc kiến thức chung: Trả lời trực diện, tự nhiên thông tin tìm thấy (ví dụ: nhiệt độ, tình trạng mưa nắng, sự kiện chính trong ngày).
4. Không tự bịa đặt thông tin. Nếu kết quả tìm kiếm không có thông tin rõ ràng, hãy thông báo ngắn gọn.

[KẾT QUẢ TÌM KIẾM INTERNET]:
{context}
"""

# Danh sách từ khóa nhận diện câu hỏi thủ tục hành chính công
ADMIN_PROCEDURE_KEYWORDS = [
    "thủ tục", "hồ sơ", "giấy tờ", "lệ phí", "đăng ký",
    "căn cước", "hộ chiếu", "visa", "thị thực", "tạm trú",
    "thường trú", "kết hôn", "khai sinh", "khai tử", "đất đai",
    "sổ đỏ", "bảo hiểm", "thuế", "nghị định", "thông tư",
    "luật", "công an", "bộ phận một cửa", "dịch vụ công",
    "xử phạt", "mức phạt", "khiếu nại", "tố cáo"
]


_LEGAL_STOPWORDS = frozenset({
    "là", "và", "của", "cho", "tại", "về", "các", "có", "được", "trong", "này",
    "đó", "những", "cần", "gì", "nào", "bao", "nhiêu", "làm", "như", "thế", "thì",
    "hỏi", "tôi", "em", "anh", "chị", "quý", "khách", "ạ", "với", "hoặc", "khi",
})


def _tokenize_admin_text(text: str) -> List[str]:
    """Tách token bảo toàn mã hiệu văn bản/mẫu đơn (VD: '73/2024/tt-btc', 'ct01')."""
    if not text:
        return []
    raw_tokens = re.findall(r"[0-9a-zA-ZÀ-ỹ/_.-]+", text.lower())
    tokens: List[str] = []
    for tok in raw_tokens:
        clean = tok.strip("._-/")
        if len(clean) <= 1 and not clean.isdigit():
            continue
        if clean in _LEGAL_STOPWORDS:
            continue
        tokens.append(clean)
        if "/" in clean or "-" in clean:
            for part in re.split(r"[/-]+", clean):
                if len(part) >= 2 and part not in _LEGAL_STOPWORDS:
                    tokens.append(part)
    return tokens


class BM25Lite:
    """Bộ chấm điểm từ khóa BM25 siêu nhẹ chạy thuần Python trên RAM (< 1ms cho kho văn bản nội bộ)."""

    def __init__(self, documents: List[Any], k1: float = 1.5, b: float = 0.75):
        self.documents = list(documents)
        self.k1 = float(k1)
        self.b = float(b)
        self.doc_freqs: List[Counter] = []
        self.doc_lens: List[int] = []
        self.idf: Dict[str, float] = {}
        df: Counter = Counter()

        for doc in self.documents:
            tokens = _tokenize_admin_text(getattr(doc, "page_content", "") or "")
            freqs = Counter(tokens)
            self.doc_freqs.append(freqs)
            self.doc_lens.append(len(tokens))
            for term in freqs:
                df[term] += 1

        n_docs = len(self.documents)
        self.avgdl = (sum(self.doc_lens) / n_docs) if n_docs > 0 else 1.0
        for term, n_q in df.items():
            self.idf[term] = math.log(((n_docs - n_q + 0.5) / (n_q + 0.5)) + 1.0)

    def search(self, query: str, top_k: int = 5) -> List[Tuple[Any, float, int, bool]]:
        """Trả về [(doc, bm25_score, matched_unique_terms, has_code_match)] sắp xếp giảm dần."""
        q_tokens = _tokenize_admin_text(query)
        if not q_tokens or not self.documents:
            return []
        unique_q = list(dict.fromkeys(q_tokens))
        results: List[Tuple[Any, float, int, bool]] = []
        for doc, freqs, dl in zip(self.documents, self.doc_freqs, self.doc_lens):
            score = 0.0
            matched_terms = 0
            has_code = False
            for term in unique_q:
                tf = freqs.get(term, 0)
                if tf <= 0:
                    continue
                matched_terms += 1
                if any(ch.isdigit() for ch in term) or "/" in term or term in ("vneid", "cccd", "gplx"):
                    has_code = True
                idf = self.idf.get(term, 0.0)
                denom = tf + self.k1 * (1.0 - self.b + self.b * (dl / max(1.0, self.avgdl)))
                score += idf * ((tf * (self.k1 + 1.0)) / max(1e-9, denom))
            if score > 0.0:
                results.append((doc, score, matched_terms, has_code))
        results.sort(key=lambda item: item[1], reverse=True)
        return results[:top_k]


def is_admin_procedure_query(query: str) -> bool:
    """Kiểm tra xem câu hỏi có thuộc nhóm thủ tục hành chính / pháp lý hay không."""
    q = query.lower()
    return any(kw in q for kw in ADMIN_PROCEDURE_KEYWORDS)


class AdministrativeRAG:
    def __init__(self, similarity_threshold: float = SIMILARITY_THRESHOLD):
        """Khởi tạo kết nối Vector Store, mô hình LLM và công cụ Web Search."""
        print("[*] Đang khởi tạo kết nối Vector Store (ChromaDB)...")
        self.similarity_threshold = similarity_threshold
        self.enable_web_search = ENABLE_WEB_SEARCH_FALLBACK
        self.web_searcher = TavilyWebSearch()
        self.embedding_fn = get_embedding_model()
        self.vector_store = Chroma(
            persist_directory=str(VECTOR_DB_DIR),
            embedding_function=self.embedding_fn,
            collection_metadata={"hnsw:space": "cosine"},
        )
        self.llm = get_llm_model(temperature=0.1)
        self._bm25_index: Optional[BM25Lite] = None
        self._bm25_loaded: bool = False
        self._retrieval_cache = _TTLLRUCache(RAG_RETRIEVAL_CACHE_SIZE, RAG_RETRIEVAL_CACHE_TTL_SEC)
        self._response_cache = _TTLLRUCache(RAG_RESPONSE_CACHE_SIZE, RAG_RESPONSE_CACHE_TTL_SEC)
        self._embedding_cache = _TTLLRUCache(max(128, RAG_RETRIEVAL_CACHE_SIZE * 2), RAG_RETRIEVAL_CACHE_TTL_SEC)
        self._install_embedding_cache()
        
        # Thiết lập Prompt Chain cho CSDL nội bộ
        self.prompt = ChatPromptTemplate.from_messages([
            ("system", ADMIN_RAG_SYSTEM_PROMPT),
            ("human", "{question}")
        ])
        self.chain = self.prompt | self.llm | StrOutputParser()

        # Thiết lập Prompt Chain cho Web Search Fallback
        self.web_prompt = ChatPromptTemplate.from_messages([
            ("system", WEB_SEARCH_SYSTEM_PROMPT),
            ("human", "{question}")
        ])
        self.web_chain = self.web_prompt | self.llm | StrOutputParser()

    def _install_embedding_cache(self) -> None:
        """Bọc LRU cache quanh embed_query để tránh gọi lại Embedding API với truy vấn trùng lặp."""
        emb = self.embedding_fn
        if _is_mock_obj(emb) or not hasattr(emb, "embed_query"):
            return
        orig_embed = getattr(emb, "embed_query")
        if _is_mock_obj(orig_embed) or getattr(orig_embed, "_agy_cached", False):
            return

        cache = self._embedding_cache

        def _cached_embed_query(text: str, *args, **kwargs):
            key = " ".join(str(text).lower().strip().split())
            if not args and not kwargs and key:
                hit = cache.get(key)
                if hit is not None:
                    return hit
            vec = orig_embed(text, *args, **kwargs)
            if not args and not kwargs and key and vec is not None:
                cache.set(key, vec)
            return vec

        _cached_embed_query._agy_cached = True  # type: ignore[attr-defined]
        try:
            setattr(emb, "embed_query", _cached_embed_query)
        except Exception:
            pass

    def clear_caches(self) -> None:
        """Xóa toàn bộ bộ nhớ đệm truy xuất và câu trả lời."""
        self._retrieval_cache.clear()
        self._response_cache.clear()
        self._embedding_cache.clear()

    def warm_up(self, async_load: bool = True) -> bool:
        """Nạp trước BM25 index và làm nóng kết nối TLS Embedding API giảm spike lượt đầu."""
        try:
            self.load_bm25_index()
        except Exception:
            pass

        emb = self.embedding_fn
        if _is_mock_obj(emb) or not hasattr(emb, "embed_query") or _is_mock_obj(self.vector_store):
            return True

        def _warm_network():
            try:
                emb.embed_query("thủ tục hành chính")
            except Exception:
                pass

        if async_load:
            threading.Thread(target=_warm_network, daemon=True, name="RAGWarmupThread").start()
        else:
            _warm_network()
        return True

    def load_bm25_index(self, documents: Optional[List[Any]] = None) -> Optional[BM25Lite]:
        """Khởi tạo bộ chỉ mục BM25 nội bộ phục vụ tìm kiếm lai (Hybrid Cosine + BM25 RRF)."""
        if documents is not None:
            self._bm25_index = BM25Lite(documents) if documents else None
            self._bm25_loaded = True
            return self._bm25_index

        if self._bm25_loaded:
            return self._bm25_index

        try:
            raw = self.vector_store.get()
        except Exception:
            raw = None

        if not isinstance(raw, dict):
            return None
        docs_txt = raw.get("documents")
        metas = raw.get("metadatas") or []
        if not isinstance(docs_txt, list) or not docs_txt:
            return None

        from langchain_core.documents import Document

        built_docs = []
        for idx, txt in enumerate(docs_txt):
            if not isinstance(txt, str) or not txt.strip():
                continue
            meta = metas[idx] if idx < len(metas) and isinstance(metas[idx], dict) else {}
            built_docs.append(Document(page_content=txt, metadata=meta))
        if not built_docs:
            return None
        self._bm25_index = BM25Lite(built_docs)
        self._bm25_loaded = True
        return self._bm25_index

    def _hybrid_bm25_fusion(
        self,
        search_query: str,
        docs_with_scores: List[Tuple[Any, float]],
        k: int = 3,
    ) -> List[Tuple[Any, float]]:
        """
        Kết hợp điểm Dense Cosine + BM25 (Reciprocal Rank Fusion nhẹ + xác nhận mã hiệu văn bản)
        mà vẫn bảo toàn ngưỡng từ chối an toàn với câu hỏi ngoài phạm vi.
        """
        bm25 = self.load_bm25_index()
        if bm25 is None:
            return docs_with_scores

        bm25_hits = bm25.search(search_query, top_k=max(k, 5))
        if not bm25_hits:
            return docs_with_scores

        max_bm25 = max(item[1] for item in bm25_hits) or 1.0
        merged: Dict[Tuple[str, str], Tuple[Any, float]] = {}
        for doc, dense_score in docs_with_scores:
            meta = getattr(doc, "metadata", None) or {}
            key = (str(meta.get("source_file", "")), str(getattr(doc, "page_content", "")))
            prev = merged.get(key)
            if prev is None or float(dense_score) > float(prev[1]):
                merged[key] = (doc, float(dense_score))

        # Tổng hợp chứng cứ BM25 với ranh giới chặt tránh nâng điểm nhầm tài liệu OOD
        near_floor = max(0.50, self.similarity_threshold - 0.12)
        max_dense_score = max((float(score) for _, score in docs_with_scores), default=0.0)
        dense_context_floor = max(0.45, near_floor - 0.10)
        is_short_code_query = len(_tokenize_admin_text(search_query)) <= 2
        for rank_idx, (bm_doc, bm_score, matched_terms, has_code) in enumerate(bm25_hits):
            meta = getattr(bm_doc, "metadata", None) or {}
            key = (str(meta.get("source_file", "")), str(getattr(bm_doc, "page_content", "")))
            bm_ratio = bm_score / max_bm25
            rrf_bonus = 1.0 / (60.0 + rank_idx + 1.0)
            if key in merged:
                dense_doc, dense_score = merged[key]
                fused_score = dense_score
                if dense_score >= near_floor and (matched_terms >= 2 or (has_code and is_short_code_query)) and bm_ratio >= 0.45:
                    lexical_boost = min(0.12, 0.05 * bm_ratio + (0.06 if has_code else 0.02) + rrf_bonus)
                    fused_score = min(0.99, dense_score + lexical_boost)
                merged[key] = (dense_doc, fused_score)
            elif (
                has_code
                and (matched_terms >= 2 or is_short_code_query)
                and bm_ratio >= 0.75
                and (is_short_code_query or max_dense_score >= dense_context_floor)
            ):
                # Kéo bổ sung đoạn chứa chính xác mã thông tư/biểu mẫu bị rơi khỏi top-k dense
                lexical_score = min(0.84, max(self.similarity_threshold + 0.02, 0.62 + 0.15 * bm_ratio))
                merged[key] = (bm_doc, lexical_score)

        ranked = sorted(merged.values(), key=lambda pair: float(pair[1]), reverse=True)
        return ranked[:max(k, len(docs_with_scores))]

    def query_web_search(
        self,
        question: str,
        start_total: float,
        retrieval_latency: float
    ) -> Dict[str, Any]:
        """
        Tìm kiếm dự phòng trên Internet khi câu hỏi nằm ngoài CSDL nội bộ.
        Tự động phân loại:
          - Câu hỏi hành chính/pháp lý: Ưu tiên domain chính thống (.gov.vn, luatvietnam...).
          - Câu hỏi thời tiết/đời sống: Tìm kiếm mở rộng toàn mạng để lấy dữ liệu thời gian thực.
        """
        import datetime
        is_admin = is_admin_procedure_query(question)
        prioritize_gov = is_admin

        # Tối ưu hóa truy vấn nếu là câu hỏi thời tiết chung chung
        clean_q = question.strip(" ?.,!")
        search_query = clean_q
        q_lower = clean_q.lower()
        if "thời tiết" in q_lower:
            if not any(loc in q_lower for loc in ["hà nội", "tp.hcm", "hồ chí minh", "đà nẵng", "tại", "ở"]):
                search_query = f"Dự báo {q_lower} tại Việt Nam"
            else:
                search_query = f"Dự báo {q_lower}"

        search_mode = "Chính thống (Gov/Luật)" if prioritize_gov else "Mở rộng (Thời tiết/Đời sống)"
        print(f"[*] Đang kích hoạt Web Search Fallback qua Tavily AI Search [{search_mode}]...")
        search_res = self.web_searcher.search(search_query, max_results=3, prioritize_gov=prioritize_gov)
        
        if not search_res.get("success") or not search_res.get("results"):
            # Nếu tìm kiếm thất bại hoặc không có kết quả, trả về câu từ chối chuẩn
            print(f"[!] Tìm kiếm mạng không có kết quả hoặc gặp sự cố: {search_res.get('error')}")
            total_latency = time.time() - start_total
            return {
                "question": question,
                "answer": (
                    "Hiện tại trong cơ sở dữ liệu nội bộ chưa có quy định cụ thể về vấn đề này. "
                    "Quý công dân vui lòng tra cứu thêm tại Cổng Dịch vụ công Quốc gia (dichvucong.gov.vn) "
                    "hoặc liên hệ trực tiếp Bộ phận một cửa của cơ quan có thẩm quyền để được hướng dẫn chi tiết."
                ),
                "sources": [],
                "found_in_docs": False,
                "source_type": "refusal",
                "warning_issued": False,
                "latency": {
                    "retrieval_sec": round(retrieval_latency, 2),
                    "web_search_sec": search_res.get("latency_sec", 0.0),
                    "generation_sec": 0.0,
                    "total_sec": round(total_latency, 2)
                }
            }

        # Ghép ngữ cảnh từ kết quả tìm kiếm internet
        web_context_parts = []
        for i, item in enumerate(search_res["results"], 1):
            web_context_parts.append(
                f"--- [Nguồn web {i}: {item.get('title', 'Tài liệu')} - {item.get('url', '')}] ---\n"
                f"{item.get('content', '')}"
            )
        web_context_str = "\n\n".join(web_context_parts)

        # Gọi LLM tổng hợp lời giải đáp
        t1 = time.time()
        current_date_str = datetime.datetime.now().strftime("ngày %d/%m/%Y")
        try:
            raw_web_answer = self.web_chain.invoke({
                "context": web_context_str,
                "question": question,
                "current_date": current_date_str
            })
        except Exception as e:
            print(f"[!] Lỗi khi gọi LLM cho Web Search: {e}")
            raw_web_answer = "Hệ thống đã tìm thấy thông tin trên mạng nhưng gặp sự cố khi xử lý lời đáp."

        generation_latency = time.time() - t1
        total_latency = time.time() - start_total

        # Đính kèm Hộp Cảnh báo (Disclaimer Box) chỉ khi là câu hỏi thủ tục pháp lý
        if is_admin:
            warning_header = (
                "⚠️ CẢNH BÁO TRA CỨU INTERNET:\n"
                "Thông tin dưới đây được tra cứu từ Internet (chưa có trong CSDL nội bộ đã thẩm định của cơ quan). "
                "Quý công dân vui lòng đối chiếu lại với cán bộ tại quầy hoặc Cổng Dịch vụ công Quốc gia (dichvucong.gov.vn).\n\n"
            )
            warning_issued = True
        else:
            warning_header = ""
            warning_issued = False

        sources_footer = "\n\n📚 NGUỒN TRA CỨU INTERNET:\n" + "\n".join([f"- {url}" for url in search_res.get("sources", [])])
        formatted_answer = warning_header + raw_web_answer.strip() + sources_footer

        return {
            "question": question,
            "answer": formatted_answer,
            "sources": search_res.get("sources", []),
            "found_in_docs": False,
            "source_type": "web",
            "warning_issued": warning_issued,
            "latency": {
                "retrieval_sec": round(retrieval_latency, 2),
                "web_search_sec": search_res.get("latency_sec", 0.0),
                "generation_sec": round(generation_latency, 2),
                "total_sec": round(total_latency, 2)
            }
        }

    def _prepare_retrieval(
        self,
        question: str,
        k: int = 3,
        session: Optional[Any] = None,
        ambiguity_detector: Optional[Any] = None,
    ) -> Dict[str, Any]:
        """Thực hiện Anaphora Resolution, truy xuất ChromaDB và kiểm tra ngưỡng trước bước LLM."""
        start_total = time.time()

        # 0. Anaphora Resolution: Làm giàu câu truy vấn vector nếu người dân hỏi câu nối tiếp
        search_query = question
        if session and getattr(session, "slots", None) and session.slots.procedure_name:
            proc_name = session.slots.procedure_name.strip()
            q_lower = question.lower()
            if proc_name.lower() not in q_lower:
                anaphora_indicators = [
                    "nó", "đó", "thủ tục này", "quy trình này", "ở đâu", "bao nhiêu",
                    "giấy tờ gì", "hồ sơ gì", "mất bao lâu", "thời hạn", "lệ phí", "điều kiện gì",
                    "cần gì", "ai làm", "trẻ em", "người lớn", "cấp đổi", "cấp lại"
                ]
                unrelated_topic_markers = (
                    "thời tiết", "nhiệt độ", "dự báo thời tiết", "mưa", "nắng",
                    "mấy giờ", "ngày mấy", "hôm nay thứ", "du lịch", "visa",
                )
                is_unrelated_topic = any(tok in q_lower for tok in unrelated_topic_markers)
                if not is_unrelated_topic and (
                    any(ind in q_lower for ind in anaphora_indicators) or len(question.split()) <= 6
                ):
                    search_query = f"{proc_name} {question}"
                    print(f"[*] [Anaphora Resolution] Làm giàu truy vấn Vector: \"{search_query}\"")

        # 1. Truy xuất Vector DB kèm điểm tương đồng (Relevance Scores) + Retrieval LRU Cache
        t0 = time.time()
        norm_search_query = " ".join(search_query.lower().strip().split())
        search_fn = getattr(self.vector_store, "similarity_search_with_relevance_scores", None)
        can_use_ret_cache = (
            not _is_mock_obj(self.vector_store)
            and not _is_mock_obj(search_fn)
            and bool(norm_search_query)
        )
        ret_cache_key = (norm_search_query, int(k))
        cached_docs = self._retrieval_cache.get(ret_cache_key) if can_use_ret_cache else None
        if cached_docs is not None:
            docs_with_scores = list(cached_docs)
        else:
            try:
                docs_with_scores = self.vector_store.similarity_search_with_relevance_scores(search_query, k=k)
                if can_use_ret_cache and docs_with_scores:
                    self._retrieval_cache.set(ret_cache_key, list(docs_with_scores))
            except Exception as e:
                print(f"[!] Lỗi truy vấn Vector Store: {e}")
                docs_with_scores = []
        retrieval_latency = time.time() - t0
        docs_with_scores = self._hybrid_bm25_fusion(search_query, docs_with_scores, k=k)

        # 1.5. Lớp 2 Phân tích độ phân tán vector (Vector Entropy Check)
        if ambiguity_detector:
            entropy_res = ambiguity_detector.vector_entropy_check(
                question, docs_with_scores, session=session, threshold=self.similarity_threshold
            )
            if entropy_res.is_ambiguous:
                return {
                    "status": "early_result",
                    "result": {
                        "question": question,
                        "answer": entropy_res.clarification_prompt,
                        "sources": [],
                        "found_in_docs": False,
                        "source_type": "clarification",
                        "is_clarification": True,
                        "clarification_options": entropy_res.candidates,
                        "ambiguity_result": entropy_res,
                        "warning_issued": False,
                        "latency": {
                            "retrieval_sec": round(retrieval_latency, 2),
                            "web_search_sec": 0.0,
                            "generation_sec": 0.0,
                            "total_sec": round(time.time() - start_total, 2),
                        },
                    },
                }

        relevant_docs = [doc for doc, score in docs_with_scores if score >= self.similarity_threshold]

        if not relevant_docs:
            if self.enable_web_search and self.web_searcher.is_configured():
                return {
                    "status": "early_result",
                    "result": self.query_web_search(search_query, start_total, retrieval_latency),
                }
            total_latency = time.time() - start_total
            return {
                "status": "early_result",
                "result": {
                    "question": question,
                    "answer": (
                        "Hiện tại trong cơ sở dữ liệu nội bộ chưa có quy định cụ thể về vấn đề này. "
                        "Quý công dân vui lòng tra cứu thêm tại Cổng Dịch vụ công Quốc gia (dichvucong.gov.vn) "
                        "hoặc liên hệ trực tiếp Bộ phận một cửa của cơ quan có thẩm quyền để được hướng dẫn chi tiết."
                    ),
                    "sources": [],
                    "found_in_docs": False,
                    "source_type": "refusal",
                    "warning_issued": False,
                    "latency": {
                        "retrieval_sec": round(retrieval_latency, 2),
                        "web_search_sec": 0.0,
                        "generation_sec": 0.0,
                        "total_sec": round(total_latency, 2),
                    },
                },
            }

        context_parts = []
        sources = []
        for i, doc in enumerate(relevant_docs, 1):
            source_file = doc.metadata.get("source_file", "Tài liệu nội bộ")
            sources.append(source_file)
            context_parts.append(f"--- [Trích đoạn {i} - Nguồn: {source_file}] ---\n{doc.page_content}")

        conv_context = (
            session.get_context_prompt()
            if (session and hasattr(session, "get_context_prompt"))
            else "Không có (đây là câu hỏi mở đầu)."
        )
        return {
            "status": "ready",
            "start_total": start_total,
            "retrieval_latency": retrieval_latency,
            "context_str": "\n\n".join(context_parts),
            "conv_context": conv_context,
            "sources": list(set(sources)),
            "search_query": search_query,
            "norm_question": " ".join(question.lower().strip().split()),
        }

    def _build_local_rag_result(
        self,
        question: str,
        answer: str,
        sources: List[str],
        api_error: bool,
        start_total: float,
        retrieval_latency: float,
        generation_latency: float,
    ) -> Dict[str, Any]:
        total_latency = time.time() - start_total
        normalized_answer = answer.strip().lower()
        found_in_docs = (
            not api_error
            and len(sources) > 0
            and bool(normalized_answer)
            and "chưa có quy định cụ thể" not in normalized_answer[:120]
        )
        return {
            "question": question,
            "answer": answer,
            "sources": sources,
            "found_in_docs": found_in_docs,
            "source_type": "error" if api_error else "local",
            "warning_issued": False,
            "latency": {
                "retrieval_sec": round(retrieval_latency, 2),
                "web_search_sec": 0.0,
                "generation_sec": round(generation_latency, 2),
                "total_sec": round(total_latency, 2),
            },
        }

    def _get_response_cache_key(self, prep: Dict[str, Any], k: int) -> Optional[Tuple[str, str, int]]:
        if _is_mock_obj(self.chain) or _is_mock_obj(self.vector_store):
            return None
        norm_q = prep.get("norm_question") or ""
        if not norm_q:
            return None
        return (norm_q, prep.get("conv_context", ""), int(k))

    def query(
        self,
        question: str,
        k: int = 3,
        session: Optional[Any] = None,
        ambiguity_detector: Optional[Any] = None
    ) -> Dict[str, Any]:
        """
        Thực hiện truy vấn câu hỏi người dân (Hỗ trợ đa lượt đàm thoại Multi-turn RAG).
        """
        prep = self._prepare_retrieval(
            question, k=k, session=session, ambiguity_detector=ambiguity_detector
        )
        if prep["status"] != "ready":
            return prep["result"]

        cache_key = self._get_response_cache_key(prep, k)
        if cache_key is not None:
            cached_ans = self._response_cache.get(cache_key)
            if cached_ans is not None:
                return self._build_local_rag_result(
                    question=question,
                    answer=cached_ans["answer"],
                    sources=cached_ans["sources"],
                    api_error=False,
                    start_total=prep["start_total"],
                    retrieval_latency=prep["retrieval_latency"],
                    generation_latency=0.0,
                )

        t1 = time.time()
        api_error = False
        try:
            answer = self.chain.invoke({
                "context": prep["context_str"],
                "question": question,
                "conversation_context": prep["conv_context"],
            })
        except Exception as e:
            print(f"[!] Lỗi khi gọi mô hình ngôn ngữ (LLM): {e}")
            api_error = True
            answer = (
                "Rất tiếc, hệ thống đang gặp gián đoạn kết nối với máy chủ AI. "
                "Quý công dân vui lòng thử lại sau giây lát hoặc liên hệ cán bộ hướng dẫn tại quầy."
            )
        generation_latency = time.time() - t1
        result = self._build_local_rag_result(
            question=question,
            answer=answer,
            sources=prep["sources"],
            api_error=api_error,
            start_total=prep["start_total"],
            retrieval_latency=prep["retrieval_latency"],
            generation_latency=generation_latency,
        )
        if cache_key is not None and result.get("found_in_docs"):
            self._response_cache.set(cache_key, {"answer": result["answer"], "sources": list(result["sources"])})
        return result

    def query_stream(
        self,
        question: str,
        k: int = 3,
        session: Optional[Any] = None,
        ambiguity_detector: Optional[Any] = None,
    ) -> Dict[str, Any]:
        """
        Phiên bản Token-Streaming cho Token-to-Speech Pipeline (`self.chain.stream`).
        Trả về `is_stream=False` với `result` sẵn cho câu làm rõ / từ chối / Web Fallback,
        hoặc `is_stream=True` kèm `token_stream()` và `finalize()` để TTS tổng hợp song song.
        """
        prep = self._prepare_retrieval(
            question, k=k, session=session, ambiguity_detector=ambiguity_detector
        )
        if prep["status"] != "ready":
            return {"is_stream": False, "result": prep["result"]}

        cache_key = self._get_response_cache_key(prep, k)
        if cache_key is not None:
            cached_ans = self._response_cache.get(cache_key)
            if cached_ans is not None:
                def cached_token_stream():
                    yield cached_ans["answer"]

                def cached_finalize() -> Dict[str, Any]:
                    return self._build_local_rag_result(
                        question=question,
                        answer=cached_ans["answer"],
                        sources=cached_ans["sources"],
                        api_error=False,
                        start_total=prep["start_total"],
                        retrieval_latency=prep["retrieval_latency"],
                        generation_latency=0.0,
                    )

                return {
                    "is_stream": True,
                    "sources": list(cached_ans["sources"]),
                    "token_stream": cached_token_stream,
                    "finalize": cached_finalize,
                }

        answer_chunks: List[str] = []
        state = {"api_error": False, "generation_latency": 0.0}

        def token_stream():
            t1 = time.time()
            try:
                for chunk in self.chain.stream({
                    "context": prep["context_str"],
                    "question": question,
                    "conversation_context": prep["conv_context"],
                }):
                    if chunk:
                        s_chunk = chunk if isinstance(chunk, str) else str(chunk)
                        answer_chunks.append(s_chunk)
                        yield s_chunk
            except Exception as e:
                print(f"[!] Lỗi khi stream mô hình ngôn ngữ (LLM): {e}")
                state["api_error"] = True
                if not answer_chunks:
                    fallback_err = (
                        "Rất tiếc, hệ thống đang gặp gián đoạn kết nối với máy chủ AI. "
                        "Quý công dân vui lòng thử lại sau giây lát hoặc liên hệ cán bộ hướng dẫn tại quầy."
                    )
                    answer_chunks.append(fallback_err)
                    yield fallback_err
            finally:
                state["generation_latency"] = time.time() - t1

        def finalize() -> Dict[str, Any]:
            full_answer = "".join(answer_chunks).strip()
            result = self._build_local_rag_result(
                question=question,
                answer=full_answer,
                sources=prep["sources"],
                api_error=state["api_error"],
                start_total=prep["start_total"],
                retrieval_latency=prep["retrieval_latency"],
                generation_latency=state["generation_latency"],
            )
            if cache_key is not None and result.get("found_in_docs"):
                self._response_cache.set(cache_key, {"answer": result["answer"], "sources": list(result["sources"])})
            return result

        return {
            "is_stream": True,
            "sources": prep["sources"],
            "token_stream": token_stream,
            "finalize": finalize,
        }


def main():
    rag = AdministrativeRAG()
    test_question = "Làm thẻ căn cước cho trẻ dưới 14 tuổi thì cần làm những gì?"
    print("\n" + "=" * 60)
    print(f"[*] Câu hỏi thử nghiệm: {test_question}")
    print("=" * 60)
    res = rag.query(test_question)
    print("\n[+] Câu trả lời:")
    print(res["answer"])
    print("\n[*] Nguồn tài liệu:", res["sources"])
    print(f"[*] Độ trễ: Tìm kiếm {res['latency']['retrieval_sec']}s | LLM {res['latency']['generation_sec']}s | Tổng {res['latency']['total_sec']}s")
    print("=" * 60)


if __name__ == "__main__":
    main()
