#!/usr/bin/env python3
"""
ROS 2 Launch File: Khởi chạy SLAM Toolbox Online Async + RViz2 để quét và sinh bản đồ 2D.
Sử dụng file tham số tùy biến tại `ros2_config/config/slam_toolbox_online_async.yaml`.

Cách chạy trong Ubuntu WSL 2 (sau khi đã mở Gazebo `turtlebot3_world.launch.py`):
  ros2 launch /mnt/d/Thesis/prototype/ros2_config/launch/robot_slam_mapping.launch.py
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
    default_params = os.path.join(ros2_cfg_root, "config", "slam_toolbox_online_async.yaml")

    slam_pkg = get_package_share_directory("slam_toolbox")
    rviz_config = os.path.join(slam_pkg, "config", "slam_toolbox_default.rviz")

    use_sim_time = LaunchConfiguration("use_sim_time")
    slam_params_file = LaunchConfiguration("slam_params_file")

    return LaunchDescription([
        # WSLg Qt6 mặc định chọn Wayland gây lỗi GLXWindow::create cho Ogre trong RViz2 -> ép dùng X11 (xcb)
        SetEnvironmentVariable(name="QT_QPA_PLATFORM", value="xcb"),
        DeclareLaunchArgument(
            "use_sim_time",
            default_value="true",
            description="Sử dụng đồng hồ mô phỏng Gazebo (/clock)",
        ),
        DeclareLaunchArgument(
            "slam_params_file",
            default_value=default_params,
            description="Đường dẫn file cấu hình SLAM Toolbox YAML",
        ),
        IncludeLaunchDescription(
            PythonLaunchDescriptionSource(
                os.path.join(slam_pkg, "launch", "online_async_launch.py")
            ),
            launch_arguments={
                "use_sim_time": use_sim_time,
                "slam_params_file": slam_params_file,
            }.items(),
        ),
        Node(
            package="rviz2",
            executable="rviz2",
            name="rviz2_slam",
            arguments=["-d", rviz_config],
            parameters=[{"use_sim_time": use_sim_time}],
            output="screen",
        ),
    ])
