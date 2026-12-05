"""
Module Quản lý Hội thoại Đa lượt & Bộ nhớ Ngữ cảnh Thông minh (Multi-turn Dialogue Manager).
Thiết kế Kiến trúc 2 Tầng:
  - Tầng 1 (Pinned Session Slots): Ghim vĩnh viễn thủ tục cốt lõi & đối tượng xuyên suốt phiên.
  - Tầng 2 (Sliding-window Buffer): Lưu 3-5 lượt đối đáp gần nhất để giải quyết đại từ nối tiếp.
Tự động dọn dẹp ngữ cảnh (Session Auto-Flush) khi camera phát hiện người đó rời đi.
"""
import json
import re
import sqlite3
import time
import threading
import unicodedata
from pathlib import Path
from typing import Dict, List, Optional, Any, Union
from dataclasses import dataclass, field, asdict


def _strip_accents(text: str) -> str:
    """Loại bỏ dấu tiếng Việt để chuẩn hóa định danh nhóm thủ tục."""
    text = text.replace("đ", "d").replace("Đ", "D")
    nfkd = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in nfkd if not unicodedata.combining(ch))


class SessionState:
    """Định nghĩa các trạng thái của một phiên hội thoại."""
    NORMAL = "NORMAL"
    AWAITING_CLARIFICATION = "AWAITING_CLARIFICATION"


_PROCEDURE_KEYWORDS: Dict[str, str] = {
    "thẻ căn cước": "thẻ căn cước",
    "căn cước": "căn cước",
    "đăng ký kết hôn": "đăng ký kết hôn",
    "kết hôn": "đăng ký kết hôn",
    "khai sinh": "đăng ký khai sinh",
    "khai tử": "đăng ký khai tử",
    "tạm trú": "đăng ký tạm trú",
    "thường trú": "đăng ký thường trú",
    "hộ chiếu": "cấp hộ chiếu",
    "visa": "thủ tục visa",
    "sổ đỏ": "sang tên sổ đỏ",
    "đất đai": "thủ tục đất đai",
    "chứng thực": "chứng thực bản sao",
    "sao y": "chứng thực bản sao",
    "công chứng": "chứng thực bản sao",
    "tình trạng hôn nhân": "xác nhận tình trạng hôn nhân",
    "độc thân": "xác nhận tình trạng hôn nhân",
    "giấy phép lái xe": "cấp đổi giấy phép lái xe",
    "bằng lái": "cấp đổi giấy phép lái xe",
    "gplx": "cấp đổi giấy phép lái xe",
    "hộ kinh doanh": "đăng ký hộ kinh doanh",
    "bảo hiểm y tế": "cấp lại thẻ bảo hiểm y tế",
    "thẻ bhyt": "cấp lại thẻ bảo hiểm y tế",
    "bhyt": "cấp lại thẻ bảo hiểm y tế",
    # Hỗ trợ tiếng Việt không dấu (Accentless input)
    "the can cuoc": "thẻ căn cước",
    "can cuoc": "căn cước",
    "dang ky ket hon": "đăng ký kết hôn",
    "ket hon": "đăng ký kết hôn",
    "khai tu": "đăng ký khai tử",
    "tam tru": "đăng ký tạm trú",
    "thuong tru": "đăng ký thường trú",
    "ho chieu": "cấp hộ chiếu",
    "so do": "sang tên sổ đỏ",
    "dat dai": "thủ tục đất đai",
    "chung thuc": "chứng thực bản sao",
    "cong chung": "chứng thực bản sao",
    "tinh trang hon nhan": "xác nhận tình trạng hôn nhân",
    "doc than": "xác nhận tình trạng hôn nhân",
    "giay phep lai xe": "cấp đổi giấy phép lái xe",
    "bang lai": "cấp đổi giấy phép lái xe",
    "ho kinh doanh": "đăng ký hộ kinh doanh",
    "bao hiem y te": "cấp lại thẻ bảo hiểm y tế",
    "the bhyt": "cấp lại thẻ bảo hiểm y tế",
}

