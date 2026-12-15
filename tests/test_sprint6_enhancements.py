"""
Sprint 6 Unit & Integration Tests:
1. Diem nghen 5: Unified LLM & Vision SDK Adapter (src/llm_adapter.py + config + vision_context)
2. Diem nghen 7: Persistent SQLite Dialogue Session Storage (src/rag/dialogue_manager.py)
3. Proactive Next-Question Suggestion (Dialogue State Tracking -> pipeline + HUD telemetry)
4. Diem nghen 2: Full-Duplex Voice Barge-in & < 50 ms TTS Playback Interruption
"""
import os
import queue
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import src.config as config_mod
from src.llm_adapter import UnifiedLLMAdapter
from src.rag.dialogue_manager import DialogueSessionManager, SessionState
from src.audio.recorder import AudioRecorder
from src.audio.tts import TextToSpeech
from src.vision.hud_renderer import DevHUDVisualizer
from src.vision.visual_context import VisionContextManager
from src.pipeline import VoiceAgentPipeline


class TestUnifiedLLMAdapterPoint5(unittest.TestCase):
    def test_google_api_key_fallback_to_gemini_env(self):
        with patch.object(config_mod, "GOOGLE_API_KEY", ""), patch.dict(
            "os.environ", {"GEMINI_API_KEY": "fallback-gemini-key"}, clear=False
        ):
            adapter = UnifiedLLMAdapter(provider="gemini", timeout_sec=25.0, max_retries=2)
            self.assertEqual(adapter.resolve_google_api_key(), "fallback-gemini-key")

    def test_chat_model_receives_timeout_and_retry_bounds(self):
        with patch.object(config_mod, "GOOGLE_API_KEY", "unit-test-key"), patch(
            "langchain_google_genai.ChatGoogleGenerativeAI"
        ) as mock_chat:
            adapter = UnifiedLLMAdapter(provider="gemini", timeout_sec=25.0, max_retries=2)
            adapter.create_chat_model(temperature=0.1)
            mock_chat.assert_called_once()
            _, kwargs = mock_chat.call_args
            self.assertEqual(kwargs["timeout"], 25.0)
            self.assertEqual(kwargs["max_retries"], 2)
            self.assertEqual(kwargs["google_api_key"], "unit-test-key")
            self.assertEqual(kwargs["max_output_tokens"], 240)

    def test_chat_model_sets_model_family_thinking_defaults(self):
        with patch.object(config_mod, "GOOGLE_API_KEY", "unit-test-key"), patch(
            "langchain_google_genai.ChatGoogleGenerativeAI"
        ) as mock_chat:
            adapter = UnifiedLLMAdapter(provider="gemini", timeout_sec=25.0, max_retries=2)
            with patch.object(config_mod, "GEMINI_MODEL", "gemini-2.5-flash-lite"):
                adapter.create_chat_model(temperature=0.1)
                self.assertEqual(mock_chat.call_args.kwargs["thinking_budget"], 0)
                self.assertNotIn("reasoning_effort", mock_chat.call_args.kwargs)

            mock_chat.reset_mock()
            with patch.object(config_mod, "GEMINI_MODEL", "gemini-3.5-flash-lite"):
                adapter.create_chat_model(temperature=0.1)
                self.assertEqual(mock_chat.call_args.kwargs["reasoning_effort"], "minimal")
                self.assertNotIn("thinking_budget", mock_chat.call_args.kwargs)

    def test_vision_manager_delegates_to_unified_adapter(self):
        mock_cam = MagicMock()
        mock_cam.get_frame.return_value = np.zeros((480, 640, 3), dtype=np.uint8)
        vcm = VisionContextManager(camera=mock_cam, detector=None)

        fake_client = MagicMock()
        fake_response = MagicMock()
        fake_response.text = "Đây là Căn cước công dân hợp lệ."
        fake_client.models.generate_content.return_value = fake_response
        vcm._genai_client = fake_client

        res = vcm.ask_multimodal_vision("Kiểm tra giúp tôi giấy tờ này")
        self.assertEqual(res["answer"], "Đây là Căn cước công dân hợp lệ.")
        self.assertIn("latency_sec", res)
        fake_client.models.generate_content.assert_called_once()

    def test_adapter_client_creation_and_error_handling(self):
        with patch.object(config_mod, "GOOGLE_API_KEY", "test-key"), \
             patch("google.genai.Client") as mock_genai_client:
            adapter = UnifiedLLMAdapter(provider="gemini", timeout_sec=10.0, max_retries=2)
            client = adapter.get_vision_client()
            self.assertIs(client, mock_genai_client.return_value)
            mock_genai_client.assert_called_once()
            # Lần 2 dùng lại cache client thay vì khởi tạo lại
            self.assertIs(adapter.get_vision_client(), client)
            mock_genai_client.assert_called_once()
            # Lỗi non-transient (401) không retry vô ích mà ném RuntimeError ngay
            client.models.generate_content.side_effect = RuntimeError("401 Unauthorized")
            with self.assertRaises(RuntimeError):
                adapter.ask_multimodal_vision(b"\xff\xd8\xff", "Mô tả ảnh", "System prompt")
            self.assertEqual(client.models.generate_content.call_count, 1)


