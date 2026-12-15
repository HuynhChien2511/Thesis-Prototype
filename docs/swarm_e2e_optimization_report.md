# Báo Cáo Chi Tiết Đợt Tối Ưu Độ Trễ Toàn Trình Bằng Swarm (Giai Đoạn 1 & 2)

> **Ngày thực hiện:** `03/12/2026`  
> **Phạm vi mã nguồn:** [`d:\Thesis\prototype`](file:///d:/Thesis/prototype)  
> **Nhánh làm việc:** `perf/swarm-e2e-opt` (tách từ `optimize`)  
> **Mốc neo ổn định (Golden Baseline):** Tag `v1.3-stable-baseline` tại commit `1b29502` trên nhánh `optimize` (nhánh `main` không bị thay đổi).  
> **Commit kết quả Swarm E2E:** `2fa8eb2` (+ đợt hậu kiểm mở rộng `N` thủ tục & nạp `12` văn bản pháp lý cùng ngày `03/12/2026`)

---

## 1. Tổng Quan & Chiến Lược Triển Khai

### 1.1. Mục tiêu
Giảm mạnh thời gian phản hồi thực tế (End-to-End Voice-to-First-Audio — **TTFA**) và thời gian khởi động (**Cold-Start**) của hệ thống Trợ lý Robot Hành chính công mà **không đánh đổi** độ chính xác nhận diện tiếng Việt (STT CER), độ chuẩn xác trích dẫn pháp lý (RAG Grounding), hay tính ổn định của toàn bộ bộ kiểm thử tự động.

### 1.2. Cơ chế Neo Bản Ổn Định & Cô Lập Rủi Ro
1. **Neo mốc an toàn:** Gắn tag bất biến `v1.3-stable-baseline` trực tiếp tại commit `1b29502` trên nhánh `optimize`; giữ nguyên hoàn toàn nhánh `main`.
2. **Tách nhánh thử nghiệm:** Tạo nhánh `perf/swarm-e2e-opt` xuất phát từ `optimize` để toàn bộ đội Swarm thử nghiệm, đo đạc và tinh chỉnh tự do.
3. **Sở hữu file tách biệt (Disjoint File Ownership):** Mỗi worker chỉ được phép chỉnh sửa tập file thuộc phân hệ của mình để tránh xung đột; riêng `gatekeeper` nắm quyền chạy benchmark GPU/API **tuần tự**, cập nhật cấu hình mặc định và quyết định giữ (`commit`) hoặc loại bỏ (`revert`).

### 1.3. Kiến trúc Đội Swarm (2 Giai Đoạn)

| Giai đoạn | Vai trò (Worker) | Phạm vi sở hữu chính | Đầu ra / Commit |
| :--- | :--- | :--- | :--- |
| **Giai đoạn 1** | `audio-sandbox-fixer` | `src/audio/tts.py`, `local_tts.py`, `recorder.py`, 5 file test | Vá treo audio/asyncio trong sandbox (`e87a2fb`) |
| **Giai đoạn 1** | `benchmarker` | `benchmark_e2e_swarm.py`, `docs/benchmark_e2e_swarm_baseline.*` | Bộ đo E2E + Accuracy Gate & khóa số liệu baseline (`e306c80`) |
| **Giai đoạn 2** | `opt-stt` | `src/audio/stt.py`, `recorder.py`, `tests/test_audio_recorder_stt.py` | Tối ưu Whisper `small` + pad clip ngắn + VAD `50ms` (`f3ade6b`, `59d8c3d`) |
| **Giai đoạn 2** | `opt-rag-llm` | `src/rag/*`, `src/llm_adapter.py`, 3 file test RAG/NLU | Fast-path `_LocalFastIndex`, cache từ chối, gọn prompt (`f1dd5c6`, `cc983d5`) |
| **Giai đoạn 2** | `opt-pipeline-tts` | `src/pipeline.py`, `src/audio/tts.py`, `local_tts.py`, 3 file test | Diệt overhead `shutil.which`, WAV in-RAM, tách mệnh đề 1 (`3402890`) |
| **Giai đoạn 2** | `gatekeeper` | `src/config.py`, `docs/benchmark_e2e_swarm_optimized.*` | Kiểm thử tuần tự, loại phương án lỗi, chốt benchmark cuối (`2fa8eb2`) |

---

## 2. Giai Đoạn 1 — Gỡ Treo Sandbox & Khóa Thước Đo Baseline

### 2.1. Phát hiện và xử lý lỗi treo unit test trong Sandbox (`e87a2fb`)
- **Hiện tượng ban đầu:** Chạy `tests/test_circuit_breaker_conditions.py` trong môi trường Windows Sandbox (`BypassSandbox: false`) bị treo vô hạn.
- **Nguyên nhân gốc (xác định qua `faulthandler`):** Không phải `pygame.mixer.init()` (chỉ mất ~`0.25s`), mà là `asyncio.run(...)` trên Windows khởi tạo `ProactorEventLoop._make_self_pipe()` $\to$ `socket.socketpair()` $\to$ `lsock.accept()`, bị treo vĩnh viễn khi sandbox chặn kết nối loopback `127.0.0.1` (`WinError 10013`).
- **Giải pháp đã triển khai:**
  - [`src/audio/tts.py`](file:///d:/Thesis/prototype/src/audio/tts.py): Khởi tạo lười `pygame.mixer.init()` khi gọi `play()`, thêm tham số `init_audio: bool = True`, fallback `SDL_AUDIODRIVER=dummy`, bổ sung `_can_use_socketpair()`, `_SocketlessEventLoop` và `TextToSpeech._run_async()`.
  - [`src/audio/local_tts.py`](file:///d:/Thesis/prototype/src/audio/local_tts.py): Truyền `stdin=subprocess.DEVNULL` và dọn file dở khi `synthesize_sapi()` lỗi, giới hạn `proc.wait(timeout=2.0)` khi Piper CLI timeout.
  - [`src/audio/recorder.py`](file:///d:/Thesis/prototype/src/audio/recorder.py): Thoát nhanh khi `stop_event` đã set ở `record_until_event()` và `start_barge_in_monitor()`.
  - Cô lập `SDL_AUDIODRIVER=dummy` trong 5 file test TTS/Circuit Breaker.
- **Kết quả sau vá:** `23/24` bộ test không mở loopback server (`197/197` ở thời điểm đó) chạy xong trong `18.48s` trong sandbox (`0` treo); chạy ngoài sandbox đạt `209/209` trong `14.625s`.

### 2.2. Xây dựng Benchmark E2E + Accuracy Gate & Khóa Baseline (`e306c80`)
- Tạo [`benchmark_e2e_swarm.py`](file:///d:/Thesis/prototype/benchmark_e2e_swarm.py) hỗ trợ `--offline-only`, `--compare`, `--candidate`, đo song song cả **Latency (Mean/P50/P95)** và **11 tiêu chí Accuracy Gate** (Guardrail `100%`, Ambiguity L1 `100%`, Tracker `100%`, STT Core-6 Keyword Hit `>= 90%`, STT Core-6 Mean CER `<= 10%`, Piper Valid WAV `100%`, RAG Source/Grounding `>= 87.5%`, E2E Cold & Warm Success `100%`).
- **3 điểm nghẽn lớn lộ ra từ Baseline ([`benchmark_e2e_swarm_baseline.md`](file:///d:/Thesis/prototype/docs/benchmark_e2e_swarm_baseline.md)):**
  1. **STT (`faster-whisper medium`):** Chiếm `616.00 ms P50` trên tập mẫu và `758.43 ms P50` trong E2E Warm (~`66%` tổng độ trễ Warm TTFA); đồng thời clip ngắn `0.77s` (`cmd_phong_mot_cua.wav`) bị trả rỗng `""` (`All-7 Non-Empty = 85.71%`).
  2. **Dense Retrieval Cold-Miss:** Mất `408.69 ms P50` gọi mạng tới `models/gemini-embedding-001`; ngoài ra câu hỏi Q8 (từ chối ngoại miền có mã `73/2024/TT-BTC`) không được cache ở Warm-Cache gây spike `P95 = 395.50 ms`.
  3. **E2E Warm `NLU+RAG+TTS_S1` (`355.39 ms P50`):** Dù RAG Warm chỉ `0.25 ms` và Piper Warm trực tiếp chỉ `8.78 ms`, luồng qua `VoiceAgentPipeline` vẫn bị dư hàng trăm ms overhead.

---

## 3. Giai Đoạn 2 — Tối Ưu Song Song & Kiểm Duyệt Gatekeeper

### 3.1. Phân hệ Audio & STT (`opt-stt` — `f3ade6b`, tinh chỉnh `59d8c3d`)
- **File chỉnh sửa:** [`src/audio/stt.py`](file:///d:/Thesis/prototype/src/audio/stt.py), [`src/audio/recorder.py`](file:///d:/Thesis/prototype/src/audio/recorder.py), [`src/config.py`](file:///d:/Thesis/prototype/src/config.py), [`tests/test_audio_recorder_stt.py`](file:///d:/Thesis/prototype/tests/test_audio_recorder_stt.py) (cùng cập nhật `.env` cục bộ `WHISPER_MODEL=small`, `STT_MODEL=small`, `WHISPER_BEAM_SIZE=3`).
- **Thay đổi kỹ thuật chính:**
  - Chuyển model mặc định sang `small` (`cuda / float16`), đọc snapshot HuggingFace cục bộ (`_resolve_model_source()`) để bỏ kiểm tra mạng lúc boot.
  - Bổ sung `_decode_audio_input()` đọc nhanh `.wav` qua stdlib `wave` (tiết kiệm ~`15–18 ms`/lần) và `_prepare_audio_array()` chèn đệm im lặng `0.30s` / kéo dài tối thiểu `1.35s` cho clip `< 2.0s` có tiếng sát biên $\to$ **cứu hoàn toàn clip `0.77s`** (`All-7 Non-Empty`: `85.71%` $\to$ `100.0%`).
  - Bật `without_timestamps=True` cho `small`, chuẩn hóa `DEFAULT_ADMIN_PROMPT` bao phủ cả địa danh ROS 2, và tinh chỉnh ở `recorder.py` (giảm khung VAD `100ms` $\to$ `50ms`, cắt đuôi im lặng dư quá `0.25s`, chuyển mono zero-copy).
- **Phương án bị Gatekeeper loại/tinh chỉnh:**
  - *Loại `beam_size=1`:* Thực nghiệm offline cho thấy `288.88 ms` chậm hơn cấu hình beam tốt hơn.
  - *Tinh chỉnh `beam_size=2, temperature=0.0`:* Khi chạy E2E thật với âm thanh Piper câu `"Đăng ký tạm trú mất bao lâu?"`, cấu hình này nhận nhầm thành `"Đăng ký tạm chú mất bào luôn."` làm E2E rơi xuống `83.33%`. Gatekeeper chốt **`beam_size=3` + `temperature=(0.0, 0.2)` + `log_prob_threshold=-0.8`** (clip tự tin không tốn thêm ms, clip điểm logprob thấp mới thử lại 1 lần).

### 3.2. Phân hệ Cold Retrieval, Embedding & LLM TTFT (`opt-rag-llm` — `f1dd5c6`, tinh chỉnh `cc983d5`)
- **File chỉnh sửa:** [`src/rag/retriever.py`](file:///d:/Thesis/prototype/src/rag/retriever.py), [`src/llm_adapter.py`](file:///d:/Thesis/prototype/src/llm_adapter.py), [`src/rag/guardrail.py`](file:///d:/Thesis/prototype/src/rag/guardrail.py), [`src/rag/dialogue_manager.py`](file:///d:/Thesis/prototype/src/rag/dialogue_manager.py), [`src/rag/ambiguity_detector.py`](file:///d:/Thesis/prototype/src/rag/ambiguity_detector.py), [`tests/test_rag_advanced.py`](file:///d:/Thesis/prototype/tests/test_rag_advanced.py), [`tests/test_web_search_rag.py`](file:///d:/Thesis/prototype/tests/test_web_search_rag.py), [`tests/test_sprint6_enhancements.py`](file:///d:/Thesis/prototype/tests/test_sprint6_enhancements.py).
- **Thay đổi kỹ thuật chính:**
  - **Cold Retrieval Fast-Path (`_LocalFastIndex`):** Kết hợp khớp tên thủ tục đơn (10 thủ tục, có dấu & không dấu), định tuyến khía cạnh (`fee`, `time`, `location`, `docs`, `conditions`), `BM25Lite` và hàng rào từ chối an toàn (đẩy mọi truy vấn chứa mã văn bản lạ như `73/2024/TT-BTC` hoặc từ ngoại miền về Dense Retrieval). Kết quả hạ `RAG Cold Retrieval P50` từ `408.61 ms` xuống **`0.60 ms` (`-99.9%`)**.
  - **Cache luôn phản hồi từ chối hợp lệ:** `query()` và `query_stream()` cache các phản hồi `source_type == "local"` không lỗi (bao gồm Q8), kéo `RAG Stream Warm Total P95` từ `395.50 ms` xuống **`0.57 ms`**.
  - **Hạ LLM TTFT & Sentence-1 Ready:** Rút gọn `ADMIN_RAG_SYSTEM_PROMPT` (~45%), ưu tiên xuất câu 1 trực tiếp (`< 18` từ) để phát TTS sớm, loại bỏ chunk chỉ có tiêu đề, khử trùng lặp header `[THỦ TỤC]`, đặt `max_output_tokens=240` + thinking tối thiểu (`thinking_budget=0` / `reasoning_effort="minimal"`), và warm-up TLS qua `models.get()`.
  - **Tối ưu NLU & SQLite WAL:** Precompile regex cho Guardrail/Ambiguity và đặt `PRAGMA synchronous=NORMAL`, `temp_store=MEMORY`, `cache_size=-2000`.
  - **Bù lỗi đồng âm giọng nói (`cc983d5`):** Trong vòng kiểm tra cuối của Gatekeeper, Whisper `small` đọc câu `"Đăng ký tạm trú mất bao lâu?"` thành `"Đăng ký tạm chú mít bao lâu?"`. Đã bổ sung nhận diện đồng âm Bắc Bộ `"tam chu"` $\sim$ `"tam tru"` và dung sai 1 ký tự cho từ hỏi ngắn (`"mít"` $\sim$ `"mất"`) nhưng vẫn khóa chặt các từ ngoại miền.

### 3.3. Phân hệ Pipeline & Local TTS (`opt-pipeline-tts` — `3402890`)
- **File chỉnh sửa:** [`src/audio/local_tts.py`](file:///d:/Thesis/prototype/src/audio/local_tts.py), [`src/audio/tts.py`](file:///d:/Thesis/prototype/src/audio/tts.py), [`src/pipeline.py`](file:///d:/Thesis/prototype/src/pipeline.py), [`tests/test_local_tts.py`](file:///d:/Thesis/prototype/tests/test_local_tts.py), [`tests/test_streaming_tts.py`](file:///d:/Thesis/prototype/tests/test_streaming_tts.py), [`tests/test_pipeline_and_vision_modules.py`](file:///d:/Thesis/prototype/tests/test_pipeline_and_vision_modules.py).
- **Truy vết nguyên nhân gốc khoảng trễ `355 ms` E2E Warm:**
  1. `LocalTTSEngine.synthesize()` gọi `_check_piper_availability()` mỗi lượt, kích hoạt `shutil.which("piper")` quét `PATH` Windows mất `29–49 ms/lần`, cộng thêm dọn cache đồng bộ (`2–6 ms/lần`) và `normalize_for_tts()` lặp lại.
  2. `E2E_Cold` xóa `_wav_cache` trước mỗi lượt `1..6`, khiến lượt `1..5` của `E2E_Warm` bị cache miss trên câu dài (`120–163` ký tự).
- **Thay đổi kỹ thuật chính:**
  - Cache kết quả kiểm tra `piper` (giảm từ `30–49 ms` xuống `< 0.05 ms`), tổng hợp trực tiếp PCM $\to$ RIFF/WAV bytes trong RAM (bỏ `wave.open` + `read_bytes` trung gian), đẩy `cleanup_tts_cache()` sang luồng nền tiết lưu 20s, mở rộng `_wav_cache` lên `128` mục (`<= 512` ký tự), và warmup bằng câu tiếng Việt ~138 ký tự để định cỡ sẵn ORT arena. *(Giữ nguyên ORT `SessionOptions` mặc định vì A/B cho thấy nhanh hơn custom thread overrides).*
  - Lazy-import `edge_tts` (hạ cold import `src.audio.tts` từ `740.2 ms` xuống `205.6 ms`, bỏ hẳn ở chế độ `local`), tách mệnh đề câu 1 sớm tại `first_clause_min_chars=40` (có rào chắn số, dấu ngoặc và danh sách liệt kê), đi thẳng `local_engine.synthesize()` cho câu 1 khi ở chế độ `local`, và khởi động `tts.warm_up()` sớm ngay trong `VoiceAgentPipeline.__init__`.

---

## 4. Bảng Tổng Kết Định Lượng Trước & Sau (`2fa8eb2`)

Số liệu trích xuất trực tiếp từ [`benchmark_e2e_swarm_baseline.md`](file:///d:/Thesis/prototype/docs/benchmark_e2e_swarm_baseline.md) và [`benchmark_e2e_swarm_optimized.md`](file:///d:/Thesis/prototype/docs/benchmark_e2e_swarm_optimized.md):

### 4.1. Tốc độ xử lý từng tầng & End-to-End

| Hạng mục đo | Baseline P50 (P95) | Optimized P50 (P95) | Cải thiện (P50) |
| :--- | ---: | ---: | ---: |
| **Cold-Start (`vision=False`)** | `4,224.065 ms` | **`2,481.253 ms`** | **`-41.3%`** |
| **Cold-Start + Warmup Settled** | `5,922.764 ms` | **`3,609.643 ms`** | **`-39.1%`** |
| **STT All Fixtures (n=14)** | `616.000 ms` (`818.190 ms`) | **`239.863 ms`** (`338.282 ms`) | **`-61.1%`** |
| **STT Admin Query (5.2s MP3)** | `818.394 ms` (`819.008 ms`) | **`338.521 ms`** (`339.237 ms`) | **`-58.6%`** |
| **Local Piper Cold-Miss (Câu 1)** | `164.147 ms` (`177.169 ms`) | **`145.180 ms`** (`206.077 ms`) | **`-11.6%`** |
| **Local Piper Cold-Miss (Full)** | `411.282 ms` (`463.659 ms`) | **`396.958 ms`** (`462.736 ms`) | **`-3.5%`** |
| **Local Piper Warm-Cache (Câu 1)** | `8.776 ms` (`9.309 ms`) | **`1.352 ms`** (`1.649 ms`) | **`-84.6%`** |
| **RAG Cold Retrieval (`query_stream`)** | `408.614 ms` (`426.230 ms`) | **`0.603 ms`** (`253.070 ms`) | **`-99.9%`** |
| **LLM Only Cold TTFT** | `519.231 ms` (`798.344 ms`) | **`416.289 ms`** (`619.716 ms`) | **`-19.8%`** |
| **RAG Stream Cold TTFT** | `938.221 ms` (`1,206.313 ms`) | **`459.531 ms`** (`743.223 ms`) | **`-51.0%`** |
| **RAG Stream Cold First Sentence** | `1,074.526 ms` (`1,311.313 ms`) | **`593.409 ms`** (`874.183 ms`) | **`-44.8%`** |
| **RAG Stream Warm Total** | `0.291 ms` (`395.503 ms`) | **`0.455 ms`** (`0.568 ms`) | **P95 `-99.9%`** |
| **E2E Cold-Miss Voice TTFA** | **`2,562.599 ms`** (`3,651.557 ms`) | **`1,348.358 ms`** (`1,792.260 ms`) | **`-47.4%` (P95 `-50.9%`)** |
| **E2E Cold-Miss Total Turn** | `3,059.941 ms` (`4,689.472 ms`) | **`1,845.214 ms`** (`2,330.488 ms`) | **`-39.7%`** |
| **E2E Warm-Cache Voice TTFA** | **`1,141.796 ms`** (`1,402.736 ms`) | **`388.617 ms`** (`463.518 ms`) | **`-66.0%` (P95 `-67.0%`)** |
| **E2E Warm-Cache NLU+RAG+TTS_S1** | `355.394 ms` (`553.644 ms`) | **`133.206 ms`** (`156.223 ms`) | **`-62.5%`** |
| **E2E Warm-Cache Total Turn** | `1,538.482 ms` (`2,362.864 ms`) | **`590.134 ms`** (`928.705 ms`) | **`-61.6%`** |

### 4.2. Accuracy Gate (`11/11 PASS`)

| Tiêu chí kiểm định | Baseline | Optimized | Ngưỡng yêu cầu | Trạng thái |
| :--- | ---: | ---: | :--- | :--- |
| Guardrail Classification Accuracy | `100.0%` | `100.0%` | `== 100.0%` | **PASS** |
| Ambiguity L1 Accuracy | `100.0%` | `100.0%` | `== 100.0%` | **PASS** |
| PersonTracker ID Stability | `100.0%` | `100.0%` | `== 100.0%` | **PASS** |
| STT Core-6 Non-Empty Rate | `100.0%` | `100.0%` | `== 100.0%` | **PASS** |
| STT Core-6 Keyword Hit Rate | `92.86%` | **`100.0%`** | `>= 90.0%` | **PASS** |
| STT Core-6 Mean CER | `2.22%` | **`0.0%`** | `<= 10.0%` | **PASS** |
| STT All-7 Non-Empty / Mean CER *(theo dõi bổ sung)* | `85.71%` / `16.19%` | **`100.0%` / `1.68%`** | — | Cải thiện mạnh |
| TTS Piper Valid WAV Rate | `100.0%` | `100.0%` | `== 100.0%` | **PASS** |
| RAG Source File Hit Rate | `100.0%` | `100.0%` | `>= 87.5%` | **PASS** |
| RAG Legal Grounding Hit Rate | `100.0%` | `100.0%` | `>= 87.5%` | **PASS** |
| E2E Cold-Miss & Warm-Cache Success | `100.0%` / `100.0%` | `100.0%` / `100.0%` | `== 100.0%` | **PASS** |

---

## 5. Kiểm Chứng Toàn Hệ Thống & Quản Trị Phiên Bản

### 5.1. Kiểm thử tự động sau commit `2fa8eb2` (mốc 10 thủ tục)
- **23 bộ test non-ROS (chạy trong sandbox):** `209/209` (`failures=0, errors=0, expectedFailures=1`).
- **Bộ ROS 2 Bridge Runtime (`tests.test_ros2_bridge_runtime`, chạy với loopback ngoài sandbox):** `12/12 OK` trong `2.863s`.
- **Tổng hợp lúc chốt benchmark:** **`221/221` test trên 24 suites** (`220 pass, 1 expected failure`).

### 5.2. Lịch sử Git trên `perf/swarm-e2e-opt` & Khôi phục nhanh
- `e87a2fb` — `fix(audio): lazy mixer init, dummy fallback, and socketless asyncio loop for Windows sandbox`
- `e306c80` — `bench(e2e): add quantitative E2E + Accuracy benchmark harness and locked baseline`
- `f3ade6b` — `perf(stt): optimize Whisper small decode, short-clip edge padding, WAV fast path, and 50ms VAD`
- `f1dd5c6` — `perf(rag): add LocalFastIndex fast-path, abstention caching, compact prompt, and SQLite/NLU tuning`
- `3402890` — `perf(pipeline,tts): direct Piper WAV synthesis, first-clause streaming, cached CLI probe, and eager warmup`
- `59d8c3d` — `perf(stt,config): refine Whisper small beam_size=3 with low-logprob temperature fallback`
- `cc983d5` — `perf(rag): tolerate voice-ASR homophones and 1-char STT typos on fast-path and prompt`
- `2fa8eb2` — `bench(e2e): record verified optimized E2E + Accuracy benchmark report`

**Lưu ý vận hành:**
- File `.env` cục bộ (không track trong git) đang đặt `WHISPER_MODEL=small`, `STT_MODEL=small`, `WHISPER_BEAM_SIZE=3`.
- Nếu cần quay về bản ổn định trước tối ưu: `git checkout v1.3-stable-baseline` (hoặc `git checkout optimize`), và đặt lại `WHISPER_MODEL=medium`, `WHISPER_BEAM_SIZE=2` trong `.env`.

---

## 6. Hậu Kiểm Khả Năng Mở Rộng (10 $\to$ 12+ Thủ Tục) & Auto-Discovery

Sau đánh giá [`2fa8eb2`](file:///d:/Thesis/prototype/docs/benchmark_e2e_swarm_optimized.md), quá trình kiểm toán mở rộng phát hiện điểm nghẽn kiến trúc **hard-code danh sách 10 thủ tục** khiến việc thêm văn bản mới sẽ làm tắt Fast-Path, chặn OOD nhầm hoặc lệch ghim ngữ cảnh. Đã xử lý dứt điểm toàn bộ ngay trên nhánh `perf/swarm-e2e-opt`:

### 6.1. Tái cấu trúc Auto-Discovery không giới hạn số thủ tục
- **[`src/rag/retriever.py`](file:///d:/Thesis/prototype/src/rag/retriever.py):** `_LocalFastIndex` tự động trích xuất tiêu đề `procedure_title`, cụm viết tắt (như `(BHYT)`), và danh sách alias theo độ dài giảm dần từ chính các chunk trong `BM25Lite` (`_derive_procedure_aliases()`); đồng thời lọc động `_OOD_GUARD_PHRASES` thành `active_ood_guard_re` theo `header_corpus` hiện có trong KB (chủ đề đã ingest tự động mở khóa khỏi OOD guard, chủ đề ngoài KB vẫn bị chặn). Bổ sung trường `primary_procedure` vào kết quả truy xuất và response cache.
- **[`src/rag/ambiguity_detector.py`](file:///d:/Thesis/prototype/src/rag/ambiguity_detector.py):** Thêm `register_procedures_from_docs()` + `_ensure_dynamic_procedures_loaded()` đọc `vector_store.get(include=["metadatas"])` (an toàn với mock) để Layer 1 (`extract_procedure_entity`) nhận diện thủ tục mới tự động (giữ nguyên cụm `giấy phép ...`); thay nhánh `if/elif` 10 thủ tục trong `vector_entropy_check()` (Layer 2) bằng `_format_doc_procedure_title()`.
- **[`src/rag/dialogue_manager.py`](file:///d:/Thesis/prototype/src/rag/dialogue_manager.py) & [`src/pipeline.py`](file:///d:/Thesis/prototype/src/pipeline.py):** Thêm `SessionSlots.pin_procedure_if_empty()` (gọi ngay trong `VoiceAgentPipeline.process_text()` sau `update_from_query()`), chuẩn hóa động `_canonical_procedure_group()` bằng `_strip_accents`, và mở rộng `_counter_for_procedure()` (`Cơ quan Bảo hiểm xã hội`, `Bộ phận Một cửa - Đăng ký kinh doanh`).
- **[`src/ros/bridge_client.py`](file:///d:/Thesis/prototype/src/ros/bridge_client.py):** Mở rộng `PROCEDURAL_SUBJECT_START_PATTERN` và `INFO_QUERY_EXCLUSION_PATTERN` thêm các nhóm thủ tục/động từ phổ quát (`cấp mới/lại/đổi/phép`, `gia hạn`, `sang tên`, `tích hợp`, `xác nhận`, `bảo hiểm`, `bhyt`, `bhxh`, `hộ kinh doanh`, `giấy phép`, `thuế`).

### 6.2. Nạp 2 thủ tục hành chính thật mới & Kiểm chứng trên 12 thủ tục
- Bổ sung [`thu_tuc_dang_ky_ho_kinh_doanh.txt`](file:///d:/Thesis/prototype/data/thu_tuc_dang_ky_ho_kinh_doanh.txt) (Nghị định `01/2021/NĐ-CP`, Thông tư `02/2023/TT-BKHĐT`) và [`thu_tuc_cap_lai_the_bao_hiem_y_te.txt`](file:///d:/Thesis/prototype/data/thu_tuc_cap_lai_the_bao_hiem_y_te.txt) (Luật BHYT, Nghị định `146/2018/NĐ-CP`).
- Rebuild `vector_db/` qua `python -m src.rag.ingest`: nạp thành công **12/12 tài liệu** $\to$ **55 chunks** Cosine.
- **Kiểm chứng Live trên 12 thủ tục:** `_LocalFastIndex` tự phát hiện đủ `12` thủ tục, gỡ đúng `ho kinh doanh` & `bao hiem` khỏi `active_ood_guard_re` trong khi vẫn chặn `dang ky xe` & `thoi tiet`; `AmbiguityDetector` trích xuất động `'Đăng ký thành lập hộ kinh doanh'` và `'Cấp lại, cấp đổi thẻ bảo hiểm y tế (BHYT)'`; RAG truy vấn live đúng nguồn cho **Hộ kinh doanh** (`2.07s`) và **Thẻ BHYT** (`1.23s`, `retrieval_sec=0.0`); ROS NLU không kích hoạt điều hướng nhầm.
- **Kết quả kiểm thử tự động tại mốc `182e731` (24 suites):** **`225/225` ca kiểm thử** (`212` offline + `13` ROS 2 runtime).

---

## 7. Đánh Giá Tổng Kết Chạy Thử Toàn Hệ Thống (`05/12/2026`): Điểm Đạt Được & Điểm Còn Thiếu Sót

Sau khi chạy thử khép kín 4 terminal (Gazebo + Nav2 + ROS 2 Bridge + AI Microphone/TTS) và sửa các lỗi phát sinh từ log thực tế, dưới đây là đánh giá trung thực hai mặt của bản hợp nhất vào `main`:

### 7.1. Các cải tiến thực nghiệm phát sinh từ test thực tế (`05/12/2026`)
- **Chuyển `GEMINI_MODEL=gemini-3.1-flash-lite` (`.env`, `.env.example`, `src/config.py`) + cập nhật [`src/llm_adapter.py`](file:///d:/Thesis/prototype/src/llm_adapter.py):** Kết quả đo trực tiếp ngày `05/12` cho thấy `gemini-2.5-flash-lite` đã bị Google API ngưng (`404 NOT_FOUND`), còn alias `gemini-flash-lite-latest` trỏ sang `gemini-3.5-flash-lite` có TTFT `5.0–10.4s` (ngay cả với `thinking_level=minimal`). Chuyển sang `gemini-3.1-flash-lite` (`reasoning_effort="minimal"`) hạ thời gian phản hồi lượt 1 từ `~7.79s` xuống **`1.69s`** (`Pipeline=1.69s` trên câu mẫu `[4]`; `1.42–2.18s` trên các câu thủ tục khác).
- **Chặn gắn nhầm cảnh báo Internet khi không hiểu câu hỏi ([`src/rag/retriever.py`](file:///d:/Thesis/prototype/src/rag/retriever.py), [`src/audio/text_normalizer.py`](file:///d:/Thesis/prototype/src/audio/text_normalizer.py)):** Khi Web Fallback chỉ trả lời hỏi lại (*"chưa nhận diện rõ nội dung..."*), bỏ hẳn hộp `⚠️ CẢNH BÁO TRA CỨU INTERNET` & nguồn URL; đồng thời sửa regex đọc loa tránh sót vế *"Quý công dân vui lòng đối chiếu lại..."*.
- **Minh bạch nhãn log TTFA ([`src/pipeline.py`](file:///d:/Thesis/prototype/src/pipeline.py)):** Đổi `TTS=...` thành `LLM+TTS_S1=...` vì bộ đếm `speak_from_token_stream()` bao gồm cả thời gian chờ LLM stream câu 1.
- **Tối ưu thu âm mic thật:** Phát hiện `Audio enhancements: Device Default Effects` trên Realtek làm dải âm cao `2500–7500 Hz` giảm còn `3.0%`; sau khi tắt (`Off`) kết hợp `medium` / `beam=2` trong `.env`, STT nhận diện rõ ràng trở lại.

### 7.2. Những điểm tối ưu đã đạt kết quả tốt
1. **Xử lý cục bộ xuống mức mili-giây / dưới nửa giây:** Truy xuất Fast-Path nội bộ (`_LocalFastIndex`) đạt **`0.001s`** (`~1 ms` so với `408 ms` Dense Embedding ban đầu); Piper ONNX tổng hợp câu 1 chỉ mất **`0.29–0.42s`** lúc máy rảnh; các câu lặp lại trúng `_response_cache` hoặc Guardrail/Ambiguity phản hồi **`< 0.5s`**.
2. **Độ trễ E2E trên benchmark chuẩn giảm sâu & không mất độ chính xác:** Cold TTFA giảm **`-47.4%`**, Warm TTFA giảm **`-66.0%`**, Cold-Start giảm **`-41.3%`**, đạt **`11/11 PASS` Accuracy Gate**.
3. **Mở rộng tri thức linh hoạt (Auto-Discovery `N` thủ tục):** Đã loại bỏ danh sách hard-code `10` thủ tục; việc nạp thêm văn bản mới (đã kiểm chứng trên `12` thủ tục / `55` chunks) tự động cập nhật Fast-Path, OOD guard, Bộ lọc Mơ hồ và Ghim ngữ cảnh đa lượt.
4. **Độ phủ kiểm thử & an toàn cầu nối ROS 2 Batch 1:** Bảo vệ bởi **`234/234` ca kiểm thử** (`24 suites`: `233 PASS`, `1` `@unittest.expectedFailure` kiến trúc có chủ đích — cập nhật `13/12/2026`), bổ sung `ROS_BRIDGE_TOKEN`, single-active `ros2`, dẫn đường ngữ cảnh động không hard-code, và chống bắt nhầm lệnh điều hướng.

### 7.3. Những điểm còn thiếu sót & giới hạn khách quan cần lưu ý
1. **Phụ thuộc độ trễ máy chủ Cloud LLM (~`1.7–2.8s` lượt mới):** Với `gemini-3.1-flash-lite` (`thinking_level=minimal`), phần lớn thời gian chờ khi hỏi câu mới chưa từng cache vẫn nằm ở phía **máy chủ Google API (`llm_tok0`: `1.66–2.80s`)**, nằm ngoài tầm kiểm soát của tối ưu cục bộ.
2. **Tranh chấp CPU khi chạy dồn toàn bộ trên 1 laptop (~`4–5s` thực tế):** Khi bật đồng thời Gazebo + Nav2 + RViz2 (WSL 2) + Camera YOLOv8n (`CPU`) + Whisper `medium` (`CUDA`) + Piper ONNX (`CPU`), chia sẻ CPU làm độ trễ thực tế câu 1 tăng từ `~2.5–3.2s` (đo lẻ) lên **`~4–5s`**.
3. **Độ nhạy mic thật với Whisper `small` và phụ thuộc cấu hình OS:** Whisper `small` chỉ đạt `0% CER` trên âm thanh sạch; ngoài thực tế với mic tai nghe có tạp âm/DSP Windows, `small` dễ sai hơn `medium` (khuyến nghị đặt `WHISPER_MODEL=medium` trong `.env` khi demo mic thật và tắt `Audio enhancements -> Off` trong Windows Sound Settings).
4. **Backlog ROS 2 Đợt 2 (ĐÃ XỬ LÝ `13/12/2026`) & Chế độ Offline 100% ([`POST_DEMO_BUG_BACKLOG.md`](file:///d:/Thesis/prototype/docs/POST_DEMO_BUG_BACKLOG.md)):**
   - Các điểm kỹ thuật trên [`ros2_bridge_node.py`](file:///d:/Thesis/prototype/src/ros/ros2_bridge_node.py) (`/estop_lock` QoS `TRANSIENT_LOCAL` `p=150`, bỏ quét DDS graph `100 Hz`, race condition Goal A/B, thread-safety `rclpy` & Comms Watchdog) **đã được xử lý** trong kiểm toán `13/12/2026`, hiện chỉ chờ chạy kiểm nghiệm trực tiếp sâu trên WSL 2 / phần cứng thật.
   - Kịch bản **Offline 100% không Internet** (tự tách thư mục `vector_db` `3072`-dim Gemini vs `1024`-dim Ollama `bge-m3`, fallback VLM cục bộ cho VQA) hiện chưa triển khai.
   - Còn giữ `1` `@unittest.expectedFailure` trong [`test_negative_and_stress.py`](file:///d:/Thesis/prototype/tests/test_negative_and_stress.py) phản ánh giới hạn tracker thuần IoU khi mất dữ liệu `/odom`.

---

## 8. Hiệu Chuẩn Ngưỡng Similarity Threshold, Guardrail Test Mic & Bảo Vệ Khung Nhớ (`09/12/2026`)

Qua theo dõi thực tế sau đợt hợp nhất (`"alo alo 123456"` vẫn đi qua RAG và các câu nhảm bị từ chối vẫn bị ghi vào khung nhớ trượt `max_history_turns=5`), đã tiến hành đo đạc lại trực tiếp trên **ChromaDB 12 thủ tục / 55 chunks (`gemini-embedding-001`)** với **33 truy vấn thực nghiệm** (`4` test mic + `5` OOD + `24` in-domain):

### 8.1. Kết quả đo đạc Cosine & Hybrid BM25 (33 mẫu)
- **Nhóm Test Mic / Nhảm (`4` mẫu):** `"alo alo 123456"` (`0.6054`), `"alo 1234567"` (`0.6198`), `"Alo một hai ba bốn năm sáu bảy"` (`0.6357`), `"test mic kiểm tra âm thanh"` (`0.5754`). *(Điểm Cosine tối đa chỉ `0.6357`, nhưng trước đây vẫn lọt vào RAG + Web Fallback do `GuardrailManager` chỉ khớp cứng `"alo 123"`).*
- **Nhóm Ngoài Phạm Vi OOD (`5` mẫu):** `"Thời tiết..."` (`0.5522`), `"Giá vàng..."` (`0.5724`), `"Thủ tục xin visa..."` (`0.6551` thuần — bị `_hybrid_bm25_fusion` cộng từ khóa chung lên `0.7078`), `"Thủ tục đăng ký xe máy..."` (`0.6758`), `"Làm thẻ căn cước cho chó?"` (`0.7085`).
- **Nhóm Trong Phạm Vi (`24` mẫu = `12` câu chuẩn + `12` câu ngắn tự nhiên 3–6 từ):** `12` câu chuẩn đạt **`0.7687 – 0.7996`** (Hybrid `0.8534 – 0.9050`); `12` câu cộc lốc tự nhiên thấp nhất là *"sao y bản chính bao nhiêu tiền"* (`0.7358`, Hybrid `0.8133`).
- **Chốt ngưỡng mới `SIMILARITY_THRESHOLD = 0.72`:** Nằm chính giữa khoảng tách biệt giữa OOD/bẫy (`<= 0.7085`) và câu In-Domain ngắn nhất (`>= 0.7358`).

### 8.2. Các chỉnh sửa đã triển khai & kiểm chứng
- **[`src/rag/guardrail.py`](file:///d:/Thesis/prototype/src/rag/guardrail.py):** Bổ sung `_mic_test_noise_regex` vào Tier 1.3 chặn `< 1ms` mọi biến thể `"alo alo 123456"`, `"alo một hai ba..."`, `"test mic kiểm tra âm thanh"`, dãy số test.
- **[`src/pipeline.py`](file:///d:/Thesis/prototype/src/pipeline.py):** Chặn ghi vào `session.turns` (`max_history_turns=5`), không cho `session.slots.update_from_query()` / `pin_procedure_if_empty()` chạy và tắt `suggest_next_questions()` khi câu trả lời là `error` / `refusal` / `clarification` hoặc `local` từ chối (`found_in_docs=False`).
- **[`src/rag/retriever.py`](file:///d:/Thesis/prototype/src/rag/retriever.py), [`src/config.py`](file:///d:/Thesis/prototype/src/config.py), [`.env.example`](file:///d:/Thesis/prototype/.env.example):** Khóa `_hybrid_bm25_fusion()` không nâng điểm truy vấn khớp OOD guard (giữ Visa `0.6551 < 0.72`) và cập nhật mặc định **`SIMILARITY_THRESHOLD=0.72`**.
- **Kết quả kiểm thử sau chỉnh sửa (24 suites) và Kiểm toán + Tối ưu Thực chiến (`13/12/2026`):** **`234/234` ca kiểm thử** (`221` offline trong sandbox [`220 PASS, 1 expected failure`] + `13` ROS 2 runtime ngoài sandbox [`13 PASS`] $\to$ **`233 PASS`, `1 expected failure`, `0 lỗi/fail`**; đã xử lý toàn bộ Đợt 2 ROS 2 safety trên `ros2_bridge_node.py` / `twist_mux.yaml` / `nav2_waffle_params.yaml`, hội thoại RAG đa lượt + dẫn đường ngữ cảnh động ROS 2, tách đồng hồ TTS khỏi `finalize()`, và cô lập test sạch `data/`).
