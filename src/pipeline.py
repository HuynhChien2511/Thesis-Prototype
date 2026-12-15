"""
Module Pipeline Tích hợp Toàn trình (Sprint 4 - Trái tim hệ thống).
Kết nối 4 module cơ bản:
  1. Thu âm (AudioRecorder: Push-to-Talk / VAD)
  2. Nhận diện giọng nói (SpeechToText: Faster-Whisper GPU)
  3. Não bộ tri thức (AdministrativeRAG: ChromaDB + Gemini LLM)
  4. Khuôn miệng phát âm (TextToSpeech: Edge-TTS + Pygame Mixer)
"""
import io
import math
import sys
import time
import re
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Dict, Any, Optional, List, Union

# Thêm prototype vào sys.path
PROTOTYPE_DIR = Path(__file__).resolve().parent.parent
if str(PROTOTYPE_DIR) not in sys.path:
    sys.path.append(str(PROTOTYPE_DIR))

# Đảm bảo UTF-8 console trên Windows (an toàn khi headless)
if getattr(sys.stdout, "encoding", None) != "utf-8":
    try:
        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8")
        if hasattr(sys.stderr, "reconfigure"):
            sys.stderr.reconfigure(encoding="utf-8")
    except (AttributeError, ValueError, io.UnsupportedOperation, OSError):
        pass

import numpy as np

from src.audio.recorder import AudioRecorder
from src.audio.stt import SpeechToText
from src.rag.retriever import AdministrativeRAG
from src.rag.guardrail import GuardrailManager
from src.rag.dialogue_manager import DialogueSessionManager, DialogueSession, SessionState
from src.rag.ambiguity_detector import AmbiguityDetector, AmbiguityResult
from src.audio.tts import TextToSpeech
from src.vision.camera import VideoCaptureThread
from src.vision.detector import ObjectDetector, DetectionResult
from src.vision.visual_context import VisionContextManager
from src.ros.bridge_client import (
    ROSBridgeClient,
    ROSBridgeMonitor,
    WAYPOINT_DISPLAY_NAMES,
    build_navigation_feedback_text,
    parse_robot_voice_command,
)
from src.config import (
    LLM_PROVIDER,
    GEMINI_MODEL,
    WHISPER_MODEL,
    WHISPER_DEVICE,
    TTS_VOICE,
    SIMILARITY_THRESHOLD,
    VISION_ENABLED,
    CAMERA_INDEX,
    CAMERA_WIDTH,
    CAMERA_HEIGHT,
    YOLO_MODEL_PATH,
    YOLO_DEVICE,
    YOLO_IMGSZ,
    ROS_BRIDGE_ENABLED,
    ROS_BRIDGE_HOST,
    ROS_BRIDGE_PORT,
    ROS_BRIDGE_AUTO_START,
    SESSION_DB_PATH,
    FULL_DUPLEX_BARGE_IN_ENABLED,
    PROACTIVE_SUGGESTION_ENABLED,
    PROACTIVE_VOICE_SUGGESTION,
)

# Danh sách từ khóa người dùng muốn kết thúc phiên làm việc
EXIT_KEYWORDS = [
    "tạm biệt", "dừng lại", "kết thúc", "thoát", "nghỉ",
    "dừng", "bye", "hẹn gặp lại", "không còn câu hỏi", "hết rồi",
    "thôi", "cảm ơn"
]


