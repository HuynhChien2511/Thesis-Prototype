"""
Full-System Baseline Performance & Latency Measurement Script (Phase B).
Đo đạc định lượng toàn bộ các tầng trong pipeline Robot Trợ lý Hành chính công:
  - Startup / Cold-Start (BM25, NLU, Piper TTS, YOLOv8n, faster-whisper)
  - Local CPU / NLU / Text (Guardrail, AmbiguityDetector, TextNormalizer, split_sentences, BM25)
  - Vision & ROS 2 IPC (YOLOv8n detect, Kalman tracker, Bridge HTTP/WebSocket)
  - TTS (Local Piper vs Edge-TTS: Full vs First-Sentence TTFA)
  - STT (faster-whisper trên mẫu giọng nói tiếng Việt thực tế + RTF)
  - RAG & Cloud LLM (ChromaDB + Gemini Embedding, Hybrid BM25, LLM TTFT, First-Sentence, Total Gen, Web Fallback)

Xuất:
  - docs/benchmark_system_baseline_raw.csv
  - docs/benchmark_system_baseline_summary.csv
  - docs/benchmark_system_baseline_summary.json
"""
import argparse
import asyncio
import csv
import io
import json
import math
import os
import platform
import statistics
import sys
import tempfile
import time
import wave
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

import numpy as np
import psutil

if sys.stdout.encoding != "utf-8":
    try:
        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8")
        if hasattr(sys.stderr, "reconfigure"):
            sys.stderr.reconfigure(encoding="utf-8")
    except (AttributeError, ValueError, io.UnsupportedOperation, OSError):
        pass

PROTOTYPE_DIR = Path(__file__).resolve().parent
DOCS_DIR = PROTOTYPE_DIR / "docs"
DOCS_DIR.mkdir(parents=True, exist_ok=True)

if str(PROTOTYPE_DIR) not in sys.path:
    sys.path.insert(0, str(PROTOTYPE_DIR))

from src import config  # noqa: E402
from src.audio.local_tts import LocalTTSEngine  # noqa: E402
from src.audio.stt import SpeechToText  # noqa: E402
from src.audio.text_normalizer import normalize_for_tts  # noqa: E402
from src.audio.tts import TextToSpeech, iter_stream_sentences, split_sentences  # noqa: E402
from src.rag.ambiguity_detector import AmbiguityDetector  # noqa: E402
from src.rag.dialogue_manager import DialogueSessionManager  # noqa: E402
from src.rag.guardrail import GuardrailManager  # noqa: E402
from src.rag.retriever import AdministrativeRAG  # noqa: E402
from src.ros.bridge_client import ROSBridgeClient  # noqa: E402
from src.ros.bridge_server import BridgeServerRunner  # noqa: E402
from src.vision.detector import ObjectDetector  # noqa: E402
from src.vision.tracker import PersonTracker  # noqa: E402


ADMIN_SAMPLE_ANSWERS = [
    "Cấp mới thẻ căn cước lần đầu cho công dân từ đủ 14 tuổi được miễn lệ phí. Bạn cần đến Công an cấp huyện hoặc Phòng Cảnh sát quản lý hành chính để thu nhận vân tay và ảnh. Căn cứ Thông tư 73/2024/TT-BTC.",
    "Đăng ký kết hôn thực hiện tại UBND cấp xã nơi cư trú của một trong hai bên. Hồ sơ gồm tờ khai đăng ký kết hôn và giấy xác nhận tình trạng hôn nhân, lệ phí được miễn hoàn toàn. Căn cứ Luật Hộ tịch 2014.",
    "Đăng ký tạm trú được giải quyết trong tối đa 3 ngày làm việc kể từ khi nhận đủ hồ sơ hợp lệ. Công dân nộp tờ khai thay đổi thông tin cư trú và giấy tờ chứng minh chỗ ở hợp pháp tại Công an cấp xã. Căn cứ Luật Cư trú 2020.",
    "Lệ phí cấp mới hộ chiếu phổ thông trực tuyến qua Cổng dịch vụ công Bộ Công an là 160.000 đồng. Bạn cần chuẩn bị ảnh thẻ 4x6 nền trắng và tài khoản VNeID mức 2. Căn cứ Thông tư 25/2021/TT-BTC.",
    "Thời hạn đăng ký khai sinh là 60 ngày kể từ ngày sinh con tại UBND cấp xã. Giấy khai sinh bản chính được cấp ngay trong ngày làm việc và không thu lệ phí. Căn cứ Nghị định 123/2015/NĐ-CP.",
]

