"""
Module Phát hiện Câu hỏi Mơ hồ & Chủ động Hỏi lại Làm rõ (Ambiguity Detection & Guided Clarification).
Kiến trúc Lọc 2 Lớp:
  - Lớp 1 (Fast Rule-based Gate < 0.1ms): Quét thực thể thủ tục & kiểm tra SessionState ghim sẵn.
  - Lớp 2 (Vector Distribution Divergence): Đánh giá độ phân tán tài liệu từ ChromaDB.
Áp dụng quy tắc công thái học giọng nói (Voice UI - Rule of Three): Gợi ý tối đa 2-3 phương án ngắn gọn.
"""
import re
from typing import List, Optional, Tuple, Dict, Any
from dataclasses import dataclass, field

from src.rag.dialogue_manager import DialogueSession


@dataclass
class AmbiguityResult:
    """Kết quả đánh giá tính mơ hồ của câu hỏi."""
    is_ambiguous: bool = False
    ambiguity_type: Optional[str] = None       # "missing_procedure", "polysemous", "missing_age_condition"
    missing_slots: List[str] = field(default_factory=list)
    clarification_prompt: Optional[str] = None
    suggested_options: List[str] = field(default_factory=list)

    @property
    def candidates(self) -> List[str]:
        return self.suggested_options


# Danh sách thủ tục cụ thể đã có dữ liệu hoặc phổ biến tại bộ phận Một cửa
SPECIFIC_PROCEDURE_ENTITIES = [
    (r"\b(căn cước|cccd|cmnd|thẻ căn cước)\b", "Thẻ Căn cước"),
    (r"\b(tạm trú|đkttr)\b", "Đăng ký Tạm trú"),
    (r"\b(thường trú|đktt|hộ khẩu)\b", "Đăng ký Thường trú"),
    (r"\b(kết hôn|đăng ký kết hôn|hôn thú)\b", "Đăng ký Kết hôn"),
    (r"\b(khai sinh|giấy khai sinh)\b", "Đăng ký Khai sinh"),
    (r"\b(khai tử|chứng tử)\b", "Đăng ký Khai tử"),
    (r"\b(hộ chiếu|passport)\b", "Cấp Hộ chiếu"),
    (r"\b(giấy phép lái xe|bằng lái|gplx)\b", "Giấy phép lái xe"),
    (r"\b(đăng ký xe|cà vẹt xe)\b", "Đăng ký xe"),
    (r"\b(sổ đỏ|đất đai|nhà đất)\b", "Cấp Giấy chứng nhận quyền sử dụng đất"),
    (r"\b(chứng thực|sao y|chứng thực chữ ký|chứng thực bản sao)\b", "Chứng thực bản sao"),
    (r"\b(xác nhận độc thân|tình trạng hôn nhân|chứng nhận độc thân)\b", "Xác nhận tình trạng hôn nhân"),
]

