"""
Client giao tiếp & Bộ phân tích Khẩu lệnh Robot cho Phân hệ Trợ lý AI (Windows).

Chức năng:
  1. Gửi lệnh REST HTTP độ trễ thấp tới `bridge_server.py` (localhost:8765).
  2. Nhận diện nhanh (<1ms) các khẩu lệnh điều khiển Robot tiếng Việt:
     - Phanh khẩn cấp (Emergency Stop): "dừng lại", "đứng yên", "dừng xe", "khoan đã"...
     - Điều khiển vận tốc Cấp 1 (Không cần bản đồ): "tiến lên", "lùi lại", "quay trái", "rẽ phải"...
     - Điều hướng ngữ nghĩa Cấp 2 (Nav2 Waypoint): "dẫn tôi tới phòng một cửa", "đi đến bàn hướng dẫn"...
  3. Lấy dữ liệu Telemetry (/odom omega_z, /battery_state) để bù trừ Camera Tracker và cảnh báo pin yếu.
"""
import asyncio
import json
import math
import os
import re
import threading
import time
from abc import ABC, abstractmethod
from typing import Any, Callable, Dict, Optional, Tuple

import requests

from src.ros.protocol import (
    DEFAULT_BRIDGE_PORT,
    lookup_waypoint,
    match_waypoint_in_text,
    normalize_vietnamese_slug,
    resolve_waypoint_key,
)
from src.ros.ws_client import StdlibWebSocketClient

# Tên hiển thị thân thiện tiếng Việt cho các Waypoint
WAYPOINT_DISPLAY_NAMES: Dict[str, str] = {
    "phong_mot_cua": "Phòng Tiếp nhận Một cửa",
    "ban_huong_dan": "Bàn Hướng dẫn",
    "phong_cong_chung": "Phòng Công chứng",
    "tram_sac_pin": "Trạm Sạc pin",
}

EMERGENCY_STOP_PATTERNS = [
    r"\b(dừng\s+lại|đứng\s+yên|dừng\s+xe|dừng\s+hẳn|ngừng\s+lại|khoan\s+đã|phanh\s+lại|stop)\b",
]

MOTION_RULES = [
    (
        [r"\b(tiến\s+lên|đi\s+thẳng|tiến\s+tới|chạy\s+tới|đi\s+lên)\b"],
        "move_forward",
        0.25,
        0.0,
        3.0,
        "Dạ, em đang tiến lên phía trước ạ.",
    ),
    (
        [r"\b(lùi\s+lại|đi\s+lùi|lùi\s+xuống|lùi\s+ra)\b"],
        "move_backward",
        -0.22,
        0.0,
        2.5,
        "Dạ, em đang lùi lại phía sau ạ.",
    ),
    (
        [r"\b(quay\s+(sang\s+)?trái|rẽ\s+trái|xoay\s+trái)\b"],
        "turn_left",
        0.0,
        1.0,
        1.6,
        "Dạ, em đang quay sang bên trái ạ.",
    ),
    (
        [r"\b(quay\s+(sang\s+)?phải|rẽ\s+phải|xoay\s+phải)\b"],
        "turn_right",
        0.0,
        -1.0,
        1.6,
        "Dạ, em đang quay sang bên phải ạ.",
    ),
]

NAVIGATION_EXPLICIT_LEAD_PATTERNS = [
    r"\b(dẫn|đưa|dắt)\s+(?:(?:tôi|tối|tui|tớ|em|anh|chị|bác|cô|chú|mình|quý\s+khách|khách)\s+)?(tới|đến|đếm|ra|về|vào|qua|lên|xuống|đi)\b",
    r"\bchỉ\s+(?:đường|lối)\s+(?:tới|đến|đếm|ra|về|vào|qua)\b",
]

NAVIGATION_TRIGGER_PATTERNS = [
    *NAVIGATION_EXPLICIT_LEAD_PATTERNS,
    r"\b(đi|chạy|di\s+chuyển|quay|trở|mời)\s+(tới|đến|đếm|ra|về|vào|qua|lại)\b",
]

INLINE_WAYPOINT_PREP_PATTERN = re.compile(
    r"\b(?:tới|đến|đếm|qua|về|vào|ra)\s+"
    r"(?:phòng|bàn|quầy|trạm|bộ\s+phận|chỗ|khu\s+vực|một\s+cửa|công\s+chứng|bàn\s+hướng\s+dẫn|trạm\s+sạc)\b"
)

