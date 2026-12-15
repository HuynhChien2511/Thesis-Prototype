"""
Kiểm thử Unit Test cho ROS 2 Bridge Node (`src/ros/ros2_bridge_node.py`) bằng mock `rclpy`:
Cho phép chạy hoàn toàn độc lập trên Windows (không cần cài ROS 2 / Gazebo) để kiểm chứng:
  1. Giữ xung phanh E-Stop 100 Hz (tối thiểu max(1.5s wall, 0.35s sim_time) hoặc chờ Nav2 hủy xong, trần 4.5s).
  2. Race condition: Nhận E-Stop khi `send_goal_async()` đang bay (`_nav_goal_in_flight=True`) -> hủy ngay khi handshake.
  3. Xử lý lỗi/từ chối phản hồi Nav2 goal (`future.result()` raise Exception hoặc `accepted=False`).
  4. Tự động chuyển đổi kiểu `/cmd_vel` (`TwistStamped` vs `Twist`) và watchdog dừng xe theo `sim_time`/`wall_time`.
  5. Callback `/odom`, `/battery_state`, `/amcl_pose` và bảo vệ `_should_auto_init_pose()` không ghi đè pose giữa hành trình.
"""
import importlib
import queue
import sys
import types
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

PROTOTYPE_DIR = Path(__file__).resolve().parent.parent
if str(PROTOTYPE_DIR) not in sys.path:
    sys.path.append(str(PROTOTYPE_DIR))


def _build_ros2_stub_modules():
    """Tạo bộ module `rclpy` và ROS 2 messages giả lập chỉ phục vụ kiểm thử logic Node."""
    class _FakeStamp:
        def __init__(self):
            self.sec = 0
            self.nanosec = 0

    class _FakeHeader:
        def __init__(self):
            self.frame_id = ""
            self.stamp = _FakeStamp()

    class _FakeVec3:
        def __init__(self):
            self.x = 0.0
            self.y = 0.0
            self.z = 0.0

    class _FakeQuat:
        def __init__(self):
            self.x = 0.0
            self.y = 0.0
            self.z = 0.0
            self.w = 1.0

    class _FakePose:
        def __init__(self):
            self.position = _FakeVec3()
            self.orientation = _FakeQuat()

    class _FakePoseWithCov:
        def __init__(self):
            self.pose = _FakePose()
            self.covariance = [0.0] * 36

    class FakeTwist:
        def __init__(self):
            self.linear = _FakeVec3()
            self.angular = _FakeVec3()

    class FakeTwistStamped:
        def __init__(self):
            self.header = _FakeHeader()
            self.twist = FakeTwist()

    class FakePoseWithCovarianceStamped:
        def __init__(self):
            self.header = _FakeHeader()
            self.pose = _FakePoseWithCov()

    class FakeOdometry:
        pass

    class FakeOccupancyGrid:
        pass

    class FakeBatteryState:
        pass

    class FakeBool:
        def __init__(self):
            self.data = False

    class FakeNavigateToPose:
        class Goal:
            def __init__(self):
                self.pose = SimpleNamespace(header=_FakeHeader(), pose=_FakePose())

    class FakePublisher:
        def __init__(self, msg_cls, topic: str):
            self.msg_cls = msg_cls
            self.topic = topic
            self.published = []
            self.sub_count = 1

        def publish(self, msg):
            self.published.append(msg)

        def get_subscription_count(self):
            return self.sub_count

    class FakeActionClient:
        def __init__(self, node, action_cls, name: str):
            self.node = node
            self.action_cls = action_cls
            self.name = name
            self.ready = True
            self.last_future = None

        def server_is_ready(self):
            return self.ready

        def wait_for_server(self, timeout_sec: float = 0.5):
            return self.ready

        def send_goal_async(self, goal_msg, feedback_callback=None):
            self.last_goal = goal_msg
            self.feedback_callback = feedback_callback
            fut = MagicMock()
            self.last_future = fut
            return fut

    class FakeNode:
        def __init__(self, node_name: str):
            self.node_name = node_name
            self.publishers = []
            self.subscriptions = []
            self.timers = []
            self.sub_topics_override = []
            self._logger = MagicMock()

        def create_publisher(self, msg_cls, topic: str, qos: int):
            pub = FakePublisher(msg_cls, topic)
            self.publishers.append(pub)
            return pub

        def destroy_publisher(self, pub):
            if pub in self.publishers:
                self.publishers.remove(pub)

        def create_subscription(self, msg_cls, topic: str, callback, qos):
            self.subscriptions.append((msg_cls, topic, callback, qos))
            return SimpleNamespace(topic=topic, callback=callback)

        def create_timer(self, period: float, callback):
            self.timers.append((period, callback))
            return SimpleNamespace(period=period, callback=callback)

        def get_subscriptions_info_by_topic(self, topic: str):
            return list(self.sub_topics_override)

        def get_logger(self):
            return self._logger

        def get_clock(self):
            clock = MagicMock()
            clock.now.return_value.to_msg.return_value = _FakeStamp()
            return clock

    rclpy_mod = types.ModuleType("rclpy")
    rclpy_action = types.ModuleType("rclpy.action")
    rclpy_action.ActionClient = FakeActionClient
    rclpy_node = types.ModuleType("rclpy.node")
    rclpy_node.Node = FakeNode
    rclpy_qos = types.ModuleType("rclpy.qos")
    rclpy_qos.DurabilityPolicy = SimpleNamespace(TRANSIENT_LOCAL=1)
    rclpy_qos.ReliabilityPolicy = SimpleNamespace(BEST_EFFORT=1)
    rclpy_qos.QoSProfile = lambda **kwargs: kwargs

    geom_mod = types.ModuleType("geometry_msgs")
    geom_msg = types.ModuleType("geometry_msgs.msg")
    geom_msg.PoseWithCovarianceStamped = FakePoseWithCovarianceStamped
    geom_msg.Twist = FakeTwist
    geom_msg.TwistStamped = FakeTwistStamped

    nav_mod = types.ModuleType("nav_msgs")
    nav_msg = types.ModuleType("nav_msgs.msg")
    nav_msg.OccupancyGrid = FakeOccupancyGrid
    nav_msg.Odometry = FakeOdometry

    sens_mod = types.ModuleType("sensor_msgs")
    sens_msg = types.ModuleType("sensor_msgs.msg")
    sens_msg.BatteryState = FakeBatteryState

    std_mod = types.ModuleType("std_msgs")
    std_msg = types.ModuleType("std_msgs.msg")
    std_msg.Bool = FakeBool

    nav2_mod = types.ModuleType("nav2_msgs")
    nav2_action = types.ModuleType("nav2_msgs.action")
    nav2_action.NavigateToPose = FakeNavigateToPose

    return {
        "rclpy": rclpy_mod,
        "rclpy.action": rclpy_action,
        "rclpy.node": rclpy_node,
        "rclpy.qos": rclpy_qos,
        "geometry_msgs": geom_mod,
        "geometry_msgs.msg": geom_msg,
        "nav_msgs": nav_mod,
        "nav_msgs.msg": nav_msg,
        "sensor_msgs": sens_mod,
        "sensor_msgs.msg": sens_msg,
        "std_msgs": std_mod,
        "std_msgs.msg": std_msg,
        "nav2_msgs": nav2_mod,
        "nav2_msgs.action": nav2_action,
    }


