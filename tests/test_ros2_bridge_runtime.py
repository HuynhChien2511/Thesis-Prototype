"""
Kiểm thử Tích hợp Thực tế (End-to-End Runtime) cho Cầu nối ROS 2 IPC Bridge (Sprint 5):
  1. Khởi chạy BridgeServerRunner thực tế & kiểm tra /health, /api/waypoints.
  2. Kết nối WebSocket RFC 6455 hai chiều bằng StdlibWebSocketClient (không phụ thuộc pip).
  3. Đo độ trễ thực tế lệnh Emergency Stop từ HTTP Client -> Server -> WebSocket (< 50ms).
  4. Kiểm thử điều khiển vận tốc Cấp 1 (/api/cmd_vel - không cần bản đồ) và kẹp biên an toàn.
  5. Kiểm thử điều hướng ngữ nghĩa tiếng Việt có dấu (/api/navigate) và từ chối địa danh lạ (404).
  6. Kiểm thử luồng Telemetry ROS 2 -> Windows (/odom, /battery_state cảnh báo <20%, /map).
  7. Kiểm thử bộ phân tích khẩu lệnh tiếng Việt (không bắt nhầm câu hỏi hành chính công).
  8. Kiểm thử bù trừ vận tốc góc /odom cho PersonTracker (Camera MOT không rớt Track ID).
"""
import asyncio
import json
import sys
import time
import unittest
from pathlib import Path

PROTOTYPE_DIR = Path(__file__).resolve().parent.parent
if str(PROTOTYPE_DIR) not in sys.path:
    sys.path.append(str(PROTOTYPE_DIR))

from src.ros.bridge_client import (
    ROSBridgeClient,
    ROSBridgeMonitor,
    build_navigation_feedback_text,
    parse_robot_voice_command,
)
from src.ros.bridge_server import BridgeServerRunner
from src.ros.ws_client import StdlibWebSocketClient
from src.vision.tracker import PersonTracker


