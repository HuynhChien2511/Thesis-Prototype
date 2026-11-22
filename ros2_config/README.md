# 🤖 TỆP CẤU HÌNH ROS 2 & SLAM / NAV2 (SPRINT 5)

Thư mục này chứa toàn bộ cấu hình ROS 2 Lyrical, tệp khởi chạy (Launch Files) và bản đồ SLAM dùng cho Phân hệ Robot Tự hành (Ubuntu WSL 2) kết nối với Hệ thống Trợ lý AI Windows 11 qua IPC Bridge.

---

## 📁 Cấu trúc thư mục

| Đường dẫn | Vai trò kỹ thuật |
| :--- | :--- |
| `config/slam_toolbox_online_async.yaml` | Tham số `slam_toolbox` chế độ `mapping` (`base_frame: base_footprint`, `scan_topic: /scan`, `map_update_interval: 1.5s`). |
| `config/nav2_waffle_params.yaml` | Tham số Nav2 Stack cho TurtleBot3 Waffle trên ROS 2 Lyrical (`enable_stamped_cmd_vel: true`, `collision_monitor` xuất `cmd_vel_nav_out`). |
| `config/twist_mux.yaml` | Cấu hình bộ trọng tài `twist_mux` (`use_stamped: true`): `cmd_vel_nav_out` (`p=10`), khóa `/estop_lock` (`p=50`), `/cmd_vel_bridge` (`p=100`) $\rightarrow$ `/cmd_vel`. |
| `launch/robot_slam_mapping.launch.py` | Khởi chạy `slam_toolbox` + RViz2 để thực hành quét và sinh bản đồ 2D. |
| `launch/robot_nav2_navigation.launch.py` | Khởi chạy Nav2 + AMCL + Map Server + `twist_mux` + RViz2 (ưu tiên nạp `maps/office_slam_map.yaml` nếu đã sinh). |
| `maps/` | Thư mục lưu trữ file bản đồ (`.yaml` & `.pgm`) sinh ra từ SLAM Toolbox. |

---

## 🚀 Hướng dẫn Vận hành (Ubuntu WSL 2)

### Quy trình A: Quét & Sinh Bản đồ mới bằng SLAM Toolbox (Tự hành không cần lái tay)
```bash
# Terminal 1: Mở thế giới mô phỏng Gazebo TurtleBot3 World
ros2 launch turtlebot3_gazebo turtlebot3_world.launch.py

# Terminal 2: Mở SLAM Toolbox + RViz2 theo file config dự án
ros2 launch /mnt/d/Thesis/prototype/ros2_config/launch/robot_slam_mapping.launch.py

# Terminal 3: Chạy Robot tự hành né cột bằng LaserScan & tự động lưu file map khi xong
python3 /mnt/d/Thesis/prototype/ros2_config/scripts/auto_slam_explorer.py --sim-duration 50
```
*(Bản đồ sẽ tự động lưu thành `maps/office_slam_map.yaml` và `.pgm`. Có thể nhấn `Ctrl+C` bất kỳ lúc nào để dừng sớm và lưu ngay phần đã quét).*

### Quy trình B: Chạy Điều hướng Tự hành Nav2 + Voice Feedback Toàn trình
```bash
# Terminal 1: Mở Gazebo World
ros2 launch turtlebot3_gazebo turtlebot3_world.launch.py

# Terminal 2: Mở Nav2 Stack (tự động nhận bản đồ office_slam_map.yaml & initial pose)
ros2 launch /mnt/d/Thesis/prototype/ros2_config/launch/robot_nav2_navigation.launch.py

# Terminal 3: Mở Cầu nối ROS 2
python3 /mnt/d/Thesis/prototype/src/ros/ros2_bridge_node.py

# Terminal 4 (Windows PowerShell): Mở Trợ lý AI + Bridge Server
d:\Thesis\prototype\.venv\Scripts\python.exe d:\Thesis\prototype\main.py --ros-server --mode text
```

### Quy trình C: Benchmark Thực nghiệm Tự động Tuần 5 (`>= 30` E-Stop + Nav2 E2E + Edge Cases)
*(Giữ Terminal 1 Gazebo, Terminal 2 Nav2 và Terminal 3 `ros2_bridge_node.py` đang chạy):*
```powershell
d:\Thesis\prototype\.venv\Scripts\python.exe d:\Thesis\prototype\benchmark_week5_ros2.py
```

#### Tọa độ 4 Mốc Địa danh chuẩn khớp với `maps/office_slam_map.yaml`
*(Giá trị `min_occ` đo tới tâm pixel chiếm đóng trong lưới `0.05 m/px`; khoảng trống thực tính theo mép vật cản đều `> 0.50 m`, khớp `src/ros/protocol.py`)*

| Khóa (`target_key`) | Tên hiển thị | Tọa độ `(x, y, theta)` | Khoảng trống vật cản (`min_occ`) |
| :--- | :--- | :---: | :---: |
| `tram_sac_pin` | Trạm Sạc pin (Gốc SLAM) | `(0.00, 0.00, 0.0)` | `0.499 m` |
| `ban_huong_dan` | Bàn Hướng dẫn | `(1.50, 2.30, 1.57)` | `0.695 m` |
| `phong_mot_cua` | Phòng Tiếp nhận Một cửa | `(3.80, 0.00, 0.0)` | `0.691 m` |
| `phong_cong_chung` | Phòng Công chứng | `(1.50, -1.35, -1.57)` | `0.654 m` |
