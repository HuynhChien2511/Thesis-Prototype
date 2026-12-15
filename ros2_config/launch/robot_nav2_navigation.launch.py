#!/usr/bin/env python3
"""
ROS 2 Launch File: Khởi chạy Nav2 Autonomous Navigation Stack + RViz2 cho Trợ lý Robot.
Tự động ưu tiên sử dụng bản đồ mới sinh bởi SLAM Toolbox (`maps/office_slam_map.yaml`) nếu tồn tại,
ngược lại sử dụng bản đồ chuẩn của `turtlebot3_navigation2`.

Cách chạy trong Ubuntu WSL 2:
  ros2 launch /mnt/d/Thesis/prototype/ros2_config/launch/robot_nav2_navigation.launch.py
"""
import os
from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, IncludeLaunchDescription, SetEnvironmentVariable
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node


def generate_launch_description():
    ros2_cfg_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    default_params = os.path.join(ros2_cfg_root, "config", "nav2_waffle_params.yaml")
    twist_mux_params = os.path.join(ros2_cfg_root, "config", "twist_mux.yaml")
    slam_generated_map = os.path.join(ros2_cfg_root, "maps", "office_slam_map.yaml")

    tb3_nav_pkg = get_package_share_directory("turtlebot3_navigation2")
    fallback_map = os.path.join(tb3_nav_pkg, "map", "map.yaml")
    default_map = slam_generated_map if os.path.exists(slam_generated_map) else fallback_map

    use_sim_time = LaunchConfiguration("use_sim_time")
    map_yaml = LaunchConfiguration("map")
    params_file = LaunchConfiguration("params_file")

    return LaunchDescription([
        # WSLg Qt6 mặc định chọn Wayland gây lỗi GLXWindow::create cho Ogre trong RViz2 -> ép dùng X11 (xcb)
        SetEnvironmentVariable(name="QT_QPA_PLATFORM", value="xcb"),
        SetEnvironmentVariable(name="TURTLEBOT3_MODEL", value=os.environ.get("TURTLEBOT3_MODEL", "waffle")),
        DeclareLaunchArgument(
            "use_sim_time",
            default_value="true",
            description="Sử dụng đồng hồ mô phỏng Gazebo (/clock)",
        ),
        DeclareLaunchArgument(
            "map",
            default_value=default_map,
            description="Đường dẫn file bản đồ .yaml dùng cho Nav2 Map Server",
        ),
        DeclareLaunchArgument(
            "params_file",
            default_value=default_params,
            description="Đường dẫn file tham số Nav2 tùy biến (Waffle Lyrical)",
        ),
        # nav2_waffle_params.yaml cấu hình collision_monitor (PolygonStop) đọc cmd_vel_smoothed
        # và xuất ra cmd_vel_nav_out tới twist_mux; tránh SetRemap toàn cục làm vượt qua collision_monitor.
        IncludeLaunchDescription(
            PythonLaunchDescriptionSource(
                os.path.join(tb3_nav_pkg, "launch", "navigation2.launch.py")
            ),
            launch_arguments={
                "use_sim_time": use_sim_time,
                "map": map_yaml,
                "params_file": params_file,
            }.items(),
        ),
        Node(
            package="twist_mux",
            executable="twist_mux",
            name="twist_mux",
            output="screen",
            remappings=[("/cmd_vel_out", "/cmd_vel")],
            parameters=[
                {"use_sim_time": use_sim_time},
                twist_mux_params,
            ],
        ),
    ])
