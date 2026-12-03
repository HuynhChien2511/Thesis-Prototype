# Báo Cáo Đo Đạc Thông Số Toàn Hệ Thống (Phase B Baseline)

**Ngày đo đạc:** `2026-12-03 08:44:45`  
**Mục tiêu:** Thiết lập đường cơ sở định lượng (quantitative baseline) trên từng tầng của Robot Trợ lý Hành chính công trước khi triển khai các tối ưu hạ độ trễ ở Giai đoạn B.  
**Dữ liệu & Script tái lập:**
- Script đo: [`benchmark_system_baseline.py`](../benchmark_system_baseline.py)
- Script vẽ biểu đồ: [`plot_system_baseline.py`](../plot_system_baseline.py)
- Dữ liệu thô: [`benchmark_system_baseline_raw.csv`](benchmark_system_baseline_raw.csv)
- Bảng tổng hợp: [`benchmark_system_baseline_summary.csv`](benchmark_system_baseline_summary.csv) / [`benchmark_system_baseline_summary.json`](benchmark_system_baseline_summary.json)

---

## 1. Cấu Hình Môi Trường & Phần Cứng Đo Đạc

| Thông số | Giá trị thực tế |
| :--- | :--- |
| **Hệ điều hành / Python** | `Windows-10-10.0.26300-SP0` / Python `3.11.9` |
| **CPU / RAM** | `Intel64 Family 6 Model 186 Stepping 2, GenuineIntel` (16 luồng) / `15.71 GB` RAM (`5.30 GB` khả dụng lúc đo) |
| **STT Engine** | `faster-whisper` model `medium` trên `cuda` (`float16` qua CTranslate2) |
| **Vision Engine** | `YOLOv8n` trên `CPU` (`torch.cuda.is_available() == False`) |
| **LLM & Embedding** | `gemini-flash-lite-latest` + `models/gemini-embedding-001` (`similarity_threshold=0.7`) |
| **TTS Engine** | `local` (Piper ONNX `vi_VN-vais1000-medium`); `Edge-TTS` ghi nhận lỗi `NoAudioReceived` và kích hoạt Circuit Breaker `OPEN` |

---

## 2. Kết Quả Đo Đạc Chi Tiết Theo Từng Tầng

### 2.1. Thời Gian Khởi Động (Cold-Start, `n=1`)

| Module | Thời gian (ms) | Tỷ trọng |
| :--- | ---: | ---: |
| `faster-whisper (medium)` Init | `3,277.74` | `36.3%` |
| `Local Piper TTS` Init | `3,274.82` | `36.3%` |
| `YOLOv8n Detector` Init | `1,383.43` | `15.3%` |
| `AdministrativeRAG` Init | `1,071.61` | `11.9%` |
| `BM25Lite Index Build (from ChromaDB)` | `13.57` | `0.15%` |
| `NLU (Guardrail + DST + Ambiguity)` Init | `2.03` | `0.02%` |
| **Tổng Cold-Start tuần tự** | **`9,023.19` ms (~`9.02 s`)** | **100%** |

### 2.2. Các Tầng Xử Lý Runtime (Mean / P50 / P95)

| Nhóm | Thành phần | Số mẫu (`n`) | Mean | P50 | P95 | Đơn vị |
| :--- | :--- | ---: | ---: | ---: | ---: | :--- |
| **STT** | `faster-whisper (medium/cuda)` Transcribe | 10 | `1,736.54` | `1,735.40` | `1,865.07` | ms |
| **STT** | Real-Time Factor (`RTF`) | 10 | `0.141` | `0.142` | `0.153` | ratio |
| **RAG** | `Dense Retrieval (Gemini Embed + Chroma)` | 8 | `704.62` | `406.02` | `1,974.29` | ms |
| **RAG** | `Hybrid BM25 Fusion Overhead` | 8 | `0.227` | `0.232` | `0.294` | ms |
| **RAG** | `LLM Only TTFT (after Retrieval)` | 8 | `541.12` | `480.46` | `847.79` | ms |
| **RAG** | `RAG Stream TTFT` (Retrieval + First Token) | 8 | `955.26` | `884.83` | `1,248.24` | ms |
| **RAG** | `RAG Stream First Sentence Ready` | 8 | `1,098.12` | `1,043.51` | `1,413.84` | ms |
| **RAG** | `RAG Stream Total` (Retrieval + Full LLM) | 8 | `1,231.15` | `1,218.17` | `1,517.44` | ms |
| **RAG Quality** | Độ dài câu trả lời (sau siết prompt) | 8 | `246.25` | `241.50` | `365.20` | chars |
| **RAG Quality** | Số câu mỗi lượt trả lời | 8 | `2.25` | `2.00` | `3.00` | sentences |
| **Web Fallback** | `Tavily Web Search + Synthesis` | 2 | `1,574.89` | `1,574.89` | `1,700.55` | ms |
| **TTS** | `Local Piper TTS (Sentence 1 TTFA)` | 10 | `189.87` | `188.29` | `233.41` | ms |
| **TTS** | `Local Piper TTS (Full Answer)` | 10 | `466.06` | `464.29` | `558.63` | ms |
| **Local NLU** | `Guardrail evaluate` | 30 | `0.029` | `0.027` | `0.045` | ms |
| **Local NLU** | `Ambiguity + DST Layer 1` | 30 | `0.050` | `0.012` | `0.048` | ms |
| **Local NLU** | `TextNormalizer + split_sentences` | 30 | `0.255` | `0.251` | `0.303` | ms |
| **Local NLU** | `BM25Lite Search (CPU)` | 30 | `0.140` | `0.138` | `0.212` | ms |
| **Vision & IPC** | `YOLOv8n ObjectDetector.detect (640x480)` | 30 | `17.893` | `18.200` | `24.083` | ms |
| **Vision & IPC** | `PersonTracker Kalman Update` | 30 | `0.025` | `0.023` | `0.034` | ms |
| **Vision & IPC** | `ROS2 IPC HTTP E-Stop Roundtrip` | 20 | `1.875` | `1.717` | `2.345` | ms |