DIRECT_DESTINATION_PREFIX_PATTERN = re.compile(
    r"^(?:(?:dạ|vâng|ờ|à|ơi|robot(?:\s+ơi)?|em(?:\s+ơi)?|trợ\s+lý(?:\s+ơi)?|"
    r"làm\s+ơn|vui\s+lòng|hãy|giúp\s+(?:tôi|em|mình)|cho\s+(?:tôi|em|mình)|"
    r"(?:tôi|em|mình|anh|chị)\s+(?:muốn|cần))\b[\s,:]*)*"
    r"(?:tới|đến|về|vào|ra|qua|lại)\b"
)

SPATIAL_PLACE_NOUN_PATTERN = re.compile(
    r"\b(phòng|bàn|quầy|trạm|bộ\s+phận|căn\s+tin|nhà\s+vệ\s+sinh|tầng|khu\s+vực|cổng|sảnh|bãi\s+xe)\b"
)

INTERROGATIVE_EXCLUSION_PATTERN = re.compile(
    r"(\?|"
    r"\b(gì|bao\s+nhiêu|bao\s+lâu|mấy\s+giờ|khi\s+nào|thế\s+nào|ra\s+sao|tại\s+sao|vì\s+sao|"
    r"ở\s+đâu|chỗ\s+nào|có\s+cần|cần\s+(?:mang|làm|chuẩn\s+bị)|hỏi\s+về|nói\s+về|"
    r"tìm\s+hiểu|thông\s+tin\s+về|tư\s+vấn|gồm\s+những|như\s+thế\s+nào)\b)"
)

PROCEDURAL_SUBJECT_START_PATTERN = re.compile(
    r"^(?:(?:cho|giúp)\s+(?:tôi|em|mình)\s+hỏi\s+)?"
    r"(?:thủ\s+tục|hồ\s+sơ|giấy\s+tờ|lệ\s+phí|chi\s+phí|thời\s+hạn|quy\s+định|"
    r"chứng\s+thực|sao\s+y|đăng\s+ký|cấp\s+(?:mới|lại|đổi|phép)|gia\s+hạn|"
    r"sang\s+tên|tích\s+hợp|xác\s+nhận|làm\s+(?:thẻ|giấy|hộ|sổ))\b"
)

INFO_QUERY_EXCLUSION_PATTERN = re.compile(
    r"(\?|"
    r"\b(gì|bao\s+nhiêu|bao\s+lâu|mấy\s+giờ|khi\s+nào|thế\s+nào|ra\s+sao|tại\s+sao|vì\s+sao|"
    r"ở\s+đâu|chỗ\s+nào|có\s+cần|cần\s+(?:mang|làm|giấy|chuẩn\s+bị)|thủ\s+tục|hồ\s+sơ|giấy\s+tờ|"
    r"lệ\s+phí|chi\s+phí|thời\s+hạn|quy\s+định|chứng\s+thực|sao\s+y|đăng\s+ký|căn\s+cước|hộ\s+khẩu|"
    r"tạm\s+trú|bảo\s+hiểm|bhyt|bhxh|hộ\s+kinh\s+doanh|kinh\s+doanh|giấy\s+phép|thuế|"
    r"gia\s+hạn|cấp\s+(?:mới|lại|đổi|phép)|sang\s+tên|tích\s+hợp|xác\s+nhận|"
    r"làm\s+việc|mở\s+cửa|hỏi\s+về|nói\s+về|tìm\s+hiểu|thông\s+tin\s+về|tư\s+vấn|nộp\s+(?:ở|tại|cho|đến)|"
    r"gồm\s+những|như\s+thế\s+nào)\b)"
)


CONTEXTUAL_NAV_REF_PATTERN = re.compile(
    r"(?:^|_)(?:(?:cho|noi|quay|ban|phong|bo_phan|dia_diem)_"
    r"(?:nop(?:_ho_so)?|lam(?:_thu_tuc)?|giai_quyet|tiep_nhan|huong_dan|thu_tuc|nay|do)"
    r"|(?:den|toi|qua|ve|ra)_(?:do|nay|kia))(?:$|_)"
)


def is_contextual_navigation_reference(text: str) -> bool:
    """Nhận diện các cụm quy chiếu địa điểm nộp/làm thủ tục theo ngữ cảnh hội thoại (không hard-code điểm đến)."""
    slug = normalize_vietnamese_slug(text)
    return bool(slug and CONTEXTUAL_NAV_REF_PATTERN.search(slug))


