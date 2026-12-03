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
        mgr = DialogueSessionManager(max_history_turns=5)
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

    def test_navigation_suggestion_targets_notary_counter_when_procedure_is_notarization(self):
        mgr = DialogueSessionManager(max_history_turns=5)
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

        with patch("src.pipeline.ROSBridgeClient"), patch("src.pipeline.ROSBridgeMonitor"):
            pipeline = VoiceAgentPipeline(
                record_mode="ptt",
                tts_enabled=False,
                vision_enabled=False,
                ros_enabled=True,
                auto_start_bridge=False,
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
        tts = TextToSpeech(engine_mode="local")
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
        mock_tts = MagicMock()
        mock_tts.interrupt.return_value = 4.2
        mock_tts_cls.return_value = mock_tts

        pipeline = VoiceAgentPipeline(
            record_mode="vad",
            tts_enabled=True,
            vision_enabled=False,
            ros_enabled=False,
            auto_start_bridge=False,
        )
        ms = pipeline.interrupt_speaking_on_barge_in(reason="hud_spacebar")
        self.assertLess(ms, 50.0)
        self.assertEqual(pipeline.telemetry["barge_in_count"], 1)
        self.assertEqual(pipeline.telemetry["status"], "BARGE_IN_INTERRUPTED")
        self.assertTrue(pipeline._barge_in_event.is_set())
        mock_tts.interrupt.assert_called_once()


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
        self.assertGreaterEqual(detector.similarity_threshold, 0.70)

        # Vùng [0.55, 0.70) trước đây bị lọt qua Lớp 2 -> nay phải kích hoạt hỏi làm rõ
        res_mid = detector.vector_entropy_check(
            "thủ tục cần gì", [(doc1, 0.62), (doc2, 0.60)], session=DialogueSession(track_id=0)
        )
        self.assertTrue(res_mid.is_ambiguous)

        # Trên ngưỡng (>= 0.70) -> tự tin đi thẳng RAG
        res_high = detector.vector_entropy_check(
            "thủ tục cần gì", [(doc1, 0.74), (doc2, 0.72)], session=DialogueSession(track_id=0)
        )
        self.assertFalse(res_high.is_ambiguous)

    def test_tts_nonblocking_play_clears_playing_event_after_return(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            wav_path = Path(tmpdir) / "beep.wav"
            wav_path.write_bytes(b"RIFF" + b"\x00" * 64)
            tts = TextToSpeech(engine_mode="local")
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

        pipeline = VoiceAgentPipeline(
            record_mode="ptt",
            tts_enabled=False,
            vision_enabled=False,
            ros_enabled=False,
            auto_start_bridge=False,
        )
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

        with patch("src.pipeline.AudioRecorder"), patch("src.pipeline.SpeechToText"), patch(
            "src.pipeline.AdministrativeRAG"
        ) as mock_rag_cls, patch("src.pipeline.TextToSpeech") as mock_tts_cls:
            mock_rag_cls.return_value = MagicMock(vector_store=None, similarity_threshold=0.70)
            pipe = VoiceAgentPipeline(
                record_mode="ptt",
                tts_enabled=True,
                vision_enabled=False,
                ros_enabled=False,
                auto_start_bridge=False,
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
            rag = AdministrativeRAG(similarity_threshold=0.70)
            rag.enable_web_search = False
            rag.load_bm25_index([doc_decree, doc_noise])

            # 1) Điểm dense 0.65 (< 0.70) nhưng trùng mã thông tư 73/2024/TT-BTC -> BM25 hợp nhất kéo lên >= 0.70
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


if __name__ == "__main__":
    unittest.main(verbosity=2)