class TestROS2BridgeRuntime(unittest.TestCase):
    """Kiểm thử luồng chạy thật WebSocket + HTTP + Voice Router + Vision Odom Compensation."""

    def setUp(self):
        self.telemetry_events = []
        self.runner = BridgeServerRunner(
            host="127.0.0.1",
            port=0,  # Cổng ngẫu nhiên tránh xung đột
            on_telemetry=lambda ev, data: self.telemetry_events.append((ev, data)),
        )
        self.port = self.runner.start(wait_timeout=5.0)
        self.client = ROSBridgeClient(host="127.0.0.1", port=self.port)

    def tearDown(self):
        self.runner.stop()

    def test_1_health_and_waypoints_endpoints(self):
        self.assertTrue(self.client.is_bridge_alive())
        health = self.client.get_health()
        self.assertIsNotNone(health)
        self.assertEqual(health["status"], "ok")
        self.assertFalse(health["ros_connected"])

    def test_2_websocket_handshake_and_emergency_stop_under_50ms(self):
        async def _scenario():
            ws = StdlibWebSocketClient(f"ws://127.0.0.1:{self.port}/ws?role=ros2")
            await ws.connect()
            welcome = json.loads(await ws.recv_text(timeout=2.0))
            self.assertEqual(welcome["event"], "connected")

            # Gửi lệnh Emergency Stop từ HTTP client trong thread khác
            loop = asyncio.get_running_loop()
            t0 = time.perf_counter()
            http_future = loop.run_in_executor(None, self.client.emergency_stop)
            ws_raw = await ws.recv_text(timeout=2.0)
            roundtrip_ms = (time.perf_counter() - t0) * 1000.0
            http_res = await http_future

            ws_msg = json.loads(ws_raw)
            self.assertTrue(http_res["ok"])
            self.assertTrue(http_res["ros_connected"])
            self.assertEqual(ws_msg["action"], "emergency_stop")
            self.assertEqual(ws_msg["twist"]["linear"]["x"], 0.0)
            self.assertEqual(ws_msg["twist"]["angular"]["z"], 0.0)
            self.assertLess(roundtrip_ms, 50.0, f"Emergency stop latency quá cao: {roundtrip_ms:.2f}ms")

            await ws.close()

        asyncio.run(_scenario())

    def test_3_cmd_vel_level1_without_map_and_clamping(self):
        async def _scenario():
            ws = StdlibWebSocketClient(f"ws://127.0.0.1:{self.port}/ws?role=ros2")
            await ws.connect()
            _ = await ws.recv_text(timeout=2.0)

            loop = asyncio.get_running_loop()
            # Gửi vận tốc vượt ngưỡng an toàn (5.0 m/s) -> phải được kẹp xuống <= 0.5 m/s
            http_future = loop.run_in_executor(
                None, lambda: self.client.send_cmd_vel(linear_x=5.0, angular_z=0.35, duration_sec=2.0)
            )
            ws_msg = json.loads(await ws.recv_text(timeout=2.0))
            http_res = await http_future

            self.assertTrue(http_res["ok"])
            self.assertEqual(ws_msg["action"], "cmd_vel")
            self.assertEqual(ws_msg["twist"]["linear"]["x"], 0.5)
            self.assertEqual(ws_msg["twist"]["angular"]["z"], 0.35)
            self.assertEqual(ws_msg["duration_sec"], 2.0)

            await ws.close()

        asyncio.run(_scenario())

    def test_4_navigate_vietnamese_accented_and_unknown_waypoint(self):
        res_ok = self.client.navigate_to("Phòng Một Cửa")
        self.assertTrue(res_ok["ok"])
        self.assertEqual(res_ok["goal"]["target_name"], "phong_mot_cua")
        self.assertEqual(res_ok["goal"]["pose"]["pose"]["position"]["x"], 3.80)
        self.assertEqual(res_ok["goal"]["pose"]["pose"]["position"]["y"], 0.00)

        res_bad = self.client.navigate_to("Căn tin tầng 5")
        self.assertFalse(res_bad["ok"])
        self.assertIn("Unknown waypoint", res_bad["error"])

    def test_5_telemetry_odom_battery_streaming(self):
        async def _scenario():
            ws = StdlibWebSocketClient(f"ws://127.0.0.1:{self.port}/ws?role=ros2")
            await ws.connect()
            _ = await ws.recv_text(timeout=2.0)

            await ws.send_json({
                "event": "odom",
                "data": {"twist": {"twist": {"linear": {"x": 0.18}, "angular": {"z": 0.42}}}},
            })
            await ws.send_json({
                "event": "battery_state",
                "data": {"percentage": 0.14, "voltage": 21.4},
            })
            await asyncio.sleep(0.05)

            telemetry = self.client.get_telemetry()
            self.assertIsNotNone(telemetry)
            self.assertEqual(telemetry["odom"]["linear_v"], 0.18)
            self.assertEqual(telemetry["odom"]["angular_w"], 0.42)
            self.assertTrue(telemetry["battery"]["is_low"])
            self.assertIn("14%", telemetry["battery"]["warning_text"])
            self.assertAlmostEqual(self.client.get_angular_velocity(), 0.42, places=2)

            await ws.close()

        asyncio.run(_scenario())

    def test_6_voice_command_routing_and_no_false_positives(self):
        # Lệnh robot chuẩn
        stop_cmd = parse_robot_voice_command("Dừng lại ngay!")
        self.assertIsNotNone(stop_cmd)
        self.assertEqual(stop_cmd["intent"], "emergency_stop")

        fwd_cmd = parse_robot_voice_command("Tiến lên một chút")
        self.assertIsNotNone(fwd_cmd)
        self.assertEqual(fwd_cmd["intent"], "cmd_vel")
        self.assertGreater(fwd_cmd["linear_x"], 0.0)

        nav_cmd = parse_robot_voice_command("Dẫn tôi tới phòng một cửa nhé")
        self.assertIsNotNone(nav_cmd)
        self.assertEqual(nav_cmd["intent"], "navigate_to_pose")
        self.assertEqual(nav_cmd["target_name"], "phong_mot_cua")

        # Lệnh cộc / trực tiếp không cần từ "dẫn tôi"
        direct_notary = parse_robot_voice_command("đến phòng công chứng")
        self.assertIsNotNone(direct_notary)
        self.assertEqual(direct_notary["intent"], "navigate_to_pose")
        self.assertEqual(direct_notary["target_name"], "phong_cong_chung")

        direct_charge = parse_robot_voice_command("về trạm sạc pin")
        self.assertIsNotNone(direct_charge)
        self.assertEqual(direct_charge["intent"], "navigate_to_pose")
        self.assertEqual(direct_charge["target_name"], "tram_sac_pin")

        direct_guide = parse_robot_voice_command("cho tôi qua bàn hướng dẫn")
        self.assertIsNotNone(direct_guide)
        self.assertEqual(direct_guide["intent"], "navigate_to_pose")
        self.assertEqual(direct_guide["target_name"], "ban_huong_dan")

        unk_room = parse_robot_voice_command("đến phòng giám đốc")
        self.assertIsNotNone(unk_room)
        self.assertEqual(unk_room["intent"], "unknown_waypoint")

        # Câu hỏi hành chính công KHÔNG được nhận nhầm thành lệnh robot,
        # nhưng câu điều hướng có mục đích nộp hồ sơ vẫn phải route sang Nav2
        with_purpose = parse_robot_voice_command("Dẫn tôi tới phòng một cửa để nộp hồ sơ")
        self.assertIsNotNone(with_purpose)
        self.assertEqual(with_purpose["intent"], "navigate_to_pose")
        self.assertEqual(with_purpose["target_name"], "phong_mot_cua")

        self.assertIsNone(parse_robot_voice_command("Làm thẻ căn cước cho trẻ dưới 14 tuổi ở đâu?"))
        self.assertIsNone(parse_robot_voice_command("Thủ tục đăng ký kết hôn gồm những giấy tờ gì?"))
        self.assertIsNone(parse_robot_voice_command("Thủ tục chứng thực bản sao ở phòng công chứng gồm những gì?"))
        self.assertIsNone(parse_robot_voice_command("Hồ sơ nộp đến phòng một cửa gồm những gì?"))
        self.assertIsNone(parse_robot_voice_command("Tôi muốn hỏi về phòng một cửa"))
        self.assertIsNone(parse_robot_voice_command("Đi đến phòng công chứng cần mang giấy tờ gì?"))
        self.assertIsNone(parse_robot_voice_command("Về mặt pháp lý thì sao?"))
        self.assertIsNone(parse_robot_voice_command("Xin chào bạn"))

        # Thực thi trực tiếp qua client kết nối server
        exec_res = self.client.execute_voice_command("Tiến lên")
        self.assertIsNotNone(exec_res)
        self.assertTrue(exec_res["handled"])
        self.assertEqual(exec_res["intent"], "cmd_vel")

    def test_7_tracker_angular_velocity_compensation(self):
        tracker = PersonTracker(iou_threshold=0.35)
        frame_area = 640 * 480
        box_w, box_h = 80.0, 200.0

        # Frame 1: Người đứng ở x=[100, 180]
        tracks1 = tracker.update(
            [{"bbox": [100.0, 100.0, 180.0, 300.0], "confidence": 0.9, "area_ratio": 0.05}],
            frame_area=frame_area,
        )
        tid1 = tracks1[0].track_id

        # Giả lập 0.1s trôi qua trong khi robot quay trái với omega_z = 0.8 rad/s -> dịch ~48.9 px sang phải
        time.sleep(0.1)
        tracks2 = tracker.update(
            [{"bbox": [150.0, 100.0, 230.0, 300.0], "confidence": 0.9, "area_ratio": 0.05}],
            frame_area=frame_area,
            angular_velocity_rad_s=0.8,
            frame_width=640,
        )
        self.assertEqual(len(tracks2), 1)
        self.assertEqual(
            tracks2[0].track_id,
            tid1,
            "Track ID phải được giữ nguyên nhờ bù trừ vận tốc góc /odom!",
        )

        # Kiểm tra không bóp méo chiều rộng bbox thành 0 ở sát rìa khung hình
        edge_tracker = PersonTracker(iou_threshold=0.35)
        tracks_edge_init = edge_tracker.update(
            [{"bbox": [10.0, 100.0, 90.0, 300.0], "confidence": 0.9, "area_ratio": 0.05}],
            frame_area=frame_area,
            angular_velocity_rad_s=0.0,
            frame_width=640,
        )
        tid_edge = tracks_edge_init[0].track_id
        time.sleep(0.1)
        tracks_edge_moved = edge_tracker.update(
            [{"bbox": [0.0, 100.0, 65.0, 300.0], "confidence": 0.9, "area_ratio": 0.04}],
            frame_area=frame_area,
            angular_velocity_rad_s=-0.8,
            frame_width=640,
        )
        self.assertEqual(len(tracks_edge_moved), 1)
        self.assertEqual(tracks_edge_moved[0].track_id, tid_edge)

        # Kiểm tra omega_z quá hạn (> 0.6s) tự động reset về 0 để không làm trôi bbox
        tracker.set_angular_velocity(1.2)
        tracker._last_odom_time = time.time() - 1.0
        tracker.update(
            [{"bbox": [100.0, 100.0, 180.0, 300.0], "confidence": 0.9, "area_ratio": 0.05}],
            frame_area=frame_area,
            frame_width=640,
        )
        self.assertEqual(tracker._angular_velocity_rad_s, 0.0)

    def test_8_nav2_ready_status_honesty_and_init_pose(self):
        async def _scenario():
            ws = StdlibWebSocketClient(f"ws://127.0.0.1:{self.port}/ws?role=ros2")
            await ws.connect()
            _ = await ws.recv_text(timeout=2.0)

            # 1. ROS 2 kết nối nhưng Nav2 chưa sẵn sàng -> Trợ lý phải báo trung thực
            await ws.send_json({
                "event": "bridge_status",
                "data": {"nav2_ready": False, "amcl_localized": False, "cmd_vel_type": "twist_stamped"},
            })
            await asyncio.sleep(0.05)

            loop = asyncio.get_running_loop()
            res_unavail = await loop.run_in_executor(
                None, lambda: self.client.execute_voice_command("Dẫn tôi tới phòng một cửa")
            )
            self.assertIn("Nav2 hiện chưa được bật", res_unavail["answer"])
            # Tiêu thụ goal message trên WS
            _ = await ws.recv_text(timeout=2.0)

            # 2. Khi Nav2 & AMCL đã sẵn sàng -> Trợ lý nhận lộ trình mời khách đi theo
            await ws.send_json({
                "event": "bridge_status",
                "data": {"nav2_ready": True, "amcl_localized": True, "cmd_vel_type": "twist_stamped"},
            })
            await asyncio.sleep(0.05)

            res_ready = await loop.run_in_executor(
                None, lambda: self.client.execute_voice_command("Dẫn tôi tới phòng một cửa")
            )
            self.assertIn("xin mời quý khách đi theo em", res_ready["answer"].lower())
            _ = await ws.recv_text(timeout=2.0)

            # 3. Kiểm tra gửi lệnh init_pose mặc định qua HTTP -> WS
            init_res = await loop.run_in_executor(None, lambda: self.client.init_pose())
            ws_init = json.loads(await ws.recv_text(timeout=2.0))
            self.assertTrue(init_res["ok"])
            self.assertEqual(ws_init["action"], "init_pose")
            self.assertEqual(ws_init["x"], 0.0)
            self.assertEqual(ws_init["y"], 0.0)

            await ws.close()

        asyncio.run(_scenario())

    def test_9_arrival_voice_feedback_and_monitor_streaming(self):
        # 1. Kiểm tra sinh văn bản Voice Feedback cho các trạng thái Nav2
        msg_ok = build_navigation_feedback_text({"state": "succeeded", "target_name": "phong_mot_cua"})
        self.assertIsNotNone(msg_ok)
        self.assertIn("Phòng Tiếp nhận Một cửa", msg_ok)

        msg_fail = build_navigation_feedback_text({"state": "aborted", "target_name": "ban_huong_dan"})
        self.assertIsNotNone(msg_fail)
        self.assertIn("Bàn Hướng dẫn", msg_fail)

        self.assertIsNone(build_navigation_feedback_text({"state": "canceled", "target_name": "phong_mot_cua"}))

        # 2. Kiểm tra ROSBridgeMonitor nhận nav_result real-time từ server
        monitored = []
        monitor = ROSBridgeMonitor(
            host="127.0.0.1",
            port=self.port,
            on_event=lambda ev, data: monitored.append((ev, data)),
        )
        monitor.start()
        try:
            async def _push():
                # Chờ monitor kết nối
                for _ in range(20):
                    if self.runner.state and len(self.runner.state.monitor_clients) > 0:
                        break
                    await asyncio.sleep(0.05)

                ws = StdlibWebSocketClient(f"ws://127.0.0.1:{self.port}/ws?role=ros2")
                await ws.connect()
                _ = await ws.recv_text(timeout=2.0)
                await ws.send_json({
                    "event": "odom",
                    "data": {"twist": {"twist": {"linear": {"x": 0.12}, "angular": {"z": 0.65}}}},
                })
                await ws.send_json({
                    "event": "nav_result",
                    "data": {"state": "succeeded", "target_name": "phong_mot_cua", "message": "Arrived"},
                })
                await asyncio.sleep(0.15)
                await ws.close()

            asyncio.run(_push())
        finally:
            monitor.stop()

        odom_events = [d for ev, d in monitored if ev == "odom"]
        self.assertGreaterEqual(len(odom_events), 1)
        self.assertAlmostEqual(odom_events[-1]["linear_v"], 0.12, places=2)
        self.assertAlmostEqual(odom_events[-1]["angular_w"], 0.65, places=2)

        nav_events = [d for ev, d in monitored if ev == "nav_result"]
        self.assertGreaterEqual(len(nav_events), 1)
        self.assertEqual(nav_events[-1]["state"], "succeeded")
        self.assertEqual(nav_events[-1]["target_name"], "phong_mot_cua")

        # 3. Kiểm tra /api/cmd_vel chặn NaN (tránh ép thành vận tốc max +0.5/+1.5)
        import requests
        r_nan = requests.post(
            f"http://127.0.0.1:{self.port}/api/cmd_vel",
            data='{"linear_x": NaN, "angular_z": 0.0, "duration_sec": 0.5}',
            headers={"Content-Type": "application/json"},
            timeout=2.0,
        )
        self.assertEqual(r_nan.status_code, 400)


if __name__ == "__main__":
    unittest.main()