def resolve_contextual_waypoint(context: Optional[Dict[str, Any]]) -> Tuple[Optional[str], Optional[str]]:
    """
    Suy luận động waypoint từ ngữ cảnh hội thoại (câu gợi ý trước, câu trả lời gần nhất, quầy thủ tục).
    Trả về `(waypoint_key, external_counter_name)`.
    """
    if not isinstance(context, dict):
        return None, None

    candidates = []
    if context.get("last_suggestion"):
        candidates.append(str(context["last_suggestion"]))
    if context.get("last_answer"):
        candidates.append(str(context["last_answer"]))
    recent_answers = context.get("recent_answers")
    if isinstance(recent_answers, (list, tuple)):
        for ans in reversed(recent_answers):
            if ans:
                candidates.append(str(ans))

    for snippet in candidates:
        key = match_waypoint_in_text(snippet)
        if key:
            return key, None

    counter_name = str(context.get("procedure_counter") or "").strip()
    if counter_name:
        key = match_waypoint_in_text(counter_name)
        if key:
            return key, None
        return None, counter_name

    return None, None


def parse_robot_voice_command(
    text: str,
    context: Optional[Dict[str, Any]] = None,
) -> Optional[Dict[str, Any]]:
    """
    Phân tích chuỗi câu nói tiếng Việt thành ý định điều khiển Robot (<1ms).
    Trả về None nếu là câu hỏi thông thường (không phải lệnh điều khiển robot).
    """
    if not text or len(text.strip()) < 2:
        return None
    q_lower = text.strip().lower()

    # 1. Ưu tiên cao nhất: Phanh khẩn cấp (Safety Emergency Stop)
    for pat in EMERGENCY_STOP_PATTERNS:
        if re.search(pat, q_lower):
            return {
                "intent": "emergency_stop",
                "speak_text": "Dạ, em đã dừng lại ngay lập tức ạ.",
            }

    # 2. Hủy dẫn đường
    if re.search(r"\b(hủy\s+(dẫn\s+đường|điều\s+hướng|lộ\s+trình)|không\s+đi\s+nữa)\b", q_lower):
        return {
            "intent": "cancel_navigation",
            "speak_text": "Dạ, em đã hủy lộ trình dẫn đường hiện tại ạ.",
        }

    # 3. Kiểm tra yêu cầu dẫn đường theo địa danh (Semantic Waypoints)
    best_key: Optional[str] = match_waypoint_in_text(q_lower)

    has_explicit_lead = any(re.search(pat, q_lower) for pat in NAVIGATION_EXPLICIT_LEAD_PATTERNS)
    has_generic_move_nav = any(re.search(pat, q_lower) for pat in NAVIGATION_TRIGGER_PATTERNS)
    # Tránh 'chạy tới một chút' / 'chạy tới' (cmd_vel move_forward) bị nuốt nhầm thành 'unknown_waypoint'
    is_bare_motion_phrase = any(
        re.search(pat, q_lower) for patterns, *_rest in MOTION_RULES for pat in patterns
    ) and best_key is None and not SPATIAL_PLACE_NOUN_PATTERN.search(q_lower)
    has_explicit_nav = has_explicit_lead or (has_generic_move_nav and not is_bare_motion_phrase)
    has_direct_prefix = bool(DIRECT_DESTINATION_PREFIX_PATTERN.search(q_lower))
    has_info_query = bool(INFO_QUERY_EXCLUSION_PATTERN.search(q_lower))
    has_interrogative = bool(INTERROGATIVE_EXCLUSION_PATTERN.search(q_lower))
    starts_with_procedural = bool(PROCEDURAL_SUBJECT_START_PATTERN.search(q_lower))

    is_nav_command = False
    if has_explicit_nav and not has_interrogative and not starts_with_procedural:
        is_nav_command = True
    elif (
        has_direct_prefix
        or (best_key is not None and INLINE_WAYPOINT_PREP_PATTERN.search(q_lower))
    ) and not has_info_query and not has_interrogative and not starts_with_procedural:
        if best_key is not None or SPATIAL_PLACE_NOUN_PATTERN.search(q_lower):
            is_nav_command = True

    if is_nav_command:
        external_counter: Optional[str] = None
        if best_key is None and context and is_contextual_navigation_reference(q_lower):
            best_key, external_counter = resolve_contextual_waypoint(context)

        if best_key:
            display = WAYPOINT_DISPLAY_NAMES.get(best_key, best_key)
            return {
                "intent": "navigate_to_pose",
                "target_name": best_key,
                "display_name": display,
                "speak_text": f"Dạ, xin mời quý khách đi theo em tới {display} ạ.",
            }

        if external_counter:
            return {
                "intent": "unknown_waypoint",
                "speak_text": (
                    f"Dạ, thủ tục này thực hiện tại {external_counter}. "
                    "Trong khu vực hiện tại em chỉ hỗ trợ dẫn đường tới Phòng Tiếp nhận Một cửa, "
                    "Bàn Hướng dẫn, Phòng Công chứng hoặc Trạm Sạc pin. "
                    "Quý khách có muốn đến điểm nào trong số trên không ạ?"
                ),
            }

        # Người dùng ra lệnh đi tới một nơi không có trong bản đồ Semantic
        return {
            "intent": "unknown_waypoint",
            "speak_text": (
                "Dạ, hiện em chỉ hỗ trợ dẫn đường tới Phòng Tiếp nhận Một cửa, "
                "Bàn Hướng dẫn, Phòng Công chứng hoặc Trạm Sạc pin. "
                "Quý khách muốn đến khu vực nào trong số trên ạ?"
            ),
        }

    # 4. Kiểm tra lệnh di chuyển cơ bản Cấp 1 (/cmd_vel - không cần bản đồ)
    if not has_interrogative and not starts_with_procedural:
        for patterns, label, lin_x, ang_z, dur, reply in MOTION_RULES:
            for pat in patterns:
                if re.search(pat, q_lower):
                    return {
                        "intent": "cmd_vel",
                        "label": label,
                        "linear_x": lin_x,
                        "angular_z": ang_z,
                        "duration_sec": dur,
                        "speak_text": reply,
                    }

    return None