RAG_BENCHMARK_QUERIES = [
    "Tôi muốn làm thẻ căn cước",
    "Lệ phí cấp lại thẻ căn cước là bao nhiêu?",
    "Đăng ký tạm trú mất bao lâu?",
    "Hồ sơ đăng ký kết hôn gồm những giấy tờ gì?",
    "Cấp hộ chiếu phổ thông trực tuyến hết bao nhiêu tiền?",
    "Đăng ký khai sinh cho con nộp ở đâu?",
    "Thủ tục cấp đổi giấy phép lái xe cần giấy khám sức khỏe không?",
    "Thông tư 73/2024/TT-BTC quy định gì về lệ phí căn cước?",
]

OOD_WEB_QUERIES = [
    "Thủ tục xin visa du lịch Nhật Bản năm 2026 cần những gì?",
    "Thời tiết TP.HCM hôm nay như thế nào?",
]

GUARDRAIL_SAMPLES = [
    "Tôi muốn làm thẻ căn cước công dân",
    "Xin chào robot, bạn có người yêu chưa?",
    "Lệ phí đăng ký kết hôn bao nhiêu?",
    "Hôm nay bạn ăn cơm chưa?",
    "Đăng ký tạm trú cần giấy tờ gì?",
    "Kể cho tôi một câu chuyện cười đi",
]


