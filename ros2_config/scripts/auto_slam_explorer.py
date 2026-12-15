#!/usr/bin/env python3
"""
Bộ tự hành Quét & Sinh Bản đồ SLAM Tự động (Autonomous SLAM Explorer for ROS 2 Lyrical).

Chức năng:
  1. Đọc tia Laser /scan (tự động thích ứng dải góc angle_min..angle_max), /odom và /map.
  2. Điều khiển Robot chạy mượt mà, tự tránh cột/tường và phát hiện kẹt (anti-stuck recovery),
     phù hợp với môi trường WSL 2 Gazebo RTF < 1.0 mà không cần lái tay W-A-S-D.
  3. Theo dõi diện tích bản đồ SLAM đã khám phá theo thời gian mô phỏng (sim_time).
  4. Tự động dừng an toàn và gọi `nav2_map_server map_saver_cli` lưu thành file `.yaml` & `.pgm`.

Cách chạy trong Ubuntu WSL 2 (khi Gazebo + robot_slam_mapping.launch.py đang chạy):
  python3 /mnt/d/Thesis/prototype/ros2_config/scripts/auto_slam_explorer.py --sim-duration 75
"""
import argparse
import math
import os
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import List, Optional, Tuple

import rclpy
from geometry_msgs.msg import Twist, TwistStamped
from nav_msgs.msg import OccupancyGrid, Odometry
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy
from sensor_msgs.msg import LaserScan


def _normalize_angle(rad: float) -> float:
    return math.atan2(math.sin(rad), math.cos(rad))


def _save_occupancy_grid_fallback(msg: OccupancyGrid, prefix: str, free_thresh: float = 0.25) -> None:
    """Dự phòng ghi trực tiếp /map ra .pgm và .yaml nếu map_saver_cli gặp timeout."""
    w = msg.info.width
    h = msg.info.height
    res = msg.info.resolution
    ox = msg.info.origin.position.x
    oy = msg.info.origin.position.y

    pgm_path = Path(f"{prefix}.pgm")
    yaml_path = Path(f"{prefix}.yaml")
    pgm_path.parent.mkdir(parents=True, exist_ok=True)

    # PGM lưu theo thứ tự từ trên xuống (hàng cuối của OccupancyGrid lên trước)
    pixels = bytearray()
    data = msg.data
    for row in range(h - 1, -1, -1):
        row_offset = row * w
        for col in range(w):
            val = data[row_offset + col]
            if val == -1:
                pixels.append(205)  # Unknown -> Xám
            elif val >= 65:
                pixels.append(0)    # Occupied -> Đen
            else:
                pixels.append(254)  # Free -> Trắng

    with open(pgm_path, "wb") as f:
        f.write(f"P5\n# CREATOR: auto_slam_explorer\n{w} {h}\n255\n".encode("ascii"))
        f.write(pixels)

    yaml_content = (
        f"image: {pgm_path.name}\n"
        f"mode: trinary\n"
        f"resolution: {res:.6f}\n"
        f"origin: [{ox:.6f}, {oy:.6f}, 0.0]\n"
        f"negate: 0\n"
        f"occupied_thresh: 0.65\n"
        f"free_thresh: {float(free_thresh):.3f}\n"
    )
    yaml_path.write_text(yaml_content, encoding="utf-8")


