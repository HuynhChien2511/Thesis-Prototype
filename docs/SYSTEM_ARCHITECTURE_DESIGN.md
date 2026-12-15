# 🏛️ TÀI LIỆU THIẾT KẾ KIẾN TRÚC HỆ THỐNG (SYSTEM ARCHITECTURE DESIGN SPECIFICATION)

> **Dự án:** Robot Trợ lý Di động Tự hành Hỗ trợ Dịch vụ Công  
> **Tên đề tài tiếng Anh:** *Design and Implementation of an Autonomous Mobile AI Assistant Robot Using ROS 2, SLAM, and Large Language Models*  
> **Sinh viên thực hiện:** Huỳnh Văn Quang Chiến  
> **Giảng viên hướng dẫn:** TS. Lê Thanh Lành  
> **Cập nhật lần cuối:** 13/12/2026 (Hoàn tất Kiểm toán Wave 1–5, Tối ưu Hội thoại RAG Đa lượt & Dẫn đường Ngữ cảnh Động ROS 2: `SIMILARITY_THRESHOLD=0.72` trên `12` thủ tục / `55` chunks, an toàn `twist_mux` `/estop_lock` `TRANSIENT_LOCAL` `p=150`, `RobotBackend`/`AlphaMiniAdapter`, cô lập 100% test; **`234/234` Unit Tests [24 suites]**)  

---

## 1. TỔNG QUAN KIẾN TRÚC TỔNG THỂ (DUAL-SUBSYSTEM ARCHITECTURE)

Hệ thống được thiết kế theo mô hình **Phân tán lai (Hybrid Distributed Architecture)** chạy song song trên 2 môi trường:
1. **Phân hệ 1 (Windows 11):** Đảm nhiệm các tác vụ tương tác người - máy đa phương thức (HMI: Mic, Camera, Loa, Multi-turn Dialogue Manager, Ambiguity Detection Gate, RAG Tri thức, LLM, Computer Vision, Guardrail, Streaming TTS).
2. **Phân hệ 2 (WSL 2 Ubuntu Linux):** Đảm nhiệm các tác vụ điều khiển robot thời gian thực (ROS 2 Lyrical, Gazebo Sim, 2D SLAM, Nav2 Autonomous Navigation).

```mermaid
flowchart TB
    subgraph Subsystem1["Phân hệ 1: AI Multimodal Interaction (Windows 11)"]
        direction TB
        subgraph Perception["Cảm nhận Đa phương thức"]
            Mic["Microphone (Audio)"] --> VAD["AudioRecorder (PTT / VAD)"] --> STT["Faster-Whisper (CUDA)"]
            Cam["RGB Camera (Vision)"] --> CamThread["Zero-lag VideoThread"] --> YOLO["YOLOv8n + MOT Tracker (Track ID)"]
        end

        subgraph DialogueCore["Tầng Quản lý Hội thoại & Lọc Ý định"]
            Guardrail{"Guardrail 0.09ms"}
            AmbigDetector{"Bộ lọc Mơ hồ 2 Lớp<br/>(Rule Gate + Vector Entropy)"}
            SessionMgr[("Dialogue Session Manager<br/>(Bộ nhớ 2 Tầng gán Track ID)")]
        end

        subgraph CoreAI["Não bộ Tri thức RAG & LLM"]
            RAG["Administrative RAG (ChromaDB)"]
            WebFall["Adaptive Web Fallback (Tavily)"]
            LLM["Google Gemini Flash-Lite\n(gemini-3.1-flash-lite)"]
            VQA["Multimodal VQA Snapshot"]
        end

        subgraph Actuation["Khuôn miệng & Phản hồi Người dùng"]
            StreamTTS["Token-to-Speech & Sentence Streaming\n(Stateful Circuit Breaker + Piper ONNX)"] --> Speaker["Loa ngoài (TTFA tối ưu)"]
            HUD["Developer Telemetry HUD (OpenCV 960x720)"]
        end

        STT --> Guardrail
        Guardrail -- "Noise / Profanity / Chit-chat / Deflect" --> StreamTTS
        Guardrail -- "Câu hỏi nghiệp vụ" --> AmbigDetector
        
        AmbigDetector -- "Mơ hồ / Thiếu Slot" --> ClarifyPrompt["Hỏi làm rõ: Rule of Three (2-3 options)"] --> StreamTTS
        AmbigDetector -- "Đủ thông tin / Đã làm rõ" --> SessionMgr
        
        SessionMgr <--> RAG
        RAG -- "chain.stream() tokens" --> LLM --> StreamTTS
        RAG -- "Ngoài CSDL nội bộ" --> WebFall --> LLM --> StreamTTS
        CamThread --> VQA --> LLM --> StreamTTS
        YOLO -- "Phát hiện người mới" --> AutoGreet["Proactive Greeting"] --> StreamTTS
        YOLO -- "Người rời đi" --> AutoFlush["Session Auto-Flush"] --> SessionMgr
    end

    subgraph Bridge["Tầng Cầu nối Tích hợp (Bridge Layer)"]
        FastAPI_Bridge["IPC Bridge (aiohttp REST + RFC6455 WebSocket :8765)"]
    end

    subgraph Subsystem2["Phân hệ 2: Robot Autonomous Navigation (WSL 2 ROS 2)"]
        direction TB
        NavGoal["Nav2 NavigateToPose Action"]
        Costmap["Global & Local Costmap 2D"]
        Planner["Nav2 Planner (NavFn)"]
        Controller["Nav2 Controller (DWB + TwistStamped)"]
        SlamToolbox["SLAM Toolbox (office_slam_map.yaml)"]
        Gazebo["Gazebo Sim 10.5.0 (TurtleBot3 Waffle)"]

        NavGoal --> Planner --> Controller --> Gazebo
        Gazebo -- "LiDAR / Odometry / AMCL" --> Costmap & SlamToolbox
    end

    SessionMgr -. "Ý định dẫn đường / Dừng khẩn cấp" .-> FastAPI_Bridge
    FastAPI_Bridge -. "Goal Pose / /cmd_vel" .-> NavGoal
    Controller -- "omega_z (/odom)" -.-> FastAPI_Bridge -.-> YOLO
```

---

## 2. THIẾT KẾ CHI TIẾT PHÂN HỆ 1: AI MULTIMODAL INTERACTION

### 2.1. Đường ống Giọng nói (Audio Pipeline: Đôi tai & Khuôn miệng)
- **Thu âm Microphone (`src/audio/recorder.py`):**
  - Sử dụng `sounddevice` với tần số lấy mẫu $16{,}000\text{ Hz}$, $1\text{ channel}$, $16\text{-bit PCM}$.
  - Hỗ trợ 2 chế độ: **Push-to-Talk (PTT)** (nhấn Enter để bắt đầu nói) và **Voice Activity Detection (VAD)**.
  - **Hiệu chuẩn tiếng ồn động (Dynamic Noise Floor Calibration):** Lấy mẫu $300\text{ ms}$ đầu tiên để đo $RMS_{ambient}$ và nâng ngưỡng kích hoạt: $\text{Threshold} = \max(0.015, RMS_{ambient} \times 1.6)$, giúp mic hoạt động ổn định kể cả khi có quạt gió hoặc tiếng ồn điều hòa.