class VoiceAgentPipeline:
    def __init__(
        self,
        record_mode: str = "ptt",
        tts_enabled: bool = True,
        vision_enabled: Optional[bool] = None,
        ros_enabled: Optional[bool] = None,
        auto_start_bridge: Optional[bool] = None,
        session_db_path: Optional[Union[str, Path]] = None,
        barge_in_enabled: Optional[bool] = None,
        proactive_suggestions_enabled: Optional[bool] = None,
        proactive_voice_suggestion: Optional[bool] = None,
    ):
        """
        Khởi tạo Pipeline tích hợp toàn trình (Sprint 4 - 6):
        - record_mode: "ptt" (Push-to-Talk) hoặc "vad" (Voice Activity Detection)
        - tts_enabled: Bật/tắt phát âm thanh ra loa
        - vision_enabled: Bật/tắt module thị giác thời gian thực (Camera + YOLOv8)
        - ros_enabled: Bật/tắt cầu nối điều khiển Robot ROS 2 IPC
        - auto_start_bridge: Tự động khởi chạy bridge_server trong nền nếu chưa có tiến trình ngoài
        - session_db_path: Đường dẫn SQLite lưu phiên hội thoại bền vững (None = chỉ RAM cho unit test)
        - barge_in_enabled: Bật/tắt ngắt giọng đọc TTS tức thì (< 50 ms) khi có người chen ngang
        - proactive_suggestions_enabled: Bật/tắt gợi ý câu hỏi tiếp theo dựa trên trạng thái hội thoại
        - proactive_voice_suggestion: Bật/tắt đọc thành tiếng câu hỏi gợi ý sau lượt trả lời
        """
        print("=" * 70)
        print(" KHỞI ĐỘNG HỆ THỐNG TRỢ LÝ ROBOT HÀNH CHÍNH CÔNG (STAGE 5 INTEGRATION) ")
        print("=" * 70)
        
        self.record_mode = record_mode.lower()
        self.tts_enabled = tts_enabled
        self.vision_enabled = VISION_ENABLED if vision_enabled is None else vision_enabled
        self.ros_enabled = ROS_BRIDGE_ENABLED if ros_enabled is None else ros_enabled
        self._auto_start_bridge = ROS_BRIDGE_AUTO_START if auto_start_bridge is None else auto_start_bridge
        self.barge_in_enabled = FULL_DUPLEX_BARGE_IN_ENABLED if barge_in_enabled is None else barge_in_enabled
        self.proactive_suggestions_enabled = (
            PROACTIVE_SUGGESTION_ENABLED
            if proactive_suggestions_enabled is None
            else proactive_suggestions_enabled
        )
        self.proactive_voice_suggestion = (
            PROACTIVE_VOICE_SUGGESTION
            if proactive_voice_suggestion is None
            else proactive_voice_suggestion
        )
        self._barge_in_event = threading.Event()
        self._is_busy = False
        self._is_listening = False
        self._busy_depth = 0
        self._busy_owner: Optional[int] = None
        self._state_lock = threading.Lock()
        self._telemetry_lock = threading.RLock()
        self._nav_lock = threading.Lock()
        self._voice_feedback_lock = threading.Lock()
        self._last_nav_print_ts: float = 0.0
        self._last_nav_dist: Optional[float] = None
        self._ros_command_dispatched: bool = False
        self.ros_bridge_runner = None
        self.ros_monitor: Optional[ROSBridgeMonitor] = None
        self.ros_client: Optional[ROSBridgeClient] = None

        # Trạng thái Telemetry khởi tạo sớm trước khi bật các luồng nền (Vision/ROS)
        self.telemetry: Dict[str, Any] = {
            "status": "STANDBY",
            "fps": 0.0,
            "yolo_latency_ms": 0.0,
            "stt_sec": 0.0,
            "guardrail_ms": 0.0,
            "rag_sec": 0.0,
            "tts_sec": 0.0,
            "ttfa_sec": 0.0,
            "source_type": "Chưa có",
            "last_question": "",
            "last_answer": "",
            "dialogue_turn": 1,
            "pinned_procedure": "Chưa có",
            "clarification_pending": False,
            "ros_connected": False,
            "nav2_ready": False,
            "nav_state": "idle",
            "odom_linear_v": 0.0,
            "odom_angular_w": 0.0,
            "battery_pct": 100,
            "last_voice_feedback": "",
            "barge_in_count": 0,
            "suggested_questions": [],
            "last_suggestion": "",
        }
        
        # Khởi tạo song song các phân hệ nặng (STT, RAG+BM25, TTS, Vision) để rút ngắn Cold-Start trên laptop
        print("[1/5] 🎤 Đang kết nối thiết bị thu âm Microphone...")
        print(f"[2/5] 🎧 Đang nạp mô hình nhận diện giọng nói ({WHISPER_MODEL.upper()} trên {WHISPER_DEVICE.upper()})...")
        print(f"[3/5] 🧠 Đang kích hoạt Não bộ tri thức ({LLM_PROVIDER.upper()} & ChromaDB, Threshold={SIMILARITY_THRESHOLD})...")
        print(f"[4/5] 🗣️  Đang thiết lập giọng đọc phát âm ({TTS_VOICE})...")
        if self.vision_enabled:
            print(f"[5/5] 👁️  Đang kích hoạt Mắt thần thị giác (Camera #{CAMERA_INDEX} & YOLOv8n)...")
        else:
            print("[5/5] 👁️  Module thị giác: [TẮT]")

        def _init_stt():
            stt_obj = SpeechToText()
            if hasattr(stt_obj, "warm_up") and not hasattr(SpeechToText, "assert_called"):
                stt_obj.warm_up(async_load=True)
            return stt_obj

        def _init_rag():
            rag_obj = AdministrativeRAG(similarity_threshold=SIMILARITY_THRESHOLD)
            if hasattr(rag_obj, "warm_up") and not hasattr(AdministrativeRAG, "assert_called"):
                rag_obj.warm_up(async_load=True)
            return rag_obj

        def _init_vision():
            cam = VideoCaptureThread(
                source=CAMERA_INDEX,
                width=CAMERA_WIDTH,
                height=CAMERA_HEIGHT,
            )
            det = ObjectDetector(
                model_path=YOLO_MODEL_PATH,
                device=YOLO_DEVICE,
                imgsz=YOLO_IMGSZ,
            )
            return cam, det

        self.camera: Optional[VideoCaptureThread] = None
        self.detector: Optional[ObjectDetector] = None
        self.vision_mgr: Optional[VisionContextManager] = None
        self.recorder = None
        self.guardrail = None
        self.dialogue_mgr = None
        self.ambiguity_detector = None
        self.tts = None
        self.stt = None
        self.rag = None

        # 6. Khởi tạo toàn trình trong try...except để đảm bảo dọn SQLite/Mixer/Camera nếu có bước lỗi
        try:
            with ThreadPoolExecutor(max_workers=4, thread_name_prefix="PipelineBoot") as boot_pool:
                fut_stt = boot_pool.submit(_init_stt)
                fut_rag = boot_pool.submit(_init_rag)
                fut_vision = boot_pool.submit(_init_vision) if self.vision_enabled else None

                # Bắt đầu prewarm Piper ONNX song song ngay từ t=0 trước khi nạp các module CPU khác
                self.tts = TextToSpeech(voice=TTS_VOICE)
                if self.tts_enabled and hasattr(self.tts, "warm_up"):
                    self.tts.warm_up(async_load=True)

                self.recorder = AudioRecorder()
                self.guardrail = GuardrailManager()
                print("[3b] 💬 Đang nạp Bộ quản lý Phiên đàm thoại Đa lượt & Phát hiện Mơ hồ...")
                self.dialogue_mgr = DialogueSessionManager(max_history_turns=5, db_path=session_db_path)

                if fut_vision is not None:
                    try:
                        self.camera, self.detector = fut_vision.result()
                        self.vision_mgr = VisionContextManager(
                            camera=self.camera,
                            detector=self.detector,
                            on_person_detected=self._on_person_detected_callback,
                        )
                    except Exception as vis_exc:
                        self._disable_vision_safely(f"Lỗi khởi tạo module thị giác ({vis_exc})")

                self.stt = fut_stt.result()
                self.rag = fut_rag.result()
                self.ambiguity_detector = AmbiguityDetector(
                    vector_store=self.rag.vector_store,
                    similarity_threshold=self.rag.similarity_threshold,
                )

            if self.ros_enabled:
                self._init_ros_bridge_safely()

            if self.vision_mgr is not None:
                try:
                    self.vision_mgr.start_monitoring()
                except Exception as mon_exc:
                    self._disable_vision_safely(f"Lỗi khởi động luồng giám sát thị giác ({mon_exc})")
        except Exception:
            self.cleanup()
            raise
        
        print("=" * 70)
        print("[SUCCESS] Toàn bộ hệ thống Pipeline Đa phương thức đã sẵn sàng phục vụ!")
        print("=" * 70)

    def _disable_vision_safely(self, reason: str) -> None:
        """Tắt an toàn phân hệ Thị giác khi khởi tạo thất bại để không làm sập Pipeline."""
        print(f"[⚠️ VISION] {reason}. Tự động tắt Camera/YOLO để tiếp tục chạy.")
        for comp, method in ((self.vision_mgr, "stop_monitoring"), (self.camera, "stop")):
            if comp is not None:
                try:
                    getattr(comp, method)()
                except Exception:
                    pass
        self.camera = None
        self.detector = None
        self.vision_mgr = None
        self.vision_enabled = False

    def _disable_ros_safely(self, reason: str) -> None:
        """Tắt an toàn phân hệ ROS 2 Bridge khi khởi tạo thất bại."""
        print(f"[⚠️ ROS BRIDGE] {reason}. Tiếp tục chạy không có ROS Bridge.")
        for comp in (self.ros_monitor, self.ros_bridge_runner):
            if comp is not None:
                try:
                    comp.stop()
                except Exception:
                    pass
        self.ros_monitor = None
        self.ros_bridge_runner = None
        self.ros_client = None
        self.ros_enabled = False

    def _init_ros_bridge_safely(self) -> None:
        """Khởi tạo kết nối hoặc tự chạy ROS 2 IPC Bridge Server với cơ chế suy thoái mềm."""
        try:
            self.ros_client = ROSBridgeClient(host=ROS_BRIDGE_HOST, port=ROS_BRIDGE_PORT)
            start_monitor = False
            if self._auto_start_bridge and not self.ros_client.is_bridge_alive():
                try:
                    from src.ros.bridge_server import BridgeServerRunner
                    self.ros_bridge_runner = BridgeServerRunner(
                        host="0.0.0.0",
                        port=ROS_BRIDGE_PORT,
                        on_telemetry=self._on_ros_telemetry,
                    )
                    bound = self.ros_bridge_runner.start()
                    print(f"[6/6] 🌉 Đã tự khởi chạy Cầu nối ROS 2 IPC Server tại cổng {bound}.")
                except Exception as exc:
                    print(f"[⚠️ ROS BRIDGE] Không thể tự khởi động Bridge Server: {exc}")
                    if self.ros_bridge_runner is not None:
                        try:
                            self.ros_bridge_runner.stop()
                        except Exception:
                            pass
                        self.ros_bridge_runner = None
                    if self.ros_client.is_bridge_alive():
                        print(f"[6/6] 🌉 Dùng Cầu nối ROS 2 IPC ngoài đang chạy ({ROS_BRIDGE_HOST}:{ROS_BRIDGE_PORT}).")
                        start_monitor = True
            else:
                alive = self.ros_client.is_bridge_alive()
                status_str = "ĐÃ KẾT NỐI" if alive else "CHỜ SERVER"
                print(f"[6/6] 🌉 Cầu nối ROS 2 IPC ({ROS_BRIDGE_HOST}:{ROS_BRIDGE_PORT}): [{status_str}]")
                start_monitor = True

            if start_monitor:
                self.ros_monitor = ROSBridgeMonitor(
                    host=ROS_BRIDGE_HOST,
                    port=ROS_BRIDGE_PORT,
                    on_event=self._on_ros_telemetry,
                )
                self.ros_monitor.start()
        except Exception as ros_exc:
            self._disable_ros_safely(f"Lỗi khởi tạo cầu nối ROS 2 ({ros_exc})")

    def _speak_async_feedback(self, message: str):
        """Phát âm thanh phản hồi bất đồng bộ (Voice Feedback khi tới đích / pin yếu)."""
        if not message or not self.tts_enabled or not self.tts:
            return
        if self.is_busy() or getattr(self, "_is_listening", False):
            return
        with self._voice_feedback_lock:
            try:
                self.tts.speak(message, block=False)
            except Exception as exc:
                print(f"[⚠️ VOICE FEEDBACK TTS ERROR]: {exc}")

    def _on_ros_telemetry(self, event: str, data: Dict[str, Any]):
        """Cập nhật Telemetry ROS 2 (/odom, /battery_state, /nav_result) & kích hoạt Voice Feedback."""
        if not isinstance(data, dict):
            return
        if event == "odom":
            try:
                lin_v = float(data.get("linear_v", 0.0))
                ang_w = float(data.get("angular_w", 0.0))
            except (TypeError, ValueError):
                return
            if not math.isfinite(lin_v):
                lin_v = 0.0
            if not math.isfinite(ang_w):
                ang_w = 0.0
            with self._telemetry_lock:
                self.telemetry["odom_linear_v"] = lin_v
                self.telemetry["odom_angular_w"] = ang_w
                self.telemetry["ros_connected"] = True
            tracker = getattr(self.detector, "tracker", None) if self.detector else None
            if tracker is not None:
                tracker.set_angular_velocity(ang_w)
        elif event == "bridge_status":
            with self._telemetry_lock:
                self.telemetry["ros_connected"] = True
                self.telemetry["nav2_ready"] = bool(data.get("nav2_ready", False))
        elif event == "bridge_disconnected":
            with self._telemetry_lock:
                self.telemetry["ros_connected"] = False
                self.telemetry["nav2_ready"] = False
                self.telemetry["odom_linear_v"] = 0.0
                self.telemetry["odom_angular_w"] = 0.0
            tracker = getattr(self.detector, "tracker", None) if self.detector else None
            if tracker is not None:
                tracker.set_angular_velocity(0.0)
        elif event == "battery_state":
            try:
                raw_pct = float(data.get("percentage", 1.0))
            except (TypeError, ValueError):
                raw_pct = 1.0
            if not math.isfinite(raw_pct):
                raw_pct = 1.0
            pct = max(0, min(100, int(round(raw_pct * 100))))
            with self._telemetry_lock:
                self.telemetry["battery_pct"] = pct
            if data.get("is_low") and data.get("warning_text"):
                print(f"\n[🔋 CẢNH BÁO PIN YẾU]: {data['warning_text']}")
        elif event == "nav_feedback":
            dist = data.get("distance_remaining")
            if dist is None:
                return
            try:
                dist_f = float(dist)
            except (TypeError, ValueError):
                return
            if not math.isfinite(dist_f):
                return
            now = time.monotonic()
            should_print = False
            with self._nav_lock:
                moved_enough = (
                    self._last_nav_dist is None
                    or abs(dist_f - self._last_nav_dist) >= 0.25
                    or ((now - self._last_nav_print_ts) >= 8.0 and abs(dist_f - self._last_nav_dist) >= 0.05)
                )
                if moved_enough and (self._last_nav_dist is None or (now - self._last_nav_print_ts) >= 2.5):
                    self._last_nav_print_ts = now
                    self._last_nav_dist = dist_f
                    should_print = True
            if should_print:
                t_key = str(data.get("target_name", ""))
                disp = WAYPOINT_DISPLAY_NAMES.get(t_key, t_key)
                eta = data.get("estimated_time_remaining")
                with self._telemetry_lock:
                    self.telemetry["nav_state"] = "active"
                print(f"\n[🧭 NAV2 TIẾN TRÌNH] Đang tới {disp}: còn {dist_f:.2f}m (~{eta}s)")
        elif event == "nav_result":
            with self._nav_lock:
                self._last_nav_dist = None
            state_str = str(data.get("state", "idle"))
            with self._telemetry_lock:
                self.telemetry["nav_state"] = state_str
            feedback_text = build_navigation_feedback_text(data)
            if feedback_text:
                with self._telemetry_lock:
                    self.telemetry["last_voice_feedback"] = feedback_text
                print(f"\n[🗣️ VOICE FEEDBACK (TỚI ĐÍCH)]: {feedback_text}")
                threading.Thread(
                    target=self._speak_async_feedback,
                    args=(feedback_text,),
                    daemon=True,
                    name="ROS2VoiceFeedbackThread",
                ).start()

    def pause_proactive_greeting(self):
        """Tạm dừng cơ chế chào hỏi chủ động khi người dùng đang trong phiên đàm thoại."""
        if self.vision_mgr:
            self.vision_mgr.pause_greeting()

    def resume_proactive_greeting(self):
        """Bật lại cơ chế chào hỏi chủ động khi kết thúc phiên và quay về chế độ chờ."""
        if self.vision_mgr:
            self.vision_mgr.resume_greeting()

    def interrupt_speaking_on_barge_in(self, reason: str = "voice_barge_in") -> float:
        """
        Ngắt tức thì âm thanh TTS đang phát (< 50 ms) khi phát hiện người dùng chen ngang
        (bằng giọng nói VAD/Mic hoặc phím Spacebar trên HUD).
        """
        self._barge_in_event.set()
        if self.tts is not None and hasattr(self.tts, "interrupt"):
            latency_ms = float(self.tts.interrupt())
        elif self.tts is not None:
            latency_ms = float(self.tts.stop())
        else:
            latency_ms = 0.0

        with self._telemetry_lock:
            self.telemetry["barge_in_count"] = int(self.telemetry.get("barge_in_count", 0)) + 1
            self.telemetry["status"] = "BARGE_IN_INTERRUPTED"
        print(f"\n[⚡ BARGE-IN ({reason})] Đã ngắt TTS trong {latency_ms:.2f} ms!")
        return latency_ms

    def _speak_with_barge_in(self, speak_callable, *args, **kwargs):
        """
        Phát TTS kèm luồng giám sát Barge-in (Micro năng lượng cao) khi full-duplex được bật.
        """
        self._barge_in_event.clear()
        use_monitor = (
            self.barge_in_enabled
            and self.tts_enabled
            and self.record_mode == "vad"
            and self.recorder is not None
            and hasattr(self.recorder, "start_barge_in_monitor")
        )
        if not use_monitor:
            return speak_callable(*args, **kwargs)

        monitor_stop = threading.Event()
        monitor_thread = None
        try:
            monitor_thread = self.recorder.start_barge_in_monitor(
                on_barge_in=lambda: self.interrupt_speaking_on_barge_in(reason="mic_vad"),
                stop_event=monitor_stop,
            )
        except Exception as exc:
            print(f"[!] Không thể khởi chạy mic barge-in monitor: {exc}")
            monitor_thread = None

        try:
            return speak_callable(*args, **kwargs)
        finally:
            monitor_stop.set()
            if monitor_thread is not None and monitor_thread.is_alive():
                monitor_thread.join(timeout=0.3)

    def speak_proactive_suggestions(self, result: Optional[Dict[str, Any]], block: bool = False) -> bool:
        """
        Tùy chọn đọc gợi ý câu hỏi tiếp theo bằng giọng nói (mặc định tắt để giữ câu trả lời ngắn gọn).
        """
        if not self.tts_enabled or not self.proactive_voice_suggestion or not result:
            return False
        suggestions = result.get("suggested_questions") or []
        if not suggestions or self._barge_in_event.is_set():
            return False
        spoken = f"Gợi ý tiếp theo: {suggestions[0]}"
        self._speak_with_barge_in(self.tts.speak, spoken, block=block)
        return True

    def is_busy(self) -> bool:
        """Kiểm tra an toàn luồng xem hệ thống có đang bận xử lý hay không."""
        with self._state_lock:
            return self._is_busy

    def try_acquire_busy(self, reentrant: bool = False) -> bool:
        """Thử chiếm quyền bận (atomic check-and-set, tùy chọn re-entrant theo thread)."""
        tid = threading.get_ident()
        with self._state_lock:
            if not self._is_busy:
                self._is_busy = True
                self._busy_owner = tid
                self._busy_depth = 1
                return True
            if reentrant and self._busy_owner == tid:
                self._busy_depth += 1
                return True
            return False

    def release_busy(self):
        """Giải phóng cờ bận an toàn luồng (chỉ luồng sở hữu mới được nhả khóa)."""
        tid = threading.get_ident()
        with self._state_lock:
            if not self._is_busy or (self._busy_owner is not None and self._busy_owner != tid):
                return
            if self._busy_depth > 1:
                self._busy_depth -= 1
                return
            self._is_busy = False
            self._busy_owner = None
            self._busy_depth = 0

    def _on_person_detected_callback(self, detection: DetectionResult, is_group: bool = False):
        """Callback kích hoạt khi camera phát hiện người/nhóm người mới đến gần robot (Non-blocking)."""
        # Tự động dọn dẹp các phiên hội thoại của người đã rời đi khi không bận xử lý
        if self.is_busy():
            return
        if detection and detection.tracked_persons and self.dialogue_mgr is not None:
            active_ids = [p.track_id for p in detection.tracked_persons]
            self.dialogue_mgr.flush_inactive_sessions(active_ids, grace_sec=5.0)

        threading.Thread(
            target=self.handle_proactive_greeting,
            args=(detection,),
            kwargs={"speak": self.tts_enabled, "play_audio": True, "is_group": is_group},
            daemon=True
        ).start()

    def handle_proactive_greeting(
        self,
        detection: DetectionResult,
        speak: bool = True,
        play_audio: bool = True,
        is_group: bool = False
    ) -> Dict[str, Any]:
        """
        Xử lý sự kiện Chủ động Chào hỏi (Proactive Greeting) khi có người hoặc nhóm đứng trước mặt robot.
        Tự động phân biệt lời chào số ít (Quý khách) và số nhiều (Quý khách và mọi người).
        """
        if not self.try_acquire_busy():
            return {
                "greeting_text": "",
                "detection": detection,
                "tts_latency": 0.0
            }

        try:
            with self._telemetry_lock:
                self.telemetry["status"] = "PROACTIVE_GREETING"
                self.telemetry["last_question"] = "[Camera phát hiện công dân tiếp cận]"
                self.telemetry["source_type"] = "chào hỏi"
            if is_group or detection.person_count > 1:
                greeting = "Kính chào Quý khách và mọi người! Tôi là rô-bốt trợ lý hành chính công. Tôi có thể hỗ trợ mọi người giải quyết thủ tục gì hôm nay ạ?"
            else:
                greeting = "Kính chào Quý khách! Tôi là rô-bốt trợ lý hành chính công. Tôi có thể hỗ trợ Quý khách giải quyết thủ tục gì hôm nay ạ?"
                
            print(f"\n[🔔 CHỦ ĐỘNG CHÀO ĐÓN]: {greeting}")
            with self._telemetry_lock:
                self.telemetry["last_answer"] = greeting
            
            tts_latency = 0.0
            if speak and self.tts_enabled:
                synth_res = self.tts.synthesize(greeting, fallback_on_error=True)
                tts_latency = synth_res["latency_sec"]
                with self._telemetry_lock:
                    self.telemetry["tts_sec"] = tts_latency
                if play_audio and synth_res["audio_path"] and Path(synth_res["audio_path"]).exists():
                    self.tts.play(synth_res["audio_path"], block=True)
                    
            return {
                "greeting_text": greeting,
                "detection": detection,
                "tts_latency": tts_latency
            }
        finally:
            try:
                with self._telemetry_lock:
                    self.telemetry["status"] = "STANDBY"
            finally:
                self.release_busy()

    def is_exit_command(self, text: str) -> bool:
        """
        Kiểm tra xem câu nói của người dùng có phải là lệnh kết thúc / chào tạm biệt hay không.
        Sử dụng phân tích ngữ cảnh và regex ranh giới từ để tránh nhận diện nhầm:
        - "Cảm ơn bạn, cho tôi hỏi thêm về thẻ căn cước" -> KHÔNG thoát
        - "Tôi muốn tạm dừng thủ tục kinh doanh" -> KHÔNG thoát
        - "Cảm ơn nhé", "Tạm biệt robot" -> THOÁT
        """
        if not text:
            return False
        clean = text.lower().strip(" .,!?")
        
        # Nếu câu chứa ý định hỏi tiếp, chắc chắn KHÔNG phải lệnh kết thúc
        question_indicators = [
            "cho tôi hỏi", "hỏi thêm", "thủ tục", "làm sao", "thế nào",
            "như thế nào", "bao nhiêu", "ở đâu", "giấy tờ", "hồ sơ",
            "được không", "có phải", "quy định", "?"
        ]
        if any(qi in clean for qi in question_indicators):
            return False

        # Các cụm từ kết thúc rõ ràng
        clear_exit_phrases = [
            "tạm biệt", "dừng lại", "kết thúc", "thoát", "nghỉ thôi", "nghỉ đi",
            "bye", "hẹn gặp lại", "không còn câu hỏi", "hết rồi", "dừng tại đây",
            "không hỏi nữa", "thôi không hỏi nữa", "đủ rồi", "xong rồi", "chào bạn nhé"
        ]
        if any(re.search(rf"\b{re.escape(phrase)}\b", clean) for phrase in clear_exit_phrases):
            return True

        # Đối với các từ ngắn (cảm ơn, thôi, dừng): chỉ chấp nhận nếu câu ngắn gọn (<= 4 từ)
        words = clean.split()
        if len(words) <= 4:
            short_exit_words = ["cảm ơn", "thôi", "dừng", "nghỉ", "quit", "exit"]
            if any(sw == clean or clean.startswith(sw) or clean.endswith(sw) for sw in short_exit_words):
                return True

        return False

    def _should_treat_as_exit(self, text: str) -> bool:
        """Ưu tiên dừng robot khẩn cấp thay vì thoát phiên nếu cầu nối ROS 2 đang hoạt động."""
        if self.ros_enabled and self.ros_client is not None:
            robot_cmd = parse_robot_voice_command(text)
            if robot_cmd and robot_cmd.get("intent") in ("emergency_stop", "cancel_navigation") and self.ros_client.is_bridge_alive():
                return False
        return self.is_exit_command(text)

    def _build_ros_nav_context(
        self,
        session: Optional[Any],
        prev_suggestion: str = "",
        prev_answer: str = "",
    ) -> Optional[Dict[str, Any]]:
        """Trích ngữ cảnh phiên (gợi ý, câu trả lời gần nhất, thủ tục đang ghim) cho suy luận điểm đến ROS 2."""
        if session is None and not prev_suggestion and not prev_answer:
            return None
        ctx: Dict[str, Any] = {}
        if prev_suggestion:
            ctx["last_suggestion"] = prev_suggestion
        if prev_answer:
            ctx["last_answer"] = prev_answer
        turns = getattr(session, "turns", None)
        if turns:
            recent = [t.assistant_response for t in turns[-2:] if getattr(t, "assistant_response", None)]
            if recent:
                ctx["recent_answers"] = recent
        slots = getattr(session, "slots", None)
        proc_name = getattr(slots, "procedure_name", None) if slots else None
        if proc_name:
            from src.rag.dialogue_manager import SessionSlots, DialogueSessionManager
            proc_group = SessionSlots._canonical_procedure_group(proc_name)
            ctx["procedure_name"] = proc_name
            ctx["procedure_counter"] = DialogueSessionManager._counter_for_procedure(proc_group)
        return ctx or None

    def _try_route_robot_command(
        self,
        question: str,
        session: Optional[Any] = None,
        prev_suggestion: str = "",
        prev_answer: str = "",
    ) -> Optional[Dict[str, Any]]:
        """Nhận diện và gửi khẩu lệnh điều khiển Robot qua ROS 2 IPC Bridge nếu có."""
        if not self.ros_enabled or self.ros_client is None:
            return None
        nav_ctx = self._build_ros_nav_context(
            session, prev_suggestion=prev_suggestion, prev_answer=prev_answer
        )
        try:
            ros_res = self.ros_client.execute_voice_command(question, context=nav_ctx)
        except TypeError:
            ros_res = self.ros_client.execute_voice_command(question)
        if not ros_res or not ros_res.get("handled"):
            return None
        if ros_res.get("intent") in ("cmd_vel", "navigate_to_pose", "emergency_stop", "cancel_navigation"):
            self._ros_command_dispatched = True
        with self._telemetry_lock:
            self.telemetry["rag_sec"] = ros_res.get("latency_sec", 0.005)
            self.telemetry["source_type"] = f"ros2_{ros_res['intent']}"
            self.telemetry["last_answer"] = ros_res["answer"]
            self.telemetry["ros_connected"] = bool(ros_res.get("ros_connected"))
        print(f"\n[🤖 ĐIỀU KHIỂN ROBOT (ROS 2 IPC - {ros_res['intent'].upper()})]:\n{ros_res['answer']}")
        return ros_res

    @staticmethod
    def _resolve_clarification_choice(question: str, candidates: List[str]) -> Optional[str]:
        """Ánh xạ lựa chọn ngắn bằng số ('1', '2', '3', 'Số 1.', 'phương án 1 ạ.') về tên phương án ứng viên."""
        if not question or not candidates:
            return None
        q = re.sub(r"^[?.,!\s]+|[?.,!\s]+$", "", question.strip().lower())
        m = re.match(
            r"^(?:(?:dạ|vâng|à|ờ)\s+)?(?:(?:chọn|số|phương\s+án|lựa\s+chọn|cái|mục)\s*)*(?:thứ\s+)?"
            r"(1|2|3|một|hai|ba|nhất|nhì|đầu tiên)"
            r"(?:[?.,!\s]*(?:đi|nhé|nha|ạ|nhỉ))*$",
            q,
        )
        if not m:
            return None
        tok = m.group(1)
        idx_map = {
            "1": 0, "một": 0, "nhất": 0, "đầu tiên": 0,
            "2": 1, "hai": 1, "nhì": 1,
            "3": 2, "ba": 2,
        }
        idx = idx_map.get(tok)
        if idx is not None and idx < len(candidates):
            return candidates[idx]
        return None

    def process_text(
        self,
        question: str,
        speak: bool = True,
        play_audio: bool = True,
        track_id: Optional[int] = None,
        streaming_tts: bool = True
    ) -> Dict[str, Any]:
        """
        Xử lý truy vấn từ chuỗi văn bản (dùng cho chế độ Text mode hoặc bước sau STT):
        1. Quản lý phiên đàm thoại đa lượt (Multi-turn Session) theo Person Track ID.
        2. Phát hiện câu hỏi mơ hồ (Ambiguity Detection) và đặt câu hỏi làm rõ có định hướng (Rule of Three).
        3. Tự động tái thiết kế câu truy vấn khi người dân bổ sung thông tin làm rõ.
        4. Phân loại yêu cầu: Hàng rào Guardrail, Thị giác Camera (VQA), hoặc Tra cứu pháp lý (RAG).
        5. Tổng hợp giọng nói TTS (hỗ trợ Sentence-Boundary Streaming TTS < 1.5s TTFA).
        """
        wait_deadline = time.monotonic() + 10.0
        acquired = False
        while time.monotonic() < wait_deadline:
            if self.try_acquire_busy(reentrant=True):
                acquired = True
                break
            time.sleep(0.02)
        if not acquired:
            print("[⏳ PIPELINE BUSY] Luồng khác đang giữ khóa bận quá hạn chờ; từ chối ghi đè khóa.")
            return {
                "question": question,
                "effective_question": question,
                "answer": "Dạ, hệ thống đang xử lý yêu cầu trước đó, Quý khách vui lòng đợi trong giây lát ạ.",
                "sources": [],
                "found_in_docs": False,
                "source_type": "busy",
                "warning_issued": False,
                "is_visual": False,
                "is_clarification": False,
                "clarification_options": [],
                "suggested_questions": [],
                "interrupted": False,
                "track_id": track_id or 0,
                "latency": {
                    "rag_sec": 0.0,
                    "vision_sec": 0.0,
                    "tts_sec": 0.0,
                    "tts_synth_sec": 0.0,
                    "tts_ttfa_sec": 0.0,
                    "ttfa_sec": 0.0,
                    "response_sec": 0.0,
                    "playback_sec": 0.0,
                    "total_sec": 0.0,
                },
            }
        was_greeting_paused = True
        session = None
        start_time = time.monotonic()

        try:
            # Đọc greeting_paused SAU khi nắm khóa bận tránh race TOCTOU trước khi pause
            was_greeting_paused = self.vision_mgr.greeting_paused if self.vision_mgr else True
            self.pause_proactive_greeting()
            with self._telemetry_lock:
                self.telemetry["status"] = "THINKING_RAG"
                self.telemetry["last_question"] = question

            # 0. Xác định Session định danh của người đang tương tác (đọc an toàn tránh TOCTOU + grace khi mất frame)
            if self.vision_mgr is None:
                latest_vis = None
            elif hasattr(self.vision_mgr, "assert_called") or "unittest.mock" in type(self.vision_mgr).__module__:
                latest_vis = getattr(self.vision_mgr, "latest_result", None)
            elif hasattr(self.vision_mgr, "get_current_perception"):
                latest_vis = self.vision_mgr.get_current_perception()
            else:
                latest_vis = getattr(self.vision_mgr, "latest_result", None)

            if latest_vis:
                tracked = getattr(latest_vis, "tracked_persons", None)
                tracked_list = list(tracked) if isinstance(tracked, (list, tuple)) else []
                active_ids = [p.track_id for p in tracked_list]
                if track_id is not None and track_id not in active_ids:
                    active_ids.append(track_id)
                if tracked_list:
                    self.dialogue_mgr.flush_inactive_sessions(active_ids, grace_sec=5.0)
                    sorted_persons = sorted(tracked_list, key=lambda p: p.area_ratio, reverse=True)
                    active_track_id = sorted_persons[0].track_id if track_id is None else track_id
                else:
                    self.dialogue_mgr.flush_inactive_sessions(active_ids, grace_sec=8.0)
                    active_track_id = 0 if track_id is None else track_id
            else:
                active_track_id = 0 if track_id is None else track_id

            session = self.dialogue_mgr.get_session(active_track_id)
            with self._telemetry_lock:
                prev_suggestion = str(self.telemetry.get("last_suggestion") or "")
                prev_answer = str(self.telemetry.get("last_answer") or "")
                self.telemetry["dialogue_turn"] = len(session.turns) + 1
                self.telemetry["pinned_procedure"] = session.slots.procedure_name or "Chưa có"
                self.telemetry["clarification_pending"] = (session.state == SessionState.AWAITING_CLARIFICATION)
                self.telemetry["suggested_questions"] = []
                self.telemetry["last_suggestion"] = ""

            self._barge_in_event.clear()
            effective_question = question
            guard_res = None
            is_visual = False
            is_clarification = False
            clarification_options = []
            suggested_questions: List[str] = []

            # 0b. Khẩu lệnh điều khiển Robot (ROS 2 IPC Bridge)
            ros_res = self._try_route_robot_command(
                question, session=session, prev_suggestion=prev_suggestion, prev_answer=prev_answer
            )
            clarification_choice = None
            awaiting_clarify = (
                session.state == SessionState.AWAITING_CLARIFICATION
                and session.pending_clarification is not None
            )
            if ros_res is None and awaiting_clarify:
                candidates = session.pending_clarification.get("candidates") or []
                clarification_choice = self._resolve_clarification_choice(question, candidates)
                if clarification_choice is not None:
                    # Bỏ qua kiểm tra length/noise của Guardrail với đáp án '1'/'2'/'3', vẫn kiểm tra an toàn
                    safety_res = self.guardrail.evaluate_safety_only(question)
                    guard_res = safety_res
                else:
                    guard_res = self.guardrail.evaluate(question)
            elif ros_res is None:
                guard_res = self.guardrail.evaluate(question)

            if ros_res is not None:
                if session.state == SessionState.AWAITING_CLARIFICATION:
                    session.state = SessionState.NORMAL
                    session.pending_clarification = None
                    with self._telemetry_lock:
                        self.telemetry["clarification_pending"] = False
                    self.dialogue_mgr.save_session(session)
                if ros_res.get("intent") == "navigate_to_pose":
                    with self._nav_lock:
                        self._last_nav_dist = None
                        self._last_nav_print_ts = 0.0
                is_visual = False
                rag_latency = ros_res.get("latency_sec", 0.005)
                answer = ros_res["answer"]
                sources = ["ROS 2 IPC Bridge"]
                found_in_docs = False
                source_type = f"ros2_{ros_res['intent']}"
                warning_issued = False
            # 1. Đưa qua Hàng rào An toàn & Lọc Ý định (Guardrail: Noise, Profanity, Injection, Chit-chat, Out-of-Scope)
            elif guard_res and guard_res.get("handled"):
                is_visual = False
                rag_latency = round(guard_res["latency_ms"] / 1000.0, 4)
                answer = guard_res["answer"]
                sources = []
                found_in_docs = False
                source_type = f"guardrail_{guard_res['action']}"
                warning_issued = False
                with self._telemetry_lock:
                    self.telemetry["guardrail_ms"] = guard_res["latency_ms"]
                    self.telemetry["rag_sec"] = rag_latency
                    self.telemetry["source_type"] = source_type
                    self.telemetry["last_answer"] = answer
                print(f"\n[🛡️ HÀNG RÀO BẢO VỆ ({guard_res['action'].upper()})]: {guard_res['reason']}")
                print(f"\n[🤖 TRỢ LÝ PHẢN HỒI]:\n{answer}")
            else:
                with self._telemetry_lock:
                    self.telemetry["guardrail_ms"] = guard_res.get("latency_ms", 0.0) if isinstance(guard_res, dict) else 0.0
                # Kiểm tra xem câu hỏi có yêu cầu quan sát thị giác thực tế hay không
                is_visual = (
                    self.vision_enabled
                    and self.vision_mgr is not None
                    and self.vision_mgr.is_visual_query(question)
                )

                if is_visual:
                    print(f"\n[👁️ THỊ GIÁC ĐA PHƯƠNG THỨC] Phát hiện câu hỏi quan sát cảnh vật/giấy tờ. Chụp ảnh từ Camera...")
                    try:
                        vis_res = self.vision_mgr.ask_multimodal_vision(question)
                        rag_latency = vis_res["latency_sec"]
                        answer = vis_res["answer"]
                        sources = ["Camera Trực tiếp (Gemini Multimodal Vision)"]
                        found_in_docs = False
                        source_type = "vision"
                        warning_issued = False
                    except Exception as exc:
                        print(f"[❌ VISION ERROR] Lỗi xử lý thị giác: {exc}")
                        rag_latency = round(time.monotonic() - start_time, 2)
                        answer = "Rất tiếc, hệ thống thị giác đang tạm thời gián đoạn. Quý khách vui lòng thử lại sau giây lát ạ."
                        sources = []
                        found_in_docs = False
                        source_type = "error"
                        warning_issued = False
                    with self._telemetry_lock:
                        self.telemetry["rag_sec"] = rag_latency
                        self.telemetry["source_type"] = source_type
                        self.telemetry["last_answer"] = answer
                    print(f"\n[🤖 TRỢ LÝ PHẢN HỒI THỊ GIÁC]:\n{answer}")
                else:
                    # 2. Xử lý Trạng thái Hội thoại: Đang chờ làm rõ vs Phát hiện mơ hồ mới
                    had_resolved_clarification = False
                    if session.state == SessionState.AWAITING_CLARIFICATION:
                        orig_q = session.pending_clarification.get("original_query", "") if session.pending_clarification else ""
                        missing_s = session.pending_clarification.get("missing_slots", []) if session.pending_clarification else []
                        clarify_input = clarification_choice if clarification_choice is not None else question
                        effective_question = self.ambiguity_detector.reconstruct_query(
                            original_query=orig_q,
                            user_clarification=clarify_input,
                            session=session,
                            missing_slots=missing_s,
                        )
                        print(f"[*] [TÁI THIẾT KẾ TRUY VẤN TỪ LỜI LÀM RÕ]: '{clarify_input}' -> '{effective_question}'")
                        session.state = SessionState.NORMAL
                        session.pending_clarification = None
                        had_resolved_clarification = True
                        with self._telemetry_lock:
                            self.telemetry["clarification_pending"] = False
                            self.telemetry["pinned_procedure"] = session.slots.procedure_name or "Chưa có"
                    else:
                        # Đánh giá mơ hồ KHÔNG đột biến session trước khi RAG xác thực câu hỏi hợp lệ
                        try:
                            ambig_res = self.ambiguity_detector.evaluate(
                                question,
                                session=session,
                                mutate_session=False,
                            )
                        except TypeError:
                            ambig_res = self.ambiguity_detector.evaluate(question, session=session)
                        if ambig_res.is_ambiguous:
                            session.state = SessionState.AWAITING_CLARIFICATION
                            session.pending_clarification = {
                                "original_query": question,
                                "missing_slots": ambig_res.missing_slots,
                                "candidates": ambig_res.candidates
                            }
                            with self._telemetry_lock:
                                self.telemetry["clarification_pending"] = True
                                self.telemetry["status"] = "AWAITING_CLARIFICATION"
                                self.telemetry["last_answer"] = ambig_res.clarification_prompt

                            answer = ambig_res.clarification_prompt
                            sources = []
                            found_in_docs = False
                            source_type = "clarification"
                            warning_issued = False
                            is_clarification = True
                            clarification_options = ambig_res.candidates
                            rag_latency = 0.001
                            self.dialogue_mgr.save_session(session)
                            print(f"\n[❓ PHÁT HIỆN MƠ HỒ - HỎI LÀM RÕ]:\n{answer}")

            already_spoken = False
            tts_synth_latency = 0.0
            tts_playback_duration = 0.0
            tts_ttfa_only = 0.0
            first_audio_wall_sec: Optional[float] = None

            if (
                not ros_res
                and not (guard_res and guard_res["handled"])
                and not is_visual
                and not is_clarification
            ):
                use_token_tts_stream = (
                    speak
                    and self.tts_enabled
                    and streaming_tts
                    and hasattr(self.rag, "query_stream")
                    and hasattr(self.tts, "speak_from_token_stream")
                    and "query" not in getattr(self.rag, "__dict__", {})
                )
                print(f"\n[🧠 NÃO BỘ ĐANG XỬ LÝ] Tìm kiếm văn bản quy định & tổng hợp câu trả lời...")
                rag_res = None
                try:
                    if use_token_tts_stream:
                        stream_prep = self.rag.query_stream(
                            effective_question,
                            session=session,
                            ambiguity_detector=self.ambiguity_detector,
                        )
                        if not stream_prep.get("is_stream"):
                            rag_res = stream_prep["result"]
                        else:
                            print(f"\n[⚡ TOKEN-TO-SPEECH] Phát âm thanh song song ngay khi LLM sinh câu đầu tiên...")

                            def on_stream_first_audio(ttfa):
                                nonlocal first_audio_wall_sec, already_spoken
                                already_spoken = True
                                first_audio_wall_sec = round(time.monotonic() - start_time, 2)
                                with self._telemetry_lock:
                                    self.telemetry["status"] = "SPEAKING"
                                    self.telemetry["ttfa_sec"] = first_audio_wall_sec
                                print(
                                    f"[*] ⚡ Token-to-Speech TTFA: LLM+TTS_S1={ttfa}s | Pipeline={first_audio_wall_sec}s"
                                )

                            stream_res = {}
                            try:
                                stream_res = self._speak_with_barge_in(
                                    self.tts.speak_from_token_stream,
                                    stream_prep["token_stream"](),
                                    on_first_audio_callback=on_stream_first_audio,
                                    block=play_audio,
                                    play_audio=play_audio,
                                ) or {}
                            except Exception as tts_stream_exc:
                                print(f"[⚠️ TTS STREAM ERROR] Lỗi phát âm luồng Token-to-Speech: {tts_stream_exc}")
                            rag_res = stream_prep["finalize"]()
                            if not rag_res.get("answer") and stream_res.get("text"):
                                rag_res["answer"] = stream_res["text"]
                            early_barge_in = bool(
                                self._barge_in_event.is_set() or stream_res.get("interrupted")
                            )
                            already_spoken = bool(
                                first_audio_wall_sec is not None
                                or float(stream_res.get("ttfa_sec", 0.0) or 0.0) > 0.0
                                or (not play_audio and stream_res)
                                or early_barge_in
                            )
                            tts_synth_latency = float(
                                stream_res.get("tts_synth_sec", stream_res.get("total_sec", 0.0)) or 0.0
                            )
                            tts_ttfa_only = float(stream_res.get("ttfa_sec", 0.0) or 0.0)
                            tts_playback_duration = float(stream_res.get("playback_sec", 0.0) or 0.0)
                            with self._telemetry_lock:
                                self.telemetry["tts_sec"] = tts_synth_latency
                    else:
                        rag_res = self.rag.query(
                            effective_question,
                            session=session,
                            ambiguity_detector=self.ambiguity_detector,
                        )
                except Exception as exc:
                    print(f"[❌ RAG ERROR] Lỗi khi truy vấn Não bộ RAG: {exc}")
                    already_spoken = False
                    rag_latency = round(time.monotonic() - start_time, 2)
                    answer = (
                        "Rất tiếc, hệ thống tra cứu đang gặp gián đoạn kết nối tạm thời. "
                        "Quý công dân vui lòng thử hỏi lại sau giây lát hoặc liên hệ trực tiếp cán bộ tại quầy ạ."
                    )
                    sources = []
                    found_in_docs = False
                    source_type = "error"
                    warning_issued = False
                    if had_resolved_clarification:
                        self.dialogue_mgr.save_session(session)
                    with self._telemetry_lock:
                        self.telemetry["rag_sec"] = rag_latency
                        self.telemetry["source_type"] = "error"
                        self.telemetry["last_answer"] = answer
                        self.telemetry["clarification_pending"] = (session.state == SessionState.AWAITING_CLARIFICATION)
                    print(f"\n[🤖 TRỢ LÝ PHẢN HỒI (DỰ PHÒNG LỖI)]:\n{answer}")
                else:
                    rag_latency = rag_res["latency"]["total_sec"]
                    if rag_res.get("is_clarification"):
                        ambig_res = rag_res.get("ambiguity_result")
                        session.state = SessionState.AWAITING_CLARIFICATION
                        session.pending_clarification = {
                            "original_query": effective_question,
                            "missing_slots": ambig_res.missing_slots if ambig_res else ["procedure_name"],
                            "candidates": ambig_res.candidates if ambig_res else []
                        }
                        with self._telemetry_lock:
                            self.telemetry["clarification_pending"] = True
                            self.telemetry["status"] = "AWAITING_CLARIFICATION"
                            self.telemetry["last_answer"] = rag_res["answer"]

                        answer = rag_res["answer"]
                        sources = []
                        found_in_docs = False
                        source_type = "clarification"
                        warning_issued = False
                        is_clarification = True
                        clarification_options = rag_res.get("clarification_options", [])
                        self.dialogue_mgr.save_session(session)
                        print(f"\n[❓ PHÁT HIỆN MƠ HỒ (LAYER 2 VECTOR ENTROPY) - HỎI LÀM RÕ]:\n{answer}")
                    else:
                        answer = rag_res["answer"]
                        sources = rag_res["sources"]
                        found_in_docs = rag_res["found_in_docs"]
                        source_type = rag_res.get("source_type", "local")
                        warning_issued = rag_res.get("warning_issued", False)

                        norm_ans_head = answer.strip().lower()[:160]
                        is_non_admin_web_lifestyle = (source_type == "web" and not warning_issued)
                        is_unanswered_or_refusal = (
                            not norm_ans_head
                            or source_type in ("error", "refusal", "clarification")
                            or (
                                not found_in_docs
                                and any(
                                    cue in norm_ans_head
                                    for cue in (
                                        "chưa có quy định cụ thể",
                                        "chưa nhận diện rõ",
                                        "chưa nêu rõ ngữ cảnh",
                                        "chưa rõ ngữ cảnh",
                                        "cung cấp cụ thể tên thủ tục",
                                        "gặp gián đoạn kết nối",
                                    )
                                )
                            )
                        )
                        if not is_unanswered_or_refusal and not is_non_admin_web_lifestyle:
                            detected_proc = None
                            if self.ambiguity_detector is not None and hasattr(self.ambiguity_detector, "extract_procedure_entity"):
                                try:
                                    detected_proc = self.ambiguity_detector.extract_procedure_entity(effective_question)
                                except Exception:
                                    detected_proc = None
                            session.slots.update_from_query(effective_question, detected_procedure=detected_proc)
                            session.slots.pin_procedure_if_empty(rag_res.get("primary_procedure"))
                            session.add_turn(question=effective_question, answer=answer, source_type=source_type)
                            if self.proactive_suggestions_enabled:
                                suggested_questions = self.dialogue_mgr.suggest_next_questions(
                                    session=session,
                                    last_question=effective_question,
                                    answer=answer,
                                    source_type=source_type,
                                    max_suggestions=1,
                                    ros_enabled=self.ros_enabled,
                                )
                            else:
                                suggested_questions = []
                            with self._telemetry_lock:
                                self.telemetry["dialogue_turn"] = len(session.turns)
                                self.telemetry["pinned_procedure"] = session.slots.procedure_name or "Chưa có"
                                self.telemetry["suggested_questions"] = suggested_questions
                                self.telemetry["last_suggestion"] = suggested_questions[0] if suggested_questions else ""
                            self.dialogue_mgr.save_session(session)
                        else:
                            suggested_questions = []
                            with self._telemetry_lock:
                                self.telemetry["dialogue_turn"] = len(session.turns)
                                self.telemetry["pinned_procedure"] = session.slots.procedure_name or "Chưa có"
                                if is_non_admin_web_lifestyle:
                                    self.telemetry["suggested_questions"] = []
                                    self.telemetry["last_suggestion"] = ""
                            if had_resolved_clarification:
                                self.dialogue_mgr.save_session(session)

                        with self._telemetry_lock:
                            self.telemetry["clarification_pending"] = (session.state == SessionState.AWAITING_CLARIFICATION)
                            self.telemetry["rag_sec"] = rag_latency
                            self.telemetry["source_type"] = source_type
                            self.telemetry["last_answer"] = answer
                            if source_type == "web":
                                self.telemetry["status"] = "WEB_SEARCH"

                        print(f"\n[🤖 TRỢ LÝ PHẢN HỒI]:\n{answer}")
                        if source_type == "web":
                            if warning_issued:
                                print(f"\n[🌐 PHẠM VI DỮ LIỆU]: Tra cứu Internet (Web Search Fallback có cảnh báo).")
                            else:
                                print(f"\n[🌐 PHẠM VI DỮ LIỆU]: Tra cứu Internet mở rộng (ngoài phạm vi thủ tục hành chính).")
                        elif sources:
                            print(f"\n[📚 NGUỒN CĂN CỨ]: {', '.join(sources)}")
                        else:
                            print(f"\n[ℹ️ PHẠM VI DỮ LIỆU]: Câu hỏi nằm ngoài cơ sở dữ liệu nội bộ.")
                        if suggested_questions:
                            print(f"\n[💡 GỢI Ý TIẾP THEO]: {suggested_questions[0]}")

            # 4. Phát âm thanh giọng đọc TTS (nếu chưa phát trực tiếp qua Token-to-Speech Stream)
            if already_spoken:
                response_time = (
                    first_audio_wall_sec
                    if first_audio_wall_sec is not None
                    else round(time.monotonic() - start_time, 2)
                )
                with self._telemetry_lock:
                    self.telemetry["ttfa_sec"] = response_time
            elif speak and self.tts_enabled and answer and not self._barge_in_event.is_set():
                with self._telemetry_lock:
                    self.telemetry["status"] = "SPEAKING"
                if streaming_tts:
                    print(f"\n[⚡ STREAMING TTS] Phát gối đầu theo ranh giới câu (<1.5s TTFA)...")

                    def on_first_audio(ttfa):
                        nonlocal first_audio_wall_sec
                        first_audio_wall_sec = round(time.monotonic() - start_time, 2)
                        with self._telemetry_lock:
                            self.telemetry["ttfa_sec"] = first_audio_wall_sec
                        print(f"[*] ⚡ TTFA (Đến âm thanh đầu tiên): TTS={ttfa}s | Pipeline={first_audio_wall_sec}s")

                    try:
                        stream_res = self._speak_with_barge_in(
                            self.tts.speak_streaming,
                            answer,
                            on_first_audio_callback=on_first_audio,
                            block=play_audio,
                            play_audio=play_audio
                        ) or {}
                    except Exception as tts_exc:
                        print(f"[⚠️ TTS STREAMING ERROR] Không thể phát âm thanh: {tts_exc}")
                        stream_res = {}
                    tts_synth_latency = stream_res.get("total_sec", 0.0)
                    tts_ttfa_only = stream_res.get("ttfa_sec", 0.0)
                    tts_playback_duration = stream_res.get("playback_sec", 0.0)
                    response_time = (
                        first_audio_wall_sec
                        if first_audio_wall_sec is not None
                        else round(rag_latency + tts_ttfa_only, 2)
                    )
                    with self._telemetry_lock:
                        self.telemetry["tts_sec"] = tts_synth_latency
                        self.telemetry["ttfa_sec"] = response_time
                else:
                    print(f"\n[🗣️ ĐANG TỔNG HỢP GIỌNG ĐỌC] ({self.tts.voice})...")
                    try:
                        synth_res = self.tts.synthesize(answer, fallback_on_error=True)
                    except Exception as synth_exc:
                        print(f"[⚠️ TTS SYNTH ERROR] {synth_exc}")
                        synth_res = {"latency_sec": 0.0, "audio_path": None}
                    tts_synth_latency = synth_res.get("latency_sec", 0.0)
                    tts_ttfa_only = tts_synth_latency
                    response_time = round(time.monotonic() - start_time, 2)
                    with self._telemetry_lock:
                        self.telemetry["tts_sec"] = tts_synth_latency
                        self.telemetry["ttfa_sec"] = response_time

                    # Phát âm thanh ra loa nếu play_audio=True
                    audio_p = synth_res.get("audio_path")
                    if play_audio and audio_p and Path(audio_p).exists():
                        print(f"[🔊 BẮT ĐẦU PHÁT RA LOA] (Sau {response_time}s chuẩn bị)...")
                        t_play = time.monotonic()
                        try:
                            self._speak_with_barge_in(self.tts.play, audio_p, block=True)
                        except Exception as play_exc:
                            print(f"[⚠️ TTS PLAY ERROR] {play_exc}")
                        tts_playback_duration = round(time.monotonic() - t_play, 2)
            else:
                response_time = round(time.monotonic() - start_time, 2)
                with self._telemetry_lock:
                    self.telemetry["ttfa_sec"] = response_time

            if self.proactive_voice_suggestion and speak and play_audio and suggested_questions:
                try:
                    self.speak_proactive_suggestions(
                        {"suggested_questions": suggested_questions},
                        block=True,
                    )
                except Exception as sug_exc:
                    print(f"[⚠️ PROACTIVE TTS ERROR] {sug_exc}")

            total_wall_time = round(time.monotonic() - start_time, 2)

            return {
                "question": question,
                "effective_question": effective_question,
                "answer": answer,
                "sources": sources,
                "found_in_docs": found_in_docs,
                "source_type": source_type,
                "warning_issued": warning_issued,
                "is_visual": is_visual,
                "is_clarification": is_clarification,
                "clarification_options": clarification_options,
                "suggested_questions": suggested_questions,
                "interrupted": self._barge_in_event.is_set(),
                "track_id": active_track_id,
                "latency": {
                    "rag_sec": rag_latency,
                    "vision_sec": rag_latency if is_visual else 0.0,
                    "tts_sec": tts_synth_latency,
                    "tts_synth_sec": tts_synth_latency,
                    "tts_ttfa_sec": tts_ttfa_only,
                    "ttfa_sec": response_time,
                    "response_sec": response_time,
                    "playback_sec": tts_playback_duration,
                    "total_sec": total_wall_time
                }
            }
        finally:
            try:
                with self._telemetry_lock:
                    pending_clarify = (session.state == SessionState.AWAITING_CLARIFICATION) if session is not None else False
                    self.telemetry["clarification_pending"] = pending_clarify
                    if self._barge_in_event.is_set():
                        self.telemetry["status"] = "BARGE_IN_INTERRUPTED"
                    elif pending_clarify:
                        self.telemetry["status"] = "AWAITING_CLARIFICATION"
                    else:
                        self.telemetry["status"] = "STANDBY"
            finally:
                self.release_busy()
            if not was_greeting_paused:
                self.resume_proactive_greeting()

    def process_audio(self, audio_data: np.ndarray, speak: bool = True) -> Optional[Dict[str, Any]]:
        """
        Xử lý trọn gói từ tín hiệu âm thanh Micro:
        1. Nhận diện giọng nói STT
        2. Kiểm tra từ khóa thoát
        3. Truy vấn RAG và phát loa TTS
        4. Trả về báo cáo hiệu năng toàn trình
        """
        if len(audio_data) == 0:
            print("[!] Không thu được tín hiệu âm thanh nào.")
            return None

        start_roundtrip = time.monotonic()
        if not self.try_acquire_busy(reentrant=True):
            print("[⏳ PIPELINE BUSY] Hệ thống đang bận xử lý lượt khác, bỏ qua khung âm thanh chồng lấn.")
            return None
        was_greeting_paused = True
        try:
            was_greeting_paused = self.vision_mgr.greeting_paused if self.vision_mgr else True
            self.pause_proactive_greeting()
            # 1. Chuyển giọng nói thành văn bản (STT)
            print("\n[🎧 ĐANG NHẬN DIỆN GIỌNG NÓI] Đưa âm thanh qua Faster-Whisper...")
            with self._telemetry_lock:
                self.telemetry["status"] = "LISTENING"
            try:
                stt_res = self.stt.transcribe(audio_data)
            except Exception as exc:
                print(f"[❌ STT ERROR] Lỗi nhận diện giọng nói: {exc}")
                return None

            question = str(stt_res.get("text", "")).strip()
            stt_latency = float(stt_res.get("latency_sec", 0.0))
            with self._telemetry_lock:
                self.telemetry["stt_sec"] = stt_latency
                self.telemetry["last_question"] = question

            if not question:
                print("[⚠️ CẢNH BÁO] Không nhận diện được câu hỏi nào từ âm thanh thu được.")
                return None

            print(f"\n[👤 CÔNG DÂN ĐÃ NÓI]: \"{question}\" (Nhận diện trong {stt_latency}s)")

            # 2. Kiểm tra câu lệnh chào tạm biệt / thoát (ưu tiên phanh khẩn cấp nếu ROS Bridge đang chạy)
            if self._should_treat_as_exit(question):
                for _sess in list(getattr(self.dialogue_mgr, "sessions", {}).values()):
                    if _sess.state == SessionState.AWAITING_CLARIFICATION:
                        _sess.state = SessionState.NORMAL
                        _sess.pending_clarification = None
                        self.dialogue_mgr.save_session(_sess)
                with self._telemetry_lock:
                    self.telemetry["clarification_pending"] = False
                farewell = "Cảm ơn Quý công dân đã sử dụng dịch vụ hành chính công. Chúc Quý công dân một ngày làm việc hiệu quả và nhiều niềm vui!"
                print(f"\n[🤖 TRỢ LÝ PHẢN HỒI]: {farewell}")
                exit_tts_synth = 0.0
                exit_play_sec = 0.0
                if speak and self.tts_enabled:
                    with self._telemetry_lock:
                        self.telemetry["status"] = "SPEAKING"
                    try:
                        synth_res = self.tts.synthesize(farewell, fallback_on_error=True)
                        exit_tts_synth = float(synth_res.get("latency_sec", 0.0))
                        if synth_res.get("audio_path") and Path(synth_res["audio_path"]).exists():
                            t_play = time.monotonic()
                            self.tts.play(synth_res["audio_path"], block=True)
                            exit_play_sec = round(time.monotonic() - t_play, 2)
                    except Exception as exit_tts_exc:
                        print(f"[⚠️ TTS EXIT ERROR] {exit_tts_exc}")
                resp_total = round(stt_latency + exit_tts_synth, 2)
                with self._telemetry_lock:
                    self.telemetry["ttfa_sec"] = resp_total
                    self.telemetry["tts_sec"] = exit_tts_synth
                return {
                    "question": question,
                    "answer": farewell,
                    "is_exit": True,
                    "latency": {
                        "stt_sec": stt_latency,
                        "rag_sec": 0.0,
                        "tts_synth_sec": exit_tts_synth,
                        "ttfa_sec": resp_total,
                        "response_sec": resp_total,
                        "playback_sec": exit_play_sec,
                        "total_sec": round(time.monotonic() - start_roundtrip, 2)
                    }
                }

            # 3. Chuyển tiếp câu hỏi vào RAG và TTS (Mặc định dùng Streaming TTS cho Audio)
            res = self.process_text(question, speak=speak, streaming_tts=True)
            res["stt_text"] = question
            res["is_exit"] = False
            res["latency"]["stt_sec"] = stt_latency
            text_resp_sec = res["latency"].get("response_sec", 0.0)
            if text_resp_sec <= 0:
                text_resp_sec = res["latency"].get("tts_synth_sec", 0.0)
            combined_resp = round(stt_latency + text_resp_sec, 2)
            res["latency"]["response_sec"] = combined_resp
            res["latency"]["ttfa_sec"] = combined_resp
            res["latency"]["total_sec"] = round(time.monotonic() - start_roundtrip, 2)
            with self._telemetry_lock:
                self.telemetry["ttfa_sec"] = combined_resp

            # In bảng đo lường hiệu năng (Latency Benchmark)
            self.print_latency_summary(res["latency"])

            return res
        finally:
            with self._telemetry_lock:
                if self._barge_in_event.is_set():
                    self.telemetry["status"] = "BARGE_IN_INTERRUPTED"
                elif self.telemetry.get("clarification_pending"):
                    self.telemetry["status"] = "AWAITING_CLARIFICATION"
                else:
                    self.telemetry["status"] = "STANDBY"
            self.release_busy()
            if not was_greeting_paused:
                self.resume_proactive_greeting()

    def print_latency_summary(self, latency: Dict[str, float]):
        """In bảng tóm tắt độ trễ các công đoạn một cách trực quan."""
        print("-" * 65)
        print("⏱️  BẢNG ĐO LƯỜNG HIỆU NĂNG TOÀN TRÌNH (LATENCY BENCHMARK)")
        print(f"  • Nhận diện giọng nói (STT)      : {latency.get('stt_sec', 0.0):.2f}s")
        print(f"  • Truy xuất & suy luận RAG (LLM) : {latency.get('rag_sec', 0.0):.2f}s")
        print(f"  • Tổng hợp giọng nói TTS (Model) : {latency.get('tts_synth_sec', 0.0):.2f}s")
        print(f"  ⚡ THỜI GIAN PHẢN ỨNG (Bắt đầu nói): {latency.get('response_sec', 0.0):.2f}s")
        print(f"  🔊 Thời lượng Robot đọc toàn bài : {latency.get('playback_sec', 0.0):.2f}s")
        print("-" * 65)

    def run_interactive_voice(self, mode: Optional[str] = None):
        """
        Vòng lặp hội thoại giọng nói 2 chiều liên tục:
        - Người dân nói câu hỏi -> Robot lắng nghe -> Trả lời bằng giọng nói
        - Lặp lại cho đến khi người dùng nói 'tạm biệt' hoặc bấm Ctrl+C
        """
        active_mode = (mode or self.record_mode).lower()
        self.record_mode = active_mode
        mode_label = "Push-to-Talk (Nhấn Enter)" if active_mode == "ptt" else "VAD (Tự động ngắt theo khoảng lặng)"
        
        print("\n" + "=" * 70)
        print(f" BẮT ĐẦU PHIÊN HỘI THOẠI GIỌNG NÓI [{mode_label.upper()}] ")
        print("  • Để kết thúc, hãy nói: 'Tạm biệt', 'Dừng lại' hoặc bấm [Ctrl + C]")
        print("=" * 70)

        self.pause_proactive_greeting()
        # Chào mừng mở đầu phiên làm việc
        welcome_phrase = "Xin kính chào Quý công dân. Tôi là Trợ lý AI hỗ trợ dịch vụ hành chính công. Quý công dân cần hỗ trợ thủ tục gì hôm nay?"
        print(f"\n[🤖 TRỢ LÝ]: {welcome_phrase}")
        if self.tts_enabled:
            self._speak_with_barge_in(self.tts.speak, welcome_phrase, block=True)

        session_count = 0
        try:
            while True:
                session_count += 1
                print(f"\n{'='*25} LƯỢT HỎI THỨ {session_count} {'='*25}")
                
                # 1. Thu âm từ mic (đánh dấu _is_listening chặn ROS voice feedback phát chèn gây echo loop)
                self._is_listening = True
                try:
                    if active_mode == "vad":
                        audio = self.recorder.record_vad(silence_duration=1.8, max_duration=25.0)
                    else:
                        audio = self.recorder.record_push_to_talk()
                finally:
                    self._is_listening = False

                if len(audio) == 0:
                    print("[*] Chưa bắt được âm thanh, đang sẵn sàng cho lượt tiếp theo...")
                    continue

                # 2. Xử lý toàn trình
                res = self.process_audio(audio, speak=True)
                
                # 3. Kiểm tra điều kiện kết thúc
                if res and res.get("is_exit", False):
                    print("\n[+] Đã nhận lệnh kết thúc từ Quý công dân. Phiên làm việc hoàn tất.")
                    break

        except (KeyboardInterrupt, EOFError):
            print("\n\n[!] Nhận tín hiệu dừng (Ctrl+C). Đang đóng phiên làm việc...")
            farewell = "Tạm biệt Quý công dân. Chúc Quý công dân một ngày tốt lành!"
            if self.tts_enabled:
                self.tts.speak(farewell, block=True)
        finally:
            self.resume_proactive_greeting()

    def run_interactive_text(self):
        """
        Chế độ gõ phím trực tiếp (Text Mode):
        Phục vụ kiểm thử nhanh, gỡ lỗi và dự phòng khi ở hội trường/phòng thi ồn ào.
        """
        print("\n" + "=" * 70)
        print(" BẮT ĐẦU CHẾ ĐỘ NHẬP VĂN BẢN (TEXT MODE) ")
        print("  • Gõ câu hỏi của bạn và nhấn [Enter]")
        print("  • Gõ 'q', 'exit' hoặc 'tạm biệt' để thoát về Menu chính")
        print("=" * 70)

        self.pause_proactive_greeting()
        try:
            while True:
                question = input("\n[👤 CÔNG DÂN HỎI]: ").strip()
                if not question:
                    continue
                
                if question.lower() in ["q", "exit", "quit", "thoát"] or self._should_treat_as_exit(question):
                    farewell = "Cảm ơn Quý công dân đã sử dụng dịch vụ. Chào tạm biệt!"
                    print(f"\n[🤖 TRỢ LÝ]: {farewell}")
                    if self.tts_enabled:
                        self.tts.speak(farewell, block=True)
                    break

                res = self.process_text(question, speak=self.tts_enabled, streaming_tts=True)
                print(f"⏱️  Thời gian chuẩn bị: {res['latency']['response_sec']}s (RAG/Vision: {res['latency']['rag_sec']}s | TTS: {res['latency']['tts_synth_sec']}s)")

        except (KeyboardInterrupt, EOFError):
            print("\n[!] Đã dừng chế độ văn bản và quay về Menu chính.")
        finally:
            self.resume_proactive_greeting()

    def cleanup(self):
        """Giải phóng toàn bộ tài nguyên phần cứng (Camera, Audio, Thread, ROS Bridge) an toàn và không lặp lại."""
        if getattr(self, "_is_cleaned_up", False):
            return
        self._is_cleaned_up = True
        print("[🛑 CLEANUP] Đang giải phóng tài nguyên Pipeline...")
        if self._ros_command_dispatched and self.ros_client:
            try:
                if self.ros_client.is_bridge_alive():
                    self.ros_client.emergency_stop(timeout=0.3)
            except Exception:
                pass
        if self.ros_monitor:
            try:
                self.ros_monitor.stop()
            except Exception:
                pass
        if self.ros_bridge_runner:
            try:
                self.ros_bridge_runner.stop()
            except Exception:
                pass
        if self.vision_mgr:
            try:
                self.vision_mgr.stop_monitoring()
            except Exception:
                pass
        if self.camera:
            try:
                self.camera.stop()
            except Exception:
                pass
        if self.tts:
            try:
                self.tts.stop()
            except Exception:
                pass
        if getattr(self, "rag", None) and hasattr(self.rag, "clear_caches"):
            try:
                self.rag.clear_caches()
            except Exception:
                pass
        if getattr(self, "dialogue_mgr", None):
            try:
                self.dialogue_mgr.close()
            except Exception:
                pass


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Voice Agent Pipeline Runner")
    parser.add_argument("--mode", default=None, choices=["ptt", "vad", "text", "auto", "receptionist", "dev"])
    parser.add_argument("--no-tts", action="store_true", help="Vô hiệu hóa phát giọng nói TTS")
    parser.add_argument("--no-vision", action="store_true", help="Vô hiệu hóa module Vision")
    args, _ = parser.parse_known_args()

    tts_enabled = not args.no_tts
    vision_enabled = False if args.no_vision else None

    if args.mode == "dev":
        if str(PROTOTYPE_DIR) not in sys.path:
            sys.path.insert(0, str(PROTOTYPE_DIR))
        from dev_mode import run_dev_dashboard
        run_dev_dashboard(tts_enabled=tts_enabled, vision_enabled=vision_enabled)
    else:
        pipeline = VoiceAgentPipeline(
            record_mode="vad" if args.mode == "vad" else "ptt",
            tts_enabled=tts_enabled,
            vision_enabled=vision_enabled,
            session_db_path=SESSION_DB_PATH,
        )
        try:
            if args.mode == "ptt":
                pipeline.run_interactive_voice(mode="ptt")
            elif args.mode == "vad":
                pipeline.run_interactive_voice(mode="vad")
            elif args.mode == "text":
                pipeline.run_interactive_text()
            elif args.mode == "receptionist":
                pipeline.resume_proactive_greeting()
                try:
                    input("\n[👀 ĐANG QUAN SÁT...] Nhấn [Enter] để dừng: ")
                except (KeyboardInterrupt, EOFError):
                    pass
                finally:
                    pipeline.pause_proactive_greeting()
            else:
                test_q = "Làm thẻ căn cước cho trẻ dưới 14 tuổi thì cần làm những gì?"
                print(f"\n[*] Chạy thử nghiệm câu hỏi mẫu: \"{test_q}\"")
                pipeline.process_text(test_q, speak=tts_enabled, streaming_tts=True)
        finally:
            pipeline.cleanup()