def _drain_tx(node):
    items = []
    while not node._tx_queue.empty():
        items.append(node._tx_queue.get_nowait())
    return items


class TestROS2BridgeNodeLogic(unittest.TestCase):
    """Kiểm thử toàn diện các nhánh an toàn và điều khiển của `AIVoiceIPCBridgeNode`."""

    @classmethod
    def setUpClass(cls):
        cls._stubs = _build_ros2_stub_modules()
        cls._modules_patch = patch.dict(sys.modules, cls._stubs)
        cls._modules_patch.start()
        if "src.ros.ros2_bridge_node" in sys.modules:
            cls.bridge_mod = importlib.reload(sys.modules["src.ros.ros2_bridge_node"])
        else:
            cls.bridge_mod = importlib.import_module("src.ros.ros2_bridge_node")

    @classmethod
    def tearDownClass(cls):
        sys.modules.pop("src.ros.ros2_bridge_node", None)
        cls._modules_patch.stop()

    def _make_node(self, clock_box=None, cmd_vel_type="auto", auto_init_pose=False):
        mono_fn = (lambda: clock_box[0]) if clock_box is not None else self.bridge_mod.time.monotonic
        with patch.object(self.bridge_mod.threading, "Thread", return_value=MagicMock()), \
             patch.object(self.bridge_mod.time, "monotonic", side_effect=mono_fn):
            node = self.bridge_mod.AIVoiceIPCBridgeNode(
                cmd_vel_type=cmd_vel_type,
                auto_init_pose=auto_init_pose,
            )
        return node

    def test_1_estop_hold_wall_sim_cancel_and_ceiling(self):
        """1. E-Stop giữ xung phanh 0.0 >= max(1.5s wall, 0.35s sim) và chờ hủy xong Nav2 goal, chặn trần 4.5s."""
        clock = [100.0]
        node = self._make_node(clock_box=clock)
        with patch.object(self.bridge_mod.time, "monotonic", side_effect=lambda: clock[0]):
            node._latest_sim_time = 50.0
            node._latest_pose = (1.2, -0.4)
            node._latest_twist = (0.25, 0.4)
            cancel_future = MagicMock()
            active_handle = MagicMock()
            active_handle.cancel_goal_async.return_value = cancel_future
            node._current_goal_handle = active_handle

            node._dispatch_command({"action": "emergency_stop"})
            active_handle.cancel_goal_async.assert_called_once()
            self.assertIsNone(node._current_goal_handle)
            self.assertTrue(node._nav_cancel_in_progress)
            self.assertTrue(node._is_estop_holding())

            # Lúc t=101.6s (quá 1.5s wall), sim=50.1 (< 50.35s sim) và đang chờ cancel -> VẪN phải giữ phanh
            clock[0] = 101.6
            node._latest_sim_time = 50.1
            node._process_incoming_commands()
            last_msg = node._cmd_vel_pub.published[-1]
            self.assertEqual(last_msg.twist.linear.x, 0.0)
            self.assertEqual(last_msg.twist.angular.z, 0.0)

            # Xong cancel nhưng sim mới 50.1 -> vẫn giữ tới 50.35 sim
            cancel_done_cb = cancel_future.add_done_callback.call_args[0][0]
            cancel_done_cb(cancel_future)
            self.assertFalse(node._nav_cancel_in_progress)
            self.assertTrue(node._is_estop_holding())

            # Qua ngưỡng sim 50.35 -> nhả hold
            node._latest_sim_time = 50.40
            self.assertFalse(node._is_estop_holding())

            # Kiểm tra trần cứng 4.5s giải phóng dù _nav_cancel_in_progress kẹt True
            clock[0] = 200.0
            node._dispatch_command({"action": "emergency_stop"})
            node._nav_cancel_in_progress = True
            clock[0] = 204.6
            self.assertFalse(node._is_estop_holding())
            self.assertFalse(node._nav_cancel_in_progress)

    def test_2_estop_cancels_inflight_nav2_goal_on_handshake(self):
        """2. Race condition: Nhận emergency_stop khi send_goal_async chưa trả goal_handle -> hủy ngay khi accepted."""
        node = self._make_node()
        goal_cmd = {
            "action": "navigate_to_pose",
            "target_name": "phong_mot_cua",
            "request_id": "req_race_1",
            "pose": {"header": {"frame_id": "map"}, "pose": {"position": {"x": 3.8, "y": 0.0}, "orientation": {"w": 1.0}}},
        }
        node._dispatch_command(goal_cmd)
        self.assertTrue(node._nav_goal_in_flight)
        self.assertFalse(node._pending_nav_goal_cancel)

        # E-Stop đến ngay trong lúc handshake đang bay
        node._dispatch_command({"action": "emergency_stop"})
        self.assertTrue(node._pending_nav_goal_cancel)
        self.assertTrue(node._nav_cancel_in_progress)

        # Ngay khi goal được Nav2 chấp nhận -> phải hủy lập tức, KHÔNG gán vào _current_goal_handle
        goal_handle = MagicMock(accepted=True)
        cancel_fut = MagicMock()
        goal_handle.cancel_goal_async.return_value = cancel_fut
        send_fut = MagicMock()
        send_fut.result.return_value = goal_handle

        node._on_goal_response("phong_mot_cua", send_fut, request_id="req_race_1")
        self.assertFalse(node._nav_goal_in_flight)
        self.assertFalse(node._pending_nav_goal_cancel)
        goal_handle.cancel_goal_async.assert_called_once()
        self.assertIsNone(node._current_goal_handle)

    def test_3_goal_response_exception_and_rejection_handled_safely(self):
        """3. Nếu future.result() lỗi hoặc Nav2 từ chối goal -> phát nav_result error/rejected, không sập."""
        node = self._make_node()
        node._nav_goal_in_flight = True
        node._nav_cancel_in_progress = True

        bad_fut = MagicMock()
        bad_fut.result.side_effect = RuntimeError("Action future failed")
        node._on_goal_response("ban_huong_dan", bad_fut, request_id="r_err")
        self.assertFalse(node._nav_cancel_in_progress)
        evs = _drain_tx(node)
        self.assertEqual(evs[-1]["event"], "nav_result")
        self.assertEqual(evs[-1]["data"]["state"], "error")
        self.assertEqual(evs[-1]["data"]["request_id"], "r_err")

        rej_fut = MagicMock()
        rej_fut.result.return_value = MagicMock(accepted=False)
        node._on_goal_response("ban_huong_dan", rej_fut, request_id="r_rej")
        evs2 = _drain_tx(node)
        self.assertEqual(evs2[-1]["data"]["state"], "rejected")

    def test_4_cmd_vel_type_switching_and_sim_time_watchdog_brake(self):
        """4. Tự thích ứng TwistStamped/Twist và watchdog tự phanh về (0, 0) đúng hạn sim_time."""
        clock = [500.0]
        node = self._make_node(clock_box=clock)
        self.assertEqual(node._active_msg_type, "twist_stamped")

        with patch.object(self.bridge_mod.time, "monotonic", side_effect=lambda: clock[0]):
            node._latest_sim_time = 10.0
            node._latest_sim_wall = 500.0
            node._dispatch_command({
                "action": "cmd_vel",
                "duration_sec": 1.5,
                "twist": {"linear": {"x": 0.25}, "angular": {"z": 0.1}},
            })
            self.assertEqual(node._active_vel, (0.25, 0.1))
            self.assertTrue(node._vel_use_sim)

            # Chưa hết 1.5s sim -> giữ nguyên vận tốc
            node._latest_sim_time = 11.0
            clock[0] = 502.0
            node._tick_velocity_watchdog()
            self.assertAlmostEqual(node._cmd_vel_pub.published[-1].twist.linear.x, 0.25)

            # Quá 1.5s sim (sim_time=11.6) -> tự phanh về 0.0
            node._latest_sim_time = 11.6
            node._tick_velocity_watchdog()
            self.assertIsNone(node._active_vel)
            self.assertEqual(node._cmd_vel_pub.published[-1].twist.linear.x, 0.0)
            self.assertEqual(node._cmd_vel_pub.published[-1].twist.angular.z, 0.0)

    def test_5_telemetry_callbacks_and_auto_init_pose_safety_guard(self):
        """5. Kiểm tra /odom, chuẩn hóa /battery_state (>1.0 chia 100), và bảo vệ không ghi đè AMCL khi xe đã chạy xa."""
        clock = [1000.0]
        # Mặc định auto_init_pose phải là False để bảo vệ robot thật khỏi ghi đè (0,0)
        safe_default_node = self._make_node(clock_box=clock)
        self.assertFalse(safe_default_node.auto_init_pose)

        node = self._make_node(clock_box=clock, auto_init_pose=True)
        with patch.object(self.bridge_mod.time, "monotonic", side_effect=lambda: clock[0]):
            # Xe đứng yên ở gốc sau 3s boot -> cho phép auto init pose
            clock[0] = 1003.0
            self.assertTrue(node._should_auto_init_pose(wait_boot=True))

            # /odom báo robot đã đi xa > 0.30m (x=1.5) -> TUYỆT ĐỐI không ghi đè /initialpose về (0,0)
            odom_msg = SimpleNamespace(
                header=SimpleNamespace(stamp=SimpleNamespace(sec=12, nanosec=500_000_000)),
                pose=SimpleNamespace(pose=SimpleNamespace(position=SimpleNamespace(x=1.5, y=0.2))),
                twist=SimpleNamespace(twist=SimpleNamespace(linear=SimpleNamespace(x=0.2), angular=SimpleNamespace(z=-0.1))),
            )
            node._on_odom(odom_msg)
            self.assertFalse(node._should_auto_init_pose(wait_boot=True))

            # /battery_state percentage=14.0 -> chuẩn hóa thành 0.14
            clock[0] = 1006.0
            node._on_battery(SimpleNamespace(percentage=14.0, voltage=21.5))
            evs = _drain_tx(node)
            bat_ev = [e for e in evs if e["event"] == "battery_state"][-1]
            self.assertAlmostEqual(bat_ev["data"]["percentage"], 0.14, places=3)

    def test_6_overlapping_goals_isolated_and_nonblocking_send(self):
        """6. Goal A trễ không được xóa nhầm handle của Goal B, cancel khi đang bay trả 'canceling', và không block wait_for_server."""
        node = self._make_node()
        # Bảo đảm _send_nav2_goal dùng server_is_ready() non-blocking, KHÔNG gọi wait_for_server()
        with patch.object(node._nav_client, "wait_for_server", side_effect=AssertionError("Không được block wait_for_server")) as _:
            cmd_a = {
                "action": "navigate_to_pose",
                "target_name": "ban_huong_dan",
                "request_id": "req_A",
                "pose": {"header": {"frame_id": "map"}, "pose": {"position": {"x": 1.5, "y": 2.3}, "orientation": {"w": 1.0}}},
            }
            node._dispatch_command(cmd_a)
            fut_a = node._nav_client.last_future
            cb_a = fut_a.add_done_callback.call_args[0][0]

            # Hủy khi goal A đang in-flight -> phải báo state="canceling", KHÔNG báo "idle"
            node._dispatch_command({"action": "cancel_navigation"})
            evs_cancel = _drain_tx(node)
            self.assertTrue(any(e["event"] == "nav_status" and e["data"]["state"] == "canceling" for e in evs_cancel))

            # Gửi Goal B mới (accepted) -> Active Goal B
            cmd_b = {
                "action": "navigate_to_pose",
                "target_name": "phong_mot_cua",
                "request_id": "req_B",
                "pose": {"header": {"frame_id": "map"}, "pose": {"position": {"x": 3.8, "y": 0.0}, "orientation": {"w": 1.0}}},
            }
            node._dispatch_command(cmd_b)
            fut_b = node._nav_client.last_future
            cb_b = fut_b.add_done_callback.call_args[0][0]

            handle_a = MagicMock(accepted=True)
            handle_a.cancel_goal_async.return_value = MagicMock()
            fut_a.result.return_value = handle_a
            # Handshake Goal A về trễ sau khi Goal B đã dispatch -> Goal A phải tự hủy, KHÔNG trở thành current_goal_handle
            cb_a(fut_a)
            handle_a.cancel_goal_async.assert_called_once()
            self.assertIsNone(node._current_goal_handle)

            handle_b = MagicMock(accepted=True)
            res_fut_b = MagicMock()
            handle_b.get_result_async.return_value = res_fut_b
            fut_b.result.return_value = handle_b
            cb_b(fut_b)
            self.assertIs(node._current_goal_handle, handle_b)

            # Giả lập kết quả trễ của Goal A (goal_seq=1) -> KHÔNG được xóa _current_goal_handle của Goal B (goal_seq=2)
            node._on_nav_result("ban_huong_dan", MagicMock(), request_id="req_A", goal_seq=1)
            self.assertIs(node._current_goal_handle, handle_b)

    def test_7_twist_mux_auto_route_and_estop_lock_lifecycle(self):
        """7. Tự động chuyển sang /cmd_vel_bridge khi có twist_mux và bật/nhả /estop_lock đúng vòng đời E-Stop."""
        clock = [300.0]
        node = self._make_node(clock_box=clock)
        self.assertEqual(node.cmd_vel_topic, "/cmd_vel")
        self.assertFalse(node._estop_lock_pub.published[-1].data)

        # Khi twist_mux khởi chạy sau và lắng nghe /cmd_vel_bridge -> tự chuyển sang /cmd_vel_bridge
        def _subs_by_topic(topic):
            if topic == "/cmd_vel_bridge":
                return [SimpleNamespace(topic_type="geometry_msgs/msg/TwistStamped")]
            return []

        with patch.object(node, "get_subscriptions_info_by_topic", side_effect=_subs_by_topic), \
             patch.object(self.bridge_mod.time, "monotonic", side_effect=lambda: clock[0]):
            node._tick_nav2_and_localization()
            self.assertEqual(node.cmd_vel_topic, "/cmd_vel_bridge")
            self.assertEqual(node._active_msg_type, "twist_stamped")

            # Khi nhận E-Stop -> khóa /estop_lock=True ngay lập tức và phát 0.0 lên /cmd_vel_bridge
            node._latest_sim_time = 20.0
            node._dispatch_command({"action": "emergency_stop"})
            self.assertTrue(node._estop_lock_state)
            self.assertTrue(node._estop_lock_pub.published[-1].data)
            self.assertEqual(node._cmd_vel_pub.topic, "/cmd_vel_bridge")
            self.assertEqual(node._cmd_vel_pub.published[-1].twist.linear.x, 0.0)

            # Khi hết hold wall & sim -> tự động nhả /estop_lock=False cho Nav2 chạy lại
            clock[0] = 302.0
            node._latest_sim_time = 20.4
            self.assertFalse(node._is_estop_holding())
            self.assertFalse(node._estop_lock_state)
            self.assertFalse(node._estop_lock_pub.published[-1].data)


if __name__ == "__main__":
    unittest.main()
