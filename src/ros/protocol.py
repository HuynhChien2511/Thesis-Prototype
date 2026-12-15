"""
Giao thức truyền thông & Tuần tự hóa dữ liệu dùng chung cho Cầu nối IPC (Windows AI <-> ROS 2).

Module này chỉ sử dụng thư viện chuẩn Python (stdlib) để đảm bảo chạy đồng nhất trên cả:
  - Phân hệ AI Windows 11 (Python 3.11 .venv)
  - Phân hệ Robot Ubuntu / WSL 2 ROS 2 Lyrical (Python 3.14)
"""
import math
import re
import time
import unicodedata
from typing import Any, Dict, Optional, Tuple

# Bản đồ ngữ nghĩa các địa danh đặc trưng khớp với bản đồ SLAM vừa sinh (`office_slam_map.yaml`)
# Toàn bộ 4 mốc nằm hoàn toàn trong vùng trống (free=254) với khoảng trống vật cản >= 0.499m (tâm pixel) / > 0.50m (lưới thực).
SEMANTIC_WAYPOINTS: Dict[str, Dict[str, float]] = {
    "phong_mot_cua": {"x": 3.80, "y": 0.00, "theta": 0.0},        # Khu vực phía Đông (min_occ = 0.691m)
    "ban_huong_dan": {"x": 1.50, "y": 2.30, "theta": 1.57},      # Khu vực phía Bắc (min_occ = 0.695m)
    "phong_cong_chung": {"x": 1.50, "y": -1.35, "theta": -1.57}, # Khu vực phía Nam (min_occ = 0.654m)
    "tram_sac_pin": {"x": 0.00, "y": 0.00, "theta": 0.0},        # Điểm xuất phát (SLAM Origin, min_occ = 0.499m)
}

# Ánh xạ các cách gọi tự nhiên sang mã định danh chuẩn trong SEMANTIC_WAYPOINTS
WAYPOINT_ALIASES: Dict[str, str] = {
    "phong_mot_cua": "phong_mot_cua",
    "bo_phan_mot_cua": "phong_mot_cua",
    "quay_mot_cua": "phong_mot_cua",
    "quay_tiep_nhan": "phong_mot_cua",
    "tiep_nhan_ho_so": "phong_mot_cua",
    "mot_cua": "phong_mot_cua",
    "phong_mot": "phong_mot_cua",
    "phong_1": "phong_mot_cua",
    "ban_huong_dan": "ban_huong_dan",
    "quay_huong_dan": "ban_huong_dan",
    "ban_tu_van": "ban_huong_dan",
    "phong_cong_chung": "phong_cong_chung",
    "quay_cong_chung": "phong_cong_chung",
    "cong_chung": "phong_cong_chung",
    "tram_sac_pin": "tram_sac_pin",
    "tram_sac": "tram_sac_pin",
    "cho_sac_pin": "tram_sac_pin",
    "cho_sac": "tram_sac_pin",
    "diem_xuat_phat": "tram_sac_pin",
    "vi_tri_ban_dau": "tram_sac_pin",
}

DEFAULT_BRIDGE_PORT = 8765


def normalize_vietnamese_slug(text: str) -> str:
    """Chuẩn hóa chuỗi tiếng Việt có dấu thành slug không dấu phân tách bằng '_'."""
    if not text:
        return ""
    s = text.lower().strip().replace("đ", "d").replace("Đ", "d")
    s = unicodedata.normalize("NFKD", s)
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    s = re.sub(r"[^a-z0-9]+", "_", s).strip("_")
    return s


def lookup_waypoint(location_name: str) -> Optional[Dict[str, float]]:
    """
    Tra cứu tọa độ mục tiêu từ tên địa danh người dùng nói (hỗ trợ cả có dấu và không dấu).
    Trả về None nếu địa danh không tồn tại trong bản đồ ngữ nghĩa.
    """
    slug = normalize_vietnamese_slug(location_name)
    if not slug:
        return None
    canonical = WAYPOINT_ALIASES.get(slug, slug)
    return SEMANTIC_WAYPOINTS.get(canonical)