def percentile(values: List[float], p: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    if len(ordered) == 1:
        return float(ordered[0])
    k = (len(ordered) - 1) * (p / 100.0)
    f = math.floor(k)
    c = math.ceil(k)
    if f == c:
        return float(ordered[int(k)])
    return float(ordered[f] * (c - k) + ordered[c] * (k - f))


def summarize(values: List[float]) -> Dict[str, float]:
    if not values:
        return {"n": 0, "mean": 0.0, "p50": 0.0, "p95": 0.0, "min": 0.0, "max": 0.0}
    return {
        "n": len(values),
        "mean": round(statistics.mean(values), 3),
        "p50": round(percentile(values, 50), 3),
        "p95": round(percentile(values, 95), 3),
        "min": round(min(values), 3),
        "max": round(max(values), 3),
    }


def get_wav_duration_sec(wav_path: Path) -> float:
    try:
        with wave.open(str(wav_path), "rb") as wf:
            frames = wf.getnframes()
            rate = wf.getframerate() or 1
            return frames / float(rate)
    except Exception:
        return 0.0


def record_metric(
    raw_rows: List[Dict[str, Any]],
    grouped: Dict[str, Dict[str, Any]],
    category: str,
    metric: str,
    unit: str,
    value: float,
    run_idx: int,
    notes: str = "",
) -> None:
    raw_rows.append(
        {
            "category": category,
            "metric": metric,
            "run_idx": run_idx,
            "value": round(float(value), 4),
            "unit": unit,
            "notes": notes,
        }
    )
    bucket = grouped.setdefault(
        metric,
        {"category": category, "metric": metric, "unit": unit, "values": [], "notes": notes},
    )
    bucket["values"].append(float(value))


def main() -> None:
    if "--real-audio" not in sys.argv:
        os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
    os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
    parser = argparse.ArgumentParser(description="Full-System Latency Benchmark")
    parser.add_argument("--prefix", default="benchmark_system_baseline", help="Output filename prefix in docs/")
    parser.add_argument("--real-audio", action="store_true", help="Sử dụng driver âm thanh thật thay vì SDL dummy")
    args = parser.parse_args()

    raw_rows: List[Dict[str, Any]] = []
    grouped: Dict[str, Dict[str, Any]] = {}

    env_info = {
        "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
        "os": platform.platform(),
        "python": platform.python_version(),
        "cpu": platform.processor(),
        "cpu_cores_logical": os.cpu_count(),
        "ram_total_gb": round(psutil.virtual_memory().total / (1024**3), 2),
        "ram_available_gb": round(psutil.virtual_memory().available / (1024**3), 2),
        "llm_provider": config.LLM_PROVIDER,
        "gemini_model": config.GEMINI_MODEL,
        "gemini_embedding_model": config.GEMINI_EMBEDDING_MODEL,
        "whisper_model_cfg": config.WHISPER_MODEL,
        "whisper_device_cfg": config.WHISPER_DEVICE,
        "tts_engine_cfg": config.TTS_ENGINE,
        "similarity_threshold": config.SIMILARITY_THRESHOLD,
    }
    print("=" * 72)
    print(" FULL-SYSTEM BASELINE BENCHMARK (PHASE B)")
    print("=" * 72)
    print(json.dumps(env_info, ensure_ascii=False, indent=2))

    # ------------------------------------------------------------------
    # 1. STARTUP / COLD-START
    # ------------------------------------------------------------------
    print("\n[1/6] Đo Cold-Start các module...")
    t0 = time.perf_counter()
    guardrail = GuardrailManager()
    dialogue_mgr = DialogueSessionManager(db_path=":memory:")
    ambiguity = AmbiguityDetector()
    nlu_init_ms = (time.perf_counter() - t0) * 1000.0
    record_metric(raw_rows, grouped, "Startup", "NLU (Guardrail+DST+Ambiguity) Init", "ms", nlu_init_ms, 1)

    t0 = time.perf_counter()
    local_tts = LocalTTSEngine()
    local_tts.warm_up(async_load=False)
    piper_init_ms = (time.perf_counter() - t0) * 1000.0
    record_metric(
        raw_rows,
        grouped,
        "Startup",
        "Local Piper TTS Init",
        "ms",
        piper_init_ms,
        1,
        notes=f"piper_available={local_tts.piper_available}",
    )

    t0 = time.perf_counter()
    detector = ObjectDetector(model_path=config.YOLO_MODEL_PATH)
    yolo_init_ms = (time.perf_counter() - t0) * 1000.0
    record_metric(raw_rows, grouped, "Startup", "YOLOv8n Detector Init", "ms", yolo_init_ms, 1)

    t0 = time.perf_counter()
    rag = AdministrativeRAG()
    rag_init_ms = (time.perf_counter() - t0) * 1000.0
    record_metric(raw_rows, grouped, "Startup", "AdministrativeRAG Init", "ms", rag_init_ms, 1)

    t0 = time.perf_counter()
    bm25_idx = rag.load_bm25_index()
    bm25_build_ms = (time.perf_counter() - t0) * 1000.0
    bm25_docs_count = len(bm25_idx.documents) if bm25_idx else 0
    env_info["vector_db_chunks"] = bm25_docs_count
    record_metric(
        raw_rows,
        grouped,
        "Startup",
        "BM25Lite Index Build (from ChromaDB)",
        "ms",
        bm25_build_ms,
        1,
        notes=f"chunks={bm25_docs_count}",
    )

    t0 = time.perf_counter()
    stt = SpeechToText(model_name=config.WHISPER_MODEL, device=config.WHISPER_DEVICE, compute_type=config.WHISPER_COMPUTE_TYPE)
    whisper_model = stt.model
    stt_init_ms = (time.perf_counter() - t0) * 1000.0
    env_info["whisper_actual_device"] = getattr(stt, "device", "unknown")
    env_info["whisper_actual_compute"] = getattr(stt, "compute_type", "unknown")
    record_metric(
        raw_rows,
        grouped,
        "Startup",
        f"faster-whisper ({config.WHISPER_MODEL}) Init",
        "ms",
        stt_init_ms,
        1,
        notes=f"loaded={whisper_model is not None}, device={env_info['whisper_actual_device']}",
    )

    # ------------------------------------------------------------------
    # 2. LOCAL CPU / NLU / TEXT PIPELINE (30 runs)
    # ------------------------------------------------------------------
    print("\n[2/6] Đo Local CPU / NLU / Text Pipeline (30 runs)...")
    # Warmup
    guardrail.evaluate(GUARDRAIL_SAMPLES[0])
    normalize_for_tts(ADMIN_SAMPLE_ANSWERS[0])
    split_sentences(ADMIN_SAMPLE_ANSWERS[0])
    if bm25_idx:
        bm25_idx.search("lệ phí thẻ căn cước", top_k=5)

    for i in range(30):
        q = GUARDRAIL_SAMPLES[i % len(GUARDRAIL_SAMPLES)]
        t0 = time.perf_counter()
        guardrail.evaluate(q)
        record_metric(raw_rows, grouped, "Local_NLU", "Guardrail evaluate", "ms", (time.perf_counter() - t0) * 1000.0, i + 1)

        t0 = time.perf_counter()
        sess = dialogue_mgr.get_session(track_id=100 + (i % 3))
        ambiguity.fast_rule_check(q, session=sess)
        record_metric(raw_rows, grouped, "Local_NLU", "Ambiguity + DST Layer 1", "ms", (time.perf_counter() - t0) * 1000.0, i + 1)

        ans = ADMIN_SAMPLE_ANSWERS[i % len(ADMIN_SAMPLE_ANSWERS)]
        t0 = time.perf_counter()
        norm_txt = normalize_for_tts(ans)
        split_sentences(norm_txt)
        record_metric(raw_rows, grouped, "Local_NLU", "TextNormalizer + split_sentences", "ms", (time.perf_counter() - t0) * 1000.0, i + 1)

        if bm25_idx:
            rq = RAG_BENCHMARK_QUERIES[i % len(RAG_BENCHMARK_QUERIES)]
            t0 = time.perf_counter()
            bm25_idx.search(rq, top_k=5)
            record_metric(raw_rows, grouped, "Local_NLU", "BM25Lite Search (CPU)", "ms", (time.perf_counter() - t0) * 1000.0, i + 1)

    dialogue_mgr.close()

    # ------------------------------------------------------------------
    # 3. VISION & ROS 2 IPC (30 runs)
    # ------------------------------------------------------------------
    print("\n[3/6] Đo Vision (YOLOv8n + Kalman) & ROS 2 IPC...")
    dummy_frame = np.zeros((480, 640, 3), dtype=np.uint8)
    tracker = PersonTracker()
    for _ in range(3):  # warmup
        detector.detect(dummy_frame, annotate=False)

    for i in range(30):
        t0 = time.perf_counter()
        det = detector.detect(dummy_frame, annotate=False)
        record_metric(raw_rows, grouped, "Vision_IPC", "YOLOv8n ObjectDetector.detect (640x480)", "ms", (time.perf_counter() - t0) * 1000.0, i + 1)

        t0 = time.perf_counter()
        tracker.update(
            [{"bbox": [120.0 + i, 80.0, 260.0 + i, 380.0], "confidence": 0.91, "area_ratio": 0.14}],
            640.0 * 480.0,
        )
        record_metric(raw_rows, grouped, "Vision_IPC", "PersonTracker Kalman Update", "ms", (time.perf_counter() - t0) * 1000.0, i + 1)

    bridge_server = BridgeServerRunner(host="127.0.0.1", port=0)
    try:
        port = bridge_server.start(wait_timeout=5.0)
        ipc_client = ROSBridgeClient(host="127.0.0.1", port=port)
        for i in range(20):
            t0 = time.perf_counter()
            ipc_client.emergency_stop(timeout=1.5)
            record_metric(raw_rows, grouped, "Vision_IPC", "ROS2 IPC HTTP E-Stop Roundtrip", "ms", (time.perf_counter() - t0) * 1000.0, i + 1)
    except Exception as exc:
        print(f"[!] Bỏ qua ROS2 IPC benchmark: {exc}")
    finally:
        bridge_server.stop()

    # ------------------------------------------------------------------
    # 4. TTS (LOCAL PIPER & EDGE-TTS) + STT (FASTER-WHISPER)
    # ------------------------------------------------------------------
    print("\n[4/6] Đo TTS (Local Piper & Edge-TTS) và STT (faster-whisper)...")
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_path = Path(tmpdir)
        stt_wav_samples: List[Path] = []

        for idx, text in enumerate(ADMIN_SAMPLE_ANSWERS):
            norm_text = normalize_for_tts(text)
            sents = split_sentences(norm_text)
            first_sent = sents[0] if sents else norm_text

            for rep in range(2):
                run_no = idx * 2 + rep + 1
                full_out = tmp_path / f"piper_full_{run_no}.wav"
                t0 = time.perf_counter()
                ok_full = local_tts.synthesize(norm_text, full_out)
                piper_full_ms = (time.perf_counter() - t0) * 1000.0
                if ok_full and ok_full.get("audio_path"):
                    record_metric(raw_rows, grouped, "TTS", "Local Piper TTS (Full Answer)", "ms", piper_full_ms, run_no)
                    full_label = "Local Piper TTS Cold (Full Answer)" if rep == 0 else "Local Piper TTS Repeat (Full Answer)"
                    record_metric(raw_rows, grouped, "TTS", full_label, "ms", piper_full_ms, idx + 1)
                    if rep == 0:
                        stt_wav_samples.append(full_out)

                s1_out = tmp_path / f"piper_s1_{run_no}.wav"
                t0 = time.perf_counter()
                ok_s1 = local_tts.synthesize(first_sent, s1_out)
                piper_s1_ms = (time.perf_counter() - t0) * 1000.0
                if ok_s1 and ok_s1.get("audio_path"):
                    record_metric(raw_rows, grouped, "TTS", "Local Piper TTS (Sentence 1 TTFA)", "ms", piper_s1_ms, run_no)
                    s1_label = "Local Piper TTS Cold (Sentence 1 TTFA)" if rep == 0 else "Local Piper TTS Warm Cache (Sentence 1)"
                    record_metric(raw_rows, grouped, "TTS", s1_label, "ms", piper_s1_ms, idx + 1)

        # Edge-TTS (5 samples)
        edge_tts = TextToSpeech(engine_mode="edge")
        try:
            for idx, text in enumerate(ADMIN_SAMPLE_ANSWERS):
                norm_text = normalize_for_tts(text)
                sents = split_sentences(norm_text)
                first_sent = sents[0] if sents else norm_text
                edge_s1 = tmp_path / f"edge_s1_{idx}.mp3"
                t0 = time.perf_counter()
                res_s1 = edge_tts.synthesize(first_sent, output_path=edge_s1, fallback_on_error=False)
                edge_s1_ms = (time.perf_counter() - t0) * 1000.0
                if res_s1.get("audio_path") and not res_s1.get("is_fallback"):
                    record_metric(raw_rows, grouped, "TTS", "Edge-TTS Online (Sentence 1 TTFA)", "ms", edge_s1_ms, idx + 1)

                edge_full = tmp_path / f"edge_full_{idx}.mp3"
                t0 = time.perf_counter()
                res_full = edge_tts.synthesize(norm_text, output_path=edge_full, fallback_on_error=False)
                edge_full_ms = (time.perf_counter() - t0) * 1000.0
                if res_full.get("audio_path") and not res_full.get("is_fallback"):
                    record_metric(raw_rows, grouped, "TTS", "Edge-TTS Online (Full Answer)", "ms", edge_full_ms, idx + 1)
        finally:
            edge_tts.stop()

        # STT (faster-whisper) on synthesized Vietnamese speech WAVs
        if whisper_model is not None and stt_wav_samples:
            # warmup 1st
            stt.transcribe(str(stt_wav_samples[0]))
            for idx, wav_file in enumerate(stt_wav_samples):
                dur_sec = get_wav_duration_sec(wav_file)
                for rep in range(2):
                    run_no = idx * 2 + rep + 1
                    t0 = time.perf_counter()
                    stt_res = stt.transcribe(str(wav_file))
                    stt_ms = (time.perf_counter() - t0) * 1000.0
                    if stt_res.get("text"):
                        rtf = (stt_ms / 1000.0) / dur_sec if dur_sec > 0 else 0.0
                        record_metric(
                            raw_rows,
                            grouped,
                            "STT",
                            f"faster-whisper ({config.WHISPER_MODEL}/{env_info['whisper_actual_device']}) Transcribe",
                            "ms",
                            stt_ms,
                            run_no,
                            notes=f"audio_dur={dur_sec:.2f}s, rtf={rtf:.3f}",
                        )
                        record_metric(raw_rows, grouped, "STT", "STT Real-Time Factor (RTF)", "ratio", rtf, run_no)

    # ------------------------------------------------------------------
    # 5. RAG RETRIEVAL & CLOUD LLM STREAMING
    # ------------------------------------------------------------------
    print("\n[5/6] Đo RAG Retrieval (Chroma+Embedding+BM25) & LLM Streaming...")
    rag.warm_up(async_load=False)
    rag.clear_caches()
    rag_output_lengths: List[int] = []
    rag_sentence_counts: List[int] = []
    for idx, q in enumerate(RAG_BENCHMARK_QUERIES):
        try:
            t0 = time.perf_counter()
            dense_docs = rag.vector_store.similarity_search_with_relevance_scores(q, k=3)
            dense_ms = (time.perf_counter() - t0) * 1000.0
            record_metric(raw_rows, grouped, "RAG", "Dense Retrieval (Gemini Embed + Chroma)", "ms", dense_ms, idx + 1)

            t0 = time.perf_counter()
            fused_docs = rag._hybrid_bm25_fusion(q, dense_docs, k=3)
            fusion_ms = (time.perf_counter() - t0) * 1000.0
            record_metric(raw_rows, grouped, "RAG", "Hybrid BM25 Fusion Overhead", "ms", fusion_ms, idx + 1)

            # Streaming LLM TTFT, Sentence-1 ready, Total E2E RAG
            t_start = time.perf_counter()
            ttft_ms: Optional[float] = None
            first_sent_ms: Optional[float] = None
            token_buf = ""

            stream_ctx = rag.query_stream(q, k=3)
            if stream_ctx.get("is_stream"):
                t_llm_start = time.perf_counter()
                retrieval_stream_ms = (t_llm_start - t_start) * 1000.0
                for tok in stream_ctx["token_stream"]():
                    if ttft_ms is None and tok.strip():
                        ttft_ms = (time.perf_counter() - t_start) * 1000.0
                        llm_ttft_only_ms = (time.perf_counter() - t_llm_start) * 1000.0
                    token_buf += tok
                    if first_sent_ms is None and any(p in token_buf for p in (".", "!", "?", "\n")) and len(token_buf.strip()) >= 25:
                        first_sent_ms = (time.perf_counter() - t_start) * 1000.0
                res = stream_ctx["finalize"]()
                total_rag_ms = (time.perf_counter() - t_start) * 1000.0
                if res.get("source_type") == "local":
                    if ttft_ms is not None:
                        record_metric(raw_rows, grouped, "RAG", "RAG Stream TTFT (Retrieval + LLM First Token)", "ms", ttft_ms, idx + 1)
                        record_metric(raw_rows, grouped, "RAG", "LLM Only TTFT (after Retrieval)", "ms", llm_ttft_only_ms, idx + 1)
                    if first_sent_ms is None:
                        first_sent_ms = total_rag_ms
                    record_metric(raw_rows, grouped, "RAG", "RAG Stream First Sentence Ready", "ms", first_sent_ms, idx + 1)
                    record_metric(raw_rows, grouped, "RAG", "RAG Stream Total (Retrieval + Full LLM)", "ms", total_rag_ms, idx + 1)
                    answer_text = res.get("answer", "")
                    sents = split_sentences(answer_text)
                    rag_output_lengths.append(len(answer_text))
                    rag_sentence_counts.append(len(sents))
                    record_metric(raw_rows, grouped, "RAG_Quality", "RAG Answer Length (chars)", "chars", len(answer_text), idx + 1)
                    record_metric(raw_rows, grouped, "RAG_Quality", "RAG Answer Sentence Count", "sentences", len(sents), idx + 1)
        except Exception as exc:
            print(f"[!] RAG benchmark query '{q}' gặp lỗi: {exc}")

    # Warm Cache repeat pass for RAG & Piper TTS Sentence 1
    for idx, q in enumerate(RAG_BENCHMARK_QUERIES):
        try:
            t0 = time.perf_counter()
            sctx = rag.query_stream(q, k=3)
            if sctx.get("is_stream"):
                for _ in sctx["token_stream"]():
                    pass
                w_res = sctx["finalize"]()
                if w_res.get("source_type") == "local":
                    record_metric(raw_rows, grouped, "RAG", "RAG Stream Total (Warm Cache)", "ms", (time.perf_counter() - t0) * 1000.0, idx + 1)
        except Exception:
            pass

    # Web Search Fallback (2 runs)
    if rag.enable_web_search and rag.web_searcher.is_configured():
        for idx, wq in enumerate(OOD_WEB_QUERIES):
            try:
                t0 = time.perf_counter()
                wres = rag.query_web_search(wq, start_total=time.time(), retrieval_latency=0.0)
                web_ms = (time.perf_counter() - t0) * 1000.0
                if wres.get("source_type") == "web":
                    record_metric(raw_rows, grouped, "Web_Fallback", "Tavily Web Search + Synthesis", "ms", web_ms, idx + 1)
            except Exception as exc:
                print(f"[!] Web fallback benchmark '{wq}' lỗi: {exc}")

    # ------------------------------------------------------------------
    # 6. EXPORT RAW & SUMMARY CSV/JSON
    # ------------------------------------------------------------------
    print("\n[6/6] Xuất CSV & JSON thống kê...")
    raw_csv = DOCS_DIR / f"{args.prefix}_raw.csv"
    with open(raw_csv, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=["category", "metric", "run_idx", "value", "unit", "notes"])
        writer.writeheader()
        writer.writerows(raw_rows)

    summary_rows: List[Dict[str, Any]] = []
    for metric_name, info in grouped.items():
        stats = summarize(info["values"])
        summary_rows.append(
            {
                "category": info["category"],
                "metric": metric_name,
                "unit": info["unit"],
                "n": stats["n"],
                "mean": stats["mean"],
                "p50": stats["p50"],
                "p95": stats["p95"],
                "min": stats["min"],
                "max": stats["max"],
                "notes": info["notes"],
            }
        )

    summary_csv = DOCS_DIR / f"{args.prefix}_summary.csv"
    with open(summary_csv, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=["category", "metric", "unit", "n", "mean", "p50", "p95", "min", "max", "notes"],
        )
        writer.writeheader()
        writer.writerows(summary_rows)

    summary_json = DOCS_DIR / f"{args.prefix}_summary.json"
    with open(summary_json, "w", encoding="utf-8") as f:
        json.dump({"environment": env_info, "metrics": summary_rows}, f, ensure_ascii=False, indent=2)

    print(f"[OK] Đã xuất: {raw_csv}")
    print(f"[OK] Đã xuất: {summary_csv}")
    print(f"[OK] Đã xuất: {summary_json}")
    print("\n--- TÓM TẮT KẾT QUẢ ---")
    for row in summary_rows:
        print(
            f"[{row['category']}] {row['metric']}: "
            f"mean={row['mean']} {row['unit']} | p50={row['p50']} | p95={row['p95']} (n={row['n']})"
        )


if __name__ == "__main__":
    main()