# Các mẫu câu hỏi mơ hồ, cộc lốc hoặc thiếu thực thể xác định
AMBIGUOUS_PATTERNS = [
    # 1. Hỏi chi phí/lệ phí mà không rõ thủ tục
    (
        r"^(làm\s+)?(cái này|cái đó|thủ tục này|hồ sơ này)?\s*(hết|mất|tốn)?\s*bao nhiêu\s+(tiền|lệ phí|phí)\??$",
        "missing_procedure",
        "Dạ, Quý khách đang cần hỏi lệ phí làm Thẻ Căn cước, Đăng ký Tạm trú hay Đăng ký Kết hôn ạ?",
        ["Thẻ Căn cước", "Đăng ký Tạm trú", "Đăng ký Kết hôn"]
    ),
    # 2. Hỏi thời hạn giải quyết mà không rõ thủ tục
    (
        r"^(làm\s+)?(cái này|cái đó|thủ tục này)?\s*(mất|hết|trong)?\s*(bao lâu|mấy ngày|bao nhiêu ngày)\s*(thì có|thì xong|thì lấy được)?\??$",
        "missing_procedure",
        "Dạ, Quý khách đang cần hỏi thời hạn giải quyết của thủ tục làm Thẻ Căn cước, Đăng ký Tạm trú hay thủ tục nào khác ạ?",
        ["Thẻ Căn cước", "Đăng ký Tạm trú"]
    ),
    # 3. Hỏi thủ tục cấp đổi chung chung
    (
        r"^(cho tôi hỏi\s+)?(thủ tục\s+)?(cấp đổi|đổi lại|cấp lại|làm lại)(\s+cần\s+(gì|những gì))?\??$",
        "polysemous",
        "Dạ, Quý khách đang cần cấp đổi Thẻ Căn cước công dân, Giấy phép lái xe hay Đăng ký xe ạ?",
        ["Thẻ Căn cước", "Giấy phép lái xe", "Đăng ký xe"]
    ),
    # 4. Hỏi về độ tuổi điều kiện
    (
        r"^(cho tôi hỏi\s+)?(bao nhiêu tuổi|mấy tuổi|độ tuổi nào)\s+(thì được|mới được|phải làm)\??$",
        "missing_age_condition",
        "Dạ, Quý khách đang muốn hỏi về độ tuổi làm Thẻ Căn cước hay độ tuổi Đăng ký Kết hôn ạ?",
        ["Làm Thẻ Căn cước", "Đăng ký Kết hôn"]
    ),
    # 5. Hỏi chung chung "cần giấy tờ gì"
    (
        r"^(làm\s+)?(cái này|cái đó|thủ tục này)\s+cần\s+(giấy tờ|hồ sơ gì|những gì)\??$",
        "missing_procedure",
        "Dạ, Quý khách đang cần chuẩn bị hồ sơ làm Thẻ Căn cước, Đăng ký Tạm trú hay Đăng ký Kết hôn ạ?",
        ["Thẻ Căn cước", "Đăng ký Tạm trú", "Đăng ký Kết hôn"]
    ),
    # 6. Hỏi nơi nộp hồ sơ chung chung
    (
        r"^(nộp|làm)\s+(ở đâu|chỗ nào|cơ quan nào)\??$",
        "missing_procedure",
        "Dạ, Quý khách đang cần hỏi địa điểm nộp hồ sơ của Thẻ Căn cước, Tạm trú hay Kết hôn ạ?",
        ["Thẻ Căn cước", "Đăng ký Tạm trú", "Đăng ký Kết hôn"]
    )
]

_COMPILED_PROCEDURE_ENTITIES = [
    (re.compile(pat, re.IGNORECASE), canon_name)
    for pat, canon_name in SPECIFIC_PROCEDURE_ENTITIES
]
_COMPILED_AMBIGUOUS_PATTERNS = [
    (re.compile(pat, re.IGNORECASE), amb_type, clarification_text, options)
    for pat, amb_type, clarification_text, options in AMBIGUOUS_PATTERNS
]
_RECONSTRUCT_FEE_KEYWORDS = ("tiền", "lệ phí", "phí")
_RECONSTRUCT_TIME_KEYWORDS = ("bao lâu", "mấy ngày", "thời hạn")
_RECONSTRUCT_DOCS_KEYWORDS = ("giấy tờ", "hồ sơ", "cần gì")
_RECONSTRUCT_LOC_KEYWORDS = ("ở đâu", "chỗ nào", "nơi nộp")
_DEMONSTRATIVE_AMBIG_WORDS = ("cái này", "cái đó", "thủ tục này", "làm này")
_ACTION_AMBIG_WORDS = ("bao nhiêu", "làm sao", "ở đâu", "thế nào", "cần gì")
_AMBIG_DEMONSTRATIVE_RE = re.compile(r"\b(cái này|cái đó|thủ tục này|hồ sơ này)\b", re.IGNORECASE)

