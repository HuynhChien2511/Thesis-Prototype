"""
Kiểm thử Unit Test Bao Phủ Toàn Bộ Phân hệ Còn Sót:
  1. VoiceAgentPipeline (`src/pipeline.py`):
     - Nhánh định tuyến khẩu lệnh Robot ROS 2 trong process_text() + cleanup() idempotency.
     - Nhánh thị giác VQA trong process_text() + ngoại lệ VQA + giữ trạng thái greeting_paused.
     - process_audio() với mảng rỗng, thoát phiên ('Tạm biệt'), ghi đè E-Stop ('Dừng lại') khi ROS Bridge sống, và câu hỏi thường.
     - _on_ros_telemetry() reset tracker omega_z khi 'bridge_disconnected' và kích hoạt Voice Feedback khi 'nav_result'.
  2. ObjectDetector (`src/vision/detector.py`) & VideoCaptureThread (`src/vision/camera.py`):
     - Truyền đúng frame_width thực tế sang PersonTracker.update(), từ chối an toàn khi thiếu model.
     - Mở camera thất bại vs lấy frame thành công & stop() an toàn.
  3. DevHUDVisualizer (`src/vision/hud_renderer.py`):
     - Render khung hình giả lập (frame=None) và khung hình 480x640 + bounding box + telemetry -> 720x960 BGR.
  4. ws_client (`src/ros/ws_client.py`) & AutoSLAMExplorer (`ros2_config/scripts/auto_slam_explorer.py`):
     - Mã hóa RFC 6455 _encode_frame/_apply_mask, dò URL WSL Gateway.
     - _normalize_angle, tính cung LaserScan _sector_clearances (inf/nan), và xuất bản đồ .pgm/.yaml dự phòng.
"""
import importlib
import math
import struct
import sys
import tempfile
import types
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import numpy as np

PROTOTYPE_DIR = Path(__file__).resolve().parent.parent
if str(PROTOTYPE_DIR) not in sys.path:
    sys.path.append(str(PROTOTYPE_DIR))

from src.pipeline import VoiceAgentPipeline
from src.ros.ws_client import _apply_mask, _encode_frame, build_candidate_bridge_urls
from src.vision.camera import VideoCaptureThread
from src.vision.detector import DetectionResult, ObjectDetector
from src.vision.hud_renderer import DevHUDVisualizer
from src.vision.tracker import PersonTracker, TrackedPerson


