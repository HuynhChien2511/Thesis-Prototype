"""
Kiểm thử Unit Test cho Giao diện Tích hợp Robot ROS 2 và Cầu nối IPC Bridge (8 bài test - Task 5).
Bao gồm:
  1. Tuần tự hóa thông điệp Action Goal NavigateToPose cho Nav2.
  2. Tra cứu tọa độ địa danh đặc trưng (Semantic Waypoint Mapping).
  3. Từ chối an toàn địa danh không tồn tại trong bản đồ.
  4. Đóng gói lệnh hủy điều hướng (Cancel Navigation).
  5. Phát lệnh phanh dừng khẩn cấp (/cmd_vel Twist) khi phát hiện từ khóa nguy cấp.
  6. Trích xuất vận tốc góc quay (omega_z từ /odom) phục vụ bù trừ camera MOT.
  7. Cảnh báo pin yếu tự động (Battery State Telemetry < 20%).
  8. Phân giải siêu dữ liệu bản đồ SLAM OccupancyGrid (/map metadata & World-to-Grid).
"""
import sys
import unittest
import math
from pathlib import Path
from typing import Dict, Any, Optional, Tuple

PROTOTYPE_DIR = Path(__file__).resolve().parent.parent
if str(PROTOTYPE_DIR) not in sys.path:
    sys.path.append(str(PROTOTYPE_DIR))

from src.ros.protocol import (
    SEMANTIC_WAYPOINTS,
    create_cancel_navigation_command,
    create_emergency_stop_command,
    evaluate_battery_status,
    lookup_waypoint,
    parse_odometry_telemetry,
    serialize_nav2_goal,
    world_to_map_grid,
)


class TestROS2IPCBridge(unittest.TestCase):
    """Bộ kiểm thử cho Cầu nối giao tiếp Robot ROS 2 IPC."""

    def test_1_navigate_to_pose_action_goal_serialization(self):
        """1. Kiểm tra định dạng JSON payload mục tiêu điều hướng Nav2."""
        goal = serialize_nav2_goal("phong_mot_cua", 12.45, 8.30, theta=0.0)
        self.assertEqual(goal["action"], "navigate_to_pose")
        self.assertEqual(goal["pose"]["header"]["frame_id"], "map")
        self.assertEqual(goal["pose"]["pose"]["position"]["x"], 12.45)
        self.assertEqual(goal["pose"]["pose"]["position"]["y"], 8.30)
        self.assertEqual(goal["pose"]["pose"]["orientation"]["w"], 1.0)

    def test_2_semantic_waypoint_lookup_success(self):
        """2. Kiểm tra tra cứu tọa độ từ tên địa danh thành công."""
        wp = lookup_waypoint("phong mot cua")
        self.assertIsNotNone(wp)
        self.assertEqual(wp["x"], 3.80)
        self.assertEqual(wp["y"], 0.00)

        wp_guide = lookup_waypoint("ban_huong_dan")
        self.assertIsNotNone(wp_guide)
        self.assertEqual(wp_guide["x"], 1.50)
        self.assertEqual(wp_guide["y"], 2.30)

    def test_3_unknown_waypoint_lookup_rejection(self):
        """3. Kiểm tra địa danh lạ không có trong bản đồ trả về None an toàn."""
        wp = lookup_waypoint("phong giam doc vip")
        self.assertIsNone(wp)

    def test_4_cancel_navigation_command(self):
        """4. Kiểm tra gói tin lệnh hủy điều hướng robot từ hàm protocol thực."""
        cancel_cmd = create_cancel_navigation_command()
        self.assertEqual(cancel_cmd["action"], "cancel_navigation")
        self.assertEqual(cancel_cmd["command"], "cancel_navigation")
        self.assertIn("timestamp", cancel_cmd)

    def test_5_emergency_stop_velocity_zeroing(self):
        """5. Kiểm tra lệnh dừng khẩn cấp triệt tiêu vận tốc tuyến tính và góc về 0."""
        stop_cmd = create_emergency_stop_command()
        self.assertEqual(stop_cmd["command"], "emergency_stop")
        self.assertEqual(stop_cmd["topic"], "/cmd_vel")
        self.assertEqual(stop_cmd["twist"]["linear"]["x"], 0.0)
        self.assertEqual(stop_cmd["twist"]["angular"]["z"], 0.0)

    def test_6_odometry_angular_velocity_parsing(self):
        """6. Kiểm tra bóc tách vận tốc góc omega_z từ telemetry /odom để bù trừ camera."""
        mock_odom = {
            "twist": {
                "twist": {
                    "linear": {"x": 0.25, "y": 0.0, "z": 0.0},
                    "angular": {"x": 0.0, "y": 0.0, "z": 0.157}
                }
            }
        }
        res = parse_odometry_telemetry(mock_odom)
        self.assertEqual(res["linear_v"], 0.25)
        self.assertEqual(res["angular_w"], 0.157)

    def test_7_battery_state_low_voltage_alert(self):
        """7. Kiểm tra kích hoạt cảnh báo thoại khi pin dưới 20%."""
        mock_low_battery = {"percentage": 0.15, "voltage": 21.6}
        res = evaluate_battery_status(mock_low_battery)
        self.assertTrue(res["is_low"])
        self.assertIn("15%", res["warning_text"])

        mock_healthy_battery = {"percentage": 0.85, "voltage": 25.2}
        res_ok = evaluate_battery_status(mock_healthy_battery)
        self.assertFalse(res_ok["is_low"])
        self.assertEqual(res_ok["warning_text"], "")

    def test_8_slam_map_metadata_parsing(self):
        """8. Kiểm tra chuyển đổi tọa độ mét sang pixel bản đồ SLAM OccupancyGrid."""
        map_meta = {
            "resolution": 0.05,  # 5cm/pixel
            "origin": {"x": -10.0, "y": -10.0}
        }
        # Tọa độ (0.0m, 0.0m) với gốc (-10m, -10m):
        # (0 - (-10)) / 0.05 = 10 / 0.05 = 200 pixel
        col, row = world_to_map_grid(0.0, 0.0, map_meta)
        self.assertEqual(col, 200)
        self.assertEqual(row, 200)


if __name__ == "__main__":
    unittest.main()