class ROSBridgeClient:
    """Client HTTP đồng bộ gọn nhẹ để VoiceAgentPipeline giao tiếp với bridge_server.py."""

    def __init__(
        self,
        host: str = "127.0.0.1",
        port: int = DEFAULT_BRIDGE_PORT,
        auth_token: Optional[str] = None,
    ):
        self.base_url = f"http://{host}:{port}"
        self.auth_token = (
            os.getenv("ROS_BRIDGE_TOKEN", "").strip()
            if auth_token is None
            else auth_token.strip()
        )
        self._session = requests.Session()
        self._session.trust_env = False
        self._estop_session = requests.Session()
        self._estop_session.trust_env = False
        if self.auth_token:
            headers = {
                "Authorization": f"Bearer {self.auth_token}",
                "X-Bridge-Token": self.auth_token,
            }
            self._session.headers.update(headers)
            self._estop_session.headers.update(headers)
        self._session_lock = threading.Lock()
        self._estop_lock = threading.Lock()
        self._last_battery_warn_ts: float = 0.0

    def _safe_get(self, path: str, timeout: float) -> Optional[requests.Response]:
        with self._session_lock:
            return self._session.get(f"{self.base_url}{path}", timeout=timeout)

    def _safe_post(self, path: str, timeout: float, json_payload: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        try:
            with self._session_lock:
                if json_payload is None:
                    resp = self._session.post(f"{self.base_url}{path}", timeout=timeout)
                else:
                    resp = self._session.post(f"{self.base_url}{path}", json=json_payload, timeout=timeout)
            data = resp.json()
            return data if isinstance(data, dict) else {"ok": False, "ros_connected": False, "error": "Invalid JSON response"}
        except Exception as exc:
            return {"ok": False, "ros_connected": False, "error": str(exc)}

    def is_bridge_alive(self, timeout: float = 0.35) -> bool:
        try:
            resp = self._safe_get("/health", timeout=timeout)
            return resp is not None and resp.status_code == 200
        except Exception:
            return False

    def get_health(self, timeout: float = 0.4) -> Optional[Dict[str, Any]]:
        try:
            resp = self._safe_get("/health", timeout=timeout)
            if resp is not None and resp.status_code == 200:
                data = resp.json()
                return data if isinstance(data, dict) else None
        except Exception:
            pass
        return None

    def get_telemetry(self, timeout: float = 0.4) -> Optional[Dict[str, Any]]:
        try:
            resp = self._safe_get("/api/telemetry", timeout=timeout)
            if resp is not None and resp.status_code == 200:
                data = resp.json()
                return data if isinstance(data, dict) else None
        except Exception:
            pass
        return None

    def get_angular_velocity(self, timeout: float = 0.25) -> float:
        """Lấy vận tốc góc omega_z (rad/s) từ /odom phục vụ bù trừ camera Tracker."""
        telemetry = self.get_telemetry(timeout=timeout)
        if not isinstance(telemetry, dict):
            return 0.0
        odom = telemetry.get("odom")
        if not isinstance(odom, dict):
            return 0.0
        try:
            val = float(odom.get("angular_w", 0.0))
            return val if math.isfinite(val) else 0.0
        except (TypeError, ValueError):
            return 0.0

    def emergency_stop(self, timeout: float = 0.5) -> Dict[str, Any]:
        # Kênh ưu tiên riêng: không bị block nếu luồng khác đang đợi /api/navigate
        try:
            with self._estop_lock:
                resp = self._estop_session.post(f"{self.base_url}/api/stop", timeout=timeout)
            data = resp.json()
            return data if isinstance(data, dict) else {"ok": False, "ros_connected": False, "error": "Invalid JSON response"}
        except Exception as exc:
            return {"ok": False, "ros_connected": False, "error": str(exc)}

    def send_cmd_vel(
        self,
        linear_x: float,
        angular_z: float,
        duration_sec: float = 1.5,
        label: str = "voice_cmd_vel",
        timeout: float = 0.8,
    ) -> Dict[str, Any]:
        payload = {
            "linear_x": linear_x,
            "angular_z": angular_z,
            "duration_sec": duration_sec,
            "label": label,
        }
        return self._safe_post("/api/cmd_vel", timeout=timeout, json_payload=payload)

    def navigate_to(
        self,
        target_name: str,
        timeout: float = 1.0,
        request_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        payload: Dict[str, Any] = {"target_name": target_name}
        if request_id:
            payload["request_id"] = request_id
        return self._safe_post("/api/navigate", timeout=timeout, json_payload=payload)

    def cancel_navigation(self, timeout: float = 0.8) -> Dict[str, Any]:
        return self._safe_post("/api/cancel", timeout=timeout)

    def init_pose(self, x: float = 0.0, y: float = 0.0, theta: float = 0.0, timeout: float = 0.8) -> Dict[str, Any]:
        return self._safe_post("/api/init_pose", timeout=timeout, json_payload={"x": x, "y": y, "theta": theta})

    def execute_voice_command(
        self,
        text: str,
        context: Optional[Dict[str, Any]] = None,
    ) -> Optional[Dict[str, Any]]:
        """
        Kiểm tra xem câu nói có phải khẩu lệnh Robot không; nếu đúng thì thực thi qua IPC Bridge
        và trả về kết quả để VoiceAgentPipeline phản hồi ngay lập tức.
        """
        cmd = parse_robot_voice_command(text, context=context)
        if cmd is None:
            return None

        intent = cmd["intent"]
        t0 = time.perf_counter()

        if intent == "unknown_waypoint":
            return {
                "handled": True,
                "intent": intent,
                "answer": cmd["speak_text"],
                "ros_connected": self.is_bridge_alive(),
                "latency_sec": round(time.perf_counter() - t0, 4),
            }

        if intent == "emergency_stop":
            res = self.emergency_stop()
        elif intent == "cancel_navigation":
            res = self.cancel_navigation()
        elif intent == "navigate_to_pose":
            res = self.navigate_to(cmd["target_name"])
        elif intent == "cmd_vel":
            res = self.send_cmd_vel(
                linear_x=cmd["linear_x"],
                angular_z=cmd["angular_z"],
                duration_sec=cmd["duration_sec"],
                label=cmd["label"],
            )
        else:
            return None

        ros_ok = bool(res.get("ok") and res.get("ros_connected"))
        bridge_ok = bool(res.get("ok"))

        if not bridge_ok:
            answer = (
                "Dạ, hiện cầu nối điều khiển động cơ ROS 2 chưa được khởi động nên em chưa thể di chuyển lúc này ạ."
            )
        elif not ros_ok:
            answer = (
                "Dạ, cầu nối IPC đã nhận lệnh nhưng phân hệ ROS 2 bên Robot hiện chưa kết nối ạ."
            )
        elif intent == "navigate_to_pose":
            nav2_ready = res.get("nav2_ready")
            if nav2_ready is False:
                fresh_health = self.get_health(timeout=0.25)
                if fresh_health and fresh_health.get("nav2_ready") is True:
                    nav2_ready = True
                    res["nav2_ready"] = True
            if nav2_ready is False:
                answer = (
                    f"Dạ, phân hệ ROS 2 đã kết nối nhưng hệ thống dẫn đường bản đồ Nav2 hiện chưa được bật, "
                    f"nên em chưa thể tự dẫn đường tới {cmd['display_name']} ạ."
                )
            else:
                answer = cmd["speak_text"]
        else:
            answer = cmd["speak_text"]

        return {
            "handled": True,
            "intent": intent,
            "answer": answer,
            "bridge_result": res,
            "ros_connected": ros_ok,
            "latency_sec": round(time.perf_counter() - t0, 4),
        }


def build_navigation_feedback_text(nav_data: Dict[str, Any]) -> Optional[str]:
    """Sinh câu thông báo giọng nói tự nhiên dựa trên kết quả điều hướng Nav2."""
    state = str(nav_data.get("state", "")).lower()
    target_key = str(nav_data.get("target_name", "")).strip()
    display_name = WAYPOINT_DISPLAY_NAMES.get(target_key, target_key or "điểm đến")

    if state == "succeeded":
        return f"Dạ, chúng ta đã đến {display_name} rồi ạ. Quý khách cần em hỗ trợ thêm thông tin gì không ạ?"
    if state in ("aborted", "rejected", "error") or state.startswith("finished_"):
        return f"Dạ, lộ trình tới {display_name} hiện đang gặp vật cản hoặc gián đoạn. Xin quý khách kiểm tra giúp em nhé."
    return None


class ROSBridgeMonitor:
    """
    Luồng nền đăng ký kênh `/ws?role=monitor` để nhận Telemetry (odom, pin, nav_result)
    khi `VoiceAgentPipeline` kết nối tới một `bridge_server.py` độc lập bên ngoài.
    """

    def __init__(
        self,
        host: str = "127.0.0.1",
        port: int = DEFAULT_BRIDGE_PORT,
        on_event: Optional[Callable[[str, Dict[str, Any]], None]] = None,
        auth_token: Optional[str] = None,
    ):
        self.url = f"ws://{host}:{port}/ws?role=monitor"
        self.on_event = on_event
        self.auth_token = (
            os.getenv("ROS_BRIDGE_TOKEN", "").strip()
            if auth_token is None
            else auth_token.strip()
        )
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._last_err_msg: str = ""
        self._last_err_ts: float = 0.0

    def _log_monitor_error(self, msg: str) -> None:
        now = time.monotonic()
        if msg != self._last_err_msg or (now - self._last_err_ts) >= 30.0:
            self._last_err_msg = msg
            self._last_err_ts = now
            print(f"[⚠️ ROS MONITOR] {msg}")

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._run_loop,
            daemon=True,
            name="ROSBridgeMonitorThread",
        )
        self._thread.start()

    def _run_loop(self) -> None:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            loop.run_until_complete(self._monitor_forever())
        finally:
            loop.close()

    async def _monitor_forever(self) -> None:
        while not self._stop_event.is_set():
            client = StdlibWebSocketClient(self.url, connect_timeout=1.5, auth_token=self.auth_token)
            was_connected = False
            try:
                await client.connect()
                was_connected = True
                while not self._stop_event.is_set() and not client.closed:
                    try:
                        raw = await client.recv_text(timeout=2.0)
                    except asyncio.TimeoutError:
                        continue
                    if raw is None:
                        break
                    try:
                        msg = json.loads(raw)
                    except json.JSONDecodeError:
                        continue
                    if not isinstance(msg, dict):
                        continue
                    event = str(msg.get("event", "")).lower()
                    if not event or event in ("connected", "pong", "command_dispatched"):
                        continue
                    data = msg.get("data", msg)
                    if self.on_event:
                        try:
                            self.on_event(event, data)
                        except Exception as cb_exc:
                            self._log_monitor_error(f"Lỗi on_event callback ({event}): {cb_exc}")
            except Exception as conn_exc:
                if not self._stop_event.is_set():
                    self._log_monitor_error(f"Lỗi kết nối/đọc WebSocket ({self.url}): {conn_exc}")
            finally:
                await client.close()
                if was_connected and self.on_event:
                    try:
                        self.on_event("bridge_disconnected", {})
                    except Exception as cb_exc:
                        self._log_monitor_error(f"Lỗi callback bridge_disconnected: {cb_exc}")

            if not self._stop_event.is_set():
                for _ in range(20):
                    if self._stop_event.is_set():
                        break
                    await asyncio.sleep(0.1)

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.5)
        self._thread = None