_TARGET_KEYWORDS: Dict[str, str] = {
    "dưới 14 tuổi": "trẻ em dưới 14 tuổi",
    "trẻ em": "trẻ em",
    "trẻ nhỏ": "trẻ em",
    "người lớn": "người từ 14 tuổi trở lên",
    "từ 14 tuổi": "người từ 14 tuổi trở lên",
}

_ACTION_KEYWORDS: Dict[str, str] = {
    "cấp mới": "cấp mới",
    "làm mới": "cấp mới",
    "lần đầu": "cấp mới lần đầu",
    "cấp đổi": "cấp đổi",
    "đổi lại": "cấp đổi",
    "cấp lại": "cấp lại do bị mất",
    "bị mất": "cấp lại do bị mất",
    "mất thẻ": "cấp lại do bị mất",
}

_FACET_KEYWORDS: Dict[str, tuple] = {
    "documents": ("hồ sơ", "giấy tờ", "thành phần", "chuẩn bị", "mang theo", "cần gì", "những gì"),
    "fee": ("lệ phí", "chi phí", "bao nhiêu tiền", "mức thu", "mất tiền", "miễn phí", "đóng tiền", "phí"),
    "processing_time": ("bao lâu", "mấy ngày", "thời hạn", "thời gian trả", "khi nào nhận", "mất mấy"),
    "location": ("ở đâu", "chỗ nào", "nộp ở", "địa điểm", "cơ quan nào", "quầy nào", "bộ phận"),
    "navigation": ("dẫn tôi", "đưa tôi", "dẫn tới", "qua phòng", "tới bàn", "đến phòng"),
}