- **Nhận diện Giọng nói STT (`src/audio/stt.py`):**
  - Mô hình: `Faster-Whisper` (`medium` hoặc `small`/`base`), nạp trên GPU NVIDIA qua CUDA (`float16`), hỗ trợ `WHISPER_BEAM_SIZE` (mặc định `2`), `WHISPER_VAD_FILTER` (mặc định `false` khi đầu vào đã qua VAD ở `recorder.py`), `warm_up()` kernel đồng bộ qua `_transcribe_lock`, và `DEFAULT_ADMIN_PROMPT` chống rò chữ tiền tố.
  - Tốc độ đo kiểm thực tế trên laptop (`medium b=2`): $\sim 0.58\text{ -- }0.68\text{ s}$ cho câu hỏi $3\text{ s}$ (`small b=2` đạt $\sim 0.25\text{ s}$); RTF $0.136$ trên đoạn thoại $12\text{ s}$.
- **Phát âm Giọng nói TTS (`src/audio/tts.py`):**
  - Công nghệ: `Edge-TTS` với giọng đọc công vụ ấm áp chuẩn tiếng Việt (`vi-VN-HoaiMyNeural`).
  - **Bộ chuẩn hóa phát âm (`text_normalizer.py`):** Tự động chuyển đổi các từ viết tắt công vụ (`CCCD` $\rightarrow$ "căn cước công dân", `VNeID` $\rightarrow$ "vê nê ai đi", `Mẫu CT01` $\rightarrow$ "mẫu xê tê không một", `dichvucong.gov.vn` $\rightarrow$ "cổng dịch vụ công quốc gia").
  - **Thiết kế an toàn luồng & Xoay vòng bộ nhớ:** Trang bị `_synth_lock` và `_play_lock` riêng biệt; tự động dọn dẹp các tệp MP3 tạm thời (`_cleanup_old_cache(max_files=15)`) chống phình ổ cứng; hỗ trợ cả phương thức đồng bộ lẫn `synthesize_async()` an toàn trong event loop.

### 2.2. Đường ống Thị giác Máy tính & Định danh (Computer Vision & MOT Tracking)
- **Luồng Đọc Camera Không Trễ (`src/vision/camera.py`):**
  - Khởi tạo `VideoCaptureThread` chạy ngầm độc lập với `buffer_size = 1`. Luôn giữ khung hình mới nhất, triệt tiêu hoàn toàn hiện tượng trễ đệm của OpenCV.
  - **Cơ chế tự phục hồi & Chống ảnh đóng băng:** Khi camera đứt tín hiệu sau 15 frames liên tiếp, hệ thống tự động xóa `current_frame = None` (tránh giữ ảnh tĩnh làm robot chào nhầm) và định kỳ thử kết nối lại.
- **Nhận diện & Theo dõi Đa đối tượng (`src/vision/detector.py` & `src/vision/tracker.py`):**
  - Nhận diện thời gian thực qua `YOLOv8n` đạt tốc độ **$45.5\text{ -- }53\text{ FPS}$** ($\sim 18.8\text{ ms}$ trên CPU), tự động định vị tệp trọng số `yolov8n.pt` đa tầng (`_resolve_yolo_model_path()`).
  - **Bộ theo dõi `PersonTracker` thuần Python:** Kết hợp **Intersection over Union (IoU)** và khoảng cách tâm. Gán **Track ID** độc lập cho từng người, bảo toàn chính xác Bounding Box độc lập khi có nhiều người.
  - **Khả năng chịu lỗi cúi đầu / quay mặt (`max_missing_frames = 90`):** Cho phép người dùng cúi xuống nhặt đồ hoặc quay mặt đi $2.5\text{ -- }3.0\text{ s}$ mà không bị xóa Track ID; kết hợp bộ nhớ lịch sử 15s đối chiếu vị trí không gian để chống chào lặp lại.
- **Cơ chế Chào hỏi Chủ động Bất đồng bộ (Non-blocking Proactive Greeting):**
  - Đẩy sự kiện chào sang luồng daemon riêng biệt (`threading.Thread`), **hoàn toàn không làm nghẽn luồng camera và theo dõi**.
  - **Khóa trạng thái nguyên tử (`_state_lock`):** Áp dụng `try_acquire_busy()` và `release_busy()`, loại bỏ triệt để race condition giữa tương tác giọng nói và camera.
  - **Tách biệt Chế độ Lễ tân (`receptionist mode`):** Tự động tạm dừng chào đón tại Menu chính để bảo vệ giao diện terminal; tách thành chế độ quầy lễ tân riêng biệt (`python main.py --mode receptionist`).
- **Multimodal Visual QA (`src/vision/visual_context.py`):**
  - Chuẩn hóa bộ lọc từ khóa VQA (`"nhìn thấy"`, `"nhìn giúp"`, `"nhìn xem"`) tránh kích hoạt nhầm khi người dùng hỏi về "góc nhìn pháp lý".
  - Chụp ảnh snapshot tức thời và gửi tới Gemini Vision API, nhận diện chính xác các đặc điểm thực tế (người đeo kính, tai nghe mic, tài liệu giấy tờ).

### 2.3. Não bộ Tri thức & Hàng rào An toàn (RAG & Multi-tier Guardrail)
- **Hàng rào An toàn & Lọc Ý định (`src/rag/guardrail.py`):**
  Chạy nội bộ bằng biểu thức chính quy (Regex) với độ trễ siêu tốc **$< 0.1\text{ ms}$**:
  1. *Tier 1 (Lọc rác & Ngôn từ xấu):* Lọc rác âm thanh & biến thể test mic (*"alo alo 123456"*, *"alo một hai ba..."*, *"test mic kiểm tra âm thanh"*, *"ừm"*, tiếng cười lặp lại) qua `_mic_test_noise_regex` và cảnh báo ngôn từ thô tục, xúc phạm.
  2. *Tier 2 (Persona Chit-chat):* Đối đáp hóm hỉnh với các câu hỏi trêu đùa, đời tư (*"bạn là ai"*, *"có người yêu chưa"*, *"hát một bài đi"*) và khéo léo định hướng quay về thủ tục hành chính.
  3. *Tier 3 (Chặn Lạc đề Out-of-Scope):* Từ chối khéo léo các yêu cầu nấu ăn, chơi game, giải toán phổ thông ngay tại chỗ mà không tiêu tốn 1 xu API nào.
  4. *Tier 4 (Hợp lệ):* Cho phép câu hỏi đi tiếp vào RAG.