def resolve_waypoint_key(location_name: str) -> Optional[str]:
    """Trả về khóa địa danh chuẩn nếu tìm thấy trong từ điển bản đồ."""
    slug = normalize_vietnamese_slug(location_name)
    if not slug:
        return None
    canonical = WAYPOINT_ALIASES.get(slug, slug)
    return canonical if canonical in SEMANTIC_WAYPOINTS else None


def match_waypoint_in_text(text: str) -> Optional[str]:
    """Tìm khóa waypoint chuẩn xuất hiện trong một câu hoặc đoạn văn bản tiếng Việt."""
    slug = normalize_vietnamese_slug(text)
    if not slug:
        return None
    for alias in sorted(WAYPOINT_ALIASES.keys(), key=len, reverse=True):
        if re.search(rf"(?:^|_){re.escape(alias)}(?:$|_)", slug):
            canonical = WAYPOINT_ALIASES[alias]
            if canonical in SEMANTIC_WAYPOINTS:
                return canonical
    return None


def serialize_nav2_goal(
    target_name: str,
    x: float,
    y: float,
    theta: float = 0.0,
    request_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Tạo payload JSON chuẩn gửi Action NavigateToPose cho ROS 2 Nav2."""
    x_val = float(x)
    y_val = float(y)
    theta_val = float(theta)
    if not (math.isfinite(x_val) and math.isfinite(y_val) and math.isfinite(theta_val)):
        raise ValueError("Tham số navigate_to_pose phải là số hữu hạn.")
    qz = math.sin(theta_val / 2.0)
    qw = math.cos(theta_val / 2.0)
    payload: Dict[str, Any] = {
        "action": "navigate_to_pose",
        "target_name": target_name,
        "timestamp": round(time.time(), 3),
        "pose": {
            "header": {
                "frame_id": "map",
            },
            "pose": {
                "position": {"x": round(x_val, 2), "y": round(y_val, 2), "z": 0.0},
                "orientation": {
                    "x": 0.0,
                    "y": 0.0,
                    "z": round(qz, 4),
                    "w": round(qw, 4),
                },
            },
        },
    }
    if request_id:
        payload["request_id"] = request_id
    return payload


def create_cmd_vel_command(
    linear_x: float = 0.0,
    angular_z: float = 0.0,
    duration_sec: float = 0.0,
    label: str = "manual_velocity",
) -> Dict[str, Any]:
    """
    Tạo gói tin điều khiển vận tốc trực tiếp (/cmd_vel Twist) - Cấp độ 1 (không cần bản đồ).
    Nếu duration_sec > 0, ROS 2 node sẽ tự động phanh về 0 sau khoảng thời gian chỉ định.
    """
    import math
    lin_val = float(linear_x)
    ang_val = float(angular_z)
    dur_val = float(duration_sec)
    if not (math.isfinite(lin_val) and math.isfinite(ang_val) and math.isfinite(dur_val)):
        raise ValueError("Tham số cmd_vel phải là số hữu hạn.")
    if (abs(lin_val) > 1e-4 or abs(ang_val) > 1e-4) and dur_val <= 0.0:
        raise ValueError("duration_sec phải > 0 khi phát vận tốc khác 0.")
    return {
        "command": "cmd_vel",
        "action": "cmd_vel",
        "topic": "/cmd_vel",
        "label": label,
        "duration_sec": max(0.0, min(30.0, round(dur_val, 3))),
        "timestamp": round(time.time(), 3),
        "twist": {
            "linear": {"x": round(lin_val, 4), "y": 0.0, "z": 0.0},
            "angular": {"x": 0.0, "y": 0.0, "z": round(ang_val, 4)},
        },
    }


def create_emergency_stop_command() -> Dict[str, Any]:
    """Tạo lệnh phanh dừng khẩn cấp cho động cơ robot (<50ms dispatch)."""
    return {
        "command": "emergency_stop",
        "action": "emergency_stop",
        "topic": "/cmd_vel",
        "timestamp": round(time.time(), 3),
        "twist": {
            "linear": {"x": 0.0, "y": 0.0, "z": 0.0},
            "angular": {"x": 0.0, "y": 0.0, "z": 0.0},
        },
    }


def create_cancel_navigation_command() -> Dict[str, Any]:
    """Tạo gói tin lệnh hủy tác vụ điều hướng Nav2 đang chạy."""
    return {
        "action": "cancel_navigation",
        "command": "cancel_navigation",
        "timestamp": int(time.time()),
    }


def create_init_pose_command(x: float = 0.0, y: float = 0.0, theta: float = 0.0) -> Dict[str, Any]:
    """Tạo gói tin thiết lập tọa độ định vị ban đầu (/initialpose) cho AMCL."""
    x_val = float(x)
    y_val = float(y)
    theta_val = float(theta)
    if not (math.isfinite(x_val) and math.isfinite(y_val) and math.isfinite(theta_val)):
        raise ValueError("Tham số init_pose phải là số hữu hạn.")
    return {
        "action": "init_pose",
        "command": "init_pose",
        "x": round(x_val, 3),
        "y": round(y_val, 3),
        "theta": round(theta_val, 4),
        "timestamp": round(time.time(), 3),
    }


def parse_odometry_telemetry(odom_msg: Dict[str, Any]) -> Dict[str, float]:
    """Trích xuất vận tốc dài và vận tốc góc quay (omega_z) từ thông điệp nav_msgs/Odometry."""
    import math
    if not isinstance(odom_msg, dict):
        return {"linear_v": 0.0, "angular_w": 0.0}
    twist_outer = odom_msg.get("twist") if isinstance(odom_msg.get("twist"), dict) else {}
    twist = twist_outer.get("twist") if isinstance(twist_outer.get("twist"), dict) else {}
    linear_dict = twist.get("linear") if isinstance(twist.get("linear"), dict) else {}
    angular_dict = twist.get("angular") if isinstance(twist.get("angular"), dict) else {}
    try:
        linear_x = float(linear_dict.get("x", 0.0))
    except (TypeError, ValueError):
        linear_x = 0.0
    try:
        angular_z = float(angular_dict.get("z", 0.0))
    except (TypeError, ValueError):
        angular_z = 0.0
    if not math.isfinite(linear_x):
        linear_x = 0.0
    if not math.isfinite(angular_z):
        angular_z = 0.0
    return {"linear_v": round(linear_x, 3), "angular_w": round(angular_z, 3)}


def evaluate_battery_status(battery_msg: Dict[str, Any]) -> Dict[str, Any]:
    """Đánh giá dung lượng pin và cảnh báo nếu dưới 20%."""
    import math
    if not isinstance(battery_msg, dict):
        battery_msg = {}
    try:
        percentage = float(battery_msg.get("percentage", 1.0))
    except (TypeError, ValueError):
        percentage = 1.0
    if not math.isfinite(percentage):
        percentage = 1.0
    try:
        voltage = float(battery_msg.get("voltage", 24.0))
    except (TypeError, ValueError):
        voltage = 24.0
    if not math.isfinite(voltage):
        voltage = 24.0
    is_low = percentage < 0.20
    warning_text = ""
    if is_low:
        warning_text = (
            f"Dung lượng pin hiện tại còn {int(percentage * 100)}%, "
            "xin vui lòng đưa robot về trạm sạc."
        )
    return {
        "percentage": percentage,
        "voltage": voltage,
        "is_low": is_low,
        "warning_text": warning_text,
    }


def world_to_map_grid(x: float, y: float, map_meta: Dict[str, Any]) -> Tuple[int, int]:
    """Chuyển đổi tọa độ thế giới thực (mét) sang ô lưới pixel bản đồ SLAM."""
    import math
    if not (math.isfinite(x) and math.isfinite(y)):
        raise ValueError("Tọa độ (x, y) phải là số hữu hạn.")
    resolution = float(map_meta.get("resolution", 0.05))
    if not math.isfinite(resolution) or resolution <= 0:
        raise ValueError("Map resolution phải lớn hơn 0.")
    origin = map_meta.get("origin", {}) if isinstance(map_meta.get("origin"), dict) else {}
    origin_x = float(origin.get("x", 0.0))
    origin_y = float(origin.get("y", 0.0))
    if not (math.isfinite(origin_x) and math.isfinite(origin_y)):
        raise ValueError("Origin bản đồ phải là số hữu hạn.")

    grid_col = int((x - origin_x) / resolution)
    grid_row = int((y - origin_y) / resolution)
    return grid_col, grid_row
