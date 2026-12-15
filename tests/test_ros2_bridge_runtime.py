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
            proxies={"http": None, "https": None},
            timeout=2.0,
        )
        self.assertEqual(r_nan.status_code, 400)

    def test_10_bridge_token_auth_and_single_ros2_client_collision(self):
        import requests

        auth_runner = BridgeServerRunner(host="127.0.0.1", port=0, auth_token="secret-thesis-token")
        auth_port = auth_runner.start(wait_timeout=5.0)
        try:
            # 1) Không có token -> /health vẫn mở để kiểm tra sống, nhưng REST điều khiển và /ws phải chặn 401
            r_health = requests.get(
                f"http://127.0.0.1:{auth_port}/health",
                proxies={"http": None, "https": None},
                timeout=2.0,
            )
            self.assertEqual(r_health.status_code, 200)
            self.assertTrue(r_health.json()["auth_required"])

            r_unauth = requests.post(
                f"http://127.0.0.1:{auth_port}/api/stop",
                proxies={"http": None, "https": None},
                timeout=2.0,
            )
            self.assertEqual(r_unauth.status_code, 401)

            async def _auth_and_collision():
                ws_bad = StdlibWebSocketClient(f"ws://127.0.0.1:{auth_port}/ws?role=ros2", auth_token="wrong")
                with self.assertRaises(ConnectionError):
                    await ws_bad.connect()

                ws1 = StdlibWebSocketClient(f"ws://127.0.0.1:{auth_port}/ws?role=ros2", auth_token="secret-thesis-token")
                await ws1.connect()
                _ = json.loads(await ws1.recv_text(timeout=2.0))

                # Kết nối node ros2 thứ 2 -> tự động thay thế ws1 (single-active-node)
                ws2 = StdlibWebSocketClient(f"ws://127.0.0.1:{auth_port}/ws?role=ros2", auth_token="secret-thesis-token")
                await ws2.connect()
                _ = json.loads(await ws2.recv_text(timeout=2.0))
                await asyncio.sleep(0.05)

                self.assertEqual(len(auth_runner.state.ros_clients), 1)

                auth_client = ROSBridgeClient(host="127.0.0.1", port=auth_port, auth_token="secret-thesis-token")
                loop = asyncio.get_running_loop()
                res_stop = await loop.run_in_executor(None, auth_client.emergency_stop)
                self.assertTrue(res_stop["ok"])
                self.assertEqual(res_stop["delivered_to_ros"], 1)

                msg2 = json.loads(await ws2.recv_text(timeout=2.0))
                self.assertEqual(msg2["action"], "emergency_stop")
                # ws1 đã bị thay thế nên phải đóng hoặc nhận None
                self.assertIsNone(await ws1.recv_text(timeout=1.0))

                await ws1.close()
                await ws2.close()

            asyncio.run(_auth_and_collision())
        finally:
            auth_runner.stop()
            self.assertIsNone(auth_runner._app)
            self.assertIsNone(auth_runner._loop)

    def test_11_ws_client_fragmentation_timeout_payload_cap_and_wsl_gateway(self):
        import struct
        import tempfile
        from unittest.mock import patch
        from src.ros.ws_client import _encode_frame, build_candidate_bridge_urls, get_wsl_gateway_ip

        # 1) _encode_frame >= 65536 bytes (mã độ dài 64-bit: 127)
        big_payload = b"a" * 70000
        big_frame = _encode_frame(0x1, big_payload)
        self.assertEqual(big_frame[1] & 0x7F, 127)
        self.assertEqual(struct.unpack("!Q", big_frame[2:10])[0], 70000)

        # 2) get_wsl_gateway_ip() parse /proc/net/route & fallback /etc/resolv.conf
        with tempfile.TemporaryDirectory() as td:
            route_p = Path(td) / "route"
            resolv_p = Path(td) / "resolv.conf"
            # 172.22.160.1 in little-endian hex = 01A016AC
            route_p.write_text(
                "Iface\tDestination\tGateway\tFlags\n"
                "eth0\t00000000\t01A016AC\t0003\n",
                encoding="utf-8",
            )
            self.assertEqual(get_wsl_gateway_ip(str(route_p), str(resolv_p)), "172.22.160.1")

            route_p.write_text("Iface\tDestination\tGateway\tFlags\n", encoding="utf-8")
            resolv_p.write_text("nameserver 127.0.0.1\nnameserver 192.168.65.2\n", encoding="utf-8")
            self.assertEqual(get_wsl_gateway_ip(str(route_p), str(resolv_p)), "192.168.65.2")

        with patch("src.ros.ws_client.get_wsl_gateway_ip", return_value="172.22.160.1"), \
             patch.dict("os.environ", {"ROS_BRIDGE_HOST": ""}, clear=False):
            urls = build_candidate_bridge_urls(explicit_host=None, port=8765, path="/ws?role=ros2")
            self.assertEqual(urls, ["ws://172.22.160.1:8765/ws?role=ros2", "ws://127.0.0.1:8765/ws?role=ros2"])

        # 3) Fragmentation qua timeout & chặn payload vượt ngưỡng max_payload_bytes & status 500 giả '101'
        async def _raw_ws_tests():
            # Test A: HTTP 500 có chứa '101' vẫn phải bị từ chối handshake
            async def handle_bad_http(_reader, writer):
                await _reader.readuntil(b"\r\n\r\n")
                writer.write(b"HTTP/1.1 500 Error 101\r\nContent-Length: 0\r\n\r\n")
                await writer.drain()
                writer.close()

            srv_bad = await asyncio.start_server(handle_bad_http, "127.0.0.1", 0)
            bad_port = srv_bad.sockets[0].getsockname()[1]
            try:
                c_bad = StdlibWebSocketClient(f"ws://127.0.0.1:{bad_port}/ws")
                with self.assertRaises(ConnectionError):
                    await c_bad.connect()
            finally:
                srv_bad.close()
                await srv_bad.wait_closed()

            # Test B: Phân mảnh 2 frame bị timeout ở giữa vẫn ghép đủ, và frame quá max_payload_bytes bị ngắt sạch
            import base64, hashlib

            async def handle_frag_and_oversize(reader, writer):
                req = (await reader.readuntil(b"\r\n\r\n")).decode("latin-1")
                ws_key = ""
                for ln in req.split("\r\n"):
                    if ln.lower().startswith("sec-websocket-key:"):
                        ws_key = ln.split(":", 1)[1].strip()
                accept = base64.b64encode(
                    hashlib.sha1((ws_key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode("ascii")).digest()
                ).decode("ascii")
                writer.write(
                    b"HTTP/1.1 101 Switching Protocols\r\n"
                    b"Upgrade: websocket\r\n"
                    b"Connection: Upgrade\r\n"
                    + f"Sec-WebSocket-Accept: {accept}\r\n\r\n".encode("ascii")
                )
                await writer.drain()
                # Frame 1: FIN=0, text "Xin "
                writer.write(bytes([0x01, 4]) + b"Xin ")
                await writer.drain()
                await asyncio.sleep(0.18)
                # Frame 2: FIN=1, continuation "chao!"
                writer.write(bytes([0x80, 5]) + b"chao!")
                await writer.drain()
                # Frame 3: Oversized 100 bytes (client max=64)
                writer.write(bytes([0x81, 100]) + (b"x" * 100))
                await writer.drain()
                await asyncio.sleep(0.1)
                writer.close()

            srv_frag = await asyncio.start_server(handle_frag_and_oversize, "127.0.0.1", 0)
            frag_port = srv_frag.sockets[0].getsockname()[1]
            try:
                client = StdlibWebSocketClient(f"ws://127.0.0.1:{frag_port}/ws", max_payload_bytes=64)
                await client.connect()
                with self.assertRaises(asyncio.TimeoutError):
                    await client.recv_text(timeout=0.05)
                msg = await client.recv_text(timeout=1.0)
                self.assertEqual(msg, "Xin chao!")
                # Frame vượt 64 bytes -> đóng sạch và trả None
                self.assertIsNone(await client.recv_text(timeout=1.0))
                await client.close()
            finally:
                srv_frag.close()
                await srv_frag.wait_closed()

        asyncio.run(_raw_ws_tests())

    def test_12_nlu_motion_question_guard_and_word_boundary_alias(self):
        from unittest.mock import patch

        # 1) Câu nghi vấn chứa động từ chuyển động KHÔNG được lái robot
        self.assertIsNone(parse_robot_voice_command("Có cần lùi lại xếp hàng không?"))
        self.assertIsNone(parse_robot_voice_command("Làm thủ tục có phải tiến lên quầy không?"))
        self.assertIsNone(parse_robot_voice_command("Khi nào cần quay trái vậy?"))

        # 2) Khớp alias theo ranh giới từ (không dính substring 'cho_sac' trong 'cho_sach')
        self.assertIsNone(parse_robot_voice_command("Ở đây chỗ sạch sẽ quá"))
        nav_non_match = parse_robot_voice_command("Đi tới phòng chờ sạch sẽ")
        self.assertIsNotNone(nav_non_match)
        self.assertEqual(nav_non_match["intent"], "unknown_waypoint")

        # 3) Nav2 stale False re-check từ /health trong execute_voice_command
        fake_res = {
            "ok": True,
            "ros_connected": True,
            "nav2_ready": False,
        }
        with patch.object(self.client, "navigate_to", return_value=fake_res), \
             patch.object(self.client, "get_health", return_value={"status": "ok", "nav2_ready": True}):
            out = self.client.execute_voice_command("Dẫn tôi tới phòng một cửa")
            self.assertIn("xin mời quý khách đi theo em", out["answer"].lower())

    def test_13_procedural_guard_covers_new_administrative_procedures(self):
        # Câu hỏi hành chính thuộc các thủ tục mới (BHYT, Hộ kinh doanh, Gia hạn giấy phép...) KHÔNG được kích hoạt dẫn đường
        self.assertIsNone(parse_robot_voice_command("Đăng ký hộ kinh doanh nộp hồ sơ ở đâu"))
        self.assertIsNone(parse_robot_voice_command("Cấp lại thẻ bảo hiểm y tế mất bao lâu"))
        self.assertIsNone(parse_robot_voice_command("Gia hạn giấy phép kinh doanh cần mang giấy tờ gì"))
        self.assertIsNone(parse_robot_voice_command("Tôi muốn tìm hiểu thủ tục cấp lại thẻ bhyt"))

        # Lệnh dẫn đường tường minh vẫn hoạt động bình thường
        nav = parse_robot_voice_command("Dẫn tôi tới phòng một cửa")
        self.assertIsNotNone(nav)
        self.assertEqual(nav["intent"], "navigate_to_pose")

    def test_14_stt_homophone_and_clipped_waypoint_resilience(self):
        # 1) Lỗi thanh điệu Whisper: 'dẫn tối đến phòng một.' ('tối' ~ 'tôi' + rớt chữ 'cửa')
        stt_clipped = parse_robot_voice_command("Xin chào, dẫn tối đến phòng một.")
        self.assertIsNotNone(stt_clipped)
        self.assertEqual(stt_clipped["intent"], "navigate_to_pose")
        self.assertEqual(stt_clipped["target_name"], "phong_mot_cua")

        # 2) Lỗi STT rớt 'dẫn tôi' thành tiền tố xã giao dài trước 'đến phòng một cửa'
        stt_garbled_lead = parse_robot_voice_command("Xin chào và chào tất cả các bạn đến phòng một cửa.")
        self.assertIsNotNone(stt_garbled_lead)
        self.assertEqual(stt_garbled_lead["intent"], "navigate_to_pose")
        self.assertEqual(stt_garbled_lead["target_name"], "phong_mot_cua")

        # 3) Lỗi STT 'dẫn tối đến chỗ nộp với' kèm ngữ cảnh thủ tục vẫn suy luận đúng
        stt_ctx = parse_robot_voice_command(
            "Dẫn tối đến chỗ nộp với",
            context={"procedure_counter": "Phòng Công chứng"},
        )
        self.assertIsNotNone(stt_ctx)
        self.assertEqual(stt_ctx["intent"], "navigate_to_pose")
        self.assertEqual(stt_ctx["target_name"], "phong_cong_chung")

        # 4) Câu hỏi thủ tục có 'đến phòng một' vẫn KHÔNG kích hoạt nhầm robot
        self.assertIsNone(parse_robot_voice_command("Đăng ký kết hôn có cần đến phòng một cửa không?"))
        self.assertIsNone(parse_robot_voice_command("Nộp hồ sơ đến phòng một gồm những gì?"))


if __name__ == "__main__":
    unittest.main()