- **Cơ sở Dữ liệu Vector Cục bộ (`src/rag/ingest.py` & `src/rag/retriever.py`):**
  - Chia nhỏ văn bản đệ quy ưu tiên theo Điều/Khoản luật Việt Nam (`chunk_size = 800`, `chunk_overlap = 150`).
  - Đồng bộ kích thước vector embedding 3072 chiều (`gemini-embedding-001`), sao lưu dự phòng `.bak` trước khi làm sạch `VECTOR_DB_DIR`/collection và tự khôi phục nếu Embedding API lỗi, kèm fallback đọc `.docx` qua `python-docx`.
  - Cổng chặn tương đồng `SIMILARITY_THRESHOLD = 0.72` (`hnsw:space: cosine` — hiệu chuẩn trên 12 thủ tục: OOD/bẫy `<= 0.7085` vs In-Domain ngắn nhất `0.7358`) kèm **Hybrid `BM25Lite` + Cosine RRF** (khóa nâng điểm khi khớp từ khóa OOD như `visa`, `đăng ký xe`, `thời tiết`); thống nhất cấu hình LLM/VQA qua `UnifiedLLMAdapter` (`src/llm_adapter.py`).
  - **RAG 3-tier Cache & TTS Prompt Conciseness:** Tích hợp `_TTLLRUCache` cho Query Embedding, Retrieval `docs_with_scores`, và Local RAG Response (`query()` / `query_stream()` đạt `0.24 ms` P50 với FAQ lặp), kèm `warm_up()` TLS pool và siết `ADMIN_RAG_SYSTEM_PROMPT` về **2–4 câu ngắn** (`~221` ký tự / `2.25` câu trung bình).
  - Tích hợp **Anaphora Resolution** cho cả Local RAG lẫn Tavily Web Fallback (có lọc `unrelated_topic_markers` chống gắn nhầm thủ tục cũ khi người dân đổi chủ đề sang thời tiết/visa).
- **Tìm kiếm Internet Thích ứng (Adaptive Web Search Fallback - `src/rag/web_search.py`):**
  - Tự động phân loại: Câu hỏi thủ tục $\rightarrow$ Ưu tiên domain `.gov.vn`, tự động đính kèm Hộp Cảnh báo và trích dẫn URL; Câu hỏi đời sống (thời tiết) $\rightarrow$ Mở rộng toàn mạng kèm ngày tháng thời gian thực, phản hồi tự nhiên không gắn cảnh báo một cửa.

### 2.4. Quản lý Hội thoại Đa lượt & Kiến trúc Bộ nhớ 2 Tầng (`src/rag/dialogue_manager.py`)
- **Kiến trúc Bộ nhớ 2 Tầng (2-Tier Memory Architecture):**
  - **Tầng 1 (Pinned Session Slots - Bền vững):** Lưu trữ các thực thể cốt lõi (`procedure_name`, `target_citizen`, `action_type`, `custom_attributes`). Thông tin này được ghim cố định suốt phiên, không bị trôi mất dù người dân hỏi tiếp 10–15 câu. Tự động reset slot phụ thuộc khi người dùng chuyển sang thủ tục mới.
  - **Tầng 2 (Sliding Dialogue Window - Cửa sổ trượt):** Lưu 3–5 lượt đối đáp có giá trị hội thoại gần nhất (`user_query`, `assistant_response`, `source_type`). Các lượt bị từ chối (`refusal`, `clarification` không hiểu câu, `error`, hoặc `local` từ chối `found_in_docs=False`) bị chặn khỏi `add_turn()` và không được phép ghi đè/reset **Pinned Slots** đang giữ.
- **Định danh theo `Person Track ID` & Dọn dẹp Tự động (Session Auto-Flush):**
  - Mỗi phiên hội thoại gắn chặt với `Track ID` của camera. Người đứng trước mặt có không gian bộ nhớ riêng biệt, tránh lẫn lộn giữa hai người đứng cạnh nhau.
  - Khi camera phát hiện công dân rời khỏi khung hình, hàm `flush_inactive_sessions(active_track_ids)` tự động thu hồi và giải phóng bộ nhớ RAM.

### 2.5. Bộ lọc Mơ hồ 2 Lớp & Hỏi làm rõ có Định hướng (`src/rag/ambiguity_detector.py`)
- **Kiến trúc Lọc 2 Lớp (2-Layer Ambiguity Filter):**
  - **Lớp 1 (Fast Rule Gate < 0.1ms):** Kiểm tra sự hiện diện của thực thể thủ tục hoặc đối tượng áp dụng. Nếu phát hiện câu hỏi mơ hồ (*"Làm cái này bao nhiêu tiền?"*, *"Thủ tục cấp đổi cần gì?"*), hệ thống kích hoạt trạng thái `AWAITING_CLARIFICATION` ngay lập tức. Miễn trừ tự động nếu phiên đã có Pinned Slot.
  - **Lớp 2 (Vector Entropy Divergence):** Phân tích độ phân tán điểm số giữa các file quy định khác nhau trong ChromaDB (khi điểm số top 2–3 tài liệu thuộc nhiều file khác nhau, chênh lệch $< 0.08$ và nằm trong dải $[0.35, \text{SIMILARITY\_THRESHOLD})$ — mặc định $< 0.72$).
- **Công thái học Giọng nói (Voice UI - Rule of Three):**
  - Tuyệt đối không đặt câu hỏi mở chung chung làm người dân bối rối. Hệ thống sinh câu hỏi làm rõ kèm tối đa **2–3 phương án cụ thể** (ví dụ: *"Dạ, Quý khách cần hỏi về Thẻ Căn cước, Đăng ký Tạm trú hay Đăng ký Kết hôn ạ?"*).
- **Tái thiết kế Truy vấn (Query Reconstruction):**
  - Khi người dân trả lời làm rõ (ví dụ: *"Thẻ Căn cước"*), hệ thống tự động tổng hợp câu hỏi gốc và câu trả lời thành truy vấn RAG hoàn chỉnh: *"Lệ phí làm thủ tục Thẻ Căn cước hết bao nhiêu tiền?"* và nạp vào Pinned Slots.

### 2.6. Token-to-Speech Streaming & Stateful Circuit Breaker (`src/audio/tts.py`, `src/audio/local_tts.py`)
- **Tách câu Ngữ âm Thông minh (`split_sentences` & `iter_stream_sentences`):**
  - Dùng chung bộ bảo vệ dấu chấm (`_protect_non_boundary_dots` / `_restore_protected_dots`) cho **Số tiền** (`50.000 đồng`), **Số thập phân** (`1.5 ngày`), **Từ viết tắt** (`TP.HCM`, `TS.`, `UBND`), **Tên miền** (`dichvucong.gov.vn`) và **dấu chấm lửng** (`...`).
  - `iter_stream_sentences()` bóc tách ranh giới câu tăng dần ngay trên luồng token từ LLM (`chain.stream()`), không cắt nhầm khi số tiền hoặc từ viết tắt bị chẻ ngang qua nhiều token.
- **Token-to-Speech Streaming toàn phần (`speak_from_token_stream`) & `speak_streaming`:**
  - `AdministrativeRAG.query_stream()` nối `self.chain.stream()` vào hàng đợi 3 tầng **Token Producer → Sentence Synthesis Worker → FIFO Audio Playback**, tổng hợp và phát câu đầu tiên ngay khi LLM vừa sinh xong câu 1 trong lúc câu 2–3 vẫn đang được sinh tiếp.
  - Hỗ trợ ngắt luồng (`_streaming_stop_event`) và báo cáo chính xác cờ `is_fallback`.