class AutonomousSLAMExplorer(Node):
    """Node tự hành khám phá môi trường Gazebo & lưu bản đồ SLAM."""

    def __init__(
        self,
        sim_duration: float,
        output_prefix: str,
        use_sim_time: bool = True,
        free_thresh: float = 0.25,
    ):
        super().__init__("auto_slam_explorer")
        self.use_sim_time = bool(use_sim_time)
        self.free_thresh = float(free_thresh)
        try:
            from rclpy.parameter import Parameter
            self.set_parameters([Parameter("use_sim_time", Parameter.Type.BOOL, self.use_sim_time)])
        except Exception:
            pass
        self.sim_duration = max(15.0, sim_duration)
        self.output_prefix = output_prefix

        # Phát hiện kiểu /cmd_vel (TwistStamped trên Gazebo Lyrical vs Twist trên Humble/Fake)
        detected_type = self._detect_cmd_vel_type()
        self._cmd_vel_detected_explicitly = (detected_type is not None)
        if detected_type is not None:
            self._cmd_vel_type = detected_type
        else:
            distro = os.environ.get("ROS_DISTRO", "").lower()
            self._cmd_vel_type = "twist" if distro in ("humble", "foxy", "galactic") else "twist_stamped"
        msg_cls = TwistStamped if self._cmd_vel_type == "twist_stamped" else Twist
        self._cmd_pub = self.create_publisher(msg_cls, "/cmd_vel", 10)

        qos_scan = QoSProfile(depth=10, reliability=ReliabilityPolicy.BEST_EFFORT)
        self.create_subscription(LaserScan, "/scan", self._on_scan, qos_scan)
        self.create_subscription(Odometry, "/odom", self._on_odom, 10)

        qos_map = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL)
        self.create_subscription(OccupancyGrid, "/map", self._on_map, qos_map)

        # Trạng thái khám phá
        self.finished = False
        self._start_sim_time: Optional[float] = None
        self._latest_sim_time: Optional[float] = None
        self._start_wall_time: Optional[float] = None
        self._last_scan_wall: Optional[float] = None
        self._latest_pose: Tuple[float, float] = (0.0, 0.0)
        self._latest_scan: Optional[LaserScan] = None
        self._latest_map: Optional[OccupancyGrid] = None

        # Theo dõi phạm vi vùng đã đi qua & phát hiện kẹt
        self._known_cells: int = 0
        self._area_m2: float = 0.0
        self._last_progress_print: float = 0.0
        self._turn_dir: float = 1.0
        self._turn_hold_until_sim: float = 0.0
        self._escape_until_sim: float = 0.0
        self._anchor_pose: Tuple[float, float] = (0.0, 0.0)
        self._anchor_sim_time: Optional[float] = None

        self.create_timer(0.10, self._control_tick)
        self.get_logger().info(
            f"[🚀 SLAM EXPLORER] Bắt đầu tự hành quét bản đồ trong {self.sim_duration:.0f}s sim_time "
            f"(cmd_vel={self._cmd_vel_type}). Nhấn Ctrl+C bất kỳ lúc nào để dừng sớm & lưu ngay."
        )

    def _detect_cmd_vel_type(self) -> Optional[str]:
        try:
            subs = self.get_subscriptions_info_by_topic("/cmd_vel")
            for info in subs:
                if "TwistStamped" in info.topic_type:
                    return "twist_stamped"
                if "Twist" in info.topic_type:
                    return "twist"
        except Exception:
            pass
        return None

    def _maybe_refresh_cmd_vel_type(self) -> None:
        if self._cmd_vel_detected_explicitly:
            return
        detected = self._detect_cmd_vel_type()
        if detected is not None:
            self._cmd_vel_detected_explicitly = True
            if detected != self._cmd_vel_type:
                try:
                    self.destroy_publisher(self._cmd_pub)
                except Exception:
                    pass
                msg_cls = TwistStamped if detected == "twist_stamped" else Twist
                self._cmd_pub = self.create_publisher(msg_cls, "/cmd_vel", 10)
                self._cmd_vel_type = detected
                self.get_logger().info(f"[AUTO_SLAM] Đồng bộ kiểu /cmd_vel sang '{detected}' sau discovery.")

    def _publish_vel(self, lin_x: float, ang_z: float) -> None:
        self._maybe_refresh_cmd_vel_type()
        if self._cmd_vel_type == "twist_stamped":
            msg = TwistStamped()
            msg.header.stamp = self.get_clock().now().to_msg()
            msg.header.frame_id = "base_link"
            msg.twist.linear.x = float(lin_x)
            msg.twist.angular.z = float(ang_z)
            self._cmd_pub.publish(msg)
        else:
            msg = Twist()
            msg.linear.x = float(lin_x)
            msg.angular.z = float(ang_z)
            self._cmd_pub.publish(msg)

    def stop_robot(self) -> None:
        for _ in range(4):
            try:
                self._publish_vel(0.0, 0.0)
            except Exception:
                break

    def _on_scan(self, msg: LaserScan) -> None:
        self._latest_scan = msg
        self._last_scan_wall = time.monotonic()

    def _on_odom(self, msg: Odometry) -> None:
        if self.use_sim_time:
            sim_t = float(msg.header.stamp.sec) + float(msg.header.stamp.nanosec) * 1e-9
        else:
            sim_t = time.monotonic()
        if not math.isfinite(sim_t):
            return
        px = float(msg.pose.pose.position.x)
        py = float(msg.pose.pose.position.y)
        if not (math.isfinite(px) and math.isfinite(py)):
            return
        if self._start_sim_time is None:
            self._start_sim_time = sim_t
            self._anchor_sim_time = sim_t
            self._anchor_pose = (px, py)
        if self._start_wall_time is None:
            self._start_wall_time = time.monotonic()
        self._latest_sim_time = sim_t
        self._latest_pose = (px, py)

    def _on_map(self, msg: OccupancyGrid) -> None:
        self._latest_map = msg
        known = sum(1 for v in msg.data if v != -1)
        res = msg.info.resolution
        self._known_cells = known
        self._area_m2 = known * (res * res)

    def _sector_clearances(self, scan: LaserScan) -> Tuple[float, float, float, float, float]:
        """Tính khoảng cách tối thiểu ở 5 cung: Front, Front-Left, Front-Right, Wide-Left, Wide-Right."""
        front: List[float] = []
        f_left: List[float] = []
        f_right: List[float] = []
        left: List[float] = []
        right: List[float] = []

        ang = scan.angle_min
        inc = scan.angle_increment
        rmin = max(0.05, scan.range_min)
        rmax = scan.range_max if scan.range_max > 0 else 12.0

        for raw_r in scan.ranges:
            if not math.isfinite(raw_r):
                if math.isinf(raw_r) and raw_r > 0:
                    r = rmax
                elif math.isinf(raw_r) and raw_r < 0:
                    r = rmin
                else:
                    ang += inc
                    continue
            elif raw_r <= 0.0:
                # Nhiều cảm biến LiDAR thực trả 0.0 khi tia vượt tầm/không phản xạ -> bỏ qua thay vì coi là kề 5cm
                ang += inc
                continue
            elif raw_r < rmin:
                r = rmin
            else:
                r = min(rmax, raw_r)

            a = _normalize_angle(ang)
            deg = math.degrees(a)
            if -26.0 <= deg <= 26.0:
                front.append(r)
            elif 26.0 < deg <= 68.0:
                f_left.append(r)
            elif -68.0 <= deg < -26.0:
                f_right.append(r)
            elif 68.0 < deg <= 115.0:
                left.append(r)
            elif -115.0 <= deg < -68.0:
                right.append(r)
            ang += inc

        def _safe_min(arr: List[float]) -> float:
            return min(arr) if arr else rmax

        return (
            _safe_min(front),
            _safe_min(f_left),
            _safe_min(f_right),
            _safe_min(left),
            _safe_min(right),
        )

    def _control_tick(self) -> None:
        if self.finished:
            return
        if self._latest_scan is None or self._latest_sim_time is None or self._start_sim_time is None:
            return
        if self._last_scan_wall is not None and (time.monotonic() - self._last_scan_wall) > 1.5:
            self.stop_robot()
            return

        sim_elapsed = self._latest_sim_time - self._start_sim_time
        if sim_elapsed >= self.sim_duration:
            self.stop_robot()
            self.finished = True
            px, py = self._latest_pose
            self.get_logger().info(
                f"[✅ HOÀN TẤT QUÉT] SimTime={sim_elapsed:.1f}s | Pose=({px:.2f}, {py:.2f}) | "
                f"Đã quét={self._known_cells} ô (~{self._area_m2:.2f} m²)"
            )
            return

        # Phát hiện bị kẹt (vị trí không đổi > 0.12m trong 5.5s sim_time)
        if self._anchor_sim_time is not None and (self._latest_sim_time - self._anchor_sim_time) >= 5.5:
            dist_moved = math.hypot(
                self._latest_pose[0] - self._anchor_pose[0],
                self._latest_pose[1] - self._anchor_pose[1],
            )
            self._anchor_sim_time = self._latest_sim_time
            self._anchor_pose = self._latest_pose
            if dist_moved < 0.12 and self._latest_sim_time > self._turn_hold_until_sim:
                self._escape_until_sim = self._latest_sim_time + 2.2
                self._turn_dir *= -1.0
                self.get_logger().warning("[ANTI-STUCK] Phát hiện tiến ít -> Lùi nhẹ và đổi hướng tránh góc khuất.")

        front, f_left, f_right, w_left, w_right = self._sector_clearances(self._latest_scan)

        if self._latest_sim_time < self._escape_until_sim:
            lin_x, ang_z = -0.15, 1.05 * self._turn_dir
            action_label = "LÙI GỠ KẸT"
        elif front < 0.56 or f_left < 0.42 or f_right < 0.42:
            # Gặp chướng ngại vật phía trước -> Dừng tịnh tiến và xoay về phía thoáng hơn
            if self._latest_sim_time > self._turn_hold_until_sim:
                left_score = f_left + 0.5 * w_left
                right_score = f_right + 0.5 * w_right
                self._turn_dir = 1.0 if left_score >= right_score else -1.0
                self._turn_hold_until_sim = self._latest_sim_time + 1.4
            lin_x = 0.0
            ang_z = 0.95 * self._turn_dir
            action_label = "XOAY TRÁNH CỘT"
        else:
            # Lối thoáng: Đi thẳng tốc độ đều (~0.22 m/s) kết hợp bám nhẹ về phía thoáng để nét bản đồ sắc sảo
            steer = max(-0.45, min(0.45, 0.38 * (f_left - f_right)))
            # Mỗi 18s sim đổi thiên hướng nhẹ để bao phủ đều hai bên hành lang
            if int(sim_elapsed / 18) % 2 == 1 and abs(steer) < 0.12:
                steer += 0.15
            lin_x = 0.22
            ang_z = steer
            action_label = "TIẾN QUÉT MAP"

        self._publish_vel(lin_x, ang_z)

        now_wall = time.monotonic()
        if (now_wall - self._last_progress_print) >= 3.0:
            self._last_progress_print = now_wall
            px, py = self._latest_pose
            self.get_logger().info(
                f"[🗺️ SLAM] Sim={sim_elapsed:4.1f}/{self.sim_duration:.0f}s | Pose=({px:5.2f},{py:5.2f}) | "
                f"Đã vẽ={self._known_cells} ô (~{self._area_m2:.2f} m²) | {action_label}"
            )


