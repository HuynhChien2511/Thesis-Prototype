"""
Gói Cầu nối Giao tiếp Liên tiến trình ROS 2 IPC (Stage 5 Integration).

Thiết kế tách biệt phụ thuộc để chạy an toàn trên cả hai hệ điều hành:
  - Windows 11 AI Host: `bridge_server`, `bridge_client`
  - Ubuntu / WSL 2 ROS 2: `ros2_bridge_node`, `protocol`, `ws_client` (chỉ dùng stdlib + rclpy)
"""
from .protocol import (
    DEFAULT_BRIDGE_PORT,
    SEMANTIC_WAYPOINTS,
    create_cancel_navigation_command,
    create_cmd_vel_command,
    create_emergency_stop_command,
    evaluate_battery_status,
    lookup_waypoint,
    parse_odometry_telemetry,
    resolve_waypoint_key,
    serialize_nav2_goal,
    world_to_map_grid,
)

__all__ = [
    "DEFAULT_BRIDGE_PORT",
    "SEMANTIC_WAYPOINTS",
    "create_cancel_navigation_command",
    "create_cmd_vel_command",
    "create_emergency_stop_command",
    "evaluate_battery_status",
    "lookup_waypoint",
    "parse_odometry_telemetry",
    "resolve_waypoint_key",
    "serialize_nav2_goal",
    "world_to_map_grid",
]
