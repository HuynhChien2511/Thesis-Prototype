#!/usr/bin/env python3
"""
ROS 2 Bridge Node (Chạy trên Ubuntu WSL 2 / Robot OS - ROS 2 Lyrical).

Nhiệm vụ:
  1. Tự động kết nối tới `bridge_server.py` phía Windows qua WebSocket (RFC 6455 stdlib client).
  2. Nhận lệnh JSON điều khiển vận tốc (/cmd_vel Twist hoặc TwistStamped), phanh khẩn cấp (<50ms),
     và lệnh điều hướng Nav2 (/navigate_to_pose).
  3. Đọc dữ liệu Telemetry từ ROS 2 (/odom, /battery_state, /map) đẩy ngược về Windows AI.

Lưu ý: Không yêu cầu thư viện pip bên ngoài (chỉ dùng Python stdlib + ROS 2 rclpy/msgs).

Cách chạy trên Ubuntu WSL 2:
  source /opt/ros/lyrical/setup.bash
  python3 /mnt/d/Thesis/prototype/src/ros/ros2_bridge_node.py
"""
import argparse
import asyncio
import json
import math
import os
import queue
import sys
import threading
import time
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

PROTOTYPE_DIR = Path(__file__).resolve().parent.parent.parent
if str(PROTOTYPE_DIR) not in sys.path:
    sys.path.append(str(PROTOTYPE_DIR))

from src.ros.protocol import DEFAULT_BRIDGE_PORT
from src.ros.ws_client import StdlibWebSocketClient, build_candidate_bridge_urls

try:
    import rclpy
    from rclpy.action import ActionClient
    try:
        from rclpy.executors import ExternalShutdownException
    except Exception:
        ExternalShutdownException = None
    from rclpy.node import Node
    from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy
    from geometry_msgs.msg import PoseWithCovarianceStamped, Twist, TwistStamped
    from nav_msgs.msg import OccupancyGrid, Odometry
    from sensor_msgs.msg import BatteryState
    from std_msgs.msg import Bool
    from nav2_msgs.action import NavigateToPose
    HAS_ROS2 = True
    _SHUTDOWN_EXCEPTIONS = (
        (KeyboardInterrupt, ExternalShutdownException)
        if ExternalShutdownException is not None
        else (KeyboardInterrupt,)
    )
except ImportError as import_err:
    HAS_ROS2 = False
    _ROS2_IMPORT_ERROR = str(import_err)
    _SHUTDOWN_EXCEPTIONS = (KeyboardInterrupt,)