@dataclass
class SessionSlots:
    """Tầng 1: Các thực thể then chốt được ghim chặt trong suốt cuộc trò chuyện."""
    procedure_name: Optional[str] = None      # Ví dụ: "Thẻ căn cước", "Đăng ký tạm trú"
    target_citizen: Optional[str] = None      # Ví dụ: "Trẻ em dưới 14 tuổi", "Người lớn"
    action_type: Optional[str] = None         # Ví dụ: "Cấp mới lần đầu", "Cấp đổi", "Cấp lại"
    custom_attributes: Dict[str, Any] = field(default_factory=dict)
    asked_facets: List[str] = field(default_factory=list)
    suggested_facets: List[str] = field(default_factory=list)

    def is_empty(self) -> bool:
        return not (self.procedure_name or self.target_citizen or self.action_type or self.custom_attributes)

    @staticmethod
    def _canonical_procedure_group(name: Optional[str]) -> str:
        """Quy chuẩn tên thủ tục về nhóm định danh thống nhất để tránh reset nhầm slot khi khác chữ hoa/tiền tố."""
        if not name:
            return ""
        s = name.lower().strip()
        if "căn cước" in s or "can cuoc" in s or "cccd" in s or "cmnd" in s:
            return "can_cuoc"
        if "giấy phép lái xe" in s or "giay phep lai xe" in s or "bằng lái" in s or "bang lai" in s or "gplx" in s:
            return "gplx"
        if "kết hôn" in s or "ket hon" in s:
            return "ket_hon"
        if "khai sinh" in s:
            return "khai_sinh"
        if "khai tử" in s or "khai tu" in s:
            return "khai_tu"
        if "tạm trú" in s or "tam tru" in s:
            return "tam_tru"
        if "thường trú" in s or "thuong tru" in s:
            return "thuong_tru"
        if "hộ chiếu" in s or "ho chieu" in s:
            return "ho_chieu"
        if "đất đai" in s or "dat dai" in s or "sổ đỏ" in s or "so do" in s or "quyền sử dụng đất" in s:
            return "dat_dai"
        if "chứng thực" in s or "chung thuc" in s or "sao y" in s or "công chứng" in s or "cong chung" in s:
            return "chung_thuc"
        if "tình trạng hôn nhân" in s or "tinh trang hon nhan" in s or "độc thân" in s or "doc than" in s:
            return "doc_than"
        if "đăng ký xe" in s or "dang ky xe" in s:
            return "dang_ky_xe"
        if "bảo hiểm y tế" in s or "bao hiem y te" in s or "bhyt" in s:
            return "bao_hiem_y_te"
        if "hộ kinh doanh" in s or "ho kinh doanh" in s:
            return "ho_kinh_doanh"
        if "visa" in s:
            return "visa"

        # Chuẩn hóa động cho mọi thủ tục mới chưa liệt kê cứng
        norm = _strip_accents(s)
        norm = re.sub(r"^(?:quy\s+dinh\s+)?(?:thu\s+tuc\s+hanh\s+chinh\s*:\s*)?", "", norm)
        norm = re.sub(r"\([^)]*\)", "", norm)
        norm = re.sub(
            r"^(?:thu\s+tuc\s+|dang\s+ky\s+|cap\s+lai\s*,?\s*cap\s+doi\s+|cap\s+lai\s+|cap\s+doi\s+|cap\s+moi\s+|cap\s+|thanh\s+lap\s+|lam\s+|thuc\s+hien\s+)+",
            "",
            norm,
        )
        norm = re.sub(r"^(?:the|giay|so|ho\s+so)\s+", "", norm)
        norm = re.sub(r"[^a-z0-9]+", "_", norm).strip("_")
        return norm or s

    def pin_procedure_if_empty(self, retrieved_procedure: Optional[str]) -> None:
        """Ghim động tên thủ tục từ metadata tài liệu RAG vừa truy hồi khi slot đang trống."""
        if self.procedure_name or not retrieved_procedure:
            return
        cleaned = re.sub(
            r"^(?:QUY\s+ĐỊNH\s+)?THỦ\s+TỤC\s+HÀNH\s+CHÍNH\s*:\s*",
            "",
            retrieved_procedure.strip(),
            flags=re.IGNORECASE,
        )
        cleaned = re.sub(r"^(?:Thủ\s+tục\s+)+", "", cleaned, flags=re.IGNORECASE).strip(" :.-")
        if cleaned:
            self.procedure_name = cleaned.lower()

    def update_from_query(self, query: str):
        """Tự động trích xuất thực thể thủ tục, đối tượng, hình thức từ câu hỏi."""
        if not query:
            return
        q = query.lower()
        for kw, proc in _PROCEDURE_KEYWORDS.items():
            if kw in q:
                if self.procedure_name:
                    if self._canonical_procedure_group(self.procedure_name) != self._canonical_procedure_group(proc):
                        # Đổi sang thủ tục hoàn toàn mới -> reset các slot phụ thuộc của thủ tục cũ
                        self.target_citizen = None
                        self.action_type = None
                        self.custom_attributes.clear()
                        self.asked_facets.clear()
                        self.suggested_facets.clear()
                        self.procedure_name = proc
                else:
                    self.procedure_name = proc
                break

        for kw, tgt in _TARGET_KEYWORDS.items():
            if kw in q:
                self.target_citizen = tgt
                break

        for kw, act in _ACTION_KEYWORDS.items():
            if kw in q:
                self.action_type = act
                break

    def record_facets(self, query: str, answer: str = "") -> List[str]:
        """Nhận diện các khía cạnh đã hỏi/đã trả lời trong lượt hội thoại (hỗ trợ gợi ý chủ động DST)."""
        q_low = (query or "").lower()
        combined = f"{q_low} {(answer or '').lower()}"
        newly_seen: List[str] = []
        for facet, kws in _FACET_KEYWORDS.items():
            # Khía cạnh từ câu hỏi người dân luôn ghi nhận; câu trả lời chỉ ghi nhận nếu đủ rõ
            if any(kw in q_low for kw in kws) or (facet != "navigation" and any(kw in combined for kw in kws[:3])):
                if facet not in self.asked_facets:
                    self.asked_facets.append(facet)
                    newly_seen.append(facet)
        return newly_seen

    def format_pinned_context(self) -> str:
        """Xuất thông tin đã ghim thành đoạn tóm tắt súc tích cho LLM."""
        parts = []
        if self.procedure_name:
            parts.append(f"Thủ tục chính: {self.procedure_name}")
        if self.target_citizen:
            parts.append(f"Đối tượng áp dụng: {self.target_citizen}")
        if self.action_type:
            parts.append(f"Hình thức thực hiện: {self.action_type}")
        for k, v in self.custom_attributes.items():
            parts.append(f"{k}: {v}")
        if not parts:
            return ""
        return "THÔNG TIN CỐT LÕI ĐÃ XÁC ĐỊNH TRONG PHIÊN NÀY:\n" + "\n".join([f"  • {p}" for p in parts])


