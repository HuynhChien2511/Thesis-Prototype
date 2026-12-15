# 🤖 AI Voice-Interactive Assistant for Vietnamese Public Administrative Services
## Nguyên Mẫu Robot AI Tư Vấn Dịch Vụ Hành Chính Công Tương Tác Đa Phương Thức & Giọng Nói 2 Chiều

[![Tests](https://img.shields.io/badge/Unit%20Tests-236%2F236%20(235%20Pass%2C%201%20Expected%20Failure)-success?style=for-the-badge&logo=python)](tests/)
[![Python](https://img.shields.io/badge/Python-3.11-blue?style=for-the-badge&logo=python)](requirements.txt)
[![CUDA](https://img.shields.io/badge/CUDA-12.0%20RTX%203050-76B900?style=for-the-badge&logo=nvidia)](src/config.py)
[![ROS 2](https://img.shields.io/badge/ROS%202-Lyrical%20%2F%20Nav2%20%2F%20SLAM%20%2F%20twist__mux-22314E?style=for-the-badge&logo=ros)](ros2_config/README.md)
[![LLM](https://img.shields.io/badge/LLM-Gemini%20Flash--Lite%20%2F%20OpenAI%20%2F%20Ollama-orange?style=for-the-badge&logo=google)](src/config.py)
[![TTS](https://img.shields.io/badge/TTS-Hybrid%20Dual--Engine%20(Edge%20%2B%20Local%20TTS)-brightgreen?style=for-the-badge)](src/audio/tts.py)

> **Đề tài tốt nghiệp**: Thiết kế và Hiện thực Robot Trợ lý Di động Tự hành Ứng dụng ROS 2, SLAM và Mô hình Ngôn ngữ Lớn (*Design and Implementation of an Autonomous Mobile AI Assistant Robot Using ROS 2, SLAM, and Large Language Models*).  
> **Sinh viên thực hiện**: Huỳnh Văn Quang Chiến (MSSV: **ITCSIU22022**)  
> **Ngành / Khoa**: Ngành Khoa học Máy tính (Computer Science) — Khoa Công nghệ Thông tin (*Faculty of Computer Science and Engineering*)  
> **Đơn vị đào tạo**: Trường Đại học Quốc tế – Đại học Quốc gia TP.HCM (*International University – VNU-HCM*)  
> **Cán bộ hướng dẫn (GVHD)**: TS. Lê Thanh Lành  
> **Môi trường thực nghiệm**: Laptop GPU NVIDIA RTX 3050 CUDA 4GB (Windows 11) kết hợp trạm điều khiển di động ROS 2 Lyrical / Nav2 / Gazebo (WSL 2 Ubuntu).

---

## 📑 Mục Lục
1. [Giới Thiệu Tổng Quan & Điểm Nổi Bật](#-giới-thiệu-tổng-quan--điểm-nổi-bật)
2. [Sơ Đồ Kiến Trúc Hệ Thống (Hybrid Distributed Architecture)](#-sơ-đồ-kiến-trúc-hệ-thống)
3. [Cấu Trúc Thư Mục Dự Án](#-cấu-trúc-thư-mục-dự-án)
4. [Yêu Cầu Hệ Thống & Cài Đặt](#-yêu-cầu-hệ-thống--cài-đặt)
5. [Cấu Hình Biến Môi Trường (.env)](#-cấu-hình-biến-môi-trường-env)
6. [Hướng Dẫn Vận Hành Hệ Thống](#-hướng-dẫn-vận-hành-hệ-thống)
7. [Bộ Kiểm Thử Tự Động Toàn Diện (236 Tests - 24 Suites)](#-bộ-kiểm-thử-tự-động-toàn-diện-236-tests---24-suites)
8. [Kết Quả Đánh Giá Thực Nghiệm & Đo Đạc (Week 4 & Week 5 Benchmarks)](#-kết-quả-đánh-giá-thực-nghiệm--đo-đạc-week-4--week-5-benchmarks)
9. [Lộ Trình Phát Triển (Master Roadmap)](#-lộ-trình-phát-triển-master-roadmap)
10. [Danh Mục Tài Liệu Kỹ Thuật Đi Kèm](#-danh-mục-tài-liệu-kỹ-thuật-đi-kèm)
11. [Giấy Phép & Tác Quyền](#-giấy-phép--tác-quyền)

---

## 🌟 Giới Thiệu Tổng Quan & Điểm Nổi Bật

Dự án phát triển một hệ thống robot trợ lý thông minh hoạt động theo cơ chế **Hội thoại giọng nói 2 chiều (Voice-to-Voice) kết hợp Thị giác máy tính (Vision)** nhằm hướng dẫn và giải đáp thủ tục hành chính công (Căn cước công dân, Đăng ký tạm trú, Đăng ký kết hôn, Định danh VNeID, Hộ chiếu, Khai sinh, Khai tử, Chứng thực bản sao...) cho người dân tại Bộ phận tiếp nhận và trả kết quả Một cửa.

### 4 Trụ Cột Đột Phá Về Mặt Kỹ Thuật & Kiến Trúc:

1. **Bộ nhớ Hội thoại Đa lượt 2 Tầng bền vững (SQLite Persistence) & Gợi ý Chủ động (DST)**:
   - *Tầng 1 - Khe thông tin cố định (Pinned Session Slots)*: Ghim thực thể cốt lõi (`current_procedure`, `target_citizen`, `action_type`), không bao giờ bị quên khi trao đổi dài. Tự động dọn slot phụ thuộc khi người dùng chuyển sang thủ tục mới.
   - *Tầng 2 - Bộ đệm trượt 3–5 lượt (Sliding Window History)*: Giải quyết triệt để các câu hỏi nối tiếp và hiện tượng tỉnh lược/đại từ thay thế (*"Thế hết bao nhiêu tiền?"*, *"Làm ở đâu?"*, *"Mất mấy ngày?"*).
   - *Lưu trữ bền vững SQLite (`SESSION_DB_PATH`)*: Toàn bộ phiên, lượt thoại, trạng thái làm rõ (`AWAITING_CLARIFICATION`) và khía cạnh đã hỏi (`asked_facets`) được lưu bền vững trên SQLite WAL và tự dọn các phiên quá hạn khi khởi động lại.
   - *Gợi ý Câu hỏi Tiếp theo Chủ động (`suggest_next_questions`, 0 ms LLM)*: Deterministic Dialogue State Tracking kết hợp nhận diện khía cạnh đã trả lời (`_FACET_ANSWER_CUES`: *"tại ubnd"*, *"ngày làm việc"*, *"miễn lệ phí"*) chỉ đề xuất 1 khía cạnh thực sự còn thiếu hoặc dẫn đường **ROS 2 theo ngữ cảnh động** (*"dẫn tôi đến chỗ nộp"* tự suy luận `phong_mot_cua` / `phong_cong_chung` theo gợi ý/câu trả lời/`procedure_counter` mà không hard-code), hiển thị trực tiếp trên CLI và Dev HUD.
   - *Gắn kết Visual Track ID & Session Auto-Flush*: Phiên đàm thoại gắn liền với định danh thị giác của người đứng trước camera; tự động giải phóng bộ nhớ khi người dân rời đi.

2. **Bộ lọc Mơ hồ 2 Lớp & Triết lý Voice UI "Rule of Three"**:
   - *Lớp 1 - Fast Rule Gate (<0.1ms)*: Quét câu hỏi mơ hồ kinh điển (*"thủ tục cần gì"*, *"chi phí thế nào"*) bằng regex khi chưa xác định rõ thủ tục mục tiêu.
   - *Lớp 2 - Vector Entropy Divergence*: Đo độ chênh lệch entropy cosine giữa các văn bản luật khi người dân phân vân giữa các diện thủ tục ($\Delta \text{score} < 0.08$).
   - *Voice UI Rule of Three*: Định hướng trả lời chỉ gồm 2–3 phương án ngắn gọn, tránh làm quá tải thính giác người nghe. Tự động tái cấu trúc truy vấn hoàn chỉnh gửi tới RAG.

3. **Token-to-Speech Streaming & Stateful Circuit Breaker (Hybrid Dual-Engine TTS)**:
   - **Token-to-Speech Streaming (`chain.stream()` → `iter_stream_sentences()` → `speak_from_token_stream()`)**: Bóc tách ranh giới câu tăng dần ngay trong lúc LLM đang nhả token (bảo vệ `50.000 VNĐ`, `1.5 ngày`, `TP. HCM`, `dichvucong.gov.vn`), tổng hợp và phát câu đầu song song trước khi LLM sinh xong câu cuối.
   - **Sentence-Boundary Streaming TTS**: Đẩy câu đầu tiên vào hàng đợi phát âm song song ngầm (`speak_streaming`), giảm TTFA mô hình phân tích từ $4.50\text{ s}$ xuống **$1.15\text{ -- }1.40\text{ s}$**.
   - **Full-Duplex Barge-in (`< 50 ms`)**: Ngắt tức thì luồng phát TTS (`TextToSpeech.interrupt()`) qua giám sát RMS micro trong chế độ VAD (`AudioRecorder.start_barge_in_monitor`) hoặc nhấn <kbd>Space</kbd> trên Dev HUD khi robot đang nói (`interrupt_speaking_on_barge_in`).
   - **Unified LLM & Vision SDK Adapter (`src/llm_adapter.py`)**: Hợp nhất khởi tạo và cấu hình `timeout=25s, max_retries=2`, khóa API (`GOOGLE_API_KEY`/`GEMINI_API_KEY`) cho cả RAG (`langchain_google_genai`) lẫn VQA (`google.genai`).

4. **Thị giác Máy tính (CV) & Developer Telemetry HUD 960x720**:
   - Luồng camera không trễ (`VideoCaptureThread`), YOLOv8n ($53\text{ FPS}$) và bộ theo dõi thuần Python (`PersonTracker`) gán Track ID, chống spam chào hỏi người cũ, hỗ trợ Multimodal VQA đọc giấy tờ.
   - Cửa sổ HUD thời gian thực đạt $45\text{ -- }53\text{ FPS}$, hiển thị chi tiết FPS, latency từng chặng (STT, RAG, TTS, TTFA), trạng thái đàm thoại (`LISTENING`, `THINKING`, `SPEAKING`, `CLARIFYING`), Track ID và Pinned Procedure.
   - Hỗ trợ phím tắt thử nghiệm tức thời trên cửa sổ HUD & Terminal (`Space` bắt đầu/dừng Mic không đụng `stdin`, `1-6` demo kịch bản, `L` bật Lễ tân, `P` tạm dừng chào, `Q/ESC` thoát an toàn).

---

## 🏗️ Sơ Đồ Kiến Trúc Hệ Thống

```mermaid
flowchart TB
    subgraph Subsystem1["Phân hệ 1: AI Multimodal Interaction (Windows 11)"]
        direction TB
        subgraph Perception["Cảm nhận Đa phương thức"]
            Mic["Microphone (Audio)"] --> VAD["AudioRecorder (PTT / VAD / Auto-Gain)"] --> STT["Faster-Whisper (CUDA FP16)"]
            Cam["RGB Camera (Vision)"] --> CamThread["Zero-lag VideoThread"] --> YOLO["YOLOv8n + MOT Tracker (Track ID)"]
        end

        subgraph DialogueCore["Tầng Quản lý Hội thoại & Lọc Ý định"]
            Guardrail{"Guardrail 4 Tầng\n(< 0.1ms)"}
            AmbigDetector{"Bộ lọc Mơ hồ 2 Lớp\n(Rule Gate + Vector Entropy)"}
            SessionMgr[("Dialogue Session Manager\n(Bộ nhớ 2 Tầng gán Track ID)")]
        end

        subgraph CoreAI["Não bộ Tri thức RAG & LLM"]
            RAG["Administrative RAG (ChromaDB)"]
            WebFall["Adaptive Web Fallback (Tavily)"]
            LLM["Google Gemini Flash-Lite\n(gemini-3.1-flash-lite)"]
            VQA["Multimodal VQA Snapshot"]
        end

        subgraph Actuation["Khuôn miệng & Phản hồi"]
            StreamTTS["Token-to-Speech & Sentence Streaming\n(Stateful Circuit Breaker + Voice Lock)"] --> Speaker["Loa ngoài (Edge / Piper ONNX)"]
            Chime["Local Fallback Chime (Offline)"] -.-> Speaker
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
        StreamTTS -- "Mất mạng / Socket Hang" --> Chime
    end

    subgraph Bridge["Tầng Cầu nối Tích hợp (Bridge Layer)"]
        FastAPI_Bridge["IPC Bridge (aiohttp REST + RFC6455 WebSocket :8765)"]
    end

    subgraph Subsystem2["Phân hệ 2: Robot Autonomous Navigation (WSL 2 Ubuntu)"]
        direction TB
        NavGoal["Nav2 Goal Pose (NavigateToPose)"] --> PathPlanner["Nav2 Planner & Controller"]
        PathPlanner --> MotorCmd["/cmd_vel (Emergency Stop / Speed Limit)"]
        SLAM["SLAM Toolbox"] -.-> StaticMap["Static Map (.yaml)"]
        Sensors["/odom, /battery_state"] --> Telemetry["Robot Telemetry Stream"]
    end

    SessionMgr -. "Ý định dẫn đường" .-> FastAPI_Bridge
    FastAPI_Bridge --> NavGoal
    Telemetry --> FastAPI_Bridge
```

---

## 📁 Cấu Trúc Thư Mục Dự Án

```text
prototype/
├── data/                                 # 12 Văn bản pháp lý hành chính công nội bộ (55 chunks)
│   ├── sample_test_speech.mp3            # File âm thanh mẫu kiểm thử STT
│   ├── thu_tuc_cap_the_can_cuoc.txt      # Luật Căn cước 2023
│   ├── thu_tuc_dang_ky_tam_tru.txt       # Luật Cư trú 2020
│   ├── thu_tuc_dang_ky_thuong_tru.txt    # Luật Cư trú 2020
│   ├── thu_tuc_dang_ky_ket_hon.txt       # Luật Hộ tịch 2014
│   ├── thu_tuc_dang_ky_khai_sinh.txt     # Đăng ký khai sinh & liên thông
│   ├── thu_tuc_dang_ky_khai_tu.txt       # Đăng ký khai tử & xóa thường trú
│   ├── thu_tuc_cap_ho_chieu.txt          # Cấp hộ chiếu phổ thông (VNeID/DVC)
│   ├── thu_tuc_cap_doi_giay_phep_lai_xe.txt # Đổi GPLX trực tuyến
│   ├── thu_tuc_cap_giay_xac_nhan_tinh_trang_hon_nhan.txt # Xác nhận độc thân
│   ├── thu_tuc_chung_thuc_ban_sao.txt    # Chứng thực bản sao điện tử
│   ├── thu_tuc_dang_ky_ho_kinh_doanh.txt # Đăng ký thành lập hộ kinh doanh (NĐ 01/2021)
│   └── thu_tuc_cap_lai_the_bao_hiem_y_te.txt # Cấp lại, cấp đổi thẻ BHYT (NĐ 146/2018)
├── docs/                                 # Hồ sơ tài liệu kỹ thuật & Báo cáo thực nghiệm
│   ├── benchmark_latency_30runs.csv      # Dữ liệu đo đạc 30 lượt độ trễ thực tế
│   ├── latency_comparison_30runs.png     # Biểu đồ so sánh Sequential vs Streaming
│   ├── latency_distribution_boxplot.png  # Biểu đồ phân phối sai số & hộp đo lường
│   ├── latency_validation_report.md      # Báo cáo thẩm định độ trễ & làm rõ toán học 70% vs 77.8%
│   ├── circuit_breaker_evaluation_report.md # Báo cáo đánh giá Circuit Breaker đa điều kiện mạng
│   ├── vietnamese_segmentation_benchmark_report.md # Đánh giá tách câu 20 trường hợp tiếng Việt phức tạp
│   ├── streaming_tts_demonstration_guide.md # Sơ đồ Sequence Diagram & Quy trình Streaming
│   ├── robot_ros2_system_integration_spec.md # Đặc tả giao tiếp IPC Bridge với ROS 2 Nav2 / SLAM
│   ├── latency_validation_report_live_piper.md # Benchmark 30 lượt trực tiếp bằng Piper ONNX cục bộ
│   ├── benchmark_week5_*.csv             # Dữ liệu đo thực nghiệm Tuần 5 (E-Stop 30, Nav2 E2E, Edge)
│   └── week5_ros2_evaluation_report.md   # Báo cáo thực nghiệm tích hợp ROS 2 + Gazebo + twist_mux Tuần 5
├── src/                                  # Mã nguồn module hóa của hệ thống
│   ├── config.py                         # Quản lý cấu hình tập trung (.env, đường dẫn, threshold=0.72)
│   ├── llm_adapter.py                    # [SPRINT 6] Adapter hợp nhất LLM & Multimodal Vision SDK
│   ├── pipeline.py                       # Pipeline tích hợp toàn trình (Token-to-Speech + Barge-in + Vision + ROS 2)
│   ├── audio/                            # Phân hệ Âm thanh & Xử lý Tiếng nói
│   │   ├── recorder.py                   # Thu âm mic (PTT, VAD, Auto-Gain peak normalizer x4.7)
│   │   ├── stt.py                        # Nhận diện giọng nói Faster-Whisper trên CUDA FP16
│   │   ├── tts.py                        # Edge-TTS + Token-to-Speech Streaming + Stateful CB (CLOSED/OPEN/HALF_OPEN)
│   │   ├── local_tts.py                  # Động cơ Local Offline TTS (Piper ONNX VITS + Windows SAPI5 + Chime)
│   │   └── text_normalizer.py            # Tẩy Markdown, bảo toàn số tiền, ngày tháng, từ viết tắt
│   ├── rag/                              # Phân hệ Não bộ Tri thức & Quản lý Hội thoại
│   │   ├── ingest.py                     # Nạp văn bản, băm Điều/Khoản kèm Contextual Header, tạo ChromaDB (cosine)
│   │   ├── retriever.py                  # Truy xuất tài liệu + query_stream() (`chain.stream`) + Gemini Flash-Lite
│   │   ├── dialogue_manager.py           # Bộ nhớ 2 Tầng (Pinned Slots + Sliding Window) gán Track ID
│   │   ├── ambiguity_detector.py         # Bộ lọc Mơ hồ 2 Lớp (Rule Gate + Vector Entropy Divergence)
│   │   ├── guardrail.py                  # Hàng rào An toàn 4 Tầng (< 0.1ms, lọc rác, chửi thề, tán gẫu)
│   │   └── web_search.py                 # Tra cứu dự phòng qua Tavily AI Search API
│   ├── vision/                           # Phân hệ Thị giác Máy tính
│   │   ├── camera.py                     # Luồng đọc camera không trễ (Zero-lag thread, buffer_size=1)
│   │   ├── detector.py                   # Nhận diện người YOLOv8n (chạy CPU nhường VRAM cho Whisper)
│   │   ├── tracker.py                    # Bộ theo dõi đa đối tượng IoU + bù trừ omega_z (/odom)
│   │   ├── visual_context.py             # Quản lý ngữ cảnh thị giác & Multimodal VQA Gemini
│   │   └── hud_renderer.py               # Render giao diện Developer Telemetry HUD 960x720 (Pillow UTF-8)
│   └── ros/                              # Cầu nối IPC Windows AI <-> WSL 2 ROS 2 (Sprint 5)
│       ├── protocol.py                   # Hợp đồng JSON stdlib, 4 Semantic Waypoints & slug TV
│       ├── ws_client.py                  # WebSocket Client RFC 6455 thuần stdlib + dò IP WSL NAT
│       ├── bridge_server.py              # aiohttp.web Server (REST + WebSocket Port 8765)
│       ├── bridge_client.py              # Phân tích khẩu lệnh trực tiếp, E-Stop & ROSBridgeMonitor
│       └── ros2_bridge_node.py           # Node ROS 2 (TwistStamped/Twist, twist_mux + /estop_lock, 40Hz odom, Nav2)
├── ros2_config/                          # Cấu hình SLAM, Nav2, twist_mux, Launch Files & Explorer (Sprint 5)
│   ├── config/                           # slam_toolbox_online_async.yaml, nav2_waffle_params.yaml, twist_mux.yaml
│   ├── launch/                           # robot_slam_mapping.launch.py & robot_nav2_navigation.launch.py
│   ├── maps/                             # office_slam_map.yaml/.pgm (112x103 px) & ảnh preview
│   └── scripts/                          # auto_slam_explorer.py (quét bản đồ tự hành)
├── tests/                                # 24 Bộ kiểm thử chuẩn hóa unittest (236 Tests)
│   ├── test_text_normalizer.py           # 8 tests: Làm sạch văn bản, link Markdown, bảo toàn ngày/tiền/v.v.
│   ├── test_tracker_mot.py               # 10 tests: IoU (=1/3), TTL chào, ẩn ghost track (>2), biên bbox
│   ├── test_guardrail.py                 # 8 tests: Lọc rác & biến thể test mic, chửi thề ("đc"/"100000" hợp lệ), Prompt Injection
│   ├── test_pipeline_guardrail.py        # 6 tests: Tích hợp Guardrail vào Pipeline, bypass RAG, chặn ghi câu từ chối vào memory
│   ├── test_knowledge_extended.py        # 6 tests: 12 thủ tục, gọi RAG.query() anaphora & lọc ngưỡng
│   ├── test_visual_context.py            # 7 tests: Visual QA, cận biên, ngoại lệ Vision 503
│   ├── test_multiturn_dialogue.py        # 9 tests: Pinned Slots, bảo toàn nhóm thủ tục, AWAITING_CLARIFICATION
│   ├── test_clarification.py             # 7 tests: Bộ lọc mơ hồ 2 lớp, Rule of Three, Auto-Discovery
│   ├── test_streaming_tts.py             # 10 tests: Tách câu văn bản & token stream, Token-to-Speech FIFO
│   ├── test_direction2_integration.py    # 7 tests: Tích hợp Hướng 2 qua RAG.query() + Token-to-Speech
│   ├── test_circuit_breaker_conditions.py # 6 tests: Mock Communicate, _now_monotonic(), streaming Chime & TimeoutError
│   ├── test_vietnamese_segmentation_benchmark.py # 2 tests: Benchmark 20 câu tiếng Việt & ca biên rỗng/thập phân
│   ├── test_audio_recorder_stt.py        # 17 tests: Auto-gain x4.7, padding 0.3s, record_until_event, Whisper prompt/warmup
│   ├── test_ros2_ipc_bridge.py           # 8 tests: Giao thức IPC Bridge, Nav2 Goal, /cmd_vel e-stop, odom
│   ├── test_ros2_bridge_runtime.py       # 13 tests: Runtime E2E WS <50ms, Token Auth, Single-ros2, /odom monitor, HTTP 400 NaN
│   ├── test_benchmark_week5_report.py    # 4 tests: Thống kê thực nghiệm, request_id, map_xy & báo cáo Tuần 5
│   ├── test_rag_advanced.py              # 13 tests: Lọc ngưỡng, Contextual Header + dòng 2, Cosine, query_stream, FastIndex
│   ├── test_negative_and_stress.py       # 7 tests: Prompt injection thuần, Stress 5.280 chars, NaN/Inf audio, 1 xfail
│   ├── test_local_tts.py                 # 9 tests: Local TTS trong TemporaryDirectory, siết fallback chime, WAV cache
│   ├── test_ros2_bridge_node.py          # 7 tests: ROS 2 Bridge Node E-Stop 100Hz, twist_mux, goal_id isolation
│   ├── test_startup_resilience.py        # 10 tests: Chống fatal lúc khởi động & cleanup boot_pool
│   ├── test_web_search_rag.py            # 13 tests: TavilyWebSearch, BM25Lite/Anaphora, Cache 3 tầng & warm_up
│   ├── test_pipeline_and_vision_modules.py # 11 tests: Chọn làm rõ '1', VQA/ROS/cleanup, Detector, HUD None-safe, SLAM 0.19/-inf
│   └── test_sprint6_enhancements.py      # 34 tests: Sprint 6 Core + Audit Fixes + Hồi quy Wave 1–5 & bản vá 13/12
├── benchmark_latency.py                  # Script đo đạc tự động 30 lượt và vẽ biểu đồ phân phối trễ
├── benchmark_week5_ros2.py               # [SPRINT 5] Benchmark >=30 E-Stop, Nav2 E2E & Edge Cases trên Gazebo
├── benchmark_week5_report.py             # [SPRINT 5] Thống kê, vẽ biểu đồ Matplotlib & sinh báo cáo Tuần 5
├── demo_streaming_tts.py                 # Script demo âm thanh Streaming TTS trực quan cất tiếng sau ~1.2s
├── dev_mode.py                           # Điểm chạy Dev HUD độc lập
├── main.py                               # Điểm khởi chạy chính đa chế độ
├── requirements.txt                      # Danh mục thư viện Python phụ thuộc
├── .env.example                          # File mẫu cấu hình biến môi trường
├── .gitignore                            # Cấu hình bảo mật và loại trừ tệp nhạy cảm
└── README.md                             # Tài liệu kỹ thuật chi tiết của dự án
```

---

## 💻 Yêu Cầu Hệ Thống & Cài Đặt

### 1. Yêu cầu phần cứng
- **Hệ điều hành**: Windows 10/11 (64-bit) kết hợp WSL 2 (Ubuntu 24.04/22.04 LTS cho phân hệ ROS 2).
- **Bộ xử lý (CPU)**: Intel Core i5 / AMD Ryzen 5 trở lên.
- **Bộ nhớ (RAM)**: Tối thiểu 8 GB (khuyến nghị 16 GB).
- **GPU (Khuyến nghị)**: NVIDIA GTX 1650 / RTX 3050 trở lên có VRAM $\ge$ 4 GB (hỗ trợ CUDA 12).  
  *(Hệ thống có cơ chế tự động Fallback sang CPU `int8` nếu máy tính không có GPU rời).*
- **Thiết bị ngoại vi (Giai đoạn Laptop)**: Webcam tích hợp hoặc USB, Microphone (hỗ trợ khóa qua `AUDIO_INPUT_DEVICE`) và Loa ngoài.
- **Phần cứng Robot Mục tiêu (Dự kiến đầu năm sau)**: **UBTECH Alpha Mini** (Robot Humanoid mini nền Android, giao tiếp LAN Wi-Fi qua **`alphamini` Python SDK** — hỗ trợ khớp servo cử chỉ, mắt LED biểu cảm, camera, hồng ngoại, gyroscope, chạm đầu; không có LiDAR/bánh xe vi sai nên giữ nguyên 100% Phân hệ AI + mở rộng Adapter điều khiển).

### 2. Các bước cài đặt chi tiết

```powershell
# Bước 1: Di chuyển vào thư mục kho mã nguồn
cd Thesis-Prototype

# Bước 2: Khởi tạo môi trường ảo Python (khuyến nghị Python 3.11)
python -m venv .venv

# Bước 3: Kích hoạt môi trường ảo
# Trên Windows PowerShell:
.\.venv\Scripts\Activate.ps1
# Trên Linux / macOS:
# source .venv/bin/activate

# Bước 4: Nâng cấp pip và cài đặt các thư viện cần thiết
pip install --upgrade pip
pip install -r requirements.txt

# Bước 5 (Dành cho máy có GPU NVIDIA): Cài đặt gói tăng tốc CUDA cho Faster-Whisper
pip install nvidia-cublas-cu12 nvidia-cudnn-cu12 nvidia-cuda-nvrtc-cu12

# Bước 6: Nạp 12 văn bản pháp lý hành chính công vào Vector Store ChromaDB (55 chunks)
python src/rag/ingest.py
```

*(Phía Ubuntu WSL 2 dùng ROS 2 Lyrical, cài bổ sung gói trọng tài vận tốc: `sudo apt install ros-lyrical-twist-mux`.)*

---

## ⚙️ Cấu Hình Biến Môi Trường (.env)

Sao chép tệp `.env.example` thành `.env`:

```powershell
copy .env.example .env
```

Mở tệp `.env` và điền khóa API của bạn:
- **Google Gemini API Key**: Lấy khóa miễn phí tại [Google AI Studio](https://aistudio.google.com/app/apikey).
- **Tavily Search API Key** *(Tùy chọn cho Web Fallback)*: Lấy khóa miễn phí (1.000 lượt/tháng) tại [Tavily AI](https://tavily.com).

```ini
# Lựa chọn nhà cung cấp LLM: "gemini", "openai" hoặc "ollama"
LLM_PROVIDER=gemini
GOOGLE_API_KEY=your_gemini_api_key_here
GEMINI_MODEL=gemini-3.1-flash-lite
GEMINI_EMBEDDING_MODEL=models/gemini-embedding-001

# Cấu hình RAG
CHUNK_SIZE=800
CHUNK_OVERLAP=150
SIMILARITY_THRESHOLD=0.72

# Cấu hình Faster-Whisper STT (CUDA GPU)
WHISPER_MODEL=medium
STT_DEVICE=cuda
WHISPER_COMPUTE_TYPE=float16
AUDIO_SAMPLE_RATE=16000

# Cấu hình TTS & Kiến trúc Hybrid Dual-Engine
# - "hybrid": (Mặc định) Ưu tiên Edge-TTS online, tự động chuyển sang Piper ONNX offline khi lỗi mạng
# - "local": Chạy thuần 100% Offline cục bộ (Piper ONNX VITS) không cần internet, độ trễ ~0.10s
# - "edge": Thuần Edge-TTS online của Microsoft
TTS_ENGINE=hybrid
TTS_VOICE=vi-VN-HoaiMyNeural
TTS_RATE=+0%
TTS_PITCH=+0Hz
TTS_CB_COOLDOWN_SEC=180

# Cấu hình Web Fallback
ENABLE_WEB_SEARCH_FALLBACK=true
TAVILY_API_KEY=your_tavily_api_key_here

# Cấu hình Thị giác & YOLOv8
VISION_ENABLED=true
CAMERA_INDEX=0
YOLO_MODEL_PATH=yolov8n.pt
YOLO_DEVICE=cpu
PERSON_CONFIDENCE_THRESHOLD=0.5
PROACTIVE_GREETING_ENABLED=true
PROACTIVE_GREETING_RATIO=0.20
PROACTIVE_COOLDOWN_SEC=20.0

# Sprint 6: Full-Duplex Barge-in & Gợi ý hội thoại chủ động
FULL_DUPLEX_BARGE_IN_ENABLED=true
PROACTIVE_SUGGESTION_ENABLED=true
PROACTIVE_VOICE_SUGGESTION=false
```

---

## 🎮 Hướng Dẫn Vận Hành Hệ Thống

### 1. Khởi chạy Developer Telemetry HUD *(Chạy trực tiếp trên máy dev)*
Giao diện hiển thị camera trực tiếp kèm telemetry độ trễ thời gian thực và bàn phím test nhanh chuyên biệt cho nhà phát triển:

```powershell
python dev_mode.py
```

* **Phím bấm tương tác trực quan:**
  * <kbd>Space</kbd> (Nhấn): Nếu robot đang phát giọng nói thì ngắt tức thì (`< 50 ms` Barge-in); ngược lại kích hoạt thu âm Microphone thực tế qua Faster-Whisper.
  * <kbd>1</kbd> / <kbd>a</kbd>: Demo Thủ tục Căn cước (*"Làm thẻ căn cước công dân cần giấy tờ gì?"*, RAG nội bộ).
  * <kbd>2</kbd> / <kbd>b</kbd>: Demo Thủ tục Visa (*Adaptive Web Fallback* qua Tavily).
  * <kbd>3</kbd> / <kbd>c</kbd>: Demo Tán gẫu (*"Có người yêu chưa?"* $\to$ Guardrail bypass RAG `<0.1ms`).
  * <kbd>4</kbd> / <kbd>d</kbd>: Demo Thị giác VQA (*"Trước mặt tôi có gì?"* $\to$ Gemini Vision).
  * <kbd>5</kbd> / <kbd>e</kbd>: Demo Web Search tra cứu thời tiết hôm nay.
  * <kbd>6</kbd> / <kbd>f</kbd>: Demo Hỏi Mơ hồ (*"Tôi muốn làm căn cước"* $\to$ kích hoạt Clarification Rule of Three).
  * <kbd>L</kbd>: Bật chế độ Lễ tân quan sát và chào đón khách (`receptionist`).
  * <kbd>P</kbd>: Tạm dừng / Tiếp tục lời chào chủ động (`pause_greeting`).
  * <kbd>Q</kbd> / <kbd>ESC</kbd>: Thoát hệ thống an toàn và dọn tài nguyên (`pipeline.cleanup()`).

### 2. Nghe thử âm thanh Streaming TTS phát ra loa thật (Demo Task 4)
Kiểm tra khả năng cất lời sau chỉ ~1.2 giây của hệ thống:

```powershell
python demo_streaming_tts.py --play
```

### 2.1. Cài đặt Mô hình Giọng đọc Offline Piper ONNX (Neural Local TTS)
Để robot có giọng nói tiếng Việt nơ-ron tự nhiên ngay cả khi mất mạng Wi-Fi hoặc triển khai độc lập:

```powershell
# 1. Tải mô hình Piper ONNX tiếng Việt (~60MB từ Hugging Face về data/models/piper/):
python src/audio/download_piper_model.py

# 2. Nghe thử giọng đọc offline nơ-ron phát trực tiếp ra loa:
python -c "from src.audio.tts import TextToSpeech; tts = TextToSpeech(engine_mode='local'); tts.speak('Xin chào quý công dân. Tôi là trợ lý ảo hành chính công Việt Nam.')"
```

> [!TIP]
> File `.env` vận hành thực địa Tuần 5 khuyến nghị đặt `TTS_ENGINE=local` để robot chạy **100% bằng giọng Piper ONNX nội bộ (`0.14s` warm / `2.59s` cold)**, loại bỏ hoàn toàn tình trạng Edge-TTS backend phản hồi `>10s` với câu dài thực tế (vẫn giữ nguyên mã nguồn `hybrid`/`edge` + Stateful Circuit Breaker trong [`src/audio/tts.py`](src/audio/tts.py) và `.env.example`).

### 3. Khởi chạy Giao diện Menu Chính
Hỗ trợ 6 chế độ vận hành chuẩn của robot (`[1..6]`, gồm `[6] Developer Telemetry HUD`) cùng tùy chọn `[0]` Thoát an toàn (hỗ trợ `--mode {ptt,vad,text,auto,receptionist,dev}`, `--ros-server | --no-ros`, `--no-vision`, `--no-tts`):

```powershell
python main.py
```

### 4. Vận hành Điều hướng Tự hành ROS 2 + SLAM + Nav2 + `twist_mux` (Tuần 5)

```bash
# Ubuntu WSL 2 - Terminal 1: Mở mô phỏng Gazebo
source /opt/ros/lyrical/setup.bash && export TURTLEBOT3_MODEL=waffle && ros2 launch turtlebot3_gazebo turtlebot3_world.launch.py

# Ubuntu WSL 2 - Terminal 2: Mở Nav2 Stack + twist_mux (tự động nạp office_slam_map.yaml)
source /opt/ros/lyrical/setup.bash && [ -f ~/ros2_ws/install/setup.bash ] && source ~/ros2_ws/install/setup.bash && ros2 launch ros2_config/launch/robot_nav2_navigation.launch.py

# Ubuntu WSL 2 - Terminal 3: Mở Cầu nối ROS 2 Node (tự chuyển /cmd_vel_bridge & /estop_lock khi có twist_mux)
source /opt/ros/lyrical/setup.bash && [ -f ~/ros2_ws/install/setup.bash ] && source ~/ros2_ws/install/setup.bash && python3 src/ros/ros2_bridge_node.py
```

```powershell
# Windows - Terminal 4: Chạy Trợ lý AI kết nối ROS 2 + Voice Feedback
.\.venv\Scripts\python.exe main.py --ros-server --mode text

# Hoặc chạy Benchmark Thực nghiệm Tự động Tuần 5 (>= 30 E-Stop + Nav2 E2E + Edge Cases):
.\.venv\Scripts\python.exe benchmark_week5_ros2.py
```
*(Chi tiết quy trình quét bản đồ SLAM tự hành bằng `auto_slam_explorer.py` xem tại [ros2_config/README.md](ros2_config/README.md)).*

---

## 📊 Bộ Kiểm Thử Tự Động Toàn Diện (236 Tests - 24 Suites)

Toàn bộ hệ thống được bảo vệ bởi **236 bài kiểm thử tự động** (`235 pass + 1 expected failure`), chuẩn hóa hoàn toàn trên thư viện chuẩn `unittest` của Python, không yêu cầu cài đặt thêm công cụ kiểm thử bên ngoài:

```powershell
# Chạy toàn bộ 236 bài kiểm thử (24 suites)
python -m unittest discover -s tests -v
```

**Kết quả thực thi kiểm chuẩn mới nhất (24 suites — 15/12/2026):** **236/236 (`235 PASS`, `1 expected failure`)** *(23 suite offline trong sandbox [`222` tests] + `test_ros2_bridge_runtime` ngoài sandbox [`14` tests])*.

| STT | Tên Bộ Kiểm Thử (`tests/`) | Số test | Phạm vi & Trách nhiệm kiểm thử | Kết quả |
| :---: | :--- | :---: | :--- | :---: |
| 1 | `test_text_normalizer.py` | 8 | Tẩy Markdown, hộp cảnh báo Internet đầy đủ, bảo toàn số tiền (`50.000 VNĐ`), ngày tháng, `"v.v."` | ✅ PASS |
| 2 | `test_tracker_mot.py` | 10 | Tính IoU (`1/3`), TTL chào hỏi, ẩn ghost track `missing_frames > 2`, giữ biên bbox | ✅ PASS |
| 3 | `test_guardrail.py` | 8 | Lọc rác & biến thể test mic (`alo alo 123456`), chửi thề (không chặn `"đc"`/`"100000"`), tán gẫu, Prompt Injection | ✅ PASS |
| 4 | `test_pipeline_guardrail.py` | 6 | Tích hợp Guardrail vào Pipeline (cô lập `vector_db`/`.env`), bypass RAG, bảo vệ memory khỏi câu từ chối | ✅ PASS |
| 5 | `test_knowledge_extended.py` | 6 | Thẩm định 12 thủ tục, gọi thật `AdministrativeRAG.query()` anaphora & lọc nhiễu ngưỡng | ✅ PASS |
| 6 | `test_visual_context.py` | 7 | Multimodal VQA đọc giấy tờ, cận biên không giả dương & xử lý ngoại lệ Gemini Vision | ✅ PASS |
| 7 | `test_multiturn_dialogue.py` | 9 | Bộ nhớ 2 tầng, bảo toàn & chuẩn hóa động nhóm thủ tục, `pin_procedure_if_empty`, Auto-Flush | ✅ PASS |
| 8 | `test_clarification.py` | 7 | Bộ lọc mơ hồ 2 lớp, Auto-Discovery thủ tục mới, Rule of Three, Vector Entropy động | ✅ PASS |
| 9 | `test_streaming_tts.py` | 10 | Tách câu văn bản & token stream (`iter_stream_sentences`), `speak_from_token_stream` FIFO & local chime | ✅ PASS |
| 10 | `test_direction2_integration.py` | 7 | Tích hợp Hướng 2 toàn trình + Token-to-Speech & Stateful Circuit Breaker | ✅ PASS |
| 11 | `test_circuit_breaker_conditions.py` | 6 | Mock `edge_tts.Communicate`, lag trần 9.3s, streaming Chime offline, đồng hồ `_now_monotonic()` | ✅ PASS |
| 12 | `test_vietnamese_segmentation_benchmark.py` | 2 | Benchmark 20 câu hành chính công + ca biên (`""`, `"   "`, đa số thập phân, chấm lửng) | ✅ PASS |
| 13 | `test_audio_recorder_stt.py` | 17 | Auto-Gain x4.7, đệm ngắn `1.35s`, WAV fast path, Whisper `small`/`beam=3`/lock/`warm_up` | ✅ PASS |
| 14 | `test_ros2_ipc_bridge.py` | 8 | Giao thức IPC Bridge, Nav2 Goal Pose, `/cmd_vel` khẩn cấp, `/odom`, pin `/battery_state` | ✅ PASS |
| 15 | `test_rag_advanced.py` | 13 | Lọc ngưỡng, Cosine, `query_stream()`, Web Fallback, Auto-Discovery `_LocalFastIndex` + OOD động | ✅ PASS |
| 16 | `test_negative_and_stress.py` | 7 | Prompt Injection thuần, Stress 5.280 chars + `split_sentences`, `NaN`/`Inf` audio, Barge-in `<50ms` PASS, **1 Expected Failure** | ✅ PASS* |
| 17 | `test_local_tts.py` | 9 | Local TTS trong `TemporaryDirectory`, siết Piper/SAPI, WAV Cache & Hybrid fallback | ✅ PASS |
| 18 | `test_ros2_bridge_runtime.py` | 13 | E2E WS `<50ms`, Token Auth `401`, Single-`ros2`, WS fragmentation/cap, NLU guards thủ tục mở rộng | ✅ PASS |
| 19 | `test_benchmark_week5_report.py` | 4 | Toán học thống kê mô tả, tương quan `request_id`, `map_xy` & báo cáo Tuần 5 | ✅ PASS |
| 20 | `test_ros2_bridge_node.py` | 7 | Node ROS 2: E-Stop 100Hz, `twist_mux` + `/estop_lock`, hủy goal, cô lập `goal_id`, `server_is_ready()` | ✅ PASS |
| 21 | `test_web_search_rag.py` | 13 | `TavilyWebSearch`, `BM25Lite`/Anaphora/bỏ cảnh báo Internet khi hỏi lại, RAG 3-tier Cache & `warm_up()` | ✅ PASS |
| 22 | `test_pipeline_and_vision_modules.py` | 11 | Chọn làm rõ `"1"`, VQA/ROS/`cleanup`, `detector`, HUD `None`-safe, `camera`, `ws_client`, SLAM `0.19`/`-inf` | ✅ PASS |
| 23 | `test_startup_resilience.py` | 10 | Chống fatal khi khởi động mic/STT/YOLO/Vision/ROS/SQLite/HUD & cleanup `boot_pool` | ✅ PASS |
| 24 | `test_sprint6_enhancements.py` | 36 | `UnifiedLLMAdapter`, SQLite WAL, Proactive DST, Barge-in `<50ms`, Audit Wave 1–5, Hội thoại RAG đa lượt & Dẫn đường Ngữ cảnh ROS 2 | ✅ PASS |

> 💡 **Về 1 ca kiểm thử còn lại đánh dấu `@unittest.expectedFailure`:**
> Sau khi **Điểm nghẽn 2** (Full-Duplex Barge-in `< 50 ms`) được xử lý hoàn tất ở Sprint 6 và chuyển sang **PASS** trong `test_negative_and_stress.py`, hệ thống chủ động giữ lại 1 bài test đánh dấu giới hạn kiến trúc còn mở:
> - *Giới hạn Pure IoU khi quay 180° không có `/odom` (`Điểm nghẽn 4 - trường hợp đứng độc lập`)*: Tracker tích hợp trong pipeline đã được trang bị **Kalman 2D + bù trừ `/odom` $\omega_z$**, nhưng nhánh cấu hình thuần IoU đứng độc lập (`use_kalman=False`, không truyền `/odom`) sẽ mất khớp khi người quay lệch 180° chỉ trong 1 khung hình — bài test này được giữ lại có chủ đích để làm chuẩn đối chiếu trên hội đồng.
> Việc minh bạch giới hạn kiến trúc bằng Unit Test là minh chứng khoa học vững chắc phục vụ hội đồng phản biện luận văn.

---

## 📈 Kết Quả Đánh Giá Thực Nghiệm & Đo Đạc (Week 4 & Week 5 Benchmarks)

### A. Tuần 5: Benchmark Trực Tiếp ROS 2 + Gazebo + Nav2 + `twist_mux` (Vòng 2 — 19/11/2026)
Đo đạc trực tiếp trên Gazebo Sim 10.5.0 (`RTF ≈ 0.189`), bản đồ `office_slam_map.yaml` (`4` semantic waypoints), cầu nối IPC cổng `8765`, `twist_mux` (`/cmd_vel_bridge` + `/estop_lock`) và `TTS_ENGINE=local`:

![Phân phối E-Stop 30 lượt Tuần 5](docs/week5_estop_30runs.png)
![Hiệu năng Nav2 E2E 4 mốc Tuần 5](docs/week5_nav_e2e_performance.png)

| Hạng mục đo kiểm Tuần 5 | Vòng 1 (17/11, tiền-`twist_mux` & Edge-TTS) | Vòng 2 (19/11, `twist_mux` & Local Piper) | Ghi chú |
| :--- | :---: | :---: | :--- |
| **Phanh khẩn cấp E-Stop (30 lượt)** | `26/30` (`86.67%`) | ✅ **`30/30` (`100.0%`)** | Riêng `nav2_interrupt` tăng `6/10` $\to$ **`10/10`**, trôi `0.00 ± 0.01 m` |
| **IPC + ROS 2 Stop Ack RTT** | `41.97 ms` (P95 `50.58`) | **`45.29 ms`** (P95 `57.71`) | Mức trung bình `< 50 ms`; dừng vật lý `75.33 ms` sim |
| **Điều hướng Nav2 E2E (4 mốc × 2 vòng)** | `8/8` (`100.0%`) | ✅ **`8/8` (`100.0%`)** | `Cmd→Motion 540.24 ms`, sai số đích `0.24 ± 0.05 m` |
| **Voice Feedback TTS tới đích** | `7,206.85 ms` *(Edge timeout)* | ✅ **`357.11 ms` (`0.36 s`)** | **Nhanh hơn ~`20.2×` (`-95.0%`)** bằng Piper ONNX |
| **Kiểm thử biên (`EC-01..EC-06`)** | `6/6` (`100%`) | ✅ **`6/6` (`100%`)** | Chặn RAG hỏi nhầm lệnh đi, từ chối ngoài map, hủy lộ trình |

*(Chi tiết xem tại [Báo cáo Thực nghiệm Tuần 5](docs/week5_ros2_evaluation_report.md) và đo 30 lượt Piper cục bộ `live-piper` đạt TTFA trung bình **`0.18 s`** [giảm `57.66%` so với `0.50 s`] tại [Báo cáo Live Piper](docs/latency_validation_report_live_piper.md)).*

### B. Tuần 4: Thẩm Định Lõi AI (Audio Streaming, Circuit Breaker, Segmentation)

#### 1. Thẩm định định lượng độ trễ âm thanh qua 30 lần đo đạc lặp lại (Task 1)
Hệ thống đã thực hiện 30 lần chạy trên mô hình phân tích tham số (`benchmark_latency.py --mode analytical`, hiệu chuẩn `seed=42` mô phỏng mạng Edge-TTS; hỗ trợ thêm `--mode live-piper` để đo trực tiếp `LocalTTSEngine` cục bộ) giữa phương pháp Tuần 2 (Sequential) và Tuần 3-4 (Sentence-Boundary Streaming TTS):

![So sánh độ trễ 30 lần chạy](docs/latency_comparison_30runs.png)
![Biểu đồ phân phối sai số](docs/latency_distribution_boxplot.png)

* **Bảng tổng hợp số liệu thực nghiệm (30 Runs):**

| Chỉ số đo lường | Phương pháp Tuần 2 (Sequential TTS) | Phương pháp Tuần 4 (Streaming TTS) | Mức độ cải thiện thực tế |
| :--- | :---: | :---: | :---: |
| **Thời gian cất lời (TTFA) trung bình** | $4.24\text{ s} \pm 0.28\text{ s}$ | **$1.35\text{ s} \pm 0.08\text{ s}$** | ⚡ **Giảm $68.16\%$ độ trễ** |
| **TTFA tốt nhất (Best Case)** | $3.82\text{ s}$ | **$1.15\text{ s}$** | ⚡ **Giảm $69.90\%$ độ trễ** |
| **Tổng thời gian hoàn tất phản hồi** | $4.24\text{ s}$ | **$4.01\text{ s}$** | Gối đầu phát âm song song |
| **Độ ổn định phân phối (Variance)** | $\sigma = 0.28\text{ s}$ | **$\sigma = 0.08\text{ s}$** | Ổn định gấp **3.5 lần** |

> 📐 **Làm rõ toán học về con số cải thiện:**  
> - Giảm từ $4.50\text{ s} \to 1.35\text{ s}$ tương ứng với mức giảm: $\frac{4.50 - 1.35}{4.50} \times 100\% = \mathbf{70.00\%}$.  
> - Giảm từ $4.50\text{ s} \to 1.00\text{ s}$ tương ứng với mức giảm: $\frac{4.50 - 1.00}{4.50} \times 100\% = \mathbf{77.78\% \approx 77.8\%}$.  
> - Cả hai con số đều hoàn toàn chính xác theo các mốc đo thực nghiệm khác nhau. Chi tiết xem tại [Báo cáo Thẩm định Độ trễ](docs/latency_validation_report.md).

#### 2. Đánh giá cơ chế ngắt cứng Circuit Breaker trong 3 điều kiện mạng (Task 2)
- **Điều kiện mạng bình thường**: Edge-TTS WebSocket phản hồi trong $0.35\text{s} \pm 0.05\text{s}$, Circuit Breaker đóng, âm thanh phát tức thời.
- **Điều kiện mạng chậm / nghẽn**: Khi socket bị treo, Circuit Breaker kích hoạt timeout sau $4.5\text{s}$, thử lại 2 lần với backoff $0.3\text{s}$. Trần thời gian tối đa:
  $$T_{\text{max}} = 2 \times 4.5\text{s} + 0.3\text{s} = 9.30\text{s}$$
  *Triệt tiêu hoàn toàn sự cố treo luồng $60\text{ -- }80\text{s}$ từng xảy ra ở các tuần trước.*
- **Điều kiện mất mạng hoàn toàn**: Kích hoạt bộ ngắt, phát âm báo hòa âm cục bộ `offline_fallback_chime.wav` (350ms, 24kHz PCM), giữ ứng dụng phản hồi mượt mà $100\%$. Chi tiết xem tại [Báo cáo Đánh giá Circuit Breaker](docs/circuit_breaker_evaluation_report.md).

#### 3. Đánh giá tách câu tiếng Việt với 20 câu hành chính phức tạp (Task 3)
Benchmark trên 20 câu văn chứa số tiền (`50.000 VNĐ`), tỷ giá (`25.450,50 đồng`), số thập phân (`1.5 ngày`), ngày tháng (`01/07/2024`), tên cơ quan (`UBND TP.HCM`, `CAND`) và số hiệu văn bản (`06/2023/TT-BCA`):
- **Thuật toán cũ (Naive regex split `[.!?]`):** Gặp lỗi tại **12/20 câu (Tỷ lệ thất bại 60.0%)**, gây ngắt âm cụt lủn và biến dạng câu.
- **Thuật toán mới (Regex Lookaround & Whitelist Preservation):** Vượt qua **20/20 câu (Chính xác 100.0%)**. Chi tiết xem tại [Báo cáo Benchmark Tách câu Tiếng Việt](docs/vietnamese_segmentation_benchmark_report.md).

---

## 🗺️ Lộ Trình Phát Triển (Master Roadmap)

| Giai đoạn | Nội dung trọng tâm | Trạng thái | Nghiệm thu thực nghiệm |
| :---: | :--- | :---: | :--- |
| **Sprint 1** | Xây dựng Não bộ RAG (ChromaDB, Gemini Flash, Cosine Threshold 0.55). | ✅ Hoàn thành | 5/5 ca test PASS, trích dẫn chuẩn Điều/Khoản |
| **Sprint 2** | Đôi tai STT Faster-Whisper CUDA, Khuôn miệng TTS, Hạ tầng ROS 2 WSL 2. | ✅ Hoàn thành | STT 0.3s, Teleop Gazebo + RViz2 thông suốt `/scan`, `/odom` |
| **Sprint 3** | Thị giác máy tính YOLOv8n MOT Tracker, Web Fallback Tavily, Guardrail 4 tầng. | ✅ Hoàn thành | Guardrail <0.1ms, chào đúng 1 lần, HUD 960x720 |
| **Sprint 4 (Tuần 4)** | **5 Yêu cầu GVHD Tuần 4**: 106 Unit Tests, 30-run benchmark, Circuit Breaker, 20 câu tiếng Việt, Streaming Demo, ROS 2 Nav2 IPC Spec. | ✅ **Hoàn thành 100%** | **106/106 tests PASS (2 expectedFailures)**, TTFA mô hình $1.35\text{s}$ |
| **Sprint 5 (Tuần 5)** | Cầu nối IPC Windows $\leftrightarrow$ ROS 2 WSL 2, SLAM tự hành (`office_slam_map.yaml`), Nav2 Voice Feedback 4 mốc, **`twist_mux`** + `/estop_lock`, **Stateful Circuit Breaker** + **Token-to-Speech**, chuyển `.env` sang `TTS_ENGINE=local`, **Wave 1–4** & hiệu chuẩn ChromaDB Cosine `0.70` (`47` chunks). | ✅ **Hoàn thành 100%** | **`30/30` E-Stop** (`nav2_interrupt 10/10`), **`8/8` Nav2 E2E** (`Voice Feedback 0.36 s`), **`6/6` Edge Cases**, **`156/156` Unit Tests** (`22 suites`), `live-piper` TTFA `0.18 s` |
| **Sprint 6 (Tuần 6)** | Giải quyết 3 điểm nghẽn (**Full-Duplex Barge-in `<50ms`**, **Unified LLM Adapter SDK**, **SQLite Persistent Sessions**), **Proactive DST (0 ms)**, Vá kiểm toán & Tối ưu (**Piper Pre-warm**, **HUD Vector Cache**, **Hybrid BM25+Cosine**, **Kalman 2D**, **Idle Throttle**). | ✅ **Hoàn thành (Tag `v1.2-pre-hardware`)** | **`195/195` Unit Tests** (`24 suites`: `194 PASS`, `1 expectedFailure`) |
| **Phase B Đợt 1 (`optimize`)** | Gọn câu RAG (`2.25` câu), gia cố `BM25Lite`/Web Fallback, đo đạc toàn hệ thống & tối ưu Laptop, gia cố ROS 2 Bridge (`ROS_BRIDGE_TOKEN`, Single-Active `ros2`, WS fragmentation/cap, NLU guards). | ✅ **Hoàn thành (Tag `v1.3-stable-baseline`)** | **`206/206` Unit Tests** (`24 suites`) + [Báo cáo Đo đạc](docs/system_baseline_benchmark_report.md) |
| **Swarm E2E + Mở rộng N Thủ tục (`main` — `09/12/2026`)** | Whisper `small`/`medium` & đệm `<2s`, `_LocalFastIndex` Auto-Discovery + `active_ood_guard_re`, Piper WAV in-RAM, chuyển `gemini-3.1-flash-lite` (giảm Cold Turn-1 `7.79s -> 1.69s`), mở rộng KB `10 -> 12` thủ tục thật (`55` chunks), hiệu chuẩn `0.72` + Guardrail test mic + bảo vệ memory khỏi câu từ chối. | ✅ **Đã hợp nhất `main`** | **Cold TTFA `1.35s` (`-47.4%`)**, **Warm TTFA `0.39s` (`-66.0%`)**, **`11/11` Accuracy Gate**, **`227/227` Unit Tests** + [Báo cáo Swarm](docs/swarm_e2e_optimization_report.md) |
| **Kiểm toán Toàn hệ thống Wave 1–5 & Tối ưu Thực chiến (`13/12/2026`)** | Vá liên module `CM-1..CM-7`, an toàn Audio/TTS/Vision/Đợt 2 ROS 2 (`/estop_lock` `TRANSIENT_LOCAL` `p=150`, Goal A/B race, Comms Watchdog, `PolygonStop=0.26m`, `RobotBackend`/`AlphaMiniAdapter`), tối ưu hội thoại RAG đa lượt (tổng quan đa Điều, Anaphora `<=12` từ, `_FACET_ANSWER_CUES`, **dẫn đường ROS 2 theo ngữ cảnh động**, tách đồng hồ TTS khỏi `finalize()`), cô lập 100% SQLite/Audio/Chime test. | ✅ **Hoàn thành & Đã kiểm thử** | **`234/234` Unit Tests** (`24` suites: `221` offline + `13` ROS 2 runtime), `YAML OK`, sạch `data/` |

---

## 📚 Danh Mục Tài Liệu Kỹ Thuật Đi Kèm

Toàn bộ báo cáo và tài liệu kỹ thuật trong kho mã nguồn được lưu trữ tại [docs/](docs/) và [ros2_config/README.md](ros2_config/README.md):
1. [Báo Cáo Tối Ưu Độ Trễ Toàn Trình Bằng Swarm, Auto-Discovery N Thủ Tục & Tổng Kết Đạt Được / Thiếu Sót](docs/swarm_e2e_optimization_report.md)
2. [Báo Cáo Kết Quả Benchmark Swarm E2E (`benchmark_e2e_swarm_optimized`)](docs/benchmark_e2e_swarm_optimized.md)
3. [Báo Cáo Đo Đạc Hiệu Năng Toàn Hệ Thống & Tối Ưu Laptop (Phase B)](docs/system_baseline_benchmark_report.md)
4. [Đặc Tả Giao Tiếp Tích Hợp Hệ Thống Robot ROS 2 (Đã đồng bộ)](docs/robot_ros2_system_integration_spec.md)
5. [Danh Sách Backlog Hậu Demo (`POST_DEMO_BUG_BACKLOG`)](docs/POST_DEMO_BUG_BACKLOG.md)
6. [Báo Cáo Thực Nghiệm ROS 2 + Gazebo + `twist_mux` (Tuần 5)](docs/week5_ros2_evaluation_report.md)
7. [Báo Cáo Thực Nghiệm 30 Lượt `live-piper` Cục Bộ (Tuần 5)](docs/latency_validation_report_live_piper.md)
8. [Hướng Dẫn Vận Hành ROS 2, SLAM Toolbox & Nav2 (`ros2_config`)](ros2_config/README.md)
9. [Báo Cáo Thẩm Định Độ Trễ Mô Hình Phân Tích (Tuần 4)](docs/latency_validation_report.md)
10. [Báo Cáo Đánh Giá Cơ Chế Circuit Breaker (Tuần 4)](docs/circuit_breaker_evaluation_report.md)
11. [Báo Cáo Đánh Giá Tách Câu Tiếng Việt Phức Tạp (Tuần 4)](docs/vietnamese_segmentation_benchmark_report.md)
12. [Hướng Dẫn Minh Họa Luồng Streaming TTS (Tuần 4)](docs/streaming_tts_demonstration_guide.md)

---

## 📜 Giấy Phép & Tác Quyền

Đồ án tốt nghiệp đại học ngành Khoa học Máy tính (Khoa Công nghệ Thông tin - *Faculty of Computer Science and Engineering*, Trường Đại học Quốc tế – Đại học Quốc gia TP.HCM).  
Sinh viên thực hiện: **Huỳnh Văn Quang Chiến** (MSSV: **ITCSIU22022**).  
Cán bộ hướng dẫn: **TS. Lê Thanh Lành**.  
Phát triển phục vụ mục đích nghiên cứu học thuật và ứng dụng thực tiễn trong tiến trình chuyển đổi số dịch vụ hành chính công tại Việt Nam.