class RobotIntentParser:
    """Bộ phân tích khẩu lệnh điều khiển Robot độc lập phần cứng (tái sử dụng cho ROS 2 & Alpha Mini)."""

    def parse(self, text: str) -> Optional[Dict[str, Any]]:
        return parse_robot_voice_command(text)


class RobotBackend(ABC):
    """Giao diện trừu tượng hóa phần cứng robot cho phép gắn ROS 2 hoặc robot cá nhân (Alpha Mini)."""

    @abstractmethod
    def is_available(self) -> bool:
        raise NotImplementedError

    @abstractmethod
    def stop(self) -> Dict[str, Any]:
        raise NotImplementedError

    @abstractmethod
    def move(self, linear_x: float, angular_z: float, duration_sec: float = 1.5) -> Dict[str, Any]:
        raise NotImplementedError

    @abstractmethod
    def navigate(self, target_name: str) -> Dict[str, Any]:
        raise NotImplementedError

    @abstractmethod
    def cancel(self) -> Dict[str, Any]:
        raise NotImplementedError

    def perform_gesture(self, gesture_name: str) -> Dict[str, Any]:
        return {"ok": False, "supported": False, "gesture": gesture_name, "error": "Unsupported on this robot backend"}

    def set_eye_led(self, color: str = "blue", mode: str = "solid") -> Dict[str, Any]:
        return {"ok": False, "supported": False, "color": color, "mode": mode, "error": "Unsupported on this robot backend"}

    def get_telemetry(self) -> Optional[Dict[str, Any]]:
        return None


