"""
Kiểm thử khả năng chống lỗi Fatal / Crash ngay khi khởi động (Startup Resilience Tests):
1. AudioRecorder.record_push_to_talk() không sập khi thiếu/lỗi micro mặc định.
2. SpeechToText không làm sập Pipeline khi cả CUDA lẫn CPU WhisperModel thất bại.
3. ObjectDetector không sập khi import torch lỗi DLL trên máy demo.
4. VoiceAgentPipeline.__init__ tự hạ cấp an toàn khi Vision hoặc ROSBridgeMonitor lỗi.
5. DialogueSessionManager tự cô lập file SQLite bị hỏng và tiếp tục khởi tạo.
6. DevHUDVisualizer.render() chịu được frame rỗng, grayscale 2D và BGRA 4 kênh.
7. DevModeDashboard.start() thoát sạch & cleanup khi OpenCV không tạo được cửa sổ GUI.
8. bridge_server.main() thoát gọn với mã 1 khi cổng đã bị chiếm dụng.
9. ros2_bridge_node.main() thoát sạch với ExternalShutdownException / rclpy.try_shutdown().
"""
import importlib
import sys
import tempfile
import types
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import cv2
import numpy as np

PROTOTYPE_DIR = Path(__file__).resolve().parent.parent
if str(PROTOTYPE_DIR) not in sys.path:
    sys.path.insert(0, str(PROTOTYPE_DIR))

from src.audio.recorder import AudioRecorder
from src.audio.stt import SpeechToText
from src.pipeline import VoiceAgentPipeline
from src.rag.dialogue_manager import DialogueSessionManager
from src.ros import bridge_server
from src.vision.detector import ObjectDetector
from src.vision.hud_renderer import DevHUDVisualizer