- **Stateful Circuit Breaker Có Trí Nhớ (`CLOSED → OPEN → HALF_OPEN`):**
  - Bọc `asyncio.wait_for(timeout=4.5, max_retries=2)` (trần ngắt cứng $9.3\text{ s}$) để xóa file `.mp3` rỗng $\le 300\text{ B}$ ngay khi treo socket.
  - Khi Edge-TTS lỗi liên tiếp, mạch chuyển sang **`OPEN`** trong `cb_cooldown_sec` (mặc định `TTS_CB_COOLDOWN_SEC=180s`), khiến các lượt kế tiếp rẽ thẳng sang Local TTS (`~0.10 s`) thay vì mất 6–9.6s thử mạng lại ở mỗi câu; hết cooldown tự chuyển **`HALF_OPEN`** thăm dò lại Edge-TTS.
- **Kiến trúc TTS Lai Đa tầng (`Hybrid Dual-Engine` — Giữ nguyên mã nguồn; `.env` Tuần 5 tạm đặt `TTS_ENGINE=local`):**
  - *Tầng 1 (Primary Online):* Microsoft Edge-TTS (`vi-VN-HoaiMyNeural`) khi mạng ổn định; thực nghiệm Ngày 3 (`18/11`) ghi nhận endpoint WebSocket phản hồi `10.72s` với câu hành chính 90 ký tự (vượt watchdog `4.5s`), nên `.env` thực địa tạm đặt **`TTS_ENGINE=local`** trong khi vẫn bảo toàn trọn vẹn luồng `edge`/`hybrid` & Stateful CB (chi tiết: [`edge_tts_outage_and_local_switch_note.md`](file:///d:/Thesis/reports/technical_reports/edge_tts_outage_and_local_switch_note.md)).
  - *Tầng 2 (Secondary / Active Local Offline):* **Piper ONNX Runtime VITS tiếng Việt** (`vi_VN-vais1000-medium.onnx` chạy CPU, `2.59s` cold load / **`0.14s` warm** với câu 90 ký tự) và dự phòng Windows SAPI5 (`LocalTTSEngine`), tự động dọn cache qua `cleanup_tts_cache(max_files=15)`.
  - *Tầng 3 (Safety Net):* Âm báo hòa âm cục bộ `generate_offline_chime()` (350ms, 24kHz PCM) khi mọi engine gián đoạn.

### 2.7. Trực quan hóa Telemetry HUD & Menu Điều khiển (`dev_mode.py`, `main.py`)
- **Developer Telemetry HUD (OpenCV 960x720):**
  - Hiển thị trực tiếp Camera thời gian thực, Bounding Box, Track ID, FPS, độ trễ từng chặng (STT, Guardrail, RAG, TTS, TTFA).
  - Bổ sung chỉ số phiên đối thoại: `• Phiên đối thoại: Lượt #X | [Thủ tục]`.
  - Hiển thị huy hiệu trạng thái nổi bật `HỎI LÀM RÕ Ý ĐỊNH` khi đang chờ người dân trả lời.
  - Phím tắt tức thời: [Phím 6/f] để kích hoạt câu hỏi mẫu mơ hồ kiểm chứng làm rõ ý định.
- **Tích hợp Menu Chính (`main.py` & Khởi chạy Dev Mode):**
  - `python main.py` cung cấp Menu tương tác **6 chế độ** (`[1] PTT`, `[2] VAD`, `[3] Text`, `[4] Auto Demo`, `[5] Lễ tân`, `[6] Developer Telemetry HUD`) và `[0] Thoát hệ thống`, hỗ trợ `--mode {ptt,vad,text,auto,receptionist,dev}` (với `--ros-server | --no-ros`, `--no-vision`, `--no-tts` tôn trọng `.env`).
  - Developer Telemetry HUD (`dev_mode.py` / `--mode dev`) hỗ trợ thu âm `[Space]` toggle không đụng `stdin` (`recorder.record_until_event`), bắt nút đóng `[X]` (`WND_PROP_VISIBLE`), nhãn Pillow UTF-8, ngắt dòng phụ đề và đồng hồ telemetry trung thực (`"—"` khi idle).

---

## 3. THIẾT KẾ CHI TIẾT PHÂN HỆ 2: ROBOT AUTONOMOUS NAVIGATION (WSL 2 ROS 2)

### 3.1. Môi trường Mô phỏng & Mô hình Robot
- **Nền tảng:** Ubuntu 26.04 LTS trên WSL 2, phân phối `ROS 2 Lyrical`.
- **Mô phỏng 3D:** Gazebo Sim 10.5.0 (`ros-gz-sim`, `ros-gz-bridge`) đồng bộ dữ liệu thời gian thực.
- **Mô hình Robot:** TurtleBot3 Waffle mô phỏng đầy đủ:
  - Khung gầm di động vi sai 2 bánh (Differential Drive kinematics).
  - Cảm biến quét 2D LiDAR (LaserScan topic `/scan`, tần số $5\text{ Hz}$).
  - Cảm biến đo khoảng cách bánh xe (Odometry topic `/odom`).
  - Khung biến đổi tọa độ TF (`base_link` $\rightarrow$ `base_footprint` $\rightarrow$ `odom` $\rightarrow$ `map`).

### 3.2. Bản đồ hóa 2D SLAM (SLAM Toolbox)
- Sử dụng gói thuật toán tiên tiến `slam_toolbox` (chế độ `online_async_launch.py`).
- Cập nhật đồ thị ràng buộc (Graph-based SLAM) với khả năng đóng vòng lặp (Loop Closure Detection) cực nhạy.
- Lưu trữ bản đồ chuẩn công nghiệp: `ros2_config/maps/office_slam_map.yaml` (độ phân giải $0.05\text{ m/pixel}$, $112 \times 103\text{ px}$, `19.59 m²` không gian tự do) và `office_slam_map.pgm`, đồng bộ 4 semantic waypoints trong `src/ros/protocol.py`.

### 3.3. Ngăn xếp Điều hướng Tự hành Nav2 (Navigation2 Stack)
- **Định vị toàn cục (Global Localization):** `nav2_amcl` (Adaptive Monte Carlo Localization) phát `/amcl_pose` (`TRANSIENT_LOCAL`) định vị robot trong bản đồ tĩnh.
- **Bản đồ chi phí (Costmaps):**
  - `Global Costmap` & `Local Costmap`: `inflation_radius: 0.50`, cập nhật LiDAR thời gian thực (`transform_tolerance: 0.5` phù hợp `RTF` thấp trên WSL 2).
- **Bộ lập kế hoạch đường đi & điều khiển (`nav2_waffle_params.yaml`):**
  - *Global Planner:* `NavfnPlanner`.
  - *Local Controller:* `DWBLocalPlanner` (đồng bộ `xy_goal_tolerance: 0.25`) → `velocity_smoother` → `collision_monitor` xuất `TwistStamped` trên `/cmd_vel`, giao tiếp với Windows qua `ros2_bridge_node.py` (`aiohttp` REST + WebSocket `:8765`).

---

## 4. BẢNG THÔNG SỐ VẬN HÀNH & KẾT QUẢ ĐO ĐẠC THỰC NGHIỆM

| Tiêu chí | Công nghệ / Tham số | Kết quả đo đạc | Đánh giá |
| :--- | :--- | :---: | :--- |
| **Nhận diện giọng nói STT** | Faster-Whisper Base/Medium (CUDA FP16) | $0.28\text{ -- }0.45\text{ s}$ | Bắt trọn vẹn ngữ âm tiếng Việt, VAD lọc khoảng lặng |
| **Hàng rào Guardrail** | Pure Regex State Machine (4 Tầng) | **$0.091\text{ ms}$** | Tức thì ($< 0.1\text{ ms}$), chặn $100\%$ câu rác/troll/thô tục |
| **Bộ lọc Mơ hồ (Layer 1 Gate)** | Heuristic Regex & Slot Checking | **$< 0.1\text{ ms}$** | Nhận diện câu thiếu thủ tục, kích hoạt hỏi làm rõ Rule of Three |
| **Bộ lọc Mơ hồ (Layer 2 Entropy)** | Vector Divergence Score Check (ChromaDB) | $0.03\text{ -- }0.04\text{ s}$ | Phát hiện câu hỏi phân tán ngữ nghĩa giữa nhiều tệp luật |
| **Quản lý Bộ nhớ Đa lượt** | 2-Tier Architecture (Pinned Slots + 4 Turns) | **$< 0.05\text{ ms}$** | Không bao giờ quên thủ tục gốc; Auto-flush khi người rời đi |
| **Truy xuất Vector ChromaDB** | HNSW Cosine Index tường minh (`hnsw:space=cosine`, `0.72`) | $0.03\text{ -- }0.04\text{ s}$ | In-domain `0.736–0.800` vs OOD `<= 0.709`, giữ căn cứ dòng 2 (55 chunks, 12 thủ tục) |
| **Tổng hợp trả lời RAG (LLM)** | Gemini Flash-Lite (`gemini-3.1-flash-lite`, `temp=0.1, timeout=25s`) | Hỗ trợ `chain.stream()` | Chuẩn xác, trích dẫn rõ căn cứ pháp lý, Contextual Header 55 chunks |
| **Luồng phát & Token Streaming TTS**| **Token-to-Speech Streaming** (`query_stream` → `speak_from_token_stream`) | `live-piper` TTFA **0.18 s** (`0.50 s` seq, `-57.66%`) | Bóc tách câu trên token LLM, Piper ONNX warm `~0.14 s` |
| **Độ ổn định TTS (Circuit Breaker)**| **Stateful Circuit Breaker** (`4.5s x 2`, trần `9.3s`, `OPEN 180s`) | Nhớ lỗi qua lượt | Bỏ qua Edge lỗi tức thì sang Piper ONNX (`CLOSED/OPEN/HALF_OPEN`) |
| **Tra cứu Web Search Fallback** | Tavily AI Search (`timeout=3.5s`, Gov filter + Temporal Date) | `< 3.5\text{ s}$` / call | Đính kèm Hộp cảnh báo pháp lý và URL nguồn minh bạch |
| **Thị giác Máy tính (YOLO)** | YOLOv8n (`YOLO_DEVICE=cpu` nhường VRAM cho Whisper) | **$18.8\text{ -- }22.0\text{ ms}$ ($45.5\text{ -- }53\text{ FPS}$)** | Mượt mà, nhận diện người và vật thể tức thời |
| **Bộ theo dõi MOT Tracking** | Centroid+IoU + **Kalman 2D** (`RLock`, ẩn ghost `>2`) + bù trừ $\omega_z$ (`/odom`) | **$0.03\text{ -- }0.08\text{ ms}$** | Gán Track ID chuẩn xác, giữ ID khi xoay/che khuất ngắn, reset khi mất `/odom > 0.6s` |
| **Hỏi đáp thị giác Multimodal VQA** | Camera Snapshot + Gemini Vision | $2.15\text{ s}$ | Nhận diện chính xác ngữ cảnh thực tế (khuôn mặt, kính, mic, giấy tờ) |
| **Cầu nối & Điều hướng Nav2 (Tuần 5)** | Gazebo Sim 10.5.0 + SLAM + Nav2 + IPC `:8765` (`20:57:28`, `RTF ≈ 0.192`) | **8/8 Nav2**, **6/6 Edge**, **26/30 E-Stop** | Non-blocking Action + `goal_id` isolation + BT XML + `PolygonStop=0.16m` |
| **Tổng hợp kiểm thử tự động** | `unittest` 24 test suites | **234/234 (`233 PASS, 1 xfail`)** | Bao phủ AI, RAG Cache/BM25/Anaphora/Overview, STT/Piper Cache, ROS 2 Auth/Single-Node/WS/Contextual Nav/`twist_mux`/`RobotBackend`, Startup Resilience & Hồi quy (`221` offline + `13` runtime) |

---

## 5. PHÂN TÍCH ĐIỂM NGHẼN KIẾN TRÚC & TRẠNG THÁI XỬ LÝ (CẬP NHẬT 13/12/2026)

Qua quá trình hoàn thiện Sprint 6 và kiểm toán Wave 1–5, **8/8 điểm nghẽn kiến trúc đã được xử lý trên mã nguồn** (bao gồm **Kalman 2D + bù trừ $\omega_z$** trên `PersonTracker`, và `/estop_lock TRANSIENT_LOCAL p=150` trên `twist_mux`), chỉ giữ có chủ đích 1 ca `@unittest.expectedFailure` đối chiếu cho nhánh Pure IoU đứng độc lập khi tắt Kalman/không có `/odom`:

```mermaid
flowchart TD
    subgraph Audio_Layer["1. Phân hệ Âm thanh & Tương tác"]
        B1["✅ Điểm nghẽn 1: ĐÃ KHẮC PHỤC (17/11)<br/>Token-to-Speech (`chain.stream`) + Stateful Circuit Breaker"]
        B2["✅ Điểm nghẽn 2: ĐÃ KHẮC PHỤC (Sprint 6)<br/>Full-Duplex Barge-in < 50 ms (`interrupt()` + Mic VAD + Spacebar HUD)"]
    end

    subgraph RAG_Layer["2. Phân hệ Não bộ RAG & Web"]
        B3["✅ Điểm nghẽn 3: ĐÃ KHẮC PHỤC (17/11)<br/>Contextual Header Prepension ([THỦ TỤC: ...], 55 chunks / 12 thủ tục)"]
        B6["✅ Điểm nghẽn 6: ĐÃ KHẮC PHỤC (18/11)<br/>Giảm HTTP timeout Web Fallback xuống 3.5s"]
        B7["✅ Điểm nghẽn 7: ĐÃ KHẮC PHỤC (Sprint 6)<br/>Lưu trữ bền vững SQLite WAL (`SESSION_DB_PATH`) + Proactive DST"]
    end

    subgraph Vision_Layer["3. Phân hệ Thị giác & Điều khiển Robot"]
        B4["✅ Điểm nghẽn 4: ĐÃ TÍCH HỢP (Kalman 2D + /odom omega_z)<br/>Bù trừ góc quay + Kalman 2D trên `PersonTracker`; giữ 1 xfail ref thuần IoU"]
        B5["✅ Điểm nghẽn 5: ĐÃ KHẮC PHỤC (Sprint 6)<br/>`UnifiedLLMAdapter` (`src/llm_adapter.py`) thống nhất RAG + VQA SDK"]
        B8["✅ Điểm nghẽn 8: ĐÃ GIA CỐ (Wave 1–5 13/12)<br/>`twist_mux` + `/estop_lock` (`TRANSIENT_LOCAL p=150`) & Comms Watchdog"]
    end
```

### 5.1. Điểm nghẽn 1 [ĐÃ KHẮC PHỤC]: Streaming LLM-TTS & Stateful Circuit Breaker
* **Vị trí:** [`retriever.py`](file:///d:/Thesis/prototype/src/rag/retriever.py), [`tts.py`](file:///d:/Thesis/prototype/src/audio/tts.py), [`pipeline.py`](file:///d:/Thesis/prototype/src/pipeline.py).
* **Giải pháp đã hiện thực (Tuần 5 - Ngày 2):**
  1. Bổ sung `AdministrativeRAG.query_stream()` (`self.chain.stream`), `iter_stream_sentences()` và `TextToSpeech.speak_from_token_stream()` kết nối thẳng trong `VoiceAgentPipeline.process_text()`, tự động bóc tách câu và tổng hợp âm thanh song song ngay khi LLM đang nhả token.
  2. Triển khai **Stateful Circuit Breaker (`CLOSED → OPEN → HALF_OPEN`, `TTS_CB_COOLDOWN_SEC=180s`)** nhớ trạng thái lỗi Edge-TTS qua nhiều lượt thoại, loại bỏ độ trễ chờ `~7–9s` lặp lại ở các lượt kế tiếp để rẽ thẳng sang Local Piper ONNX (`~0.10 s`).

### 5.2. Điểm nghẽn 2 [ĐÃ KHẮC PHỤC]: Đàm thoại Song công & Ngắt lời Tức thì (< 50 ms Barge-in)
* **Vị trí:** `prototype/src/audio/tts.py`, `src/audio/recorder.py`, `src/pipeline.py`, `dev_mode.py`.
* **Giải pháp đã hiện thực (Sprint 6):**
  1. Bổ sung `TextToSpeech.interrupt()` (`< 50 ms`, đồng bộ `_mixer_lock`, kiểm tra `_interrupted_event` ở 100 Hz và tự xóa `_is_playing_event` khi `block=False`).
  2. Bổ sung `AudioRecorder.start_barge_in_monitor()` + `detect_barge_in_rms()` giám sát micro trong chế độ VAD, kết hợp nút `Space` trên Dev HUD (`dev_mode.py`) gọi `pipeline.interrupt_speaking_on_barge_in()` (`test_6` trong `tests/test_negative_and_stress.py` chuyển sang **PASS**).

### 5.3. Điểm nghẽn 3 [ĐÃ KHẮC PHỤC]: Đứt gãy Ngữ cảnh khi Băm nhỏ Văn bản Pháp lý ("Lost in Chunking")
* **Vị trí:** [`prototype/src/rag/ingest.py`](file:///d:/Thesis/prototype/src/rag/ingest.py) (`extract_document_header`, `split_administrative_documents`).
* **Giải pháp đã hiện thực:** Tự động trích xuất tên thủ tục và gắn tiền tố `[THỦ TỤC: ...]` cùng `metadata["procedure_title"]` cho mọi chunk; đã rebuild ChromaDB đạt `46/46` chunks hợp lệ và kiểm chứng qua `test_rag_advanced.py`.

### 5.4. Điểm nghẽn 4 [ĐÃ VÁ LÕI]: Bù trừ Góc quay `/odom` cho `PersonTracker` trên Khung gầm Di động
* **Vị trí:** [`prototype/src/vision/tracker.py`](file:///d:/Thesis/prototype/src/vision/tracker.py) & [`detector.py`](file:///d:/Thesis/prototype/src/vision/detector.py).
* **Giải pháp đã hiện thực:** Truyền `frame_width` thật và dữ liệu vận tốc góc $\omega_z$ từ `/odom` ROS 2 qua `set_angular_velocity()`, dịch chuyển dự đoán BBox ở biên khung hình không bóp dẹt width và tự reset về `0.0` khi `/odom` cũ quá `0.6 s` (kiểm chứng qua `test_ros2_bridge_runtime.py`). Còn tồn đọng kịch bản chạy/đo thực địa kết hợp đồng thời Camera thật + robot Nav2 đang chạy và có thể bổ sung Kalman Filter cho trường hợp mất `/odom`.

### 5.5. Điểm nghẽn 5 [ĐÃ KHẮC PHỤC]: Hợp nhất SDK LLM & Vision (`UnifiedLLMAdapter`)
* **Vị trí:** [`prototype/src/llm_adapter.py`](file:///d:/Thesis/prototype/src/llm_adapter.py), `src/config.py`, `src/vision/visual_context.py`.
* **Giải pháp đã hiện thực (Sprint 6):** Thống nhất một `UnifiedLLMAdapter` tập trung quản lý khóa API (`GOOGLE_API_KEY`/`GEMINI_API_KEY`), `timeout=25s, max_retries=2`, LangChain Chat/Embeddings (`gemini`/`openai`/`ollama`) và `google.genai` client dùng chung cho VQA (`test_sprint6_enhancements.py`).

### 5.6. Điểm nghẽn 6 [ĐÃ KHẮC PHỤC]: Khối Trễ Tuần tự trong Web Search Fallback
* **Vị trí:** `prototype/src/rag/web_search.py`.
* **Giải pháp đã hiện thực:** Giảm timeout HTTP xuống `3.5s` và ưu tiên domain `.gov.vn`.

### 5.7. Điểm nghẽn 7 [ĐÃ KHẮC PHỤC]: Lưu trữ Phiên Bền vững SQLite WAL & Gợi ý Chủ động (DST)
* **Vị trí:** `prototype/src/rag/dialogue_manager.py`, `src/pipeline.py`, `src/vision/hud_renderer.py`.
* **Giải pháp đã hiện thực (Sprint 6):**
  1. Lưu bền vững `SessionSlots`, `DialogueTurn` (`turn_id` tăng đơn điệu), trạng thái `AWAITING_CLARIFICATION` và `asked_facets`/`suggested_facets` xuống SQLite WAL (`SESSION_DB_PATH` khi chạy thật, `None` để cô lập unit test), kèm xử lý an toàn nếu dòng JSON trong DB bị hỏng.
  2. Bổ sung `suggest_next_questions()` (0 ms DST) tự động gợi ý câu hỏi tiếp theo (*lệ phí, thời hạn, giấy tờ, địa điểm* hoặc *dẫn đường ROS 2*) trên CLI và Dev HUD.

### 5.8. Điểm nghẽn 8 [ĐÃ KHẮC PHỤC]: Trọng tài `/cmd_vel` qua `twist_mux` & `/estop_lock`
* **Vị trí:** `ros2_config/config/twist_mux.yaml`, `ros2_config/config/nav2_waffle_params.yaml`, `src/ros/ros2_bridge_node.py`.
* **Giải pháp đã hiện thực (19/11):** Định tuyến `collision_monitor` $\to$ `cmd_vel_nav_out` (`p=10`) và bật `/cmd_vel_bridge` (`p=100`) + `/estop_lock` (`p=50`), đưa `nav2_interrupt` lên **`10/10` (`30/30` E-Stop 100%)**.

---

## 6. LỘ TRÌNH PHÁT TRIỂN & TÍCH HỢP HỆ THỐNG 3 GIAI ĐOẠN (SYSTEM INTEGRATION ROADMAP)

Dựa trên hiện trạng kỹ thuật tính tới Ngày 3 Tuần 5 (`18/11/2026`), lộ trình 3 giai đoạn được đồng bộ như sau:

### 6.1. Giai đoạn 1: Sprint 4 (Tuần 4) — Đã hoàn thành 100%
- Hoàn tất 5 báo cáo thẩm định Tuần 4 (`latency_validation_report.md`, `circuit_breaker_evaluation_report.md`, `vietnamese_segmentation_benchmark_report.md`, `streaming_tts_demonstration_guide.md`, `robot_ros2_system_integration_spec.md`), Release v1.0.0 và tích hợp sớm **Hybrid Dual-Engine TTS (Piper ONNX)**.

---

### 6.2. Giai đoạn 2: Sprint 5 (Tuần 5 - Đang triển khai Ngày 3/7)
1. **[ĐÃ XONG] Cầu nối IPC & Hạ tầng SLAM/Nav2:** `src/ros/*` (`aiohttp` `:8765`, `ros2_bridge_node.py`), bản đồ `office_slam_map.yaml`, `4` waypoints, sửa vòng lặp `0.06m` và QoS `/amcl_pose`, bù trừ $\omega_z$ `/odom` cho `PersonTracker` (Điểm nghẽn 4 lõi).
2. **[ĐÃ XONG] Chạy Benchmark Tuần 5 trên Gazebo thật (`20:57:28`):** `8/8` Nav2 E2E, `6/6` Edge Cases, `26/30` E-Stop (`Ack RTT 41.97 ms`).
3. **[ĐÃ XONG - Ngày 2 & 3] Token-to-Speech Streaming, Stateful CB & Chuyển cấu hình `TTS_ENGINE=local`:** Triển khai `query_stream()` (`chain.stream()`), `iter_stream_sentences()`, `speak_from_token_stream()`, mạch `CLOSED/OPEN/HALF_OPEN`, vá log `'TimeoutError'` + tổng `latency_sec` fallback, và chuyển `.env` sang `TTS_ENGINE=local` (`0.14s` warm) sau đối chứng A/B Edge-TTS `10.72s`.
4. **[ĐÃ XONG - Ngày 3] Kiểm toán Khách quan & Mở rộng Bao phủ Kiểm thử (`149/149` — 22 Suites):** Siết chặt mock/assertion lỏng trong 11 suite, phát hiện & vá 4 nhóm lỗi thực tế (`recorder.py`, `guardrail.py`, `web_search.py`, `tts.py`), và bổ sung 3 suite mới (`test_ros2_bridge_node`, `test_web_search_rag`, `test_pipeline_and_vision_modules`) tại [`test_objectivity_and_coverage_report.md`](file:///d:/Thesis/reports/technical_reports/test_objectivity_and_coverage_report.md).
5. **[ĐÃ XONG - Ngày 3] Vá Lỗi Độ Bền & An Toàn Xuyên Module (Wave 1 — 16 files, `149/149` Tests):** Hoàn tất sửa lỗi `ws_client` (`_write_lock` + `asyncio.shield` giữ khung RFC 6455), `bridge_server` (`NaN`/`Inf` HTTP 400 + phát `/odom` qua `monitor_clients` `[XM-1]`), `pipeline` (`telemetry`/`_nav_lock` trước `vision_mgr` `[XM-4]`, re-entrant busy, anti-TOCTOU, TTFA & cleanup), và chuẩn hóa âm thanh/RAG/Vision (`text_normalizer`, `guardrail`, `visual_context`, `dialogue_manager`, `ambiguity_detector`, `local_tts`, `recorder`, `camera`, `detector`).
6. **[ĐÃ XONG - Ngày 3 — Wave 2–4 Hoàn Tất (`155/155` Tests, Sẵn Sàng Chạy Live Windows + ROS 2)]:**
   - *Wave 2 (AI/UI/MOT):* Bổ sung `record_until_event()` triệt tiêu tranh chấp `stdin` ở `dev_mode.py`; bỏ số giả ở `hud_renderer.py` + vẽ Pillow UTF-8; thêm `RLock` & ẩn ghost track (`missing_frames > 2`) ở `tracker.py`; hỗ trợ chọn số `"1"/"2"/"3"` khi `AWAITING_CLARIFICATION` (`[XM-3]`) + giữ slot cùng nhóm thủ tục; thêm `[6] Developer HUD` / `--mode dev` / `[0] Thoát`, tôn trọng `.env` ở `main.py` & `YOLO_DEVICE=cpu`.
   - *Wave 3 (ROS 2 / Nav2 / SLAM):* Sửa `ros2_bridge_node.py` (`server_is_ready()` non-blocking, cô lập `goal_id`, trả `"canceling"`, khóa `RLock`, `shutdown()`), `auto_slam_explorer.py` (`free_thresh: 0.19`, `use_sim_time=True`, `-inf`/`<rmin`, `Ctrl+C`), `nav2_waffle_params.yaml` (`navigate_through_poses` BT XML, bỏ `voxel_layer`/`PolygonLimit`, `PolygonStop=0.16m`, `robot_radius=0.18m`, `source_timeout=0.5s`) *(giữ `cmd_vel_out_topic: "cmd_vel"` vì `ros-lyrical-twist-mux` `NOT_INSTALLED`)* và mặc định `TURTLEBOT3_MODEL=waffle` trong launch.
   - *Wave 4 (ChromaDB Cosine & Benchmark `live-piper`):* Ép tường minh `hnsw:space: cosine` trên `ingest.py`/`retriever.py`, giữ căn cứ dòng 2 qua mọi chunk, rebuild `vector_db/` (**47 chunks**), hiệu chuẩn `SIMILARITY_THRESHOLD=0.70`, giảm Web Fallback `timeout=3.5s` (Điểm nghẽn 6), và chạy `benchmark_latency.py --mode live-piper` (30 lượt đạt TTFA `0.18 s`, giảm `57.66%`). Tiếp theo là vòng chạy live toàn hệ thống Windows + ROS 2 Gazebo.

---

### 6.3. Giai đoạn 3: Sprint 6 (Tuần 6) — Đã Hoàn Thành Tích Hợp Lõi & Vá Kiểm Toán
1. **[ĐÃ HOÀN THÀNH] Đàm thoại Song công Barge-in `< 50 ms` (Điểm nghẽn 2):** `TextToSpeech.interrupt()`, `AudioRecorder.start_barge_in_monitor()`, `pipeline.interrupt_speaking_on_barge_in()`, phím `Space` HUD.
2. **[ĐÃ HOÀN THÀNH] Hợp nhất LLM Adapter SDK (`src/llm_adapter.py` - Điểm nghẽn 5), SQLite WAL Persistent Sessions (Điểm nghẽn 7) & Proactive Next-Question Suggestion (0 ms DST).**
3. **[ĐÃ HOÀN THÀNH] Kiểm toán, Gia cố & Tối ưu Hệ thống (`179/179` Unit Tests - `23 suites`):** Vá `dev_mode`/`AmbiguityDetector` `0.70`/`pipeline`/`ingest`/lazy `YOLO`, kèm **Piper ONNX Pre-warm**, **Vectorized HUD Canvas Cache**, **Hybrid BM25+Cosine RRF**, **Kalman 2D Tracker** và **YOLO Idle Throttle**.

---

### 6.4. Giai đoạn 4 (Đã hợp nhất `main` — `03–05/12/2026`): Tối Ưu E2E Swarm, Auto-Discovery N Thủ Tục & Tổng Kết Đánh Giá
1. **[ĐÃ HOÀN THÀNH] Tối ưu độ trễ E2E (`swarm_e2e_optimization_report.md` — `11/11 PASS` Accuracy Gate):**
   - **Audio/STT (`stt.py`, `recorder.py`):** Tối ưu Whisper `small` CUDA FP16 (`_decode_audio_input()`, đệm biên `< 2.0s` tối thiểu `1.35s` cứu `0.77s`, VAD `50ms`), STT All Fixtures `616.0 -> 239.9 ms P50` (`-61.1%`), Core-6 CER `0.0%`; cấu hình khuyến nghị `.env` cho mic thật là `medium` + tắt `Audio enhancements -> Off` trên Windows Sound để tránh suy hao dải `2500–7500 Hz`.
   - **RAG/LLM (`retriever.py`, `llm_adapter.py`, `config.py`):** `_LocalFastIndex` + `BM25Lite` RRF hạ Cold Retrieval `408.6 -> 0.60 ms P50` (`-99.9%`), cache phản hồi từ chối ngoại miền, chuyển mặc định sang **`gemini-3.1-flash-lite`** (`reasoning_effort="minimal"` — khắc phục `gemini-flash-lite-latest` trỏ sang `3.5` chậm `5–10s`), bỏ gắn nhầm `⚠️ CẢNH BÁO TRA CỨU INTERNET` khi Web Fallback hỏi lại, và sửa regex đọc loa hộp cảnh báo.
   - **Pipeline/TTS (`local_tts.py`, `tts.py`, `pipeline.py`):** Cache `shutil.which("piper")`, sinh WAV bytes in-RAM, cache `_wav_cache` 128 mục, tách mệnh đề câu 1 `first_clause_min_chars=40`, minh bạch nhãn log `LLM+TTS_S1=...`, E2E Cold-Miss TTFA **`2,562.6 -> 1,348.4 ms` (`-47.4%`)**, E2E Warm TTFA **`1,141.8 -> 388.6 ms` (`-66.0%`)**, Cold-Start **`4,224.1 -> 2,481.3 ms` (`-41.3%`)**.
2. **[ĐÃ HOÀN THÀNH] Auto-Discovery không giới hạn số thủ tục & Mở rộng Kho Tri thức (`10 -> 12` thủ tục / `55` chunks):**
   - Gỡ bỏ danh sách hard-code 10 thủ tục tại `_LocalFastIndex` + `active_ood_guard_re` (`retriever.py`), `AmbiguityDetector` Layer 1/2 (`register_procedures_from_docs()` + `_format_doc_procedure_title()`), `SessionSlots.pin_procedure_if_empty()` + `_canonical_procedure_group()` (`dialogue_manager.py` + `pipeline.py`), và bộ lọc NLU ROS 2 (`bridge_client.py`).
   - Nạp thêm **2 thủ tục hành chính thật** (`thu_tuc_dang_ky_ho_kinh_doanh.txt`, `thu_tuc_cap_lai_the_bao_hiem_y_te.txt`), rebuild ChromaDB đạt **55 chunks**, hiệu chuẩn **`SIMILARITY_THRESHOLD=0.72`**, gia cố Guardrail test mic + khóa BM25 OOD boost + chặn câu từ chối làm ô nhiễm `session.turns`, và bảo vệ bởi **`227/227` Unit Tests (`24 suites`: `214` offline + `13` ROS 2 runtime; `226 PASS`, `1 expected failure`)**.
3. **Điểm còn thiếu sót & Giới hạn thực tế đã ghi nhận (`swarm_e2e_optimization_report.md` Mục 7):**
   - Chờ Cloud LLM (`gemini-3.1-flash-lite` server TTFT `~1.7–2.8s`) và chia sẻ CPU khi chạy đồng thời 4 terminal Gazebo + Nav2 + YOLOv8n (`CPU`) + Piper ONNX (`CPU`) làm lượt hỏi mới có thể lên `~4–5s`.
   - **Đợt 2 ROS 2, Hội thoại Thực chiến & Dẫn đường Ngữ cảnh (`13/12/2026` — Đã hoàn tất trên mã nguồn):** Vá QoS `/estop_lock` (`TRANSIENT_LOCAL` `p=150`), Goal A/B sequence isolation, Comms Watchdog, `PolygonStop=0.26m`, `auto_init_pose=False` + `--auto-init-pose`, trừu tượng hóa `RobotBackend`/`AlphaMiniAdapter`; hoàn thiện Guardrail/Layer 2 câu chào hỏi khả năng, tổng quan RAG đa Điều, Anaphora `<= 12` từ, `_FACET_ANSWER_CUES`, dẫn đường ngữ cảnh động ROS 2 (suy luận từ `last_suggestion` / `last_answer` / `procedure_counter` không hard-code *"chỗ nộp"*), tách đồng hồ chờ phát TTS khỏi `RAG total_sec` trong `finalize()`, cô lập 100% SQLite/Audio/Chime khỏi `data/` và hậu kiểm hồi quy đạt **`234/234` Unit Tests (`24 suites`)**. Hiện chỉ còn chờ kiểm nghiệm live trên WSL 2 / phần cứng thật, kịch bản Offline 100% (`bge-m3` `1024`-dim / VLM cục bộ), và `1` `@unittest.expectedFailure` pure IoU khi mất `/odom`.