_LEGACY_SOURCE_TITLE_MAP = (
    ("can_cuoc", "Thẻ Căn cước"),
    ("căn cước", "Thẻ Căn cước"),
    ("tam_tru", "Đăng ký Tạm trú"),
    ("tạm trú", "Đăng ký Tạm trú"),
    ("ket_hon", "Đăng ký Kết hôn"),
    ("kết hôn", "Đăng ký Kết hôn"),
    ("khai_sinh", "Đăng ký Khai sinh"),
    ("khai sinh", "Đăng ký Khai sinh"),
    ("khai_tu", "Đăng ký Khai tử"),
    ("khai tử", "Đăng ký Khai tử"),
    ("thuong_tru", "Đăng ký Thường trú"),
    ("thường trú", "Đăng ký Thường trú"),
    ("ho_chieu", "Cấp Hộ chiếu"),
    ("hộ chiếu", "Cấp Hộ chiếu"),
    ("chung_thuc", "Chứng thực bản sao"),
    ("chứng thực", "Chứng thực bản sao"),
    ("hon_nhan", "Xác nhận tình trạng hôn nhân"),
    ("độc thân", "Xác nhận tình trạng hôn nhân"),
    ("lai_xe", "Giấy phép lái xe"),
    ("bằng lái", "Giấy phép lái xe"),
    ("gplx", "Giấy phép lái xe"),
)

_VIET_STEM_WORDS = {
    "thu": "Thủ", "tuc": "tục", "dang": "Đăng", "ky": "ký",
    "cap": "Cấp", "lai": "lại", "doi": "đổi", "moi": "mới",
    "ho": "hộ", "kinh": "kinh", "doanh": "doanh", "the": "thẻ",
    "bao": "bảo", "hiem": "hiểm", "y": "y", "te": "tế",
    "thanh": "thành", "lap": "lập", "giai": "giải", "the_": "thể",
    "giay": "Giấy", "phep": "phép", "xay": "xây", "dung": "dựng",
    "tu": "tư", "phap": "pháp", "ly": "lý", "lich": "lịch",
    "dat": "đất", "dai": "đai", "thue": "thuế", "xa": "xã", "hoi": "hội",
}


def _clean_procedure_title(raw_title: str) -> str:
    """Chuẩn hóa tiêu đề thủ tục từ metadata để hiển thị ngắn gọn trong lời nhắc."""
    title = re.sub(
        r"^(?:QUY\s+ĐỊNH\s+)?THỦ\s+TỤC\s+HÀNH\s+CHÍNH\s*:\s*",
        "",
        (raw_title or "").strip(),
        flags=re.IGNORECASE,
    )
    title = re.sub(r"^(?:Thủ\s+tục\s+)+", "", title, flags=re.IGNORECASE).strip(" :.-")
    if not title:
        return ""
    if title.isupper() and len(title) > 6:
        words = title.split()
        # Giữ nguyên từ viết tắt ngắn <= 5 ký tự trong ngoặc hoặc toàn hoa như BHYT, CCCD, VNeID
        formatted = []
        for idx, w in enumerate(words):
            stripped = w.strip("(),.-/")
            if stripped in ("BHYT", "BHXH", "CCCD", "CMND", "GPLX", "VSSID", "VNEID"):
                formatted.append(w)
            elif idx == 0:
                formatted.append(w.capitalize())
            else:
                formatted.append(w.lower())
        title = " ".join(formatted)
    return title[:1].upper() + title[1:] if title else ""


def _format_doc_procedure_title(doc: Optional[Any], src: str) -> str:
    """Suy ra tên hiển thị của thủ tục từ legacy stem hoặc metadata tài liệu."""
    src_lower = (src or "").lower()
    if isinstance(doc, dict):
        meta = doc.get("metadata", doc)
    else:
        meta = getattr(doc, "metadata", None) if doc is not None else None
    proc_title_raw = str(meta.get("procedure_title", "") or "") if isinstance(meta, dict) else ""

    probe = f"{src_lower} {proc_title_raw.lower()}"
    for needle, canon in _LEGACY_SOURCE_TITLE_MAP:
        if needle in probe:
            return canon

    if proc_title_raw:
        cleaned = _clean_procedure_title(proc_title_raw)
        if cleaned:
            return cleaned

    if doc is not None:
        content = str(getattr(doc, "page_content", "") or "")
        m = re.search(r"\[THỦ TỤC:\s*([^\]]+)\]", content)
        if m:
            cleaned = _clean_procedure_title(m.group(1))
            if cleaned:
                return cleaned

    stem = re.sub(r"\.[^.]+$", "", src.rsplit("/", 1)[-1].rsplit("\\", 1)[-1])
    stem = re.sub(r"^(?:thu_tuc_|huong_dan_|quy_dinh_)", "", stem.lower())
    tokens = [t for t in stem.split("_") if t]
    if tokens:
        words = [_VIET_STEM_WORDS.get(t, t) for t in tokens]
        words[0] = words[0][:1].upper() + words[0][1:]
        return " ".join(words)
    return src