class TestPipelineAndVisionModules(unittest.TestCase):
    """Bộ kiểm thử bổ sung bao phủ các nhánh Pipeline, Vision, HUD, WS Client và SLAM Explorer."""

    def setUp(self):
        self._tmp_dirs = []

    def tearDown(self):
        for td in reversed(self._tmp_dirs):
            td.cleanup()

    def _make_isolated_pipeline(self, vision_enabled=False, ros_enabled=False):
        import tempfile
        td = tempfile.TemporaryDirectory(prefix="test_pv_")
        self._tmp_dirs.append(td)
        with patch("src.pipeline.AudioRecorder"), \
             patch("src.pipeline.SpeechToText"), \
             patch("src.pipeline.VideoCaptureThread") as mock_cam_cls, \
             patch("src.pipeline.ObjectDetector") as mock_det_cls, \
             patch("src.pipeline.TextToSpeech"), \
             patch("src.pipeline.ROSBridgeClient") as mock_ros_client_cls, \
             patch("src.pipeline.ROSBridgeMonitor") as mock_ros_mon_cls, \
             patch("src.rag.retriever.get_embedding_model"), \
             patch("src.rag.retriever.Chroma"), \
             patch("src.rag.retriever.get_llm_model"):
            mock_det_instance = MagicMock()
            mock_det_instance.tracker = PersonTracker(iou_threshold=0.35)
            mock_det_cls.return_value = mock_det_instance
            mock_cam_cls.return_value.start.return_value = False

            pipe = VoiceAgentPipeline(
                record_mode="ptt",
                tts_enabled=False,
                vision_enabled=vision_enabled,
                ros_enabled=ros_enabled,
                auto_start_bridge=False,
                session_db_path=Path(td.name) / "sessions.sqlite3",
            )
            return pipe, mock_ros_client_cls.return_value, mock_ros_mon_cls.return_value

    def test_1_pipeline_ros_command_routing_and_cleanup_idempotency(self):
        """1. Kiểm tra process_text() định tuyến lệnh ROS 2 và cleanup() gọi E-Stop đúng 1 lần."""
        pipe, mock_client, mock_mon = self._make_isolated_pipeline(ros_enabled=True)
        try:
            mock_client.is_bridge_alive.return_value = True
            mock_client.execute_voice_command.return_value = {
                "handled": True,
                "intent": "navigate_to_pose",
                "target_name": "phong_mot_cua",
                "answer": "Dạ, xin mời quý khách đi theo em tới Phòng Tiếp nhận Một cửa ạ.",
                "ros_connected": True,
                "latency_sec": 0.004,
            }
            sess = pipe.dialogue_mgr.get_session(0)
            from src.rag.dialogue_manager import SessionState
            sess.state = SessionState.AWAITING_CLARIFICATION
            sess.pending_clarification = {"original_query": "cũ"}

            with patch.object(pipe.rag, "query") as mock_rag:
                res = pipe.process_text("Dẫn tôi tới phòng một cửa", speak=False)

            mock_rag.assert_not_called()
            self.assertEqual(res["source_type"], "ros2_navigate_to_pose")
            self.assertTrue(pipe._ros_command_dispatched)
            self.assertEqual(sess.state, SessionState.NORMAL)
            self.assertIsNone(sess.pending_clarification)

            # Gọi cleanup() 2 lần -> emergency_stop & monitor.stop chỉ chạy đúng 1 lần
            pipe.cleanup()
            pipe.cleanup()
            mock_client.emergency_stop.assert_called_once()
            mock_mon.stop.assert_called_once()
        finally:
            pipe.cleanup()

    def test_2_pipeline_vqa_branch_exception_and_greeting_pause_restore(self):
        """2. Kiểm tra nhánh VQA trong process_text(), bắt lỗi VQA và bảo toàn cờ greeting_paused."""
        pipe, _, _ = self._make_isolated_pipeline(vision_enabled=True)
        try:
            pipe.vision_mgr = MagicMock()
            pipe.vision_mgr.greeting_paused = False
            pipe.vision_mgr.latest_result = None
            pipe.vision_mgr.is_visual_query.return_value = True
            pipe.vision_mgr.ask_multimodal_vision.return_value = {
                "answer": "Trước mặt có thẻ căn cước công dân.",
                "latency_sec": 0.12,
                "success": True,
            }

            res = pipe.process_text("Trước mặt tôi có gì?", speak=False)
            self.assertEqual(res["source_type"], "vision")
            self.assertTrue(res["is_visual"])
            pipe.vision_mgr.pause_greeting.assert_called_once()
            pipe.vision_mgr.resume_greeting.assert_called_once()

            # Khi greeting_paused trước đó đã True -> không tự resume
            pipe.vision_mgr.reset_mock()
            pipe.vision_mgr.greeting_paused = True
            pipe.vision_mgr.ask_multimodal_vision.side_effect = RuntimeError("Camera frozen")
            res_err = pipe.process_text("Nhìn xem đây là giấy gì?", speak=False)
            self.assertEqual(res_err["source_type"], "error")
            pipe.vision_mgr.resume_greeting.assert_not_called()
        finally:
            pipe.cleanup()

    def test_3_pipeline_process_audio_empty_exit_and_ros_estop_override(self):
        """3. Kiểm tra process_audio() với audio rỗng, 'Tạm biệt', ghi đè E-Stop 'Dừng lại' khi ROS 2 sống, và luồng thường."""
        # 3A. ros_enabled=False -> rỗng trả None, 'Tạm biệt' thoát phiên
        pipe_no_ros, _, _ = self._make_isolated_pipeline(ros_enabled=False)
        try:
            self.assertIsNone(pipe_no_ros.process_audio(np.array([], dtype=np.float32), speak=False))
            pipe_no_ros.stt.transcribe.assert_not_called()

            pipe_no_ros.stt.transcribe.return_value = {"text": "Tạm biệt nhé", "latency_sec": 0.2}
            exit_res = pipe_no_ros.process_audio(np.ones(1600, dtype=np.float32), speak=False)
            self.assertTrue(exit_res["is_exit"])
            self.assertIn("Tạm biệt", exit_res["question"])
        finally:
            pipe_no_ros.cleanup()

        # 3B. ros_enabled=True & bridge sống -> 'Dừng lại' PHẢI đi xuống emergency_stop chứ không thoát phiên
        pipe_ros, mock_client, _ = self._make_isolated_pipeline(ros_enabled=True)
        try:
            mock_client.is_bridge_alive.return_value = True
            mock_client.execute_voice_command.return_value = {
                "handled": True,
                "intent": "emergency_stop",
                "answer": "Dạ, em đã dừng lại ngay lập tức ạ.",
                "ros_connected": True,
                "latency_sec": 0.002,
            }
            pipe_ros.stt.transcribe.return_value = {"text": "Dừng lại", "latency_sec": 0.15}
            res = pipe_ros.process_audio(np.ones(1600, dtype=np.float32), speak=False)
            self.assertFalse(res["is_exit"])
            self.assertEqual(res["source_type"], "ros2_emergency_stop")
            self.assertGreaterEqual(res["latency"]["response_sec"], 0.15)
        finally:
            pipe_ros.cleanup()

    def test_4_pipeline_ros_telemetry_disconnect_and_nav_result(self):
        """4. Kiểm tra _on_ros_telemetry() reset tracker omega_z khi bridge_disconnected & cập nhật nav_result."""
        pipe, _, _ = self._make_isolated_pipeline(vision_enabled=True, ros_enabled=True)
        try:
            pipe._on_ros_telemetry("odom", {"linear_v": 0.22, "angular_w": 0.85})
            self.assertTrue(pipe.telemetry["ros_connected"])
            self.assertEqual(pipe.detector.tracker._angular_velocity_rad_s, 0.85)

            pipe._on_ros_telemetry("bridge_disconnected", {})
            self.assertFalse(pipe.telemetry["ros_connected"])
            self.assertFalse(pipe.telemetry["nav2_ready"])
            self.assertEqual(pipe.telemetry["odom_angular_w"], 0.0)
            self.assertEqual(pipe.detector.tracker._angular_velocity_rad_s, 0.0)

            pipe._on_ros_telemetry("nav_result", {"state": "succeeded", "target_name": "phong_mot_cua"})
            self.assertEqual(pipe.telemetry["nav_state"], "succeeded")
            self.assertIn("Phòng Tiếp nhận Một cửa", pipe.telemetry["last_voice_feedback"])
        finally:
            pipe.cleanup()

    def test_5_object_detector_passes_actual_frame_width_and_handles_missing_model(self):
        """5. Kiểm tra ObjectDetector truyền đúng frame_width (1280px) sang tracker & fallback khi thiếu file model."""
        # 5A. Thiếu model -> is_ready=False, detect() trả kết quả an toàn
        det_missing = ObjectDetector("khong_ton_tai_yolo_model.pt", device="cpu")
        self.assertFalse(det_missing.is_ready)
        res_missing = det_missing.detect(np.zeros((480, 640, 3), dtype=np.uint8))
        self.assertFalse(res_missing.has_person)

        # 5B. Có mock YOLO -> truyền đúng frame_width=1280 vào tracker.update()
        fake_box = MagicMock()
        fake_box.xyxy = [MagicMock(cpu=lambda: MagicMock(numpy=lambda: np.array([100.0, 120.0, 300.0, 520.0])))]
        fake_box.conf = [MagicMock(cpu=lambda: MagicMock(item=lambda: 0.91))]
        fake_box.cls = [MagicMock(item=lambda: 0)]
        fake_yolo_res = MagicMock(boxes=[fake_box])

        fake_yolo_inst = MagicMock(names={0: "person"}, return_value=[fake_yolo_res])
        with patch("src.vision.detector.YOLO", return_value=fake_yolo_inst), \
             patch.object(Path, "exists", return_value=True):
            det = ObjectDetector("fake_yolov8n.pt", device="cpu")
            self.assertTrue(det.is_ready)
            with patch.object(det.tracker, "update", wraps=det.tracker.update) as spy_update:
                frame_720p = np.zeros((720, 1280, 3), dtype=np.uint8)
                res = det.detect(frame_720p, annotate=False)
                spy_update.assert_called_once()
                self.assertEqual(spy_update.call_args.kwargs.get("frame_width"), 1280)
                self.assertAlmostEqual(spy_update.call_args[0][1], 1280.0 * 720.0)
                self.assertEqual(res.person_count, 1)

    def test_6_hud_renderer_synthetic_and_live_frame(self):
        """6. Kiểm tra DevHUDVisualizer.render() ở cả hai chế độ synthetic (frame=None) và khung hình camera thật."""
        hud = DevHUDVisualizer(target_width=960, target_height=720)
        telemetry = {
            "fps": 30.5,
            "yolo_latency_ms": 14.2,
            "stt_sec": 0.35,
            "guardrail_ms": 0.05,
            "rag_sec": 1.10,
            "tts_sec": 0.95,
            "ttfa_sec": 1.25,
            "source_type": "local",
            "dialogue_turn": 2,
            "pinned_procedure": "Thẻ Căn cước công dân",
            "status": "SPEAKING",
            "last_question": "Làm thẻ căn cước hết bao nhiêu tiền?",
            "last_answer": "Cấp mới lần đầu được miễn lệ phí hoàn toàn.",
        }

        synth_out = hud.render(None, None, telemetry)
        self.assertEqual(synth_out.shape, (720, 960, 3))
        self.assertEqual(synth_out.dtype, np.uint8)

        live_frame = np.zeros((480, 640, 3), dtype=np.uint8)
        persons = [
            TrackedPerson(track_id=1, bbox=[50, 60, 200, 400], area_ratio=0.16, confidence=0.92, last_seen_time=1.0, is_greeted=True),
            TrackedPerson(track_id=2, bbox=[300, 80, 420, 380], area_ratio=0.11, confidence=0.87, last_seen_time=1.0, is_greeted=False),
        ]
        det_res = DetectionResult(has_person=True, person_count=2, max_person_ratio=0.16, tracked_persons=persons)
        live_out = hud.render(live_frame, det_res, telemetry)
        self.assertEqual(live_out.shape, (720, 960, 3))
        self.assertEqual(live_out.dtype, np.uint8)

        # Kiểm tra None-safety khi idle / các trường telemetry bị None (không hiển thị số giả và không văng lỗi)
        none_telemetry = {
            "status": None,
            "fps": None,
            "yolo_latency_ms": None,
            "stt_sec": 0.0,
            "guardrail_ms": 0.0,
            "rag_sec": 0.0,
            "tts_sec": 0.0,
            "ttfa_sec": 0.0,
            "source_type": None,
            "dialogue_turn": None,
            "pinned_procedure": None,
            "last_question": None,
            "last_answer": None,
            "ros_connected": False,
            "battery_pct": None,
        }
        idle_out = hud.render(None, None, none_telemetry)
        self.assertEqual(idle_out.shape, (720, 960, 3))

    def test_10_pipeline_numeric_clarification_selection_bypass_noise_filter(self):
        """10. Kiểm tra khi đang AWAITING_CLARIFICATION, nhập '1' chọn đúng phương án đầu tiên thay vì bị Guardrail chặn rác."""
        pipe, _, _ = self._make_isolated_pipeline(vision_enabled=False, ros_enabled=False)
        try:
            # Lượt 1: Câu hỏi mơ hồ kích hoạt AWAITING_CLARIFICATION
            r1 = pipe.process_text("Làm cái này hết bao nhiêu tiền?", speak=False)
            self.assertTrue(r1["is_clarification"])
            self.assertGreaterEqual(len(r1["clarification_options"]), 2)
            first_option = r1["clarification_options"][0]

            # Lượt 2: Trả lời ngắn '1' -> phải ánh xạ tới phương án 1 và đi qua RAG (không bị chặn noise len<2)
            with patch.object(
                pipe.rag,
                "query",
                return_value={
                    "answer": f"Lệ phí cho {first_option} được quy định rõ.",
                    "sources": ["luat.txt"],
                    "found_in_docs": True,
                    "source_type": "local",
                    "warning_issued": False,
                    "latency": {"retrieval_sec": 0.02, "llm_sec": 0.10, "total_sec": 0.12},
                },
            ) as mock_rag:
                r2 = pipe.process_text("1", speak=False, streaming_tts=False)

            mock_rag.assert_called_once()
            self.assertNotEqual(r2["source_type"], "guardrail_noise")
            self.assertIn(first_option, mock_rag.call_args[0][0])
            self.assertEqual(pipe.dialogue_mgr.get_session(0).slots.procedure_name, first_option)
        finally:
            pipe.cleanup()

    def test_7_video_capture_thread_failure_and_mocked_capture(self):
        """7. Kiểm tra VideoCaptureThread xử lý lỗi mở camera và đọc frame qua mocked cv2.VideoCapture."""
        bad_cap = MagicMock()
        bad_cap.isOpened.return_value = False
        with patch("src.vision.camera.cv2.VideoCapture", return_value=bad_cap):
            cam_fail = VideoCaptureThread(source=99)
            self.assertFalse(cam_fail.start())
            self.assertFalse(cam_fail.is_connected)
            self.assertIsNone(cam_fail.get_frame())

        good_frame = np.full((480, 640, 3), 127, dtype=np.uint8)
        good_cap = MagicMock()
        good_cap.isOpened.return_value = True
        good_cap.read.return_value = (True, good_frame)
        with patch("src.vision.camera.cv2.VideoCapture", return_value=good_cap):
            cam_ok = VideoCaptureThread(source=0)
            self.assertTrue(cam_ok.start())
            try:
                self.assertTrue(cam_ok.is_connected)
                got = cam_ok.get_frame()
                self.assertIsNotNone(got)
                self.assertEqual(got.shape, (480, 640, 3))
            finally:
                cam_ok.stop()
                self.assertFalse(cam_ok._is_running)

    def test_8_ws_client_rfc6455_framing_and_candidate_urls(self):
        """8. Kiểm tra đóng gói frame WebSocket RFC 6455 (<126B & >=126B) và dò URL Windows Host từ WSL."""
        for payload in (b"hello ros2", b"X" * 300):
            frame = _encode_frame(0x1, payload)
            first_byte, second_byte = struct.unpack("!BB", frame[:2])
            self.assertEqual(first_byte, 0x81)  # FIN=1, Text frame
            self.assertTrue(second_byte & 0x80)  # Client mask bit PHẢI bật
            length_field = second_byte & 0x7F
            if len(payload) < 126:
                self.assertEqual(length_field, len(payload))
                offset = 2
            else:
                self.assertEqual(length_field, 126)
                ext_len = struct.unpack("!H", frame[2:4])[0]
                self.assertEqual(ext_len, len(payload))
                offset = 4
            mask_key = frame[offset:offset + 4]
            unmasked = _apply_mask(frame[offset + 4:], mask_key)
            self.assertEqual(unmasked, payload)

        with patch("src.ros.ws_client.get_wsl_gateway_ip", return_value="172.22.160.1"), \
             patch.dict("os.environ", {"ROS_BRIDGE_HOST": "127.0.0.1"}, clear=False):
            urls = build_candidate_bridge_urls(explicit_host=None, port=8765, path="/ws?role=ros2")
            self.assertEqual(urls, ["ws://127.0.0.1:8765/ws?role=ros2", "ws://172.22.160.1:8765/ws?role=ros2"])

    def test_9_auto_slam_explorer_math_sectors_and_pgm_fallback(self):
        """9. Kiểm tra thuật toán LaserScan 5 cung và xuất file bản đồ P5 PGM/YAML của auto_slam_explorer."""
        rclpy_mod = types.ModuleType("rclpy")
        rclpy_node = types.ModuleType("rclpy.node")
        rclpy_node.Node = object
        rclpy_qos = types.ModuleType("rclpy.qos")
        rclpy_qos.DurabilityPolicy = SimpleNamespace(TRANSIENT_LOCAL=1)
        rclpy_qos.ReliabilityPolicy = SimpleNamespace(BEST_EFFORT=1)
        rclpy_qos.QoSProfile = lambda **kwargs: kwargs
        geom_msg = types.ModuleType("geometry_msgs.msg")
        geom_msg.Twist = object
        geom_msg.TwistStamped = object
        nav_msg = types.ModuleType("nav_msgs.msg")
        nav_msg.OccupancyGrid = object
        nav_msg.Odometry = object
        sens_msg = types.ModuleType("sensor_msgs.msg")
        sens_msg.LaserScan = object

        stubs = {
            "rclpy": rclpy_mod,
            "rclpy.node": rclpy_node,
            "rclpy.qos": rclpy_qos,
            "geometry_msgs": types.ModuleType("geometry_msgs"),
            "geometry_msgs.msg": geom_msg,
            "nav_msgs": types.ModuleType("nav_msgs"),
            "nav_msgs.msg": nav_msg,
            "sensor_msgs": types.ModuleType("sensor_msgs"),
            "sensor_msgs.msg": sens_msg,
        }

        with patch.dict(sys.modules, stubs):
            mod = importlib.import_module("ros2_config.scripts.auto_slam_explorer")
            try:
                self.assertAlmostEqual(abs(mod._normalize_angle(3 * math.pi)), math.pi, places=5)
                self.assertAlmostEqual(mod._normalize_angle(0.25 + 2 * math.pi), 0.25, places=5)

                # Test _sector_clearances (angle_min = -pi/2, 91 tia cách nhau ~2 độ)
                dummy_node = mod.AutonomousSLAMExplorer.__new__(mod.AutonomousSLAMExplorer)
                angles = [math.radians(d) for d in range(-100, 101, 5)]
                ranges = []
                for d in range(-100, 101, 5):
                    if -26 <= d <= 26:
                        ranges.append(0.45)  # vật cản trước mặt
                    elif 26 < d <= 68:
                        ranges.append(float("inf"))  # rmax=10.0 bên trái trước
                    elif -68 <= d < -26:
                        ranges.append(float("nan"))  # điểm lỗi bị bỏ qua -> fallback rmax
                    elif 68 < d <= 115:
                        ranges.append(1.2)
                    else:
                        ranges.append(2.5)
                scan = SimpleNamespace(
                    angle_min=math.radians(-100),
                    angle_increment=math.radians(5),
                    range_min=0.08,
                    range_max=10.0,
                    ranges=ranges,
                )
                front, f_left, f_right, w_left, w_right = dummy_node._sector_clearances(scan)
                self.assertAlmostEqual(front, 0.45, places=3)
                self.assertAlmostEqual(f_left, 10.0, places=3)
                self.assertAlmostEqual(f_right, 10.0, places=3)
                self.assertAlmostEqual(w_left, 1.2, places=3)
                self.assertAlmostEqual(w_right, 2.5, places=3)

                # Test _save_occupancy_grid_fallback ghi đúng định dạng P5 PGM + YAML
                with tempfile.TemporaryDirectory() as tmp:
                    prefix = str(Path(tmp) / "test_map")
                    fake_grid = SimpleNamespace(
                        info=SimpleNamespace(
                            width=2,
                            height=2,
                            resolution=0.05,
                            origin=SimpleNamespace(position=SimpleNamespace(x=-1.0, y=-2.0)),
                        ),
                        # row 0 = [unknown(-1), occupied(100)], row 1 = [free(0), unknown(-1)]
                        data=[-1, 100, 0, -1],
                    )
                    mod._save_occupancy_grid_fallback(fake_grid, prefix)
                    pgm_bytes = Path(f"{prefix}.pgm").read_bytes()
                    header_end = pgm_bytes.index(b"255\n") + 4
                    pixels = pgm_bytes[header_end:]
                    # PGM đảo hàng trên xuống (row 1 trước rồi row 0): [254, 205, 205, 0]
                    self.assertEqual(list(pixels), [254, 205, 205, 0])
                    yaml_txt = Path(f"{prefix}.yaml").read_text(encoding="utf-8")
                    self.assertIn("resolution: 0.050000", yaml_txt)
                    self.assertIn("origin: [-1.000000, -2.000000, 0.0]", yaml_txt)
                    self.assertIn("free_thresh: 0.25", yaml_txt)

                # Tia -inf hoặc < range_min phải được coi là vật cản sát rmin (0.08m), không rớt về rmax=10.0m
                near_scan = SimpleNamespace(
                    angle_min=0.0,
                    angle_increment=0.1,
                    range_min=0.08,
                    range_max=10.0,
                    ranges=[float("-inf"), 0.03],
                )
                near_front, *_ = dummy_node._sector_clearances(near_scan)
                self.assertAlmostEqual(near_front, 0.08, places=3)
            finally:
                sys.modules.pop("ros2_config.scripts.auto_slam_explorer", None)

    def test_11_pipeline_eager_tts_warmup_and_silent_token_stream(self):
        """11. Kiểm tra Pipeline khởi chạy tts.warm_up(async_load=True) và phát stream với play_audio=False."""
        with patch("src.pipeline.AudioRecorder"), \
             patch("src.pipeline.SpeechToText"), \
             patch("src.pipeline.VideoCaptureThread"), \
             patch("src.pipeline.ObjectDetector"), \
             patch("src.pipeline.TextToSpeech") as mock_tts_cls, \
             patch("src.rag.retriever.get_embedding_model"), \
             patch("src.rag.retriever.Chroma"), \
             patch("src.rag.retriever.get_llm_model"):
            mock_tts = mock_tts_cls.return_value
            mock_tts.speak_from_token_stream.return_value = {
                "audio_path": None,
                "text": "Lệ phí được miễn.",
                "cleaned_text": "Lệ phí được miễn.",
                "ttfa_sec": 0.01,
                "tts_synth_sec": 0.01,
                "total_sec": 0.01,
                "playback_sec": 0.0,
                "sentences_count": 1,
                "is_fallback": False,
                "interrupted": False,
            }
            import tempfile
            td = tempfile.TemporaryDirectory(prefix="test_pv_11_")
            self._tmp_dirs.append(td)
            pipe = VoiceAgentPipeline(
                record_mode="ptt",
                tts_enabled=True,
                vision_enabled=False,
                ros_enabled=False,
                auto_start_bridge=False,
                session_db_path=Path(td.name) / "sessions.sqlite3",
            )
            try:
                mock_tts.warm_up.assert_called_once_with(async_load=True)
                with patch.object(
                    pipe.rag,
                    "query_stream",
                    return_value={
                        "is_stream": True,
                        "sources": ["thu_tuc.txt"],
                        "token_stream": lambda: iter(["Lệ phí được miễn."]),
                        "finalize": lambda: {
                            "answer": "Lệ phí được miễn.",
                            "sources": ["thu_tuc.txt"],
                            "found_in_docs": True,
                            "source_type": "local",
                            "warning_issued": False,
                            "latency": {"total_sec": 0.01},
                        },
                    },
                ):
                    res = pipe.process_text("Làm căn cước hết bao nhiêu tiền?", speak=True, play_audio=False)
                self.assertEqual(res["source_type"], "local")
                mock_tts.speak_from_token_stream.assert_called_once()
            finally:
                pipe.cleanup()


if __name__ == "__main__":
    unittest.main()