class TestSQLiteSessionPersistencePoint7(unittest.TestCase):
    def test_sessions_persist_slots_turns_clarification_and_facets_across_restarts(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "sessions.sqlite3"
            mgr1 = DialogueSessionManager(max_history_turns=5, session_timeout_sec=120.0, db_path=db_path)
            try:
                sess = mgr1.get_session(track_id=12)
                sess.slots.update_from_query("Thủ tục đăng ký kết hôn cần giấy tờ gì?")
                sess.add_turn(
                    question="Thủ tục đăng ký kết hôn cần giấy tờ gì?",
                    answer="Cần CCCD và giấy xác nhận tình trạng hôn nhân.",
                    source_type="local",
                )
                mgr1.suggest_next_questions(
                    sess,
                    last_question="Thủ tục đăng ký kết hôn cần giấy tờ gì?",
                    answer="Cần CCCD và giấy xác nhận tình trạng hôn nhân.",
                    source_type="local",
                    max_suggestions=1,
                    ros_enabled=True,
                )
                sess.set_awaiting_clarification("Lệ phí bao nhiêu?", "procedure_name")
                mgr1.save_session(sess)
            finally:
                mgr1.close()

            mgr2 = DialogueSessionManager(max_history_turns=5, session_timeout_sec=120.0, db_path=db_path)
            try:
                reloaded = mgr2.get_session(track_id=12)
                self.assertEqual(reloaded.slots.procedure_name, "đăng ký kết hôn")
                self.assertEqual(len(reloaded.turns), 1)
                self.assertEqual(reloaded.state, SessionState.AWAITING_CLARIFICATION)
                self.assertEqual(reloaded.pending_raw_query, "Lệ phí bao nhiêu?")
                self.assertIn("documents", reloaded.slots.asked_facets)
                self.assertIn("fee", reloaded.slots.suggested_facets)
            finally:
                mgr2.close()

    def test_expired_sessions_are_pruned_on_reload(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "sessions_expired.sqlite3"
            mgr1 = DialogueSessionManager(max_history_turns=5, session_timeout_sec=10.0, db_path=db_path)
            try:
                sess = mgr1.get_session(track_id=7)
                sess.slots.update_from_query("Làm hộ chiếu cần gì?")
                sess.last_active_at = time.time() - 60.0
                mgr1.save_session(sess)
            finally:
                mgr1.close()

            mgr2 = DialogueSessionManager(max_history_turns=5, session_timeout_sec=10.0, db_path=db_path)
            try:
                self.assertNotIn(7, mgr2.sessions)
            finally:
                mgr2.close()


class TestProactiveNextQuestionSuggestion(unittest.TestCase):
    def test_dst_suggests_unasked_facets_without_duplicates_and_skips_guardrail(self):
        with tempfile.TemporaryDirectory(prefix="test_s6_dst_") as td:
            mgr = DialogueSessionManager(max_history_turns=5, db_path=Path(td) / "sessions.sqlite3")
            try:
                sess = mgr.get_session(0)
                sess.slots.update_from_query("Thủ tục đăng ký kết hôn cần những giấy tờ gì?")

                s1 = mgr.suggest_next_questions(
                    sess,
                    last_question="Thủ tục đăng ký kết hôn cần những giấy tờ gì?",
                    answer="Quý khách cần chuẩn bị CCCD và tờ khai.",
                    source_type="local",
                    max_suggestions=1,
                    ros_enabled=True,
                )
                self.assertEqual(len(s1), 1)
                self.assertIn("lệ phí", s1[0].lower())

                s2 = mgr.suggest_next_questions(
                    sess,
                    last_question="Thế lệ phí bao nhiêu tiền?",
                    answer="Miễn lệ phí đối với công dân Việt Nam.",
                    source_type="local",
                    max_suggestions=1,
                    ros_enabled=True,
                )
                self.assertEqual(len(s2), 1)
                self.assertIn("thời hạn", s2[0].lower())

                # Bỏ qua gợi ý nếu phản hồi đến từ Guardrail hoặc Error
                s_guard = mgr.suggest_next_questions(
                    sess,
                    last_question="Xin chào",
                    answer="Xin chào",
                    source_type="guardrail_chitchat",
                    max_suggestions=1,
                    ros_enabled=True,
                )
                self.assertEqual(s_guard, [])
            finally:
                mgr.close()

    def test_navigation_suggestion_targets_notary_counter_when_procedure_is_notarization(self):
        with tempfile.TemporaryDirectory(prefix="test_s6_nav_") as td:
            mgr = DialogueSessionManager(max_history_turns=5, db_path=Path(td) / "sessions.sqlite3")
            try:
                sess = mgr.get_session(0)
                sess.slots.update_from_query("Thủ tục chứng thực chữ ký mất phí bao nhiêu, làm trong bao lâu, ở đâu?")
                sess.slots.record_facets(
                    "Thủ tục chứng thực chữ ký lệ phí bao nhiêu, giải quyết trong bao lâu, nộp ở đâu và cần giấy tờ gì?",
                    "",
                )

                s_nav = mgr.suggest_next_questions(
                    sess,
                    last_question="Chứng thực cần giấy tờ gì và ở đâu?",
                    answer="Cần bản chính giấy tờ tùy thân.",
                    source_type="local",
                    max_suggestions=1,
                    ros_enabled=True,
                )
                self.assertEqual(len(s_nav), 1)
                self.assertIn("Phòng Công chứng", s_nav[0])
            finally:
                mgr.close()

    @patch("src.pipeline.AudioRecorder")
    @patch("src.pipeline.SpeechToText")
    @patch("src.pipeline.AdministrativeRAG")
    @patch("src.pipeline.TextToSpeech")
    def test_pipeline_returns_suggested_questions_and_updates_hud_telemetry(
        self, mock_tts, mock_rag_cls, mock_stt, mock_rec
    ):
        mock_rag = MagicMock()
        mock_rag.vector_store = None
        mock_rag.query.return_value = {
            "answer": "Hồ sơ làm CCCD gồm tờ khai thu nhận thông tin căn cước.",
            "sources": ["luat_can_cuoc.txt"],
            "found_in_docs": True,
            "source_type": "local",
            "warning_issued": False,
            "is_clarification": False,
            "latency": {"total_sec": 0.12},
        }
        mock_rag_cls.return_value = mock_rag

        with tempfile.TemporaryDirectory(prefix="test_s6_p1_") as td, \
             patch("src.pipeline.ROSBridgeClient"), patch("src.pipeline.ROSBridgeMonitor"):
            pipeline = VoiceAgentPipeline(
                record_mode="ptt",
                tts_enabled=False,
                vision_enabled=False,
                ros_enabled=True,
                auto_start_bridge=False,
                session_db_path=Path(td) / "sessions.sqlite3",
            )
            try:
                pipeline._try_route_robot_command = MagicMock(return_value=None)
                pipeline.ambiguity_detector.evaluate = MagicMock(return_value=MagicMock(is_ambiguous=False))

                res = pipeline.process_text(
                    "Thủ tục làm căn cước công dân cần giấy tờ gì?",
                    speak=False,
                    play_audio=False,
                    streaming_tts=False,
                )
                self.assertEqual(len(res["suggested_questions"]), 1)
                self.assertIn("lệ phí", res["suggested_questions"][0].lower())
                self.assertEqual(pipeline.telemetry["last_suggestion"], res["suggested_questions"][0])

                # HUD renderer hiển thị dòng gợi ý không gây lỗi dựng khung hình
                frame = np.zeros((720, 960, 3), dtype=np.uint8)
                rendered = DevHUDVisualizer().render(frame, None, pipeline.telemetry)
                self.assertEqual(rendered.shape, (720, 960, 3))
            finally:
                pipeline.cleanup()


class TestFullDuplexBargeInPoint2(unittest.TestCase):
    def test_detect_barge_in_rms_handles_silence_speech_and_nan(self):
        silence = np.zeros(1600, dtype=np.float32)
        hit_s, rms_s = AudioRecorder.detect_barge_in_rms(silence, threshold=0.045)
        self.assertFalse(hit_s)
        self.assertAlmostEqual(rms_s, 0.0, places=5)

        nan_chunk = np.full(1600, np.nan, dtype=np.float32)
        hit_n, rms_n = AudioRecorder.detect_barge_in_rms(nan_chunk, threshold=0.045)
        self.assertFalse(hit_n)
        self.assertEqual(rms_n, 0.0)

        speech = np.full(1600, 0.15, dtype=np.float32)
        hit_v, rms_v = AudioRecorder.detect_barge_in_rms(speech, threshold=0.045)
        self.assertTrue(hit_v)
        self.assertGreater(rms_v, 0.10)

    def test_tts_interrupt_stops_drain_queue_under_50ms(self):
        tts = TextToSpeech(engine_mode="local", init_audio=False)
        q_audio: "queue.Queue[Path]" = queue.Queue()
        stop_evt = threading.Event()
        played_items = []

        def slow_play(path, block=True, stop_event=None):
            played_items.append(path)
            tts._is_playing_event.set()
            try:
                deadline = time.monotonic() + 2.0
                while (
                    time.monotonic() < deadline
                    and not tts._interrupted_event.is_set()
                    and not (stop_event is not None and stop_event.is_set())
                ):
                    time.sleep(0.01)
            finally:
                tts._is_playing_event.clear()

        tts.play = slow_play

        try:
            with tempfile.TemporaryDirectory() as tmpdir:
                f1 = Path(tmpdir) / "s1.wav"
                f2 = Path(tmpdir) / "s2.wav"
                f1.write_bytes(b"RIFF")
                f2.write_bytes(b"RIFF")
                q_audio.put(f1)
                q_audio.put(f2)
                q_audio.put(None)

                holder = {"done": False}

                def runner():
                    tts._drain_audio_queue_playback(q_audio, stop_evt, should_play=True)
                    holder["done"] = True

                t = threading.Thread(target=runner, daemon=True)
                t.start()

                time.sleep(0.05)
                latency_ms = tts.interrupt()
                t.join(timeout=0.5)

                self.assertTrue(holder["done"])
                self.assertLess(latency_ms, 50.0)
                self.assertEqual(len(played_items), 1)
                self.assertTrue(tts._interrupted_event.is_set())
        finally:
            tts.stop()

    @patch("src.pipeline.AudioRecorder")
    @patch("src.pipeline.SpeechToText")
    @patch("src.pipeline.AdministrativeRAG")
    @patch("src.pipeline.TextToSpeech")
    def test_pipeline_interrupt_speaking_on_barge_in(
        self, mock_tts_cls, mock_rag_cls, mock_stt, mock_rec
    ):
        mock_rag = MagicMock()
        mock_rag.vector_store = None
        mock_rag_cls.return_value = mock_rag
        real_tts = TextToSpeech(engine_mode="local", init_audio=False)
        mock_tts_cls.return_value = real_tts

        with tempfile.TemporaryDirectory(prefix="test_s6_bi_") as td:
            pipeline = VoiceAgentPipeline(
                record_mode="vad",
                tts_enabled=True,
                vision_enabled=False,
                ros_enabled=False,
                auto_start_bridge=False,
                session_db_path=Path(td) / "sessions.sqlite3",
            )
            try:
                real_tts._is_playing_event.set()
                ms = pipeline.interrupt_speaking_on_barge_in(reason="hud_spacebar")
                self.assertLess(ms, 50.0)
                self.assertFalse(real_tts._is_playing_event.is_set())
                self.assertEqual(pipeline.telemetry["barge_in_count"], 1)
                self.assertEqual(pipeline.telemetry["status"], "BARGE_IN_INTERRUPTED")
            finally:
                real_tts.stop()
                pipeline.cleanup()


class TestAuditFixesRegression(unittest.TestCase):
    def test_dev_mode_imports_cleanly_and_spacebar_triggers_barge_in(self):
        import dev_mode

        with patch("dev_mode.VoiceAgentPipeline") as mock_pipe_cls, patch(
            "dev_mode.DevHUDVisualizer"
        ):
            mock_pipe = MagicMock()
            mock_pipe.tts.is_speaking.return_value = True
            mock_pipe.is_busy.return_value = False
            mock_pipe_cls.return_value = mock_pipe

            dash = dev_mode.DevModeDashboard(tts_enabled=True, vision_enabled=False, ros_enabled=False)
            with patch.object(dash, "_dispatch_action") as mock_disp:
                dash._toggle_or_start_mic()

            mock_pipe.interrupt_speaking_on_barge_in.assert_called_once_with(reason="hud_spacebar")
            mock_disp.assert_called_once_with("mic")

    def test_ambiguity_detector_uses_calibrated_similarity_threshold(self):
        from src.rag.ambiguity_detector import AmbiguityDetector
        from src.rag.dialogue_manager import DialogueSession

        doc1 = MagicMock(metadata={"source_file": "thu_tuc_cap_the_can_cuoc.txt"})
        doc2 = MagicMock(metadata={"source_file": "thu_tuc_dang_ky_tam_tru.txt"})

        detector = AmbiguityDetector()
        self.assertGreaterEqual(detector.similarity_threshold, 0.72)

        # Vùng [0.55, 0.72) trước đây bị lọt qua Lớp 2 -> nay phải kích hoạt hỏi làm rõ
        res_mid = detector.vector_entropy_check(
            "thủ tục cần gì", [(doc1, 0.62), (doc2, 0.60)], session=DialogueSession(track_id=0)
        )
        self.assertTrue(res_mid.is_ambiguous)

        # Trên ngưỡng (>= 0.72) -> tự tin đi thẳng RAG
        res_high = detector.vector_entropy_check(
            "thủ tục cần gì", [(doc1, 0.76), (doc2, 0.73)], session=DialogueSession(track_id=0)
        )
        self.assertFalse(res_high.is_ambiguous)

    def test_tts_nonblocking_play_clears_playing_event_after_return(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            wav_path = Path(tmpdir) / "beep.wav"
            wav_path.write_bytes(b"RIFF" + b"\x00" * 64)
            tts = TextToSpeech(engine_mode="local", init_audio=False)
            tts._init_audio = True
            try:
                with patch("src.audio.tts.pygame.mixer.get_init", return_value=True), patch(
                    "src.audio.tts.pygame.mixer.music.load"
                ), patch("src.audio.tts.pygame.mixer.music.play"), patch(
                    "src.audio.tts.pygame.mixer.music.get_busy", return_value=False
                ):
                    ok = tts.play(wav_path, block=False)
                self.assertTrue(ok)
                self.assertFalse(tts._is_playing_event.is_set())
                with patch("src.audio.tts.pygame.mixer.get_init", return_value=True), patch(
                    "src.audio.tts.pygame.mixer.music.get_busy", return_value=False
                ):
                    self.assertFalse(tts.is_speaking())
            finally:
                tts.stop()

    def test_recorder_barge_in_monitor_and_silent_ptt_bounce_filter(self):
        rec = AudioRecorder()
        triggered = threading.Event()
        stop_ev = threading.Event()
        loud_chunk = np.full((1280, 1), 0.25, dtype=np.float32)

        class _FakeInput:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self, n):
                return loud_chunk, False

        with patch("src.audio.recorder.sd.InputStream", return_value=_FakeInput()):
            t = rec.start_barge_in_monitor(
                on_barge_in=triggered.set,
                stop_event=stop_ev,
                energy_threshold=0.045,
                trigger_chunks=2,
                grace_sec=0.0,
            )
            triggered.wait(timeout=1.0)
            stop_ev.set()
            t.join(timeout=1.0)
        self.assertTrue(triggered.is_set())

        # Bấm Space dừng ngay trong nền im lặng hoàn toàn -> không đẩy rác vào STT
        bounce_stop = threading.Event()
        silent_chunk = np.zeros((1600, 1), dtype=np.float32)
        cnt = {"n": 0}

        class _FakeSilentInput:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self, n):
                cnt["n"] += 1
                if cnt["n"] >= 4:
                    bounce_stop.set()
                return silent_chunk, False

        with patch("src.audio.recorder.sd.InputStream", return_value=_FakeSilentInput()):
            out = rec.record_until_event(bounce_stop, silence_duration=1.0, max_duration=2.0)
        self.assertEqual(len(out), 0)

    def test_sqlite_corrupt_row_resilience_and_monotonic_turn_id(self):
        import sqlite3

        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "corrupt.sqlite3"
            mgr1 = DialogueSessionManager(max_history_turns=3, db_path=db_path)
            try:
                sess = mgr1.get_session(5)
                for idx in range(1, 8):
                    sess.add_turn(f"Hỏi {idx}", f"Đáp {idx}")
                self.assertEqual([t.turn_id for t in sess.turns], [5, 6, 7])
                mgr1.save_session(sess)
            finally:
                mgr1.close()

            conn = sqlite3.connect(db_path)
            try:
                conn.execute(
                    "INSERT INTO dialogue_sessions VALUES (99, 1.0, ?, 'INVALID_JSON', '[]', 'NORMAL', NULL, NULL, NULL)",
                    (time.time(),),
                )
                conn.commit()
            finally:
                conn.close()

            mgr2 = DialogueSessionManager(max_history_turns=3, db_path=db_path)
            try:
                self.assertIn(5, mgr2.sessions)
                self.assertNotIn(99, mgr2.sessions)
                reloaded = mgr2.get_session(5)
                reloaded.add_turn("Hỏi 8", "Đáp 8")
                self.assertEqual(reloaded.turns[-1].turn_id, 8)
            finally:
                mgr2.close()

    @patch("src.pipeline.AudioRecorder")
    @patch("src.pipeline.SpeechToText")
    @patch("src.pipeline.AdministrativeRAG")
    @patch("src.pipeline.TextToSpeech")
    def test_pipeline_busy_lock_ownership_and_clarification_status_preserved(
        self, mock_tts_cls, mock_rag_cls, mock_stt_cls, mock_rec_cls
    ):
        mock_rag = MagicMock()
        mock_rag.vector_store = None
        mock_rag.similarity_threshold = 0.70
        mock_rag_cls.return_value = mock_rag

        with tempfile.TemporaryDirectory(prefix="test_s6_lock_") as td:
            pipeline = VoiceAgentPipeline(
                record_mode="ptt",
                tts_enabled=False,
                vision_enabled=False,
                ros_enabled=False,
                auto_start_bridge=False,
                session_db_path=Path(td) / "sessions.sqlite3",
            )
            try:
                # Giả lập luồng khác đang giữ khóa bận -> release_busy từ luồng hiện tại KHÔNG được mở nhầm
                with pipeline._state_lock:
                    pipeline._is_busy = True
                    pipeline._busy_owner = -999999
                    pipeline._busy_depth = 1
                pipeline.release_busy()
                self.assertTrue(pipeline.is_busy())
                self.assertIsNone(pipeline.process_audio(np.ones(1600, dtype=np.float32), speak=False))

                # Trả khóa hợp lệ để test giữ nguyên telemetry["status"] == "AWAITING_CLARIFICATION"
                with pipeline._state_lock:
                    pipeline._is_busy = False
                    pipeline._busy_owner = None
                    pipeline._busy_depth = 0
                res = pipeline.process_text("Làm cái này hết bao nhiêu tiền?", speak=False)
                self.assertTrue(res["is_clarification"])
                self.assertEqual(pipeline.telemetry["status"], "AWAITING_CLARIFICATION")
            finally:
                pipeline.cleanup()

    def test_ingest_docx_python_docx_fallback_and_backup_restore_on_error(self):
        import docx
        from src.rag import ingest as ingest_mod

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            data_dir = tmp / "data"
            db_dir = tmp / "vector_db"
            data_dir.mkdir()
            db_dir.mkdir()
            sentinel = db_dir / "existing.bin"
            sentinel.write_bytes(b"KEEP_ME")

            doc_file = docx.Document()
            doc_file.add_paragraph("QUY ĐỊNH THỦ TỤC HÀNH CHÍNH: TEST DOCX")
            doc_file.add_paragraph("Điều 1. Nội dung kiểm thử docx.")
            doc_file.save(str(data_dir / "thu_tuc_docx_test.docx"))

            with patch.object(ingest_mod, "DATA_DIR", data_dir), patch.object(
                ingest_mod, "VECTOR_DB_DIR", db_dir
            ), patch.dict(sys.modules, {"docx2txt": None}):
                docs = ingest_mod.load_all_documents()
                self.assertEqual(len(docs), 1)
                self.assertIn("TEST DOCX", docs[0].page_content)

                with patch.object(ingest_mod, "get_embedding_model"), patch.object(
                    ingest_mod.Chroma, "from_documents", side_effect=RuntimeError("API 429 quota")
                ):
                    with self.assertRaises(RuntimeError):
                        ingest_mod.build_vector_store()

                self.assertTrue(sentinel.exists())
                self.assertEqual(sentinel.read_bytes(), b"KEEP_ME")


class TestSystemOptimizations(unittest.TestCase):
    def test_piper_prewarm_runs_async_when_pipeline_initializes_with_tts(self):
        from src.audio.local_tts import LocalTTSEngine

        engine = LocalTTSEngine()
        fake_voice = MagicMock()
        with patch.object(engine, "_check_piper_availability", return_value=True), patch.object(
            engine, "_get_piper_voice", return_value=fake_voice
        ) as mock_get_voice:
            started = engine.warm_up(async_load=True)
            self.assertTrue(started)
            if engine._warm_thread is not None:
                engine._warm_thread.join(timeout=1.0)
            mock_get_voice.assert_called_once()

        with tempfile.TemporaryDirectory(prefix="test_s6_warm_") as td, \
             patch("src.pipeline.AudioRecorder"), patch("src.pipeline.SpeechToText"), patch(
            "src.pipeline.AdministrativeRAG"
        ) as mock_rag_cls, patch("src.pipeline.TextToSpeech") as mock_tts_cls:
            mock_rag_cls.return_value = MagicMock(vector_store=None, similarity_threshold=0.72)
            pipe = VoiceAgentPipeline(
                record_mode="ptt",
                tts_enabled=True,
                vision_enabled=False,
                ros_enabled=False,
                auto_start_bridge=False,
                session_db_path=Path(td) / "sessions.sqlite3",
            )
            try:
                mock_tts_cls.return_value.warm_up.assert_called_once_with(async_load=True)
            finally:
                pipe.cleanup()

    def test_hud_caches_vectorized_synthetic_background_across_frames(self):
        hud = DevHUDVisualizer(target_width=960, target_height=720)
        base_ref = hud._synthetic_base_canvas
        self.assertIsNotNone(base_ref)
        self.assertEqual(base_ref.shape, (720, 960, 3))

        frame1 = hud.render(None, None, {"status": "STANDBY"})
        frame2 = hud.render(None, None, {"status": "SPEAKING"})
        self.assertIs(hud._synthetic_base_canvas, base_ref)
        self.assertEqual(frame1.shape, (720, 960, 3))
        self.assertEqual(frame2.shape, (720, 960, 3))

    def test_hybrid_bm25_cosine_promotes_exact_legal_code_and_blocks_unrelated_noise(self):
        from langchain_core.documents import Document
        from src.rag.retriever import AdministrativeRAG

        doc_decree = Document(
            page_content="Thông tư 73/2024/TT-BTC quy định miễn lệ phí cấp thẻ căn cước lần đầu.",
            metadata={"source_file": "thu_tuc_cap_the_can_cuoc.txt"},
        )
        doc_noise = Document(
            page_content="Quy trình cấp đổi giấy phép lái xe hạng B2 trực tuyến.",
            metadata={"source_file": "gplx.txt"},
        )

        with patch("src.rag.retriever.get_embedding_model"), patch("src.rag.retriever.Chroma"), patch(
            "src.rag.retriever.get_llm_model"
        ):
            rag = AdministrativeRAG(similarity_threshold=0.72)
            rag.enable_web_search = False
            rag.load_bm25_index([doc_decree, doc_noise])

            # 1) Điểm dense 0.65 (< 0.72) nhưng trùng mã thông tư 73/2024/TT-BTC -> BM25 hợp nhất kéo lên >= 0.72
            rag.vector_store.similarity_search_with_relevance_scores = MagicMock(
                return_value=[(doc_decree, 0.65), (doc_noise, 0.30)]
            )
            rag.chain = MagicMock()
            rag.chain.invoke.return_value = "Miễn lệ phí cấp mới theo Thông tư 73/2024/TT-BTC."

            res_hit = rag.query("Thông tư 73/2024/TT-BTC miễn lệ phí căn cước?")
            self.assertTrue(res_hit["found_in_docs"])
            self.assertEqual(res_hit["source_type"], "local")
            self.assertIn("thu_tuc_cap_the_can_cuoc.txt", res_hit["sources"])

            # 2) Câu hỏi OOD (không trúng mã hiệu, dense 0.30) -> tuyệt đối không bị nâng điểm giả
            res_ood = rag.query("Hôm nay giá vàng thế giới bao nhiêu?")
            self.assertFalse(res_ood["found_in_docs"])
            self.assertEqual(res_ood["source_type"], "refusal")

            # 3) Câu hỏi OOD ('visa') lẫn câu lạc đề không kích hoạt OOD ('xin miễn') -> không bị nâng điểm giả >= 0.72
            doc_passport = Document(
                page_content="Thủ tục cấp hộ chiếu phổ thông cần giấy tờ tùy thân.",
                metadata={"source_file": "thu_tuc_cap_ho_chieu.txt"},
            )
            rag.load_bm25_index([doc_decree, doc_passport])
            fused_visa = rag._hybrid_bm25_fusion(
                "Thủ tục xin visa du lịch Nhật Bản cần giấy tờ gì?",
                [(doc_passport, 0.6551)],
                k=3,
            )
            self.assertLess(fused_visa[0][1], 0.72)
            fused_nearmiss = rag._hybrid_bm25_fusion(
                "Hồ sơ xin trợ cấp thất nghiệp trực tuyến gửi ở đâu?",
                [(doc_passport, 0.65)],
                k=3,
            )
            self.assertLess(fused_nearmiss[0][1], 0.72)

    def test_kalman_velocity_maintains_track_across_fast_motion_and_short_occlusion(self):
        from src.vision.tracker import PersonTracker

        tracker = PersonTracker(iou_threshold=0.25, max_missing_frames=5)
        frame_area = 640.0 * 480.0

        # Các frame 1-3 đi ngang sang phải +55px/frame (IoU 0.29 > 0.25 -> thiết lập vận tốc Kalman vx)
        boxes = [
            [40.0, 100.0, 140.0, 340.0],
            [95.0, 100.0, 195.0, 340.0],
            [150.0, 100.0, 250.0, 340.0],
        ]
        for b in boxes:
            res = tracker.update([{"bbox": b, "confidence": 0.9, "area_ratio": 0.1}], frame_area)
            self.assertEqual(len(res), 1)
            self.assertEqual(res[0].track_id, 1)

        # Frame 4 mất dấu hoàn toàn 1 khung hình -> Kalman tiếp tục tịnh tiến mượt vùng dự đoán
        tracker.update([], frame_area)

        # Frame 5 xuất hiện ở x=[260..360] (cách vị trí quan sát cuối 250px -> IoU thuần = 0.0!)
        # Nhờ Kalman 2D tịnh tiến qua frame che khuất + frame 5, tracker vẫn khớp Track ID #1 chính xác
        res_recover = tracker.update(
            [{"bbox": [260.0, 100.0, 360.0, 340.0], "confidence": 0.9, "area_ratio": 0.1}],
            frame_area,
        )
        visible = [t for t in res_recover if t.missing_frames == 0]
        self.assertEqual(len(visible), 1)
        self.assertEqual(visible[0].track_id, 1)

    def test_vision_monitoring_loop_throttles_when_greeting_paused(self):
        from src.vision.visual_context import VisionContextManager
        from src.vision.detector import DetectionResult

        mock_cam = MagicMock()
        mock_cam.is_connected = True
        mock_cam.get_frame.return_value = np.zeros((480, 640, 3), dtype=np.uint8)
        mock_det = MagicMock()
        mock_det.detect.return_value = DetectionResult()

        vcm = VisionContextManager(camera=mock_cam, detector=mock_det)
        vcm.greeting_paused = True
        vcm._is_monitoring = True

        sleep_calls = []

        def fake_sleep(dur):
            sleep_calls.append(dur)
            vcm._is_monitoring = False

        with patch("src.vision.visual_context.time.sleep", side_effect=fake_sleep):
            vcm._monitoring_loop()

        self.assertEqual(sleep_calls, [0.25])


class TestPhaseABugFixRegressions(unittest.TestCase):
    def test_guardrail_allows_cc_shorthand(self):
        from src.rag.guardrail import GuardrailManager

        gm = GuardrailManager()
        res = gm.evaluate("Thủ tục làm cc mới ở đâu?")
        self.assertFalse(res.get("handled", False))

    def test_visual_query_explicit_vs_admin_false_positive(self):
        from src.vision.visual_context import VisionContextManager

        vcm = VisionContextManager(camera=MagicMock(), detector=MagicMock())
        self.assertTrue(vcm.is_visual_query("Bạn thấy tôi rõ không?"))
        self.assertFalse(vcm.is_visual_query("Đi làm CCCD cần cầm gì?"))

    def test_dialogue_update_slots_resets_on_procedure_change(self):
        from src.rag.dialogue_manager import DialogueSession

        sess = DialogueSession(track_id=1)
        sess.update_slots(procedure_name="thẻ căn cước", target_citizen="Trẻ em dưới 14 tuổi")
        sess.slots.asked_facets.append("fee")
        sess.update_slots(procedure_name="đăng ký kết hôn")
        self.assertEqual(sess.slots.procedure_name, "đăng ký kết hôn")
        self.assertIsNone(sess.slots.target_citizen)
        self.assertEqual(sess.slots.asked_facets, [])

    def test_sqlite_operational_error_does_not_quarantine_db(self):
        import sqlite3
        import tempfile
        from src.rag.dialogue_manager import DialogueSessionManager

        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "sessions.sqlite3"
            db_path.write_bytes(b"valid_placeholder")
            with patch.object(
                DialogueSessionManager,
                "_init_sqlite_store",
                side_effect=sqlite3.OperationalError("database is locked"),
            ):
                mgr = DialogueSessionManager(db_path=str(db_path))
                try:
                    self.assertIsNone(mgr._conn)
                    self.assertTrue(db_path.exists())
                    self.assertEqual(list(Path(tmpdir).glob("*.corrupt.*")), [])
                finally:
                    mgr.close()

    def test_tracker_rotation_plus_kalman_no_double_shift(self):
        from src.vision.tracker import PersonTracker

        tracker = PersonTracker()
        tracker.set_angular_velocity(0.5)
        with patch("src.vision.tracker.time.time", side_effect=[100.0, 100.2, 100.4]):
            t1 = tracker.update(
                [{"bbox": [200.0, 100.0, 280.0, 300.0], "area_ratio": 0.1, "confidence": 0.9}],
                frame_area=640 * 480,
                frame_width=640,
                hfov_rad=1.0,
            )
            tid = t1[0].track_id
            # Robot quay trái omega_z=0.5 trong dt=0.2s -> delta_x = 0.5*0.2*(640/1.0) = +64 px
            t2 = tracker.update(
                [{"bbox": [264.0, 100.0, 344.0, 300.0], "area_ratio": 0.1, "confidence": 0.9}],
                frame_area=640 * 480,
                frame_width=640,
                hfov_rad=1.0,
            )
            self.assertEqual(t2[0].track_id, tid)
            self.assertLess(abs(t2[0]._vx), 1.0)


class TestWave1To4AuditRegressions(unittest.TestCase):
    """Kiểm thử hồi quy bao phủ Wave 1-4 (12 thủ tục, CM-1..CM-7, RobotBackend, ROS protocol & WS)."""

    def test_all_12_procedures_exist_and_slots_extract_bhyt_and_hkd(self):
        from src.rag.dialogue_manager import SessionSlots

        data_dir = PROJECT_ROOT / "data"
        txt_files = sorted(p.name for p in data_dir.glob("thu_tuc_*.txt"))
        self.assertGreaterEqual(len(txt_files), 12)
        self.assertIn("thu_tuc_cap_lai_the_bao_hiem_y_te.txt", txt_files)
        self.assertIn("thu_tuc_dang_ky_ho_kinh_doanh.txt", txt_files)

        s_bhyt = SessionSlots()
        s_bhyt.update_from_query("Cấp lại thẻ BHYT bị mất cần giấy tờ gì?")
        self.assertIn("bảo hiểm y tế", (s_bhyt.procedure_name or "").lower())

        s_hkd = SessionSlots()
        s_hkd.update_from_query("Thủ tục đăng ký hộ kinh doanh cá thể nộp ở đâu?")
        self.assertIn("hộ kinh doanh", (s_hkd.procedure_name or "").lower())

    def test_robot_backend_abstraction_and_protocol_safety(self):
        from src.ros.bridge_client import (
            AlphaMiniAdapter,
            ROS2BridgeBackend,
            RobotBackend,
            RobotIntentParser,
            parse_robot_voice_command,
        )
        from src.ros.protocol import create_cmd_vel_command

        parser = RobotIntentParser()
        parsed = parser.parse("Chạy tới một chút")
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed["intent"], "cmd_vel")
        self.assertIsNone(parse_robot_voice_command("Đóng bảo hiểm y tế ở đâu?"))

        with self.assertRaises(ValueError):
            create_cmd_vel_command(linear_x=0.25, angular_z=0.0, duration_sec=0.0)

        mock_client = MagicMock()
        mock_client.is_bridge_alive.return_value = True
        mock_client.emergency_stop.return_value = {"ok": True}
        ros_backend = ROS2BridgeBackend(client=mock_client)
        self.assertIsInstance(ros_backend, RobotBackend)
        self.assertTrue(ros_backend.is_available())
        self.assertEqual(ros_backend.stop()["ok"], True)

        alpha = AlphaMiniAdapter()
        self.assertIsInstance(alpha, RobotBackend)
        self.assertFalse(alpha.is_available())
        self.assertTrue(alpha.set_eye_led("cyan")["supported"])

    def test_ws_client_non_wsl_guard(self):
        from src.ros.ws_client import get_wsl_gateway_ip

        with patch("src.ros.ws_client._is_wsl_environment", return_value=False):
            self.assertIsNone(get_wsl_gateway_ip())

    def test_dec13_patch_regressions_guarded(self):
        """Bảo vệ hồi quy các bản vá 13/12: chuyển thủ tục, OOD thuê nhà, visual 'hộ', guardrail & clarif."""
        from langchain_core.documents import Document
        from src.rag.ambiguity_detector import AmbiguityDetector
        from src.rag.dialogue_manager import DialogueSession, SessionSlots
        from src.rag.guardrail import GuardrailManager
        from src.rag.retriever import AdministrativeRAG
        from src.vision.visual_context import VisionContextManager
        from src.vision.hud_renderer import DevHUDVisualizer

        # 1. SessionSlots: 'ho so do' không khớp nhầm 'so do', 'đăng ký khai sinh cần thẻ căn cước' giữ đúng khai sinh
        s1 = SessionSlots()
        s1.update_from_query("ho so do can gi vay")
        self.assertIsNone(s1.procedure_name)
        s1.update_from_query("Đăng ký khai sinh cần thẻ căn cước không?")
        self.assertIn("khai sinh", (s1.procedure_name or "").lower())

        # 2. AmbiguityDetector: thủ tục BHYT không bị 'CCCD' cướp, tái cấu trúc giữ tự nhiên
        mock_store = MagicMock()
        mock_store.get.return_value = {
            "metadatas": [
                {
                    "source_file": "thu_tuc_cap_lai_the_bao_hiem_y_te.txt",
                    "procedure_title": "CẤP LẠI, CẤP ĐỔI THẺ BẢO HIỂM Y TẾ (BHYT)",
                }
            ]
        }
        det = AmbiguityDetector(vector_store=mock_store)
        ent = det.extract_procedure_entity("Cấp lại thẻ BHYT có cần CCCD không?")
        self.assertIsNotNone(ent)
        self.assertIn("bảo hiểm y tế", ent.lower())
        rec_q = det.reconstruct_query(
            original_query="Làm cái này cần những gì?",
            user_clarification="Cấp lại Hộ chiếu",
            session=DialogueSession(track_id=501),
        )
        self.assertNotIn("cấp lại Cấp", rec_q)

        # 3. Retriever: chuyển thủ tục mới khi session giữ thủ tục cũ (mutate_session=False) không ghép tiền tố cũ
        sess = DialogueSession(track_id=502)
        sess.slots.procedure_name = "Thẻ Căn cước"
        seen_q = []
        with patch("src.rag.retriever.get_embedding_model"), patch("src.rag.retriever.Chroma"), patch(
            "src.rag.retriever.get_llm_model"
        ):
            rag = AdministrativeRAG(similarity_threshold=0.72)
            rag.enable_web_search = False
            rag.vector_store.similarity_search_with_relevance_scores = lambda q, k=3: seen_q.append(q) or []
            rag.query("Đăng ký kết hôn hết bao nhiêu tiền?", session=sess, ambiguity_detector=det)
            self.assertEqual(seen_q[-1], "Đăng ký kết hôn hết bao nhiêu tiền?")

        # 4. OOD guard: 'hợp đồng thuê nhà' không bị 'dong thue' chặn, 'Thông tư 06' vượt token số 06 trong KB
        from src.rag.retriever import _LocalFastIndex, BM25Lite
        tam_tru_doc = Document(
            page_content="QUY ĐỊNH THỦ TỤC: ĐĂNG KÝ TẠM TRÚ\nĐiều 1. Hợp đồng thuê nhà, thời hạn dưới 06 tuổi.",
            metadata={"source_file": "thu_tuc_dang_ky_tam_tru.txt"},
        )
        fast_idx = _LocalFastIndex([tam_tru_doc] * 10)
        bm25 = BM25Lite([tam_tru_doc] * 10)
        res_rent = fast_idx.try_retrieve("Đăng ký tạm trú cần hợp đồng thuê nhà không?", bm25=bm25, k=3)
        self.assertIsNotNone(res_rent)
        res_circ = fast_idx.try_retrieve("Thông tư 06 quy định đăng ký tạm trú thế nào?", bm25=bm25, k=3)
        self.assertIsNone(res_circ)

        # 5. Guardrail: 'Thủ tục nấu bún bò Huế' vẫn bị deflect, unaccented 'mo quan' không bị chặn
        gm = GuardrailManager()
        g_bun = gm.evaluate("Thủ tục nấu bún bò Huế cần gì?")
        self.assertTrue(g_bun["handled"])
        self.assertEqual(g_bun["action"], "deflect")
        self.assertFalse(gm.evaluate("mo quan ca phe can giay to gi")["handled"])

        # 6. Visual: không nhận nhầm 'kiểm tra giấy tờ đăng ký hộ kinh doanh' vì chữ 'hộ'
        vcm = VisionContextManager(camera=MagicMock(), detector=MagicMock())
        self.assertFalse(vcm.is_visual_query("Kiểm tra giấy tờ đăng ký hộ kinh doanh giúp tôi"))
        self.assertTrue(vcm.is_visual_query("Đọc giúp tôi thẻ căn cước này"))

        # 7. HUD _safe_int với Inf không crash OverflowError
        self.assertEqual(DevHUDVisualizer._safe_int(float("inf"), default=7), 7)

        # 8. Pipeline clarification regex chấp nhận 'dạ số 1', 'chọn cái số 1', 'số 1 đi ạ'
        from src.pipeline import VoiceAgentPipeline
        self.assertEqual(VoiceAgentPipeline._resolve_clarification_choice("dạ số 1", ["A", "B"]), "A")
        self.assertEqual(VoiceAgentPipeline._resolve_clarification_choice("chọn cái số 1", ["A", "B"]), "A")
        self.assertEqual(VoiceAgentPipeline._resolve_clarification_choice("số 2 đi ạ", ["A", "B"]), "B")

    def test_live_log_conversation_regressions(self):
        from langchain_core.documents import Document
        from src.rag.guardrail import GuardrailManager
        from src.rag.ambiguity_detector import AmbiguityDetector
        from src.rag.dialogue_manager import DialogueSession, DialogueSessionManager
        from src.rag.retriever import AdministrativeRAG, _LocalFastIndex

        # 1. Guardrail: 'xin chào, bạn có thể giúp gì tôi?' được xử lý ngay, còn câu hỏi thủ tục vẫn đi tiếp
        gm = GuardrailManager()
        g_greet = gm.evaluate("xin chào, bạn có thể giúp gì tôi?")
        self.assertTrue(g_greet["handled"])
        self.assertEqual(g_greet["action"], "chitchat")
        self.assertFalse(gm.evaluate("xin chào, tôi muốn hỏi thủ tục đăng kí kết hôn")["handled"])
        self.assertFalse(gm.evaluate("bạn có thể giúp gì cho tôi về căn cước công dân")["handled"])

        # 2. Layer 2 Entropy không kích hoạt cho câu chào/xã giao dù điểm vector phân tán trong [0.35, 0.72)
        det = AmbiguityDetector()
        d1 = Document(page_content="Điều 1...", metadata={"source_file": "thu_tuc_cap_giay_xac_nhan_tinh_trang_hon_nhan.txt"})
        d2 = Document(page_content="Điều 1...", metadata={"source_file": "thu_tuc_chung_thuc_ban_sao.txt"})
        ent_greet = det.vector_entropy_check("xin chào, bạn có thể giúp gì tôi?", [(d1, 0.52), (d2, 0.49)], DialogueSession(track_id=10))
        self.assertFalse(ent_greet.is_ambiguous)
        reconstructed = det.reconstruct_query("xin chào, bạn có thể giúp gì tôi?", "tôi muốn đăng kí kết hôn", DialogueSession(track_id=10))
        self.assertNotIn("xin chào, bạn có thể giúp gì tôi?", reconstructed)
        self.assertIn("Đăng ký Kết hôn", reconstructed)

        # 3. Anaphora Resolution cho 'tốn bao lâu', 'cần lưu ý nữa không' & mở rộng đủ Điều cho câu hỏi tổng quan
        kh_docs = [
            Document(page_content="[THỦ TỤC: ĐĂNG KÝ KẾT HÔN]", metadata={"source_file": "thu_tuc_dang_ky_ket_hon.txt"}),
            Document(page_content="Điều 1. Điều kiện: Nam từ đủ 20 tuổi, nữ từ đủ 18 tuổi.", metadata={"source_file": "thu_tuc_dang_ky_ket_hon.txt"}),
            Document(page_content="Điều 2. Giấy tờ: Tờ khai đăng ký kết hôn, CCCD.", metadata={"source_file": "thu_tuc_dang_ky_ket_hon.txt"}),
            Document(page_content="Điều 3. Địa điểm: UBND cấp xã nơi cư trú.", metadata={"source_file": "thu_tuc_dang_ky_ket_hon.txt"}),
            Document(page_content="Điều 4. Thời hạn: Ngay trong ngày làm việc.", metadata={"source_file": "thu_tuc_dang_ky_ket_hon.txt"}),
            Document(page_content="Điều 5. Lệ phí: Miễn lệ phí.", metadata={"source_file": "thu_tuc_dang_ky_ket_hon.txt"}),
        ]
        sess = DialogueSession(track_id=11)
        sess.slots.procedure_name = "Đăng ký Kết hôn"
        seen_queries = []
        with patch("src.rag.retriever.get_embedding_model"), patch("src.rag.retriever.Chroma"), patch("src.rag.retriever.get_llm_model"):
            rag = AdministrativeRAG(similarity_threshold=0.72)
            rag.enable_web_search = False
            rag._fast_index = _LocalFastIndex(kh_docs)
            rag._bm25_loaded = True
            rag.vector_store.similarity_search_with_relevance_scores = lambda q, k=3: seen_queries.append(q) or [(kh_docs[3], 0.85)]

            rag.query("vậy thủ tục sẽ tốn bao lâu?", session=sess, ambiguity_detector=det)
            self.assertTrue(seen_queries[-1].startswith("Đăng ký Kết hôn "))

            rag.query("có điểm gì cần lưu ý nữa không?", session=sess, ambiguity_detector=det)
            self.assertTrue(seen_queries[-1].startswith("Đăng ký Kết hôn "))

            rag.query("Thời tiết hôm nay thế nào?", session=sess, ambiguity_detector=det)
            self.assertEqual(seen_queries[-1], "Thời tiết hôm nay thế nào?")

            prep_overview = rag._prepare_retrieval("xin chào, tôi muốn hỏi thủ tục đăng kí kết hôn", k=3)
            self.assertIn("Điều 1", prep_overview["context_str"])
            self.assertIn("Điều 2", prep_overview["context_str"])
            self.assertIn("Điều 5", prep_overview["context_str"])

        # 4. DST nhận diện nơi nộp từ câu trả lời 'tại UBND xã...' để không gợi ý hỏi lại địa điểm
        with tempfile.TemporaryDirectory(prefix="test_dst_loc_") as td:
            mgr = DialogueSessionManager(db_path=Path(td) / "sess.sqlite3")
            try:
                dsess = mgr.get_session(0)
                dsess.slots.update_from_query("xin chào, tôi muốn hỏi thủ tục đăng kí kết hôn")
                dsess.slots.record_facets(
                    "xin chào, tôi muốn hỏi thủ tục đăng kí kết hôn",
                    "Bạn có thể đăng ký kết hôn tại UBND xã, phường, thị trấn nơi cư trú.",
                )
                self.assertIn("location", dsess.slots.asked_facets)
            finally:
                mgr.close()

        # 5. Non-admin lifestyle Web fallback (warning_issued=False) không ô nhiễm session & không gợi ý Phòng Một cửa
        with tempfile.TemporaryDirectory(prefix="test_pipe_web_") as td, \
             patch("src.pipeline.AudioRecorder"), \
             patch("src.pipeline.SpeechToText"), \
             patch("src.pipeline.AdministrativeRAG") as mock_rag_cls, \
             patch("src.pipeline.TextToSpeech"):
            mock_rag = mock_rag_cls.return_value
            mock_rag.vector_store = None
            pipe = VoiceAgentPipeline(tts_enabled=False, vision_enabled=False, ros_enabled=True)
            pipe.dialogue_mgr.close()
            pipe.dialogue_mgr = DialogueSessionManager(db_path=Path(td) / "pipe_sess.sqlite3")
            try:
                psess = pipe.dialogue_mgr.get_session(0)
                psess.slots.update_from_query("Thủ tục đăng ký kết hôn")
                psess.add_turn("Thủ tục đăng ký kết hôn", "Đăng ký tại UBND cấp xã.", source_type="local")
                mock_rag.query.return_value = {
                    "answer": "Thông tin thời tiết tham khảo: Hà Nội hôm nay nắng nhẹ.",
                    "sources": ["https://nchmf.gov.vn"],
                    "found_in_docs": False,
                    "source_type": "web",
                    "warning_issued": False,
                    "latency": {"total_sec": 0.2},
                }
                res_web = pipe.process_text("Thời tiết hôm nay thế nào?", speak=False, track_id=0)
                self.assertEqual(len(psess.turns), 1)
                self.assertEqual(res_web.get("suggested_questions"), [])
            finally:
                pipe.cleanup()

    def test_contextual_ros_navigation_and_streaming_latency_isolation(self):
        from langchain_core.documents import Document
        from src.ros.bridge_client import parse_robot_voice_command
        from src.rag.dialogue_manager import DialogueSessionManager
        from src.rag.retriever import AdministrativeRAG
        from src.pipeline import VoiceAgentPipeline

        # 1. Suy luận waypoint động theo ngữ cảnh (không hard-code 'chỗ nộp' -> 'phong_mot_cua')
        cmd_mot_cua = parse_robot_voice_command(
            "tôi chuẩn bị đủ giấy tờ rồi, dẫn tôi đến chỗ nộp với",
            context={"last_answer": "Bạn nộp trực tiếp tại Bộ phận một cửa hoặc DVCQG.", "procedure_counter": "Phòng Một cửa"},
        )
        self.assertEqual(cmd_mot_cua["intent"], "navigate_to_pose")
        self.assertEqual(cmd_mot_cua["target_name"], "phong_mot_cua")

        cmd_cong_chung = parse_robot_voice_command(
            "tôi chuẩn bị đủ giấy tờ rồi, dẫn tôi đến chỗ nộp với",
            context={"last_answer": "Thủ tục này chứng thực tại quầy hợp đồng.", "procedure_counter": "Phòng Công chứng"},
        )
        self.assertEqual(cmd_cong_chung["intent"], "navigate_to_pose")
        self.assertEqual(cmd_cong_chung["target_name"], "phong_cong_chung")

        cmd_external = parse_robot_voice_command(
            "dẫn tôi đến chỗ nộp với",
            context={"procedure_counter": "Cơ quan Bảo hiểm xã hội"},
        )
        self.assertEqual(cmd_external["intent"], "unknown_waypoint")
        self.assertIn("Bảo hiểm xã hội", cmd_external["speak_text"])

        cmd_non_anaphoric = parse_robot_voice_command(
            "dẫn tôi ra quán cà phê",
            context={"last_answer": "Nộp tại Bộ phận một cửa.", "procedure_counter": "Phòng Một cửa"},
        )
        self.assertEqual(cmd_non_anaphoric["intent"], "unknown_waypoint")

        # 2. Tích hợp qua Pipeline.process_text gửi đúng lệnh navigate_to từ session đã ghim
        with tempfile.TemporaryDirectory(prefix="test_pipe_ctx_nav_") as td, \
             patch("src.pipeline.AudioRecorder"), \
             patch("src.pipeline.SpeechToText"), \
             patch("src.pipeline.AdministrativeRAG") as mock_rag_cls, \
             patch("src.pipeline.TextToSpeech"), \
             patch("src.pipeline.ROSBridgeClient") as mock_ros_cls:
            mock_rag_cls.return_value.vector_store = None
            from src.ros.bridge_client import ROSBridgeClient
            real_client = ROSBridgeClient()
            real_client.navigate_to = MagicMock(return_value={"ok": True, "ros_connected": True, "nav2_ready": True})
            mock_ros_cls.return_value = real_client

            pipe = VoiceAgentPipeline(tts_enabled=False, vision_enabled=False, ros_enabled=True)
            pipe.dialogue_mgr.close()
            pipe.dialogue_mgr = DialogueSessionManager(db_path=Path(td) / "ctx_nav.sqlite3")
            try:
                psess = pipe.dialogue_mgr.get_session(0)
                psess.slots.update_from_query("Thủ tục chứng thực chữ ký")
                res_nav = pipe.process_text("dẫn tôi đến chỗ nộp với", speak=False, track_id=0)
                self.assertEqual(res_nav["source_type"], "ros2_navigate_to_pose")
                real_client.navigate_to.assert_called_once_with("phong_cong_chung")
            finally:
                pipe.cleanup()

        # 3. Stream finalize() không gộp thời gian chờ phát âm TTS downstream vào RAG total_sec
        class FastStreamChain:
            def stream(self, inputs):
                yield "Câu một."
                yield " Câu hai."

        with patch("src.rag.retriever.get_embedding_model"), \
             patch("src.rag.retriever.Chroma") as mock_chroma, \
             patch("src.rag.retriever.get_llm_model"):
            mock_chroma.return_value.similarity_search_with_relevance_scores.return_value = [
                (Document(page_content="Điều 1. Nội dung quy định.", metadata={"source_file": "thu_tuc_dang_ky_khai_sinh.txt"}), 0.90)
            ]
            rag = AdministrativeRAG(similarity_threshold=0.72)
            rag.chain = FastStreamChain()
            prep_s = rag.query_stream("Đăng ký khai sinh cần gì?")
            self.assertTrue(prep_s["is_stream"])
            for _chunk in prep_s["token_stream"]():
                time.sleep(0.15)
            fin = prep_s["finalize"]()
            self.assertLess(fin["latency"]["total_sec"], 0.15)


if __name__ == "__main__":
    unittest.main(verbosity=2)