@dataclass
class DialogueTurn:
    """Lưu trữ một cặp tương tác (Hỏi - Đáp)."""
    turn_id: int
    user_query: str
    assistant_response: str
    timestamp: float = field(default_factory=time.time)
    source_type: str = "rag"  # "rag", "guardrail", "web", "clarification"


class DialogueSession:
    """Quản lý toàn bộ ngữ cảnh hội thoại của một người dùng cụ thể."""

    def __init__(self, track_id: Optional[int] = None, max_history_turns: int = 4):
        self.track_id = track_id
        self.max_history_turns = max_history_turns
        self.created_at = time.time()
        self.last_active_at = time.time()
        
        # Tầng 1: Hồ sơ phiên cốt lõi (Ghim vĩnh viễn)
        self.slots = SessionSlots()
        
        # Tầng 2: Cửa sổ trượt các lượt đối đáp gần nhất
        self.turns: List[DialogueTurn] = []
        self._turn_counter: int = 0
        
        # Trạng thái hội thoại: "NORMAL" hoặc "AWAITING_CLARIFICATION"
        self.state: str = SessionState.NORMAL
        self.pending_raw_query: Optional[str] = None
        self.pending_missing_slot: Optional[str] = None
        self.pending_clarification: Optional[Dict[str, Any]] = None

    def get_context_prompt(self) -> str:
        """Alias cho build_llm_context() để tương thích các module khác."""
        return self.build_llm_context()

    def add_turn(
        self,
        user_query: str = "",
        assistant_response: str = "",
        source_type: str = "rag",
        question: Optional[str] = None,
        answer: Optional[str] = None
    ):
        """Ghi nhận một lượt tương tác mới vào phiên."""
        if question is not None:
            user_query = question
        if answer is not None:
            assistant_response = answer

        self.last_active_at = time.time()
        max_existing = max((t.turn_id for t in self.turns), default=0)
        self._turn_counter = max(self._turn_counter, max_existing) + 1
        turn = DialogueTurn(
            turn_id=self._turn_counter,
            user_query=user_query.strip(),
            assistant_response=assistant_response.strip(),
            source_type=source_type
        )
        self.turns.append(turn)
        
        # Cắt tỉa theo cửa sổ trượt (Sliding Window), chỉ giữ max_history_turns lượt gần nhất
        if len(self.turns) > self.max_history_turns:
            self.turns = self.turns[-self.max_history_turns:]

    def update_slots(self, procedure_name: Optional[str] = None, 
                     target_citizen: Optional[str] = None, 
                     action_type: Optional[str] = None, 
                     **kwargs):
        """Cập nhật các thực thể cốt lõi ở Tầng 1."""
        self.last_active_at = time.time()
        if procedure_name:
            new_proc = procedure_name.strip()
            if self.slots.procedure_name and (
                SessionSlots._canonical_procedure_group(new_proc)
                != SessionSlots._canonical_procedure_group(self.slots.procedure_name)
            ):
                self.slots.target_citizen = None
                self.slots.action_type = None
                self.slots.custom_attributes.clear()
                self.slots.asked_facets.clear()
                self.slots.suggested_facets.clear()
            self.slots.procedure_name = new_proc
        if target_citizen:
            self.slots.target_citizen = target_citizen.strip()
        if action_type:
            self.slots.action_type = action_type.strip()
        if kwargs:
            self.slots.custom_attributes.update(kwargs)

    def set_awaiting_clarification(self, raw_query: str, missing_slot: str):
        """Đặt trạng thái đang chờ người dân trả lời làm rõ câu hỏi."""
        self.state = SessionState.AWAITING_CLARIFICATION
        self.pending_raw_query = raw_query.strip()
        self.pending_missing_slot = missing_slot.strip()
        if self.pending_clarification is None:
            self.pending_clarification = {
                "original_query": self.pending_raw_query,
                "missing_slots": [self.pending_missing_slot],
                "candidates": [],
            }
        self.last_active_at = time.time()

    def resolve_clarification(self) -> Optional[str]:
        """Giải phóng trạng thái chờ làm rõ, trả về câu hỏi gốc đang chờ."""
        raw_q = self.pending_raw_query or (
            self.pending_clarification.get("original_query") if self.pending_clarification else None
        )
        self.state = SessionState.NORMAL
        self.pending_raw_query = None
        self.pending_missing_slot = None
        self.pending_clarification = None
        self.last_active_at = time.time()
        return raw_q

    def format_history_for_prompt(self) -> str:
        """Định dạng lịch sử hội thoại gần nhất thành văn bản sạch sẽ cho LLM."""
        if not self.turns:
            return ""
        lines = []
        for t in self.turns:
            lines.append(f"Công dân: {t.user_query}")
            # Rút gọn câu trả lời cũ nếu quá dài để tiết kiệm token
            resp_summary = t.assistant_response
            if len(resp_summary) > 220:
                resp_summary = resp_summary[:217] + "..."
            lines.append(f"Robot: {resp_summary}")
        return "\n".join(lines)

    def build_llm_context(self) -> str:
        """
        Ghép toàn bộ ngữ cảnh 2 tầng thành khối hướng dẫn chuẩn cho Não bộ RAG:
        - Tầng 1: Pinned Slots
        - Tầng 2: Recent Dialogues
        """
        sections = []
        pinned = self.slots.format_pinned_context()
        if pinned:
            sections.append(pinned)
            
        history = self.format_history_for_prompt()
        if history:
            sections.append("LỊCH SỬ CÁC LƯỢT ĐỐI ĐÁP GẦN NHẤT TRONG PHIÊN NÀY:\n" + history)
            
        if not sections:
            return ""
            
        return (
            "NGỮ CẢNH HỘI THOẠI ĐA LƯỢT (dùng để giải nghĩa đại từ thay thế):\n"
            + "\n".join(sections)
        )