if HAS_ROS2:
    class AIVoiceIPCBridgeNode(Node):
        """Node cầu nối hai chiều giữa Hệ thống Trợ lý AI Windows và ROS 2."""

        def __init__(
            self,
            bridge_host: Optional[str] = None,
            bridge_port: int = DEFAULT_BRIDGE_PORT,
            cmd_vel_type: str = "auto",
            cmd_vel_topic: str = "auto",
            spawn_x: float = 0.0,
            spawn_y: float = 0.0,
            spawn_yaw: float = 0.0,
            auto_init_pose: bool = False,
        ):
            super().__init__("ai_voice_ipc_bridge")
            self.bridge_host = bridge_host
            self.bridge_port = bridge_port
            self._cmd_vel_topic_mode = (cmd_vel_topic or "auto").strip()
            self.cmd_vel_topic = ""
            self.cmd_vel_mode_req = cmd_vel_type.lower()
            self.spawn_pose: Tuple[float, float, float] = (spawn_x, spawn_y, spawn_yaw)
            self.auto_init_pose = auto_init_pose

            # Hàng đợi lệnh từ WebSocket -> ROS 2 Main Thread
            self._cmd_queue: queue.SimpleQueue = queue.SimpleQueue()
            # Hàng đợi Telemetry từ ROS 2 -> WebSocket Thread
            self._tx_queue: queue.Queue = queue.Queue(maxsize=200)
            self._stop_event = threading.Event()

            # Quản lý Publisher /cmd_vel (hoặc /cmd_vel_bridge khi có twist_mux) & /estop_lock
            self._cmd_vel_pub = None
            self._active_msg_type: str = ""
            self._estop_lock_state: bool = False
            self._estop_lock_pub = self.create_publisher(
            Bool,
            "/estop_lock",
            QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL),
        )
            self._init_cmd_vel_publisher()
            self._publish_estop_lock(False, force=True)

            # Quản lý điều khiển vận tốc có thời hạn (timed cmd_vel watchdog - hỗ trợ Sim Clock)
            self._active_vel: Optional[Tuple[float, float]] = None
            self._vel_deadline: float = 0.0
            self._vel_wall_ceiling: float = 0.0
            self._vel_use_sim: bool = False
            self._latest_sim_time: Optional[float] = None
            self._latest_sim_wall: float = 0.0
            self._latest_pose: Tuple[float, float] = (0.0, 0.0)
            self._latest_twist: Tuple[float, float] = (0.0, 0.0)
            self._estop_hold_until: float = 0.0
            self._estop_hold_until_sim: float = 0.0
            self._estop_hard_ceiling: float = 0.0
            self._nav_goal_in_flight: bool = False
            self._pending_nav_goal_cancel: bool = False
            self._nav_cancel_in_progress: bool = False
            self._goal_seq: int = 0
            self._inflight_goal_seq: Optional[int] = None
            self._active_goal_seq: Optional[int] = None
            self._state_lock = threading.RLock()

            # Theo dõi throttle cho Telemetry
            self._last_odom_sent: float = 0.0
            self._last_battery_sent: float = 0.0
            self._last_nav_fb_sent: float = 0.0
            self._last_status_sent: float = 0.0
            self._last_dds_probe: float = 0.0
            self._ws_loop: Optional[asyncio.AbstractEventLoop] = None
            self._tx_event: Optional[asyncio.Event] = None
            self._ws_connected: bool = False
            self._ws_was_connected: bool = False
            self._last_ws_rx_wall: float = 0.0
            self._last_reported_nav2: Optional[bool] = None
            self._amcl_localized: bool = False
            self._init_pose_attempts: int = 0
            self._started_at_mono: float = time.monotonic()

            # Publishers & Subscribers cho Điều hướng & Định vị AMCL
            self._init_pose_pub = self.create_publisher(PoseWithCovarianceStamped, "/initialpose", 10)

            qos_sensor = QoSProfile(depth=10, reliability=ReliabilityPolicy.BEST_EFFORT)
            qos_transient = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL)
            self.create_subscription(Odometry, "/odom", self._on_odom, 10)
            self.create_subscription(BatteryState, "/battery_state", self._on_battery, qos_sensor)
            # /amcl_pose dùng TRANSIENT_LOCAL nên phải khớp QoS để nhận vị trí cũ ngay khi restart node
            self.create_subscription(PoseWithCovarianceStamped, "/amcl_pose", self._on_amcl_pose, qos_transient)
            self.create_subscription(OccupancyGrid, "/map", self._on_map, qos_transient)

            # Action Client cho Nav2 NavigateToPose
            self._nav_client = ActionClient(self, NavigateToPose, "navigate_to_pose")
            self._current_goal_handle = None

            # Timers ROS 2:
            # 1. Xử lý lệnh đến từ WebSocket với chu kỳ 10ms (đảm bảo phản ứng <50ms)
            self.create_timer(0.01, self._process_incoming_commands)
            # 2. Duy trì publish vận tốc 25 Hz khi đang thực thi duration_sec hoặc giữ phanh E-Stop
            self.create_timer(0.04, self._tick_velocity_watchdog)
            # 3. Giám sát Nav2 & Tự động khởi tạo vị trí AMCL ban đầu mỗi 1s
            self.create_timer(1.0, self._tick_nav2_and_localization)

            # Khởi động luồng WebSocket kết nối sang Windows Host
            self._ws_thread = threading.Thread(
                target=self._run_ws_worker,
                daemon=True,
                name="ROS2BridgeWSThread",
            )
            self._ws_thread.start()

            self.get_logger().info(
                f"ROS 2 IPC Bridge Node đã khởi động (topic={self.cmd_vel_topic}, "
                f"type={self._active_msg_type}, target_port={self.bridge_port})"
            )

        def _detect_twist_mux_active(self) -> bool:
            """Kiểm tra node `twist_mux` có đang lắng nghe `/cmd_vel_bridge` hay không."""
            try:
                return len(self.get_subscriptions_info_by_topic("/cmd_vel_bridge")) > 0
            except Exception:
                return False

        def _resolve_target_cmd_vel_topic(self) -> str:
            if self._cmd_vel_topic_mode != "auto":
                return self._cmd_vel_topic_mode
            return "/cmd_vel_bridge" if self._detect_twist_mux_active() else "/cmd_vel"

        def _publish_estop_lock(self, locked: bool, force: bool = False) -> None:
            locked_b = bool(locked)
            if not force and self._estop_lock_state == locked_b:
                return
            self._estop_lock_state = locked_b
            if getattr(self, "_estop_lock_pub", None) is None:
                return
            try:
                msg = Bool()
                msg.data = locked_b
                self._estop_lock_pub.publish(msg)
            except Exception:
                pass

        def _detect_expected_cmd_vel_type(self, topic: Optional[str] = None) -> Optional[str]:
            """Kiểm tra xem trên ROS 2 graph đã có subscriber nào đợi topic vận tốc kiểu nào chưa."""
            target_topic = topic or self.cmd_vel_topic or "/cmd_vel"
            try:
                subs = self.get_subscriptions_info_by_topic(target_topic)
                for info in subs:
                    t = info.topic_type
                    if "TwistStamped" in t:
                        return "twist_stamped"
                    if "Twist" in t:
                        return "twist"
            except Exception:
                pass
            return None

        def _init_cmd_vel_publisher(self) -> None:
            target_topic = self._resolve_target_cmd_vel_topic()
            detected = self._detect_expected_cmd_vel_type(target_topic)
            if self.cmd_vel_mode_req in ("twist", "twist_stamped"):
                target_type = self.cmd_vel_mode_req
            elif detected is not None:
                target_type = detected
            else:
                distro = os.environ.get("ROS_DISTRO", "").lower()
                # ROS 2 Humble/Foxy dùng Twist; Jazzy/Kilted/Lyrical TurtleBot3 dùng TwistStamped
                target_type = "twist" if distro in ("humble", "foxy", "galactic") else "twist_stamped"

            if (
                target_topic == self.cmd_vel_topic
                and target_type == self._active_msg_type
                and self._cmd_vel_pub is not None
            ):
                return

            if self._cmd_vel_pub is not None:
                self.destroy_publisher(self._cmd_vel_pub)

            self.cmd_vel_topic = target_topic
            msg_cls = TwistStamped if target_type == "twist_stamped" else Twist
            self._cmd_vel_pub = self.create_publisher(msg_cls, self.cmd_vel_topic, 10)
            self._active_msg_type = target_type
            self.get_logger().info(
                f"Publisher {self.cmd_vel_topic} đang dùng kiểu: {msg_cls.__name__} "
                f"(twist_mux={'ON' if self.cmd_vel_topic == '/cmd_vel_bridge' else 'OFF'})"
            )

        def _maybe_switch_cmd_vel_type(self, force: bool = False) -> None:
            now_wall = time.monotonic()
            if not force:
                if self._estop_hold_until > now_wall or self._nav_cancel_in_progress:
                    return
                if (now_wall - getattr(self, "_last_dds_probe", 0.0)) < 1.0:
                    return
            self._last_dds_probe = now_wall
            target_topic = self._resolve_target_cmd_vel_topic()
            topic_changed = target_topic != self.cmd_vel_topic
            type_changed = False
            if self.cmd_vel_mode_req == "auto":
                detected = self._detect_expected_cmd_vel_type(target_topic)
                if detected and detected != self._active_msg_type:
                    type_changed = True
            if topic_changed or type_changed:
                self.get_logger().info(
                    f"Cập nhật kênh điều khiển vận tốc -> topic='{target_topic}' (mode={self.cmd_vel_mode_req})!"
                )
                self._init_cmd_vel_publisher()

        def _publish_velocity(self, linear_x: float, angular_z: float) -> None:
            self._maybe_switch_cmd_vel_type(force=False)
            if self._active_msg_type == "twist_stamped":
                msg = TwistStamped()
                msg.header.stamp = self.get_clock().now().to_msg()
                msg.header.frame_id = "base_link"
                msg.twist.linear.x = float(linear_x)
                msg.twist.angular.z = float(angular_z)
                self._cmd_vel_pub.publish(msg)
            else:
                msg = Twist()
                msg.linear.x = float(linear_x)
                msg.angular.z = float(angular_z)
                self._cmd_vel_pub.publish(msg)

        def _enqueue_tx(self, event: str, data: Dict[str, Any]) -> None:
            payload = {"event": event, "timestamp": round(time.time(), 3), "data": data}
            try:
                self._tx_queue.put_nowait(payload)
            except queue.Full:
                try:
                    self._tx_queue.get_nowait()
                    self._tx_queue.put_nowait(payload)
                except queue.Empty:
                    pass
            ws_loop = getattr(self, "_ws_loop", None)
            tx_ev = getattr(self, "_tx_event", None)
            if ws_loop is not None and tx_ev is not None and not ws_loop.is_closed():
                try:
                    ws_loop.call_soon_threadsafe(tx_ev.set)
                except RuntimeError:
                    pass

        # =====================================================================
        # ROS 2 Topic Callbacks -> Đẩy Telemetry về Windows
        # =====================================================================
        def _on_odom(self, msg: Odometry) -> None:
            now = time.monotonic()
            sim_ts = float(msg.header.stamp.sec) + float(msg.header.stamp.nanosec) * 1e-9
            px = float(msg.pose.pose.position.x)
            py = float(msg.pose.pose.position.y)
            vx = float(msg.twist.twist.linear.x)
            wz = float(msg.twist.twist.angular.z)
            if not (
                math.isfinite(sim_ts)
                and math.isfinite(px)
                and math.isfinite(py)
                and math.isfinite(vx)
                and math.isfinite(wz)
            ):
                return
            self._latest_sim_time = sim_ts
            self._latest_sim_wall = now
            self._latest_pose = (px, py)
            self._latest_twist = (vx, wz)

            # Tăng tần suất lấy mẫu lên ~40 Hz khi robot đang chuyển động hoặc vừa phanh E-Stop
            high_rate = abs(vx) > 0.008 or abs(wz) > 0.008 or now < self._estop_hold_until
            min_interval = 0.025 if high_rate else 0.10
            if (now - self._last_odom_sent) < min_interval:
                return
            self._last_odom_sent = now
            self._enqueue_tx(
                "odom",
                {
                    "sim_time": round(sim_ts, 4),
                    "pose": {"x": round(px, 4), "y": round(py, 4)},
                    "twist": {
                        "twist": {
                            "linear": {"x": vx},
                            "angular": {"z": wz},
                        }
                    },
                },
            )

        def _on_battery(self, msg: BatteryState) -> None:
            now = time.monotonic()
            if (now - self._last_battery_sent) < 2.0:
                return
            self._last_battery_sent = now
            pct = float(msg.percentage)
            volt = float(msg.voltage)
            if not (math.isfinite(pct) and math.isfinite(volt)):
                return
            if pct > 1.0:
                pct = pct / 100.0
            self._enqueue_tx(
                "battery_state",
                {"percentage": pct, "voltage": volt},
            )

        def _on_map(self, msg: OccupancyGrid) -> None:
            res = float(msg.info.resolution)
            ox = float(msg.info.origin.position.x)
            oy = float(msg.info.origin.position.y)
            if not (math.isfinite(res) and res > 0.0 and math.isfinite(ox) and math.isfinite(oy)):
                return
            self._enqueue_tx(
                "map_meta",
                {
                    "resolution": res,
                    "width": int(msg.info.width),
                    "height": int(msg.info.height),
                    "origin": {
                        "x": ox,
                        "y": oy,
                    },
                },
            )

        def _on_amcl_pose(self, msg: PoseWithCovarianceStamped) -> None:
            ax = float(msg.pose.pose.position.x)
            ay = float(msg.pose.pose.position.y)
            if not (math.isfinite(ax) and math.isfinite(ay)):
                return
            with self._state_lock:
                first_localized = not self._amcl_localized
                self._amcl_localized = True
            if first_localized:
                self.get_logger().info("[AMCL] Robot đã định vị thành công trên bản đồ (/amcl_pose).")
                self._push_bridge_status()
            self._enqueue_tx(
                "amcl_pose",
                {
                    "x": round(ax, 4),
                    "y": round(ay, 4),
                },
            )

        def _publish_initial_pose(self, x: float, y: float, yaw: float) -> None:
            msg = PoseWithCovarianceStamped()
            msg.header.frame_id = "map"
            # stamp=0 yêu cầu TF2 lấy transform mới nhất, tránh lệch đồng hồ sim_time vs wall_time
            msg.header.stamp.sec = 0
            msg.header.stamp.nanosec = 0
            msg.pose.pose.position.x = float(x)
            msg.pose.pose.position.y = float(y)
            msg.pose.pose.position.z = 0.0
            msg.pose.pose.orientation.z = math.sin(yaw / 2.0)
            msg.pose.pose.orientation.w = math.cos(yaw / 2.0)
            cov = [0.0] * 36
            cov[0] = 0.25
            cov[7] = 0.25
            cov[35] = 0.0685
            msg.pose.covariance = cov
            self._init_pose_pub.publish(msg)

        def _push_bridge_status(self) -> None:
            with self._state_lock:
                nav2_ready = self._nav_client.server_is_ready()
                amcl_ok = self._amcl_localized
                self._last_reported_nav2 = nav2_ready
                self._last_status_sent = time.monotonic()
            self._enqueue_tx(
                "bridge_status",
                {
                    "nav2_ready": nav2_ready,
                    "amcl_localized": amcl_ok,
                    "cmd_vel_type": self._active_msg_type,
                    "cmd_vel_topic": self.cmd_vel_topic,
                    "twist_mux_active": self.cmd_vel_topic == "/cmd_vel_bridge",
                },
            )

        def _should_auto_init_pose(self, wait_boot: bool = True) -> bool:
            if not self.auto_init_pose or self._amcl_localized:
                return False
            if self._init_pose_pub.get_subscription_count() <= 0:
                return False
            if wait_boot and (time.monotonic() - self._started_at_mono) < 2.5:
                return False
            # Tuyệt đối không ghi đè /initialpose (0,0) nếu robot đã chạy xa khỏi gốc tọa độ
            if self._latest_sim_time is not None:
                sx, sy, _ = self.spawn_pose
                if math.hypot(self._latest_pose[0] - sx, self._latest_pose[1] - sy) > 0.30:
                    return False
            return True

        def _tick_nav2_and_localization(self) -> None:
            self._maybe_switch_cmd_vel_type(force=not self._is_estop_holding())
            with self._state_lock:
                nav2_ready = self._nav_client.server_is_ready()
                prev_nav2 = self._last_reported_nav2
                last_sent = self._last_status_sent
            now = time.monotonic()

            if nav2_ready != prev_nav2 or (now - last_sent) >= 4.0:
                if nav2_ready and prev_nav2 is False:
                    self.get_logger().info("[NAV2 READY] Action Server /navigate_to_pose đã sẵn sàng điều hướng!")
                self._push_bridge_status()

            # Tự động gửi tọa độ xuất phát /initialpose cho AMCL chỉ khi robot còn gần gốc xuất phát
            if self._should_auto_init_pose(wait_boot=True) and self._init_pose_attempts < 6:
                sx, sy, syaw = self.spawn_pose
                self._publish_initial_pose(sx, sy, syaw)
                self._init_pose_attempts += 1
                self.get_logger().info(
                    f"[AMCL INIT] Tự động gửi /initialpose ({sx:.2f}, {sy:.2f}, yaw={syaw:.2f}) lần {self._init_pose_attempts}..."
                )

        def _clear_estop_hold(self) -> None:
            self._estop_hold_until = 0.0
            self._estop_hold_until_sim = 0.0
            self._estop_hard_ceiling = 0.0
            self._nav_cancel_in_progress = False
            self._publish_estop_lock(False)

        def _is_estop_holding(self) -> bool:
            if self._active_vel is not None:
                self._publish_estop_lock(False)
                return False
            now_wall = time.monotonic()
            if self._estop_hard_ceiling <= 0.0 or now_wall >= self._estop_hard_ceiling:
                self._nav_cancel_in_progress = False
                self._publish_estop_lock(False)
                return False
            if self._nav_cancel_in_progress:
                return True
            if now_wall < self._estop_hold_until:
                return True
            if self._latest_sim_time is not None and self._latest_sim_time < self._estop_hold_until_sim:
                return True
            self._publish_estop_lock(False)
            return False

        def _on_cancel_goal_done(self, _future: Any) -> None:
            self._nav_cancel_in_progress = False

        # =====================================================================
        # Xử lý Lệnh từ Windows IPC Bridge -> ROS 2 Actions / Topics
        # =====================================================================
        def _process_incoming_commands(self) -> None:
            while not self._cmd_queue.empty():
                try:
                    cmd = self._cmd_queue.get_nowait()
                except queue.Empty:
                    break
                self._dispatch_command(cmd)
            # Giữ xung phanh 100 Hz khi vừa E-Stop để đè lên mọi gói tin trễ từ Nav2 collision_monitor / velocity_smoother
            if self._is_estop_holding():
                self._publish_velocity(0.0, 0.0)

        def _dispatch_command(self, cmd: Dict[str, Any]) -> None:
            try:
                self._dispatch_command_inner(cmd)
            except Exception as exc:
                self.get_logger().warning(f"[BRIDGE] Lỗi xử lý lệnh từ IPC ({cmd}): {exc}")

        def _dispatch_command_inner(self, cmd: Dict[str, Any]) -> None:
            action = str(cmd.get("action") or cmd.get("command") or "").lower()

            if action == "emergency_stop":
                self._active_vel = None
                self._vel_deadline = 0.0
                self._vel_wall_ceiling = 0.0
                now_wall = time.monotonic()
                # Giữ phanh ít nhất 1.5s wall & 0.35s sim_time (trần tối đa 4.5s) hoặc tới khi Nav2 hủy xong lộ trình
                self._estop_hold_until = now_wall + 1.5
                self._estop_hold_until_sim = (
                    (self._latest_sim_time + 0.35) if self._latest_sim_time is not None else 0.0
                )
                self._estop_hard_ceiling = now_wall + 4.5
                for _ in range(3):
                    self._publish_velocity(0.0, 0.0)
                self._publish_estop_lock(True, force=True)

                with self._state_lock:
                    if self._nav_goal_in_flight:
                        self._pending_nav_goal_cancel = True
                        self._nav_cancel_in_progress = True

                    goal_handle = self._current_goal_handle
                    if goal_handle is not None:
                        self._nav_cancel_in_progress = True
                        self._current_goal_handle = None
                        self._active_goal_seq = None
                if goal_handle is not None:
                    try:
                        cancel_fut = goal_handle.cancel_goal_async()
                        cancel_fut.add_done_callback(self._on_cancel_goal_done)
                    except Exception:
                        self._nav_cancel_in_progress = False
                px, py = self._latest_pose
                pre_v, pre_w = self._latest_twist
                self.get_logger().warning(f"[EMERGENCY STOP] Đã phanh dừng robot khẩn cấp (0.0 m/s) | Pose=({px:.2f}, {py:.2f})!")
                self._enqueue_tx(
                    "cmd_ack",
                    {
                        "action": "emergency_stop",
                        "status": "executed",
                        "sim_time": round(self._latest_sim_time, 4) if self._latest_sim_time is not None else None,
                        "pose": {"x": round(px, 4), "y": round(py, 4)},
                        "pre_linear_v": round(pre_v, 4),
                        "pre_angular_w": round(pre_w, 4),
                    },
                )

            elif action == "cmd_vel":
                self._clear_estop_hold()
                twist = cmd.get("twist", {})
                lin_x = float(twist.get("linear", {}).get("x", 0.0))
                ang_z = float(twist.get("angular", {}).get("z", 0.0))
                duration = float(cmd.get("duration_sec", 0.0))
                if not (math.isfinite(lin_x) and math.isfinite(ang_z) and math.isfinite(duration)):
                    raise ValueError("Giá trị vận tốc hoặc thời gian không hữu hạn (NaN/Inf)")

                has_motion = (abs(lin_x) > 1e-4 or abs(ang_z) > 1e-4)
                if has_motion and duration <= 0.0:
                    # Không chấp nhận phát vận tốc khác 0 vô thời hạn
                    lin_x = 0.0
                    ang_z = 0.0
                    has_motion = False

                if has_motion:
                    with self._state_lock:
                        if self._nav_goal_in_flight:
                            self._pending_nav_goal_cancel = True
                        if self._current_goal_handle is not None:
                            try:
                                self._current_goal_handle.cancel_goal_async()
                            except Exception:
                                pass
                            self._current_goal_handle = None
                            self._active_goal_seq = None

                self._publish_velocity(lin_x, ang_z)
                now_wall = time.monotonic()
                if duration > 0.0 and has_motion:
                    self._active_vel = (lin_x, ang_z)
                    if self._latest_sim_time is not None and (now_wall - self._latest_sim_wall) < 1.0:
                        self._vel_use_sim = True
                        self._vel_deadline = self._latest_sim_time + duration
                        self._vel_wall_ceiling = now_wall + max(15.0, duration * 6.0)
                    else:
                        self._vel_use_sim = False
                        self._vel_deadline = now_wall + duration
                        self._vel_wall_ceiling = self._vel_deadline
                else:
                    self._active_vel = None
                    self._vel_deadline = 0.0
                    self._vel_wall_ceiling = 0.0

                clock_tag = "sim_time" if self._vel_use_sim else "wall_time"
                self.get_logger().info(
                    f"[CMD_VEL] linear.x={lin_x:.2f}, angular.z={ang_z:.2f}, duration={duration:.1f}s ({clock_tag})"
                )
                self._enqueue_tx(
                    "cmd_ack",
                    {"action": "cmd_vel", "linear_x": lin_x, "angular_z": ang_z, "duration_sec": duration},
                )

            elif action == "navigate_to_pose":
                self._clear_estop_hold()
                self._pending_nav_goal_cancel = False
                self._send_nav2_goal(cmd)

            elif action == "init_pose":
                x = float(cmd.get("x", self.spawn_pose[0]))
                y = float(cmd.get("y", self.spawn_pose[1]))
                theta = float(cmd.get("theta", self.spawn_pose[2]))
                if not (math.isfinite(x) and math.isfinite(y) and math.isfinite(theta)):
                    raise ValueError("Tọa độ init_pose không hữu hạn (NaN/Inf)")
                self._publish_initial_pose(x, y, theta)
                self.get_logger().info(f"[AMCL INIT] Đã gửi /initialpose thủ công ({x:.2f}, {y:.2f}, yaw={theta:.2f})")
                self._enqueue_tx("cmd_ack", {"action": "init_pose", "x": x, "y": y, "theta": theta})

            elif action == "cancel_navigation":
                if self._nav_goal_in_flight:
                    self._pending_nav_goal_cancel = True
                if self._current_goal_handle is not None:
                    try:
                        cancel_fut = self._current_goal_handle.cancel_goal_async()
                        cancel_fut.add_done_callback(self._on_cancel_goal_done)
                    except Exception:
                        pass
                    self._current_goal_handle = None
                    self._active_goal_seq = None
                    self._enqueue_tx("nav_result", {"state": "canceled", "message": "Đã hủy điều hướng."})
                elif self._nav_goal_in_flight:
                    self._enqueue_tx(
                        "nav_status",
                        {"state": "canceling", "message": "Đang chờ Nav2 hủy mục tiêu đang gửi."},
                    )
                else:
                    self._enqueue_tx("nav_result", {"state": "idle", "message": "Không có lộ trình đang chạy."})

        def _tick_velocity_watchdog(self) -> None:
            now_wall = time.monotonic()
            comms_lost = (
                getattr(self, "_ws_was_connected", False)
                and (
                    not getattr(self, "_ws_connected", False)
                    or (now_wall - getattr(self, "_last_ws_rx_wall", now_wall)) > 12.0
                )
            )
            if self._active_vel is None:
                if comms_lost:
                    with self._state_lock:
                        goal_handle = self._current_goal_handle
                        goal_inflight = self._nav_goal_in_flight
                        if goal_inflight:
                            self._pending_nav_goal_cancel = True
                        if goal_handle is not None:
                            self._current_goal_handle = None
                            self._active_goal_seq = None
                    if goal_handle is not None or goal_inflight:
                        if goal_handle is not None:
                            try:
                                goal_handle.cancel_goal_async()
                            except Exception:
                                pass
                        self._publish_velocity(0.0, 0.0)
                        self._publish_estop_lock(True, force=True)
                        self.get_logger().warning(
                            "[NAV2] Mất tín hiệu Bridge Watchdog -> Đã hủy mục tiêu Nav2 và phanh an toàn!"
                        )
                if self._is_estop_holding():
                    self._publish_velocity(0.0, 0.0)
                return
            expired = (
                comms_lost
                or now_wall >= self._vel_wall_ceiling
                or (self._vel_use_sim and (self._latest_sim_time or 0.0) >= self._vel_deadline)
                or ((not self._vel_use_sim) and now_wall >= self._vel_deadline)
            )
            if expired:
                self._active_vel = None
                self._vel_deadline = 0.0
                self._vel_wall_ceiling = 0.0
                self._publish_velocity(0.0, 0.0)
                px, py = self._latest_pose
                reason = "Mất tín hiệu Bridge Watchdog" if comms_lost else "Hết thời gian di chuyển"
                self.get_logger().warning(
                    f"[CMD_VEL] {reason} -> Tự động dừng an toàn (0.0) | Pose=({px:.2f}, {py:.2f})"
                )
            else:
                lin_x, ang_z = self._active_vel
                self._publish_velocity(lin_x, ang_z)

        def _emit_nav_event(
            self,
            event: str,
            payload: Dict[str, Any],
            request_id: Optional[str] = None,
        ) -> None:
            if request_id:
                payload = {**payload, "request_id": request_id}
            self._enqueue_tx(event, payload)

        def _send_nav2_goal(self, cmd: Dict[str, Any]) -> None:
            target_name = cmd.get("target_name", "unknown")
            request_id = cmd.get("request_id")
            if not self._nav_client.server_is_ready():
                msg = (
                    "Nav2 Action Server (/navigate_to_pose) chưa sẵn sàng "
                    "(cần khởi chạy bản đồ & Nav2 Bringup trước)."
                )
                self.get_logger().warning(f"[NAV2] {msg}")
                self._emit_nav_event(
                    "nav_result",
                    {"state": "unavailable", "target_name": target_name, "message": msg},
                    request_id=request_id,
                )
                return

            # Hủy mục tiêu cũ nếu đang chạy để tránh xung đột handle khi đổi đích liên tiếp
            with self._state_lock:
                prev_goal_handle = self._current_goal_handle
                self._current_goal_handle = None
                self._active_goal_seq = None
            if prev_goal_handle is not None:
                try:
                    prev_goal_handle.cancel_goal_async()
                except Exception:
                    pass

            # Nếu Nav2 đã lên nhưng AMCL chưa kịp định vị (và robot đang gần gốc), gửi /initialpose trước khi chạy
            if self._should_auto_init_pose(wait_boot=False):
                sx, sy, syaw = self.spawn_pose
                self._publish_initial_pose(sx, sy, syaw)

            pose_data = cmd.get("pose", {})
            pos = pose_data.get("pose", {}).get("position", {})
            ori = pose_data.get("pose", {}).get("orientation", {})
            try:
                px = float(pos.get("x", 0.0))
                py = float(pos.get("y", 0.0))
                pz = float(pos.get("z", 0.0))
                qx = float(ori.get("x", 0.0))
                qy = float(ori.get("y", 0.0))
                qz = float(ori.get("z", 0.0))
                qw = float(ori.get("w", 1.0))
            except (TypeError, ValueError):
                px = float("nan")
                py = pz = qx = qy = qz = qw = px
            if not all(math.isfinite(v) for v in (px, py, pz, qx, qy, qz, qw)):
                self.get_logger().warning(f"[NAV2] Tọa độ mục tiêu '{target_name}' không hợp lệ (NaN/Inf).")
                self._emit_nav_event(
                    "nav_result",
                    {"state": "error", "target_name": target_name, "message": "Invalid non-finite pose"},
                    request_id=request_id,
                )
                return

            goal_msg = NavigateToPose.Goal()
            goal_msg.pose.header.frame_id = pose_data.get("header", {}).get("frame_id", "map")
            # stamp=0 tránh lỗi TF future extrapolation giữa wall clock & Gazebo sim_time
            goal_msg.pose.header.stamp.sec = 0
            goal_msg.pose.header.stamp.nanosec = 0
            goal_msg.pose.pose.position.x = px
            goal_msg.pose.pose.position.y = py
            goal_msg.pose.pose.position.z = pz
            goal_msg.pose.pose.orientation.x = qx
            goal_msg.pose.pose.orientation.y = qy
            goal_msg.pose.pose.orientation.z = qz
            goal_msg.pose.pose.orientation.w = qw

            with self._state_lock:
                self._goal_seq += 1
                goal_seq = self._goal_seq
                self._inflight_goal_seq = goal_seq
                self._nav_goal_in_flight = True
                self._pending_nav_goal_cancel = False

            self.get_logger().info(
                f"[NAV2 GOAL #{goal_seq}] Đang gửi mục tiêu '{target_name}' "
                f"(x={goal_msg.pose.pose.position.x:.2f}, y={goal_msg.pose.pose.position.y:.2f})"
            )
            self._emit_nav_event(
                "nav_status",
                {"state": "active", "target_name": target_name, "message": "Đã gửi mục tiêu tới Nav2."},
                request_id=request_id,
            )

            send_future = self._nav_client.send_goal_async(
                goal_msg,
                feedback_callback=lambda fb, g_id=goal_seq: self._on_nav_feedback(
                    target_name, fb, request_id=request_id, goal_seq=g_id
                ),
            )
            send_future.add_done_callback(
                lambda fut, g_id=goal_seq: self._on_goal_response(
                    target_name, fut, request_id=request_id, goal_seq=g_id
                )
            )

        def _on_goal_response(
            self,
            target_name: str,
            future: Any,
            request_id: Optional[str] = None,
            goal_seq: Optional[int] = None,
        ) -> None:
            with self._state_lock:
                if goal_seq is None or goal_seq == self._inflight_goal_seq:
                    self._nav_goal_in_flight = False
                is_superseded = (
                    goal_seq is not None
                    and self._inflight_goal_seq is not None
                    and goal_seq < self._inflight_goal_seq
                )

            try:
                goal_handle = future.result()
            except Exception as exc:
                if is_superseded:
                    return
                self._nav_cancel_in_progress = False
                self.get_logger().warning(f"[NAV2] Lỗi phản hồi goal '{target_name}': {exc}")
                self._emit_nav_event(
                    "nav_result",
                    {"state": "error", "target_name": target_name, "message": str(exc)},
                    request_id=request_id,
                )
                return

            if not goal_handle or not goal_handle.accepted:
                if is_superseded:
                    return
                self._nav_cancel_in_progress = False
                self.get_logger().warning(f"[NAV2] Mục tiêu '{target_name}' bị Nav2 từ chối.")
                self._emit_nav_event(
                    "nav_result",
                    {"state": "rejected", "target_name": target_name, "message": "Goal bị từ chối."},
                    request_id=request_id,
                )
                return

            with self._state_lock:
                should_cancel = is_superseded or self._pending_nav_goal_cancel
                if should_cancel and (goal_seq is None or goal_seq == self._inflight_goal_seq):
                    self._pending_nav_goal_cancel = False
            if should_cancel:
                reason = "có mục tiêu mới thay thế" if is_superseded else "nhận E-Stop trước đó"
                self.get_logger().warning(f"[NAV2] Hủy mục tiêu '{target_name}' ngay sau handshake do {reason}.")
                try:
                    cancel_fut = goal_handle.cancel_goal_async()
                    cancel_fut.add_done_callback(self._on_cancel_goal_done)
                except Exception:
                    self._nav_cancel_in_progress = False
                if not is_superseded:
                    self._emit_nav_event(
                        "nav_result",
                        {"state": "canceled", "target_name": target_name, "message": "Đã hủy điều hướng."},
                        request_id=request_id,
                    )
                return

            self.get_logger().info(f"[NAV2] Nav2 đã chấp nhận mục tiêu '{target_name}', đang điều hướng...")
            with self._state_lock:
                self._current_goal_handle = goal_handle
                self._active_goal_seq = goal_seq
            result_future = goal_handle.get_result_async()
            result_future.add_done_callback(
                lambda fut, g_id=goal_seq: self._on_nav_result(
                    target_name, fut, request_id=request_id, goal_seq=g_id
                )
            )

        def _on_nav_feedback(
            self,
            target_name: str,
            feedback_msg: Any,
            request_id: Optional[str] = None,
            goal_seq: Optional[int] = None,
        ) -> None:
            if goal_seq is not None and self._active_goal_seq is not None and goal_seq != self._active_goal_seq:
                return
            now = time.monotonic()
            if (now - self._last_nav_fb_sent) < 1.5:
                return
            self._last_nav_fb_sent = now
            fb = feedback_msg.feedback
            dist_raw = float(fb.distance_remaining)
            eta_raw = float(fb.estimated_time_remaining.sec)
            if not (math.isfinite(dist_raw) and math.isfinite(eta_raw)):
                return
            dist = round(dist_raw, 2)
            eta = int(eta_raw)
            self.get_logger().info(f"[NAV2] Đang tới '{target_name}': còn {dist:.2f}m (~{eta}s)")
            self._emit_nav_event(
                "nav_feedback",
                {
                    "state": "active",
                    "target_name": target_name,
                    "distance_remaining": dist,
                    "estimated_time_remaining": eta,
                },
                request_id=request_id,
            )

        def _on_nav_result(
            self,
            target_name: str,
            future: Any,
            request_id: Optional[str] = None,
            goal_seq: Optional[int] = None,
        ) -> None:
            with self._state_lock:
                is_current = (
                    goal_seq is None
                    or (
                        goal_seq == self._active_goal_seq
                        if self._active_goal_seq is not None
                        else (self._inflight_goal_seq is None or goal_seq >= self._inflight_goal_seq)
                    )
                )
                if is_current:
                    self._current_goal_handle = None
                    self._active_goal_seq = None
                    self._nav_cancel_in_progress = False
                else:
                    # Result trễ của goal cũ đã bị goal mới đè -> không xóa nhầm handle goal hiện tại
                    return
            status_map = {4: "succeeded", 5: "canceled", 6: "aborted"}
            try:
                res = future.result()
                status_code = getattr(res, "status", -1)
                state_str = status_map.get(status_code, f"finished_{status_code}")
                msg_map = {
                    "succeeded": "Đã hoàn tất lộ trình điều hướng tới đích.",
                    "canceled": "Lộ trình điều hướng đã được hủy an toàn.",
                    "aborted": "Lộ trình bị gián đoạn hoặc gặp vật cản.",
                }
                self.get_logger().info(f"[NAV2 RESULT] '{target_name}' kết thúc với trạng thái: {state_str}")
                self._emit_nav_event(
                    "nav_result",
                    {
                        "state": state_str,
                        "target_name": target_name,
                        "message": msg_map.get(state_str, f"Nav2 kết thúc ({state_str})."),
                    },
                    request_id=request_id,
                )
            except Exception as exc:
                self._emit_nav_event(
                    "nav_result",
                    {"state": "error", "target_name": target_name, "message": str(exc)},
                    request_id=request_id,
                )

        # =====================================================================
        # WebSocket Async Worker Thread (Kết nối Windows Bridge Server)
        # =====================================================================
        def _run_ws_worker(self) -> None:
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            try:
                loop.run_until_complete(self._ws_reconnect_loop())
            finally:
                loop.close()

        async def _ws_reconnect_loop(self) -> None:
            urls = build_candidate_bridge_urls(self.bridge_host, self.bridge_port, "/ws?role=ros2")
            self.get_logger().info(f"Danh sách endpoint Windows Bridge ứng viên: {urls}")

            while not self._stop_event.is_set():
                connected_any = False
                for url in urls:
                    if self._stop_event.is_set():
                        break
                    client = StdlibWebSocketClient(url, connect_timeout=2.0)
                    try:
                        await client.connect()
                        connected_any = True
                        self.get_logger().info(f"[✅ CONNECTED] Đã kết nối cầu nối Windows tại: {url}")
                        self._push_bridge_status()
                        await self._handle_ws_session(client)
                    except Exception as exc:
                        self.get_logger().debug(f"Thử kết nối {url} chưa thành công: {exc}")
                    finally:
                        await client.close()

                if not self._stop_event.is_set():
                    if not connected_any:
                        self.get_logger().info(
                            f"Đang chờ Windows IPC Bridge Server trên cổng {self.bridge_port}... (Thử lại sau 2s)"
                        )
                    await asyncio.sleep(2.0)

        async def _handle_ws_session(self, client: StdlibWebSocketClient) -> None:
            self._ws_loop = asyncio.get_running_loop()
            self._tx_event = asyncio.Event()
            self._ws_connected = True
            self._ws_was_connected = True
            self._last_ws_rx_wall = time.monotonic()

            async def _sender() -> None:
                last_ping = time.monotonic()
                while not self._stop_event.is_set() and not client.closed:
                    self._tx_event.clear()
                    while not self._tx_queue.empty():
                        try:
                            payload = self._tx_queue.get_nowait()
                        except queue.Empty:
                            break
                        await client.send_json(payload)

                    if (time.monotonic() - last_ping) >= 5.0:
                        await client.send_json({"event": "ping", "timestamp": time.time()})
                        last_ping = time.monotonic()

                    if self._tx_queue.empty():
                        try:
                            await asyncio.wait_for(self._tx_event.wait(), timeout=0.5)
                        except asyncio.TimeoutError:
                            pass

            async def _receiver() -> None:
                while not self._stop_event.is_set() and not client.closed:
                    try:
                        raw = await client.recv_text(timeout=15.0)
                    except asyncio.TimeoutError:
                        if (time.monotonic() - self._last_ws_rx_wall) >= 20.0:
                            break
                        continue
                    if raw is None:
                        break
                    self._last_ws_rx_wall = time.monotonic()
                    try:
                        msg = json.loads(raw)
                    except json.JSONDecodeError:
                        continue
                    if not isinstance(msg, dict):
                        continue
                    if msg.get("event") in ("connected", "pong"):
                        continue
                    self._cmd_queue.put(msg)

            sender_task = asyncio.create_task(_sender())
            receiver_task = asyncio.create_task(_receiver())
            try:
                done, pending = await asyncio.wait(
                    [sender_task, receiver_task],
                    return_when=asyncio.FIRST_COMPLETED,
                )
                for task in pending:
                    task.cancel()
                    try:
                        await task
                    except asyncio.CancelledError:
                        pass
            finally:
                self._ws_connected = False
                self._tx_event = None
                self._ws_loop = None

        def shutdown(self) -> None:
            self._stop_event.set()
            with self._state_lock:
                goal_handle = self._current_goal_handle
                self._current_goal_handle = None
                self._active_goal_seq = None
            if goal_handle is not None:
                try:
                    goal_handle.cancel_goal_async()
                except Exception:
                    pass
            try:
                self._publish_velocity(0.0, 0.0)
            except Exception:
                pass
            self._publish_estop_lock(False, force=True)
            if getattr(self, "_ws_thread", None) is not None and self._ws_thread.is_alive():
                try:
                    self._ws_thread.join(timeout=1.5)
                except Exception:
                    pass