def save_map_files(node: AutonomousSLAMExplorer, prefix: str) -> bool:
    """Lưu bản đồ bằng map_saver_cli (ưu tiên) và fallback ghi trực tiếp OccupancyGrid."""
    yaml_file = Path(f"{prefix}.yaml")
    pgm_file = Path(f"{prefix}.pgm")
    yaml_file.parent.mkdir(parents=True, exist_ok=True)

    print(f"\n[*] Đang lưu bản đồ SLAM tới '{prefix}.yaml' / '.pgm'...")
    try:
        proc = subprocess.run(
            [
                "ros2", "run", "nav2_map_server", "map_saver_cli",
                "-f", prefix,
                "--ros-args", "-p", "save_map_timeout:=10.0",
            ],
            capture_output=True,
            text=True,
            timeout=20.0,
        )
        if proc.returncode == 0 and yaml_file.exists() and pgm_file.exists():
            print(f"[✅ SAVED via map_saver_cli]\n  • {yaml_file}\n  • {pgm_file}")
            return True
        print(f"[!] map_saver_cli trả mã {proc.returncode}: {proc.stderr.strip()}")
    except Exception as exc:
        print(f"[!] map_saver_cli gặp lỗi: {exc}")

    if node._latest_map is not None:
        print("[🔄 FALLBACK] Đang xuất trực tiếp bản đồ từ OccupancyGrid cuối cùng trên /map...")
        _save_occupancy_grid_fallback(node._latest_map, prefix, free_thresh=getattr(node, "free_thresh", 0.25))
        print(f"[✅ SAVED via OccupancyGrid Fallback]\n  • {yaml_file}\n  • {pgm_file}")
        return True

    print("[❌ LỖI] Chưa nhận được dữ liệu /map từ slam_toolbox! Hãy kiểm tra robot_slam_mapping.launch.py.")
    return False