def _extract_dynamic_aliases(proc_title: str, source_file: str) -> List[str]:
    """Sinh các cụm từ khóa nhận diện thủ tục mới từ tiêu đề và tên file trong KB."""
    aliases: List[str] = []
    cleaned = _clean_procedure_title(proc_title)
    if cleaned:
        cl_lower = cleaned.lower()
        aliases.append(cl_lower)
        # Bỏ phần trong ngoặc đơn và tách thành các cụm con có nghĩa (>= 2 từ)
        no_parens = re.sub(r"\([^)]*\)", "", cl_lower).strip()
        if no_parens and no_parens != cl_lower:
            aliases.append(no_parens)
        for seg in re.split(r"[,;/]", no_parens):
            seg = seg.strip()
            if len(seg.split()) >= 2:
                aliases.append(seg)
            # Cắt tiền tố hành động phổ biến để khớp câu nói tự nhiên (vd: "đăng ký thành lập hộ kinh doanh" -> "hộ kinh doanh")
            core = re.sub(
                r"^(?:thủ\s+tục\s+|đăng\s+ký\s+|cấp\s+lại\s*,?\s*cấp\s+đổi\s+|cấp\s+lại\s+|cấp\s+đổi\s+|cấp\s+|thành\s+lập\s+|gia\s+hạn\s+)+",
                "",
                seg,
                flags=re.IGNORECASE,
            ).strip()
            if len(core.split()) >= 2:
                aliases.append(core)
                core_words = core.split()
                if len(core_words) >= 5:
                    for n_words in (3, 4):
                        prefix_phrase = " ".join(core_words[:n_words])
                        if core_words[n_words - 1] not in ("của", "về", "cho", "và", "tại", "trong", "nhà"):
                            aliases.append(prefix_phrase)
            # Bỏ từ phân loại "thẻ ", "sổ ", "giấy " (giữ nguyên "giấy phép", "giấy chứng nhận", "giấy xác nhận")
            bare = re.sub(
                r"^(?:thẻ|sổ|hồ\s+sơ|giấy(?!\s+(?:phép|chứng\s+nhận|xác\s+nhận|khai)))\s+",
                "",
                core,
                flags=re.IGNORECASE,
            ).strip()
            if len(bare.split()) >= 2:
                aliases.append(bare)

        # Lấy từ viết tắt trong ngoặc đơn như (BHYT), (GPLX), (CCCD)
        for acr in re.findall(r"\(([A-Za-z0-9]{3,10})\)", proc_title or ""):
            aliases.append(acr.lower())

    stem = re.sub(r"\.[^.]+$", "", (source_file or "").rsplit("/", 1)[-1].rsplit("\\", 1)[-1])
    stem_clean = re.sub(r"^(?:thu_tuc_|huong_dan_|quy_dinh_)", "", stem.lower()).replace("_", " ").strip()
    if len(stem_clean.split()) >= 2:
        aliases.append(stem_clean)

    dedup: List[str] = []
    seen = set()
    for a in aliases:
        a = re.sub(r"\s+", " ", a).strip()
        if a and a not in seen:
            seen.add(a)
            dedup.append(a)
    return dedup