def main() -> None:
    if not HAS_ROS2:
        print(f"[!] Không tìm thấy thư viện ROS 2 (rclpy): {_ROS2_IMPORT_ERROR}")
        print("[*] Vui lòng chạy script này trong Ubuntu/WSL 2 sau khi đã 'source /opt/ros/lyrical/setup.bash'.")
        sys.exit(1)

    parser = argparse.ArgumentParser(description="ROS 2 Bridge Node kết nối Windows AI Prototype")
    parser.add_argument("--host", default=None, help="IP Windows Host (tự dò tự động nếu bỏ trống)")
    parser.add_argument("--port", type=int, default=DEFAULT_BRIDGE_PORT, help="Cổng IPC Bridge (mặc định 8765)")
    parser.add_argument(
        "--cmd-vel-type",
        choices=["auto", "twist", "twist_stamped"],
        default="auto",
        help="Kiểu thông điệp cho topic vận tốc (auto tự nhận diện Twist hoặc TwistStamped)",
    )
    parser.add_argument(
        "--cmd-vel-topic",
        default="auto",
        help="Topic xuất vận tốc (auto: dùng /cmd_vel_bridge nếu có twist_mux, ngược lại /cmd_vel)",
    )
    parser.add_argument("--spawn-x", type=float, default=0.0, help="Tọa độ X xuất phát AMCL (mặc định 0.0 cho SLAM map)")
    parser.add_argument("--spawn-y", type=float, default=0.0, help="Tọa độ Y xuất phát AMCL (mặc định 0.0 cho SLAM map)")
    parser.add_argument("--spawn-yaw", type=float, default=0.0, help="Góc Yaw xuất phát AMCL (radian)")
    parser.add_argument(
        "--auto-init-pose",
        action="store_true",
        help="Bật tự động gửi /initialpose ban đầu cho AMCL (dùng cho mô phỏng Gazebo)",
    )
    parser.add_argument("--no-auto-init-pose", action="store_true", help="Tắt tự động gửi /initialpose cho AMCL (mặc định)")
    args = parser.parse_args()

    use_auto_init = bool(args.auto_init_pose and not args.no_auto_init_pose)

    rclpy.init()
    node: Optional[AIVoiceIPCBridgeNode] = None
    try:
        node = AIVoiceIPCBridgeNode(
            bridge_host=args.host,
            bridge_port=args.port,
            cmd_vel_type=args.cmd_vel_type,
            cmd_vel_topic=args.cmd_vel_topic,
            spawn_x=args.spawn_x,
            spawn_y=args.spawn_y,
            spawn_yaw=args.spawn_yaw,
            auto_init_pose=use_auto_init,
        )
        rclpy.spin(node)
    except _SHUTDOWN_EXCEPTIONS:
        pass
    finally:
        if node is not None:
            try:
                node.shutdown()
            except Exception:
                pass
            try:
                node.destroy_node()
            except Exception:
                pass
        if hasattr(rclpy, "try_shutdown"):
            rclpy.try_shutdown()
        elif rclpy.ok():
            rclpy.shutdown()


if __name__ == "__main__":
    main()