def main() -> None:
    default_output = str(Path(__file__).resolve().parent.parent / "maps" / "office_slam_map")
    parser = argparse.ArgumentParser(description="Robot tự hành quét & sinh bản đồ SLAM")
    parser.add_argument(
        "--sim-duration",
        type=float,
        default=75.0,
        help="Thời gian quét theo đồng hồ mô phỏng Gazebo (giây, mặc định 75s)",
    )
    parser.add_argument(
        "--output",
        default=default_output,
        help="Tiền tố đường dẫn file bản đồ đầu ra (.yaml / .pgm)",
    )
    parser.add_argument(
        "--no-sim-time",
        action="store_true",
        help="Chạy trên robot thật (dùng wall clock thay cho /clock mô phỏng Gazebo)",
    )
    parser.add_argument(
        "--free-thresh",
        type=float,
        default=0.25,
        help="Ngưỡng free_thresh ghi trong file .yaml (mặc định 0.25 khớp Nav2 map_saver)",
    )
    args = parser.parse_args()

    rclpy.init()
    stop_requested = {"flag": False}

    def _on_signal(_signum, _frame):
        stop_requested["flag"] = True

    signal.signal(signal.SIGINT, _on_signal)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, _on_signal)
    node = AutonomousSLAMExplorer(
        sim_duration=args.sim_duration,
        output_prefix=args.output,
        use_sim_time=not args.no_sim_time,
        free_thresh=args.free_thresh,
    )
    try:
        while rclpy.ok() and not node.finished and not stop_requested["flag"]:
            rclpy.spin_once(node, timeout_sec=0.1)
        if stop_requested["flag"]:
            print("\n[!] Người dùng dừng sớm -> Đang dừng xe và lưu phần bản đồ đã quét...")
    except KeyboardInterrupt:
        print("\n[!] Người dùng dừng sớm -> Đang dừng xe và lưu phần bản đồ đã quét...")
    finally:
        node.finished = True
        if rclpy.ok():
            try:
                node.stop_robot()
                # Spin thêm một nhịp ngắn để nhận bản đồ mới nhất trước khi lưu
                for _ in range(5):
                    rclpy.spin_once(node, timeout_sec=0.05)
            except Exception:
                pass
        save_map_files(node, args.output)
        try:
            node.destroy_node()
        except Exception:
            pass
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == "__main__":
    main()