class DialogueSessionManager:
    """
    Bộ điều phối toàn bộ các phiên làm việc của hệ thống:
    - Quản lý phiên theo Track ID của camera
    - Hỗ trợ phiên mặc định (Track ID = 0) cho chế độ gõ phím / không có camera
    - Tự động xóa phiên khi người dùng rời đi (Track ID biến mất)
    """

    def __init__(
        self,
        max_history_turns: int = 4,
        session_timeout_sec: float = 120.0,
        max_window_turns: Optional[int] = None,
        db_path: Optional[Union[str, Path]] = None,
    ):
        if max_window_turns is not None:
            max_history_turns = max_window_turns
        self.max_history_turns = max_history_turns
        self.session_timeout_sec = session_timeout_sec
        self._lock = threading.RLock()
        self.sessions: Dict[int, DialogueSession] = {}
        self.db_path = str(db_path) if db_path is not None else None
        self._conn: Optional[sqlite3.Connection] = None

        # Phiên mặc định cho Text Mode hoặc khi không bật Camera
        self.default_session = DialogueSession(track_id=0, max_history_turns=max_history_turns)
        self.sessions[0] = self.default_session

        if self.db_path is not None:
            self._open_sqlite_with_recovery()

    def _open_sqlite_with_recovery(self) -> None:
        """Khởi tạo SQLite store; tự động cô lập DB hỏng hoặc hạ về RAM nếu DB không mở được."""
        try:
            self._init_sqlite_store()
            self._load_sessions_from_db()
            return
        except sqlite3.Error as exc:
            print(f"[⚠️ SQLITE SESSION] Lỗi khởi tạo SQLite '{self.db_path}': {exc}")
            self.close()
            if (
                isinstance(exc, sqlite3.DatabaseError)
                and not isinstance(exc, sqlite3.OperationalError)
                and self.db_path
                and self.db_path != ":memory:"
            ):
                db_file = Path(self.db_path)
                if db_file.exists():
                    corrupt_backup = db_file.with_name(f"{db_file.name}.corrupt.{int(time.time())}")
                    try:
                        db_file.replace(corrupt_backup)
                        print(f"[*] Đã cách ly DB lỗi sang '{corrupt_backup.name}' và tạo lại DB mới.")
                        self._init_sqlite_store()
                        self._load_sessions_from_db()
                        return
                    except Exception as rec_exc:
                        print(f"[⚠️ SQLITE SESSION] Không thể khôi phục SQLite ({rec_exc}).")
                        self.close()
            print("[⚠️ SQLITE SESSION] Chuyển sang bộ nhớ phiên tạm (RAM-only) để hệ thống vẫn hoạt động.")
            self._conn = None

    def _init_sqlite_store(self) -> None:
        """Khởi tạo bảng SQLite lưu bền vững phiên đối thoại (Điểm nghẽn 7)."""
        if self.db_path != ":memory:":
            Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(self.db_path, timeout=5.0, check_same_thread=False)
        if self.db_path != ":memory:":
            try:
                self._conn.execute("PRAGMA journal_mode=WAL")
                self._conn.execute("PRAGMA synchronous=NORMAL")
                self._conn.execute("PRAGMA temp_store=MEMORY")
                self._conn.execute("PRAGMA cache_size=-2000")
            except sqlite3.Error as exc:
                print(f"[!] SQLite WAL mode warning ({self.db_path}): {exc}")
        self._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS dialogue_sessions (
                track_id INTEGER PRIMARY KEY,
                created_at REAL NOT NULL,
                last_active_at REAL NOT NULL,
                slots_json TEXT NOT NULL,
                turns_json TEXT NOT NULL,
                state TEXT NOT NULL,
                pending_raw_query TEXT,
                pending_missing_slot TEXT,
                pending_clarification_json TEXT
            )
            """
        )
        self._conn.commit()

    def _load_sessions_from_db(self) -> None:
        if self._conn is None:
            return
        now = time.time()
        with self._lock:
            rows = self._conn.execute(
                "SELECT track_id, created_at, last_active_at, slots_json, turns_json, "
                "state, pending_raw_query, pending_missing_slot, pending_clarification_json "
                "FROM dialogue_sessions"
            ).fetchall()
            expired_ids: List[int] = []
            for row in rows:
                tid, created_at, last_active_at, slots_json, turns_json, state, raw_q, miss_s, clarif_json = row
                if now - float(last_active_at) > self.session_timeout_sec:
                    expired_ids.append(int(tid))
                    continue
                sess = DialogueSession(track_id=int(tid), max_history_turns=self.max_history_turns)
                sess.created_at = float(created_at)
                sess.last_active_at = float(last_active_at)
                try:
                    slots_d = json.loads(slots_json) if slots_json else {}
                    turns_list = json.loads(turns_json) if turns_json else []
                    pending_clarif = json.loads(clarif_json) if clarif_json else None
                except (json.JSONDecodeError, TypeError, ValueError) as exc:
                    print(f"[⚠️ SQLITE SESSION] Bỏ qua bản ghi track_id={tid} do JSON lỗi định dạng: {exc}")
                    continue
                sess.slots = SessionSlots(
                    procedure_name=slots_d.get("procedure_name"),
                    target_citizen=slots_d.get("target_citizen"),
                    action_type=slots_d.get("action_type"),
                    custom_attributes=dict(slots_d.get("custom_attributes") or {}),
                    asked_facets=list(slots_d.get("asked_facets") or []),
                    suggested_facets=list(slots_d.get("suggested_facets") or []),
                )
                sess.turns = [
                    DialogueTurn(
                        turn_id=int(t.get("turn_id", idx + 1)),
                        user_query=str(t.get("user_query", "")),
                        assistant_response=str(t.get("assistant_response", "")),
                        timestamp=float(t.get("timestamp", last_active_at)),
                        source_type=str(t.get("source_type", "rag")),
                    )
                    for idx, t in enumerate(turns_list[-self.max_history_turns:])
                ]
                sess._turn_counter = max((t.turn_id for t in sess.turns), default=0)
                sess.state = str(state or SessionState.NORMAL)
                sess.pending_raw_query = raw_q
                sess.pending_missing_slot = miss_s
                sess.pending_clarification = pending_clarif
                self.sessions[int(tid)] = sess
                if int(tid) == 0:
                    self.default_session = sess
            if expired_ids:
                self._conn.executemany("DELETE FROM dialogue_sessions WHERE track_id = ?", [(i,) for i in expired_ids])
                self._conn.commit()

    def save_session(self, session: DialogueSession) -> None:
        """Lưu bền vững trạng thái hiện tại của một phiên đối thoại vào SQLite."""
        if self._conn is None or session is None:
            return
        with self._lock:
            tid = int(session.track_id or 0)
            slots_json = json.dumps(asdict(session.slots), ensure_ascii=False)
            turns_json = json.dumps([asdict(t) for t in session.turns], ensure_ascii=False)
            clarif_json = (
                json.dumps(session.pending_clarification, ensure_ascii=False)
                if session.pending_clarification is not None
                else None
            )
            self._conn.execute(
                """
                INSERT INTO dialogue_sessions (
                    track_id, created_at, last_active_at, slots_json, turns_json,
                    state, pending_raw_query, pending_missing_slot, pending_clarification_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(track_id) DO UPDATE SET
                    created_at=excluded.created_at,
                    last_active_at=excluded.last_active_at,
                    slots_json=excluded.slots_json,
                    turns_json=excluded.turns_json,
                    state=excluded.state,
                    pending_raw_query=excluded.pending_raw_query,
                    pending_missing_slot=excluded.pending_missing_slot,
                    pending_clarification_json=excluded.pending_clarification_json
                """,
                (
                    tid,
                    float(session.created_at),
                    float(session.last_active_at),
                    slots_json,
                    turns_json,
                    str(session.state),
                    session.pending_raw_query,
                    session.pending_missing_slot,
                    clarif_json,
                ),
            )
            self._conn.commit()

    def _delete_session_from_db(self, track_id: int) -> None:
        if self._conn is None:
            return
        self._conn.execute("DELETE FROM dialogue_sessions WHERE track_id = ?", (int(track_id),))
        self._conn.commit()

    def close(self) -> None:
        """Đóng kết nối SQLite an toàn khi tắt hệ thống."""
        with self._lock:
            if self._conn is not None:
                try:
                    self._conn.close()
                except sqlite3.Error as exc:
                    print(f"[!] Lỗi đóng kết nối SQLite session store: {exc}")
                self._conn = None

    @staticmethod
    def _counter_for_procedure(proc_group: str) -> str:
        if proc_group in ("chung_thuc", "dat_dai"):
            return "Phòng Công chứng"
        if "bao_hiem" in proc_group or "bhyt" in proc_group or "bhxh" in proc_group:
            return "Cơ quan Bảo hiểm xã hội"
        if "ho_kinh_doanh" in proc_group or "kinh_doanh" in proc_group:
            return "Bộ phận Một cửa - Đăng ký kinh doanh"
        return "Phòng Một cửa"

    def suggest_next_questions(
        self,
        session: DialogueSession,
        last_question: str = "",
        answer: str = "",
        source_type: str = "local",
        max_suggestions: int = 1,
        ros_enabled: bool = True,
    ) -> List[str]:
        """
        Gợi ý câu hỏi tiếp theo chủ động dựa trên Dialogue State Tracking (0ms latency, 0% ảo giác).
        Chỉ gợi ý khi đã trả lời hợp lệ câu hỏi thủ tục và còn khía cạnh chưa hỏi.
        """
        if max_suggestions <= 0 or session is None:
            return []
        if source_type not in ("local", "rag", "hybrid", "web"):
            return []

        session.slots.record_facets(last_question, answer)
        proc = session.slots.procedure_name
        if not proc:
            return []

        proc_group = SessionSlots._canonical_procedure_group(proc)
        counter_name = self._counter_for_procedure(proc_group)
        asked = set(session.slots.asked_facets)
        already_suggested = set(session.slots.suggested_facets)

        templates = [
            ("fee", f"Quý khách có muốn biết thêm về mức lệ phí của thủ tục {proc} không ạ?"),
            ("processing_time", f"Quý khách có muốn em thông tin thời hạn giải quyết {proc} không ạ?"),
            ("documents", f"Quý khách có cần xem lại danh sách giấy tờ cần chuẩn bị cho {proc} không ạ?"),
            ("location", f"Quý khách có muốn hỏi nơi nộp hồ sơ {proc} không ạ?"),
        ]
        if ros_enabled:
            templates.append(
                ("navigation", f"Quý khách có muốn em dẫn đường tới {counter_name} để làm thủ tục ngay không ạ?")
            )

        suggestions: List[str] = []
        for facet, prompt_text in templates:
            if facet in asked or facet in already_suggested:
                continue
            suggestions.append(prompt_text)
            session.slots.suggested_facets.append(facet)
            if len(suggestions) >= max_suggestions:
                break
        return suggestions

    def get_session(self, track_id: Optional[int] = None) -> DialogueSession:
        """Lấy phiên tương ứng với Track ID; nếu chưa có thì tạo mới."""
        with self._lock:
            if track_id is None or track_id <= 0:
                return self.default_session

            if track_id not in self.sessions:
                self.sessions[track_id] = DialogueSession(
                    track_id=track_id,
                    max_history_turns=self.max_history_turns
                )
            session = self.sessions[track_id]
            session.last_active_at = time.time()
            return session

    def flush_inactive_sessions(self, active_track_ids: List[int]):
        """
        Dọn dẹp các phiên không còn hoạt động:
        - Xóa các phiên có Track ID không còn nằm trong active_track_ids từ camera.
        - Xóa các phiên bị bỏ rơi quá session_timeout_sec.
        """
        now = time.time()
        active_set = set(active_track_ids or [])
        tracks_to_delete = []

        with self._lock:
            for tid, sess in list(self.sessions.items()):
                if tid == 0:
                    # Phiên mặc định chỉ reset nếu bị bỏ rơi quá timeout
                    if now - sess.last_active_at > self.session_timeout_sec:
                        sess.turns.clear()
                        sess.slots = SessionSlots()
                        sess.state = SessionState.NORMAL
                        sess.pending_raw_query = None
                        sess.pending_missing_slot = None
                        sess.pending_clarification = None
                        self._delete_session_from_db(0)
                    continue

                # Nếu Track ID này đã hoàn toàn biến mất khỏi danh sách camera
                if tid not in active_set:
                    tracks_to_delete.append(tid)
                # Hoặc phiên bị treo quá lâu
                elif now - sess.last_active_at > self.session_timeout_sec:
                    tracks_to_delete.append(tid)

            for tid in tracks_to_delete:
                del self.sessions[tid]
                self._delete_session_from_db(tid)
        return tracks_to_delete

    def reset_all(self):
        """Khởi động lại toàn bộ các phiên hội thoại."""
        with self._lock:
            self.sessions.clear()
            self.default_session = DialogueSession(track_id=0, max_history_turns=self.max_history_turns)
            self.sessions[0] = self.default_session
            if self._conn is not None:
                self._conn.execute("DELETE FROM dialogue_sessions")
                self._conn.commit()