---

## 3. Biểu Đồ Phân Tích Độ Trễ & Điểm Nghẽn

### 3.1. Phân rã độ trễ từng module (Macro vs Micro)
![Full-System Latency Breakdown](system_baseline_stage_breakdown.png)

### 3.2. Độ trễ End-to-End (Streaming TTFA vs Sequential)
- **Sequential Baseline** (STT + RAG Full + Piper Full): `1,736.5 + 0.08 + 1,231.1 + 466.1 = 3,433.8 ms` (**~`3.43 s`**)
- **Current Streaming Pipeline (TTFA)** (STT + RAG First-Sentence + Piper Sent-1): `1,736.5 + 0.08 + 1,098.1 + 189.9 = 3,024.6 ms` (**~`3.02 s`**)

![End-to-End Voice Turnaround Waterfall](system_baseline_e2e_waterfall.png)

### 3.3. Phân tích Pareto điểm nghẽn & Cold-Start
![Pareto Bottleneck and Cold-Start Analysis](system_baseline_pareto_bottlenecks.png)

---

## 4. Nhận Định Điểm Nghẽn & Kế Hoạch Tối Ưu Độ Trễ Tiếp Theo

Từ số liệu đo thực tế, **80.7% tổng độ trễ phản hồi (3.02 s)** tập trung ở 2 khối đầu vào và truy xuất, trong khi các tầng Local NLU/BM25/Kalman/IPC cộng lại chỉ tốn `< 2.5 ms`:

1. **Điểm nghẽn #1 — `faster-whisper medium` STT (`1,736.5 ms`, chiếm `57.4%` E2E):**
   - Dù đã chạy trên GPU CUDA (`float16`), `medium` + `beam_size=5` + `vad_filter=True` vẫn mất ~1.74 s cho mỗi lượt hỏi.
   - **Hướng tối ưu:**
     - Chuyển `WHISPER_MODEL` mặc định sang `small` (hoặc `turbo` / `distil-large-v3` tùy độ chính xác tiếng Việt) và giảm `beam_size=5 -> 2` (hoặc `1` với greedy + `admin_prompt`).
     - Bỏ lớp `vad_filter=True` trùng lặp bên trong `faster-whisper` khi đầu vào từ `recorder.py` đã qua WebRTC/Energy VAD cắt khoảng lặng sẵn.
     - **Kỳ vọng:** Giảm STT từ `~1,737 ms` xuống **`~450–700 ms`**.

2. **Điểm nghẽn #2 — `Dense Retrieval` gọi API Embedding (`704.6 ms` mean, `1,974.3 ms` P95, chiếm `23.3%` E2E):**
   - Truy vấn đầu tiên bị spike kết nối TLS (`P95 ~ 1.97 s`), và mỗi lượt đều phải chờ roundtrip mạng tới `models/gemini-embedding-001`.
   - **Hướng tối ưu:**
     - **Query Embedding / Semantic Cache** trong RAM (LRU cache theo câu hỏi chuẩn hóa + fuzzy/BM25 fast-path cho câu hỏi lặp lại phổ biến như *"lệ phí căn cước"*, *"đăng ký tạm trú"*).
     - **Warm-up kết nối HTTPS/Embedding** ngay lúc khởi động song song, tránh spike `1.97 s` ở lượt khách đầu tiên.
     - **Tùy chọn Embedding cục bộ nhẹ** (ví dụ `keepitreal/vietnamese-sbert` hoặc ONNX multilingual-e5-small) để đưa Retrieval từ `~705 ms` về **`< 25 ms`**.