class ROS2BridgeBackend(RobotBackend):
    """Triển khai RobotBackend sử dụng cầu nối ROSBridgeClient (TurtleBot3 / Gazebo / ROS 2 Nav2)."""

    def __init__(self, client: Optional[ROSBridgeClient] = None):
        self.client = client or ROSBridgeClient()

    def is_available(self) -> bool:
        return self.client.is_bridge_alive()

    def stop(self) -> Dict[str, Any]:
        return self.client.emergency_stop()

    def move(self, linear_x: float, angular_z: float, duration_sec: float = 1.5) -> Dict[str, Any]:
        return self.client.send_cmd_vel(linear_x=linear_x, angular_z=angular_z, duration_sec=duration_sec)

    def navigate(self, target_name: str) -> Dict[str, Any]:
        return self.client.navigate_to(target_name=target_name)

    def cancel(self) -> Dict[str, Any]:
        return self.client.cancel_navigation()

    def get_telemetry(self) -> Optional[Dict[str, Any]]:
        return self.client.get_telemetry()


class AlphaMiniAdapter(RobotBackend):
    """Bộ chuyển đổi khung (Adapter Scaffold) cho robot cá nhân UBTECH Alpha Mini."""

    def __init__(self, robot_ip: str = "127.0.0.1", port: int = 8800):
        self.robot_ip = robot_ip
        self.port = port
        self.connected = False

    def is_available(self) -> bool:
        return self.connected

    def stop(self) -> Dict[str, Any]:
        return {"ok": self.connected, "backend": "alpha_mini", "action": "stop"}

    def move(self, linear_x: float, angular_z: float, duration_sec: float = 1.5) -> Dict[str, Any]:
        return {
            "ok": self.connected,
            "backend": "alpha_mini",
            "action": "walk",
            "linear_x": linear_x,
            "angular_z": angular_z,
            "duration_sec": duration_sec,
        }

    def navigate(self, target_name: str) -> Dict[str, Any]:
        return {"ok": False, "supported": False, "backend": "alpha_mini", "target_name": target_name}

    def cancel(self) -> Dict[str, Any]:
        return self.stop()

    def perform_gesture(self, gesture_name: str) -> Dict[str, Any]:
        return {"ok": self.connected, "supported": True, "backend": "alpha_mini", "gesture": gesture_name}

    def set_eye_led(self, color: str = "blue", mode: str = "solid") -> Dict[str, Any]:
        return {"ok": self.connected, "supported": True, "backend": "alpha_mini", "color": color, "mode": mode}