class TestStartupResilience(unittest.TestCase):
    def test_1_ptt_recorder_survives_missing_microphone(self):
        rec = AudioRecorder()
        with patch("builtins.input", return_value=""), \
             patch("src.audio.recorder.sd.InputStream", side_effect=OSError("PortAudio device unavailable")):
            audio = rec.record_push_to_talk()
        self.assertIsInstance(audio, np.ndarray)
        self.assertEqual(audio.size, 0)

    def test_2_stt_survives_both_gpu_and_cpu_load_failure(self):
        with patch("src.audio.stt.WhisperModel", side_effect=RuntimeError("Offline model load failed")):
            stt = SpeechToText(model_name="small", device="cuda", compute_type="float16")
        self.assertIsNone(stt.model)
        res = stt.transcribe(np.ones(1600, dtype=np.float32))
        self.assertEqual(res["text"], "")
        self.assertEqual(res["duration_sec"], 0.1)

    def test_3_object_detector_survives_torch_import_error(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            dummy_weights = Path(tmpdir) / "yolov8n.pt"
            dummy_weights.write_bytes(b"stub")

            real_import = __import__

            def fake_import(name, globals=None, locals=None, fromlist=(), level=0):
                if name == "torch":
                    raise OSError("Simulated broken torch DLL")
                return real_import(name, globals, locals, fromlist, level)

            fake_yolo_cls = MagicMock(return_value=MagicMock())
            with patch("builtins.__import__", side_effect=fake_import), \
                 patch("src.vision.detector.YOLO", fake_yolo_cls):
                det = ObjectDetector(model_path=dummy_weights, device="0")
            self.assertTrue(det.is_ready)
            self.assertEqual(det.device, "cpu")

    def test_4_pipeline_disables_broken_vision_and_ros_gracefully(self):
        with tempfile.TemporaryDirectory(prefix="test_start4_") as td, \
             patch("src.pipeline.AudioRecorder"), \
             patch("src.pipeline.SpeechToText"), \
             patch("src.pipeline.VideoCaptureThread"), \
             patch("src.pipeline.ObjectDetector", side_effect=RuntimeError("YOLO crash")), \
             patch("src.pipeline.TextToSpeech"), \
             patch("src.pipeline.ROSBridgeClient"), \
             patch("src.pipeline.ROSBridgeMonitor") as mock_mon_cls, \
             patch("src.rag.retriever.get_embedding_model"), \
             patch("src.rag.retriever.Chroma"), \
             patch("src.rag.retriever.get_llm_model"):
            mock_mon_cls.return_value.start.side_effect = RuntimeError("Monitor start failure")
            pipe = VoiceAgentPipeline(
                record_mode="ptt",
                tts_enabled=False,
                vision_enabled=True,
                ros_enabled=True,
                auto_start_bridge=False,
                session_db_path=Path(td) / "sessions.sqlite3",
            )
            try:
                self.assertFalse(pipe.vision_enabled)
                self.assertIsNone(pipe.vision_mgr)
                self.assertIsNone(pipe.camera)
                self.assertFalse(pipe.ros_enabled)
                self.assertIsNone(pipe.ros_client)
                self.assertIsNone(pipe.ros_monitor)
            finally:
                pipe.cleanup()

    def test_5_dialogue_manager_recovers_from_corrupt_sqlite_file(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "corrupt_sessions.sqlite3"
            db_path.write_bytes(b"corrupt non-sqlite binary header")
            mgr = DialogueSessionManager(max_history_turns=3, db_path=db_path)
            try:
                sess = mgr.get_session(track_id=5)
                sess.add_turn("Hỏi thử", "Trả lời thử")
                mgr.save_session(sess)
                backups = list(Path(tmpdir).glob("corrupt_sessions.sqlite3.corrupt.*"))
                self.assertEqual(len(backups), 1)
                self.assertTrue(db_path.exists())
            finally:
                mgr.close()

    def test_6_hud_renderer_handles_empty_grayscale_and_bgra_frames(self):
        hud = DevHUDVisualizer(target_width=960, target_height=720)
        telemetry = {"status": "STANDBY", "fps": 12.0}
        for bad_frame in (
            np.array([], dtype=np.uint8),
            np.zeros((240, 320), dtype=np.uint8),
            np.zeros((240, 320, 4), dtype=np.uint8),
        ):
            out = hud.render(bad_frame, None, telemetry)
            self.assertEqual(out.shape, (720, 960, 3))

    def test_7_dev_mode_exits_cleanly_on_cv2_named_window_error(self):
        import dev_mode

        fake_pipe = MagicMock()
        fake_pipe.tts.is_speaking.return_value = False
        with patch("dev_mode.VoiceAgentPipeline", return_value=fake_pipe), \
             patch("dev_mode.cv2.namedWindow", side_effect=cv2.error("No GUI display")), \
             patch("dev_mode.cv2.destroyAllWindows"):
            dash = dev_mode.DevModeDashboard(tts_enabled=False, vision_enabled=False)
            dash.start()
        fake_pipe.cleanup.assert_called_once()

    def test_8_bridge_server_main_exits_cleanly_when_port_busy(self):
        with patch("sys.argv", ["bridge_server.py", "--host", "127.0.0.1", "--port", "8765"]), \
             patch("src.ros.bridge_server.web.run_app", side_effect=OSError(10048, "Address already in use")):
            with self.assertRaises(SystemExit) as ctx:
                bridge_server.main()
        self.assertEqual(ctx.exception.code, 1)

    def test_9_ros2_bridge_node_main_handles_external_shutdown_cleanly(self):
        class FakeExternalShutdown(Exception):
            pass

        rclpy_mod = types.ModuleType("rclpy")
        rclpy_exec = types.ModuleType("rclpy.executors")
        rclpy_exec.ExternalShutdownException = FakeExternalShutdown
        rclpy_node = types.ModuleType("rclpy.node")
        rclpy_node.Node = object
        rclpy_act = types.ModuleType("rclpy.action")
        rclpy_act.ActionClient = MagicMock()
        rclpy_qos = types.ModuleType("rclpy.qos")
        rclpy_qos.DurabilityPolicy = SimpleNamespace(TRANSIENT_LOCAL=1)
        rclpy_qos.QoSProfile = MagicMock()
        rclpy_qos.ReliabilityPolicy = SimpleNamespace(BEST_EFFORT=1)

        rclpy_mod.init = MagicMock()
        rclpy_mod.spin = MagicMock(side_effect=FakeExternalShutdown())
        rclpy_mod.try_shutdown = MagicMock()
        rclpy_mod.ok = MagicMock(return_value=False)

        fake_node = MagicMock()
        stubs = {
            "rclpy": rclpy_mod,
            "rclpy.executors": rclpy_exec,
            "rclpy.node": rclpy_node,
            "rclpy.action": rclpy_act,
            "rclpy.qos": rclpy_qos,
            "geometry_msgs": types.ModuleType("geometry_msgs"),
            "geometry_msgs.msg": SimpleNamespace(
                PoseWithCovarianceStamped=object, Twist=object, TwistStamped=object
            ),
            "nav_msgs": types.ModuleType("nav_msgs"),
            "nav_msgs.msg": SimpleNamespace(OccupancyGrid=object, Odometry=object),
            "sensor_msgs": types.ModuleType("sensor_msgs"),
            "sensor_msgs.msg": SimpleNamespace(BatteryState=object),
            "std_msgs": types.ModuleType("std_msgs"),
            "std_msgs.msg": SimpleNamespace(Bool=object),
            "nav2_msgs": types.ModuleType("nav2_msgs"),
            "nav2_msgs.action": SimpleNamespace(NavigateToPose=object),
        }

        sys.modules.pop("src.ros.ros2_bridge_node", None)
        try:
            with patch.dict(sys.modules, stubs):
                mod = importlib.import_module("src.ros.ros2_bridge_node")
                with patch.object(mod, "AIVoiceIPCBridgeNode", return_value=fake_node), \
                     patch("sys.argv", ["ros2_bridge_node.py"]):
                    mod.main()
            fake_node.shutdown.assert_called_once()
            fake_node.destroy_node.assert_called_once()
            rclpy_mod.try_shutdown.assert_called_once()
        finally:
            sys.modules.pop("src.ros.ros2_bridge_node", None)

    def test_10_pipeline_parallel_boot_cleans_up_sqlite_and_tts_on_rag_failure(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "boot_cleanup.sqlite3"
            with patch("src.pipeline.AudioRecorder"), \
                 patch("src.pipeline.SpeechToText"), \
                 patch("src.pipeline.AdministrativeRAG", side_effect=RuntimeError("RAG boot error")), \
                 patch("src.pipeline.TextToSpeech") as mock_tts_cls:
                with self.assertRaises(RuntimeError):
                    VoiceAgentPipeline(
                        record_mode="ptt",
                        tts_enabled=True,
                        vision_enabled=False,
                        ros_enabled=False,
                        session_db_path=db_path,
                    )
            mock_tts_cls.return_value.stop.assert_called_once()
            self.assertTrue(db_path.exists())


if __name__ == "__main__":
    unittest.main()