3. **Điểm nghẽn #3 — `LLM TTFT` (`541.1 ms`) & `Cold-Start` tuần tự (`9.02 s`):**
   - **LLM:** Đã rút gọn câu trả lời xuống `2.25` câu (`~246` ký tự), giúp `RAG Stream Total` chỉ còn `1.23 s`. Có thể **chạy song song Guardrail/DST + chuẩn bị prompt** và thêm **Response Cache** cho các câu hỏi FAQ cố định.
   - **Cold-Start:** Khởi tạo song song (`ThreadPoolExecutor`) cho `Whisper` (`3.28 s`), `Piper TTS` (`3.27 s`), `YOLOv8n` (`1.38 s`) và `AdministrativeRAG` (`1.07 s`) để hạ thời gian boot từ **`~9.02 s` xuống `~3.5–4.0 s`**.

---

## 5. Kết Quả Sau Triển Khai Tối Ưu Trên Laptop (Before vs After)

Các tối ưu đã triển khai trên laptop:
- **Song song hóa Cold-Start (`src/pipeline.py`):** Khởi tạo đồng thời `SpeechToText`, `AdministrativeRAG`, `TextToSpeech`, và `Vision (Camera + YOLOv8n)` qua `ThreadPoolExecutor`, kèm `warm_up()` nền cho STT CUDA kernel, Piper ONNX session và Embedding API TLS pool.
- **STT (`src/audio/stt.py`, `src/config.py`):** Cho phép cấu hình `WHISPER_BEAM_SIZE=2` (mặc định, thay cho `5`), `WHISPER_VAD_FILTER=false` (tránh lặp VAD trên audio đã cắt ở `recorder.py`), loại bỏ tiền tố `"Hỏi đáp"` gây rò prompt ở `DEFAULT_ADMIN_PROMPT`, và thêm `warm_up()`.
- **RAG 3-Tier Cache (`src/rag/retriever.py`):** Bổ sung thread-safe TTL LRU cache cho Query Embedding, Retrieval `docs_with_scores`, và Exact Local RAG Response (`query()` + `query_stream()`), tự động bypass nếu đối tượng bị `unittest.mock` giả lập.
- **Local Piper TTS (`src/audio/local_tts.py`):** Pre-warm ONNX session lúc load model + LRU WAV byte cache (`<= 220` ký tự) cho câu lặp lại/câu ngắn phổ biến.

### Bảng đối chiếu đo đạc Trước / Sau (`benchmark_system_optimized_summary.json`)

| Hạng mục | Trước tối ưu (Baseline) | Sau tối ưu (Laptop) | Mức giảm |
| :--- | ---: | ---: | ---: |
| **Cold-Start Pipeline (`vision=False`)** | `7,639.8 ms` (tuần tự) | **`3,969.9 ms`** (song song `VoiceAgentPipeline`) | **`-48.0%`** |
| **STT (12s audio, `medium` GPU)** | `1,736.5 ms` (`beam=5, vad=True`) | **`1,656.1 ms`** (`beam=2, vad=False`, RTF `0.136`) | `-4.6%` |
| **STT (3s câu hỏi thực tế)** | `664.5 ms` (`medium beam=5`) | **`580.0 ms`** (`medium b=2`) / **`253.5 ms`** (`small b=2`) | **`-12.7%` / `-61.9%`** |
| **Dense Retrieval P95 (TLS Warm-up)** | `1,974.3 ms` | **`1,490.7 ms`** (mean `612.0 ms`) | **`-24.5%`** |
| **RAG Stream Total (Cold / Warm Cache)** | `1,231.1 ms` | `1,179.4 ms` (Cold) / **`0.24 ms`** (Warm P50, mean `102.5 ms`) | **`-99.98%` (Warm P50)** |
| **Local Piper TTS (Sentence 1 TTFA)** | `189.9 ms` (`n=10`, mixed 50% repeat) | **`105.6 ms`** (Cold `n=5` mean ~`197.7 ms`, Warm Cache `n=5` mean ~`13.5 ms`) | `-44.4%` tổng hợp / `-92.9%` khi cache |
| **Local Piper TTS (Full Answer)** | `466.1 ms` (`n=10`, mixed 50% repeat) | **`313.6 ms`** (Cold `p50=457.3 ms`, Cache hit `min=10.6 ms`) | `-32.7%` tổng hợp (chỉ hiệu quả trên câu `<=220` ký tự lặp lại) |
| **E2E Streaming (Câu hỏi 3s, Warm FAQ)** | `~2,000+ ms` | **`~685 ms`** (`medium` `580 + 0.2 + 105`) / **`~360 ms`** (`small` `254 + 0.2 + 105`) | **`< 0.7 s`** |

![Laptop Optimization Comparison](system_optimization_comparison.png)