class AmbiguityDetector:
    """Bộ phát hiện mơ hồ và điều phối câu hỏi làm rõ."""

    def __init__(self, vector_store: Optional[Any] = None, similarity_threshold: Optional[float] = None):
        self.vector_store = vector_store
        if similarity_threshold is None:
            try:
                from src.config import SIMILARITY_THRESHOLD
                similarity_threshold = SIMILARITY_THRESHOLD
            except Exception:
                similarity_threshold = 0.70
        self.similarity_threshold = float(similarity_threshold)
        self._dynamic_entity_patterns: List[Tuple[re.Pattern, str]] = []
        self._registered_sources: set = set()
        self._synced_store: bool = False

    def register_procedures_from_docs(self, docs_or_metadatas: List[Any]) -> None:
        """Tự động đăng ký các thực thể thủ tục từ danh sách Document/metadata trong KB."""
        if not docs_or_metadatas:
            return
        added = False
        for item in docs_or_metadatas:
            meta = item.get("metadata", item) if isinstance(item, dict) else getattr(item, "metadata", None)
            if not isinstance(meta, dict):
                continue
            src = str(meta.get("source_file", "") or meta.get("source", "")).strip()
            proc_title = str(meta.get("procedure_title", "") or "").strip()
            dedup_key = f"{src}|{proc_title}"
            if not (src or proc_title) or dedup_key in self._registered_sources:
                continue
            self._registered_sources.add(dedup_key)

            canon = _format_doc_procedure_title(item, src)
            if not canon and proc_title:
                canon = _clean_procedure_title(proc_title)
            if not canon:
                continue

            for alias in _extract_dynamic_aliases(proc_title or canon, src):
                pat = re.compile(rf"\b{re.escape(alias)}\b", re.IGNORECASE)
                self._dynamic_entity_patterns.append((pat, canon))
                added = True

        if added:
            self._dynamic_entity_patterns.sort(key=lambda pair: len(pair[0].pattern), reverse=True)

    def _ensure_dynamic_procedures_loaded(self) -> None:
        """Nạp lười danh sách thủ tục thực tế từ vector_store.get() (an toàn với mock)."""
        if self._synced_store or self.vector_store is None:
            return
        self._synced_store = True
        get_fn = getattr(self.vector_store, "get", None)
        if not callable(get_fn):
            return
        try:
            raw = get_fn(include=["metadatas"])
        except TypeError:
            try:
                raw = get_fn()
            except Exception:
                return
        except Exception:
            return

        if isinstance(raw, dict) and isinstance(raw.get("metadatas"), list):
            self.register_procedures_from_docs(raw["metadatas"])

    def extract_procedure_entity(self, text: str) -> Optional[str]:
        """Trích xuất thực thể thủ tục cụ thể nếu có trong câu hỏi."""
        if not text:
            return None
        text_lower = text.lower()
        for compiled_pat, canon_name in _COMPILED_PROCEDURE_ENTITIES:
            if compiled_pat.search(text_lower):
                return canon_name

        self._ensure_dynamic_procedures_loaded()
        for compiled_pat, canon_name in self._dynamic_entity_patterns:
            if compiled_pat.search(text_lower):
                return canon_name
        return None

    def fast_rule_check(self, query: str, session: Optional[DialogueSession] = None) -> AmbiguityResult:
        """
        Lớp 1 (Fast Rule-based Gate < 0.1ms):
        - Nếu câu hỏi đã có thực thể thủ tục -> KHÔNG MƠ HỒ.
        - Nếu SessionState đã ghim thủ tục trước đó -> KHÔNG MƠ HỒ (đang nối tiếp mạch).
        - Khớp với các mẫu câu mơ hồ điển hình.
        """
        clean_q = query.strip()
        q_lower = clean_q.lower()

        # 1. Kiểm tra xem trong câu hỏi đã có tên thủ tục rõ ràng chưa
        found_entity = self.extract_procedure_entity(q_lower)
        if found_entity:
            # Có thủ tục rõ ràng -> Cập nhật vào session và cho qua ngay
            if session:
                session.update_slots(procedure_name=found_entity)
            return AmbiguityResult(is_ambiguous=False)

        # 2. Kiểm tra xem phiên hội thoại đã có thủ tục ghim từ các câu trước chưa
        if session and session.slots.procedure_name:
            # Đã có ngữ cảnh thủ tục ghim từ trước (ví dụ câu trước vừa hỏi Căn cước, câu này hỏi "hết bao nhiêu tiền?")
            return AmbiguityResult(is_ambiguous=False)

        # 3. Quét các mẫu câu mơ hồ kinh điển
        for compiled_pat, amb_type, clarification_text, options in _COMPILED_AMBIGUOUS_PATTERNS:
            if compiled_pat.search(q_lower):
                return AmbiguityResult(
                    is_ambiguous=True,
                    ambiguity_type=amb_type,
                    missing_slots=["procedure_name"],
                    clarification_prompt=clarification_text,
                    suggested_options=options
                )

        # 4. Kiểm tra các câu hỏi ngắn (<= 6 từ) chứa từ khóa chỉ định mơ hồ
        words = q_lower.split()
        if len(words) <= 6:
            has_demonstrative = any(w in q_lower for w in _DEMONSTRATIVE_AMBIG_WORDS)
            has_action = any(w in q_lower for w in _ACTION_AMBIG_WORDS)
            if has_demonstrative and has_action:
                return AmbiguityResult(
                    is_ambiguous=True,
                    ambiguity_type="missing_procedure",
                    missing_slots=["procedure_name"],
                    clarification_prompt="Dạ, Quý khách đang cần hỏi về thủ tục làm Thẻ Căn cước, Đăng ký Tạm trú hay Đăng ký Kết hôn ạ?",
                    suggested_options=["Thẻ Căn cước", "Đăng ký Tạm trú", "Đăng ký Kết hôn"]
                )

        return AmbiguityResult(is_ambiguous=False)

    def vector_entropy_check(
        self,
        query: str,
        docs_with_scores: List[Tuple[Any, float]],
        session: Optional[DialogueSession] = None,
        threshold: Optional[float] = None,
    ) -> AmbiguityResult:
        """
        Lớp 2 (Phân tích Độ phân tán Vector - Vector Entropy Check):
        Được gọi sau khi truy vấn ChromaDB nếu Lớp 1 chưa chắc chắn.
        Nếu các tài liệu tìm được thuộc nhiều file thủ tục hoàn toàn khác nhau
        và điểm số phân tán sàn sàn nhau (không có kết quả nào vượt trội).
        """
        # Nếu câu hỏi đã rõ hoặc session đã ghim, bỏ qua Lớp 2
        if session and session.slots.procedure_name:
            return AmbiguityResult(is_ambiguous=False)

        if not docs_with_scores or len(docs_with_scores) < 2:
            return AmbiguityResult(is_ambiguous=False)

        # Lấy danh sách tên file nguồn và đại diện Document từ metadata
        sources: List[str] = []
        source_docs: Dict[str, Any] = {}
        scores = []
        for doc, score in docs_with_scores:
            meta = getattr(doc, "metadata", None) or {}
            src = str(meta.get("source_file", "") or meta.get("source", ""))
            if src and src not in source_docs:
                sources.append(src)
                source_docs[src] = doc
            scores.append(score)

        # Nếu top 2-3 tài liệu thuộc >= 2 tệp luật khác nhau và điểm nằm trong vùng lưỡng lự [0.35, similarity_threshold)
        # (dưới 0.35 là câu hỏi OOD như thời tiết/visa -> nhường cho Web Search Fallback)
        upper_threshold = float(self.similarity_threshold if threshold is None else threshold)
        if len(sources) >= 2 and 0.35 <= scores[0] < upper_threshold:
            score_diff = abs(scores[0] - scores[1])
            # Điểm số xấp xỉ nhau (chênh lệch < 0.08) -> Bằng chứng toán học câu hỏi bị phân tán ngữ nghĩa
            if score_diff < 0.08:
                options = []
                for src in sources[:3]:
                    title = _format_doc_procedure_title(source_docs.get(src), src)
                    if title and title not in options:
                        options.append(title)
                if not options:
                    options = ["Thẻ Căn cước", "Đăng ký Tạm trú"]

                opts_text = ", ".join(options)
                return AmbiguityResult(
                    is_ambiguous=True,
                    ambiguity_type="polysemous",
                    missing_slots=["procedure_name"],
                    clarification_prompt=f"Dạ, câu hỏi của Quý khách có thể liên quan đến {opts_text}. Quý khách vui lòng cho biết rõ tên thủ tục cần hỗ trợ ạ?",
                    suggested_options=options
                )

        return AmbiguityResult(is_ambiguous=False)

    def evaluate(
        self,
        query: str,
        session: Optional[DialogueSession] = None,
        docs_with_scores: Optional[List[Tuple[Any, float]]] = None
    ) -> AmbiguityResult:
        """Đánh giá toàn diện cả 2 lớp."""
        # 1. Chạy Lớp 1 siêu tốc (< 0.1ms)
        l1_res = self.fast_rule_check(query, session)
        if l1_res.is_ambiguous:
            return l1_res

        # 2. Nếu có kết quả vector từ ChromaDB, chạy Lớp 2
        if docs_with_scores is not None:
            l2_res = self.vector_entropy_check(query, docs_with_scores, session)
            if l2_res.is_ambiguous:
                return l2_res

        return AmbiguityResult(is_ambiguous=False)

    def reconstruct_query(
        self,
        original_raw_query: str = "",
        clarification_answer: str = "",
        session: Optional[DialogueSession] = None,
        original_query: Optional[str] = None,
        user_clarification: Optional[str] = None,
        missing_slots: Optional[List[str]] = None
    ) -> str:
        """
        Tái cấu trúc câu hỏi hoàn chỉnh (Query Reconstruction):
        Ghép câu hỏi gốc (hỏi về lệ phí, thời hạn, nơi nộp) với câu trả lời làm rõ của người dân.
        Đồng thời ghim thủ tục vào SessionState Tầng 1.
        """
        if original_query is not None:
            original_raw_query = original_query
        if user_clarification is not None:
            clarification_answer = user_clarification
        clean_ans = clarification_answer.strip()
        found_entity = self.extract_procedure_entity(clean_ans)
        
        target_procedure = found_entity or clean_ans
        if session:
            # Nếu có danh sách missing_slots chỉ định, ưu tiên cập nhật đúng slot đó
            if missing_slots and "procedure_name" not in missing_slots:
                pass
            else:
                session.update_slots(procedure_name=target_procedure)

        orig_lower = original_raw_query.lower()
        
        # 1. Nếu hỏi về chi phí / lệ phí
        if any(w in orig_lower for w in _RECONSTRUCT_FEE_KEYWORDS):
            return f"Lệ phí làm thủ tục {target_procedure} hết bao nhiêu tiền?"
            
        # 2. Nếu hỏi về thời hạn
        if any(w in orig_lower for w in _RECONSTRUCT_TIME_KEYWORDS):
            return f"Thời hạn giải quyết thủ tục {target_procedure} là bao lâu?"
            
        # 3. Nếu hỏi về hồ sơ / giấy tờ
        if any(w in orig_lower for w in _RECONSTRUCT_DOCS_KEYWORDS):
            return f"Hồ sơ và giấy tờ cần chuẩn bị cho thủ tục {target_procedure} gồm những gì?"
            
        # 4. Nếu hỏi về địa điểm nộp
        if any(w in orig_lower for w in _RECONSTRUCT_LOC_KEYWORDS):
            return f"Địa điểm nộp hồ sơ thủ tục {target_procedure} ở đâu?"
            
        # 5. Mặc định ghép nối tự nhiên
        clean_orig = _AMBIG_DEMONSTRATIVE_RE.sub(target_procedure, original_raw_query)
        if target_procedure.lower() not in clean_orig.lower():
            clean_orig = f"{clean_orig} (đối với thủ tục {target_procedure})"
        return clean_orig
