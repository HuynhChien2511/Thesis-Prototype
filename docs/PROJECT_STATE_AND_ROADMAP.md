# 📘 BÁO CÁO TỔNG QUAN DỰ ÁN & TIẾN ĐỘ THỰC HIỆN LUẬN VĂN (PROJECT STATE & ROADMAP)

> **Cập nhật lần cuối:** 13/12/2026 (Hoàn tất Kiểm toán Wave 1–5 & Tối ưu Hội thoại / Dẫn đường Ngữ cảnh Động ROS 2: gia cố **Đợt 2 ROS 2**, dẫn đường ngữ cảnh không hard-code từ phiên/câu trả lời, tổng quan RAG đa Điều & Anaphora `<=12` từ, tách đồng hồ LLM khỏi TTS trong `finalize()`, cô lập 100% test khỏi `data/`; **`234/234` tests / 24 suites** [`233 pass, 1 expected failure`])  
> **Người thực hiện:** Huỳnh Văn Quang Chiến  
> **Giảng viên hướng dẫn:** TS. Lê Thanh Lành  
> **Đề tài chính thức đăng ký:**  
> *"Design and Implementation of an Autonomous Mobile AI Assistant Robot Using ROS 2, SLAM, and Large Language Models"*

---

## 📌 MỤC LỤC
1. [Thông tin Đề tài & Lịch sử Báo cáo](#1-thông-tin-đề-tài--lịch-sử-báo-cáo)
2. [Phân hệ 1: AI Assistant & Adaptive RAG (Windows Prototype)](#2-phân-hệ-1-ai-assistant--adaptive-rag-windows-prototype)
   - [Cấu trúc Thư mục Nâng cấp](#cấu-trúc-thư-mục-nâng-cấp)
   - [Chi tiết Triển khai Hướng 2: 4 Giai đoạn](#chi-tiết-triển-khai-hướng-2-4-giai-đoạn-hoàn-thành)
   - [Kết quả Nghiệm thu Kiểm thử Tự động](#kết-quả-nghiệm-thu-kiểm-thử-tự-động)
3. [Phân hệ 2: Robot Autonomous Navigation (WSL 2 Ubuntu & ROS 2)](#3-phân-hệ-2-robot-autonomous-navigation-wsl-2-ubuntu--ros-2)
4. [Sổ tay Lệnh Thường Dùng (Quick Reference Sheet)](#4-sổ-tay-lệnh-thường-dùng-quick-reference-sheet)
5. [Kế hoạch & Lộ trình Phát triển Tương lai (Master Roadmap)](#5-kế-hoạch--lộ-trình-phát-triển-tương-lai-master-roadmap)
   - [5.1. Tổng kết các Hạng mục Đã Hoàn thành](#51-tổng-kết-các-hạng-mục-đã-hoàn-thành-toàn-diện-completed-milestones)
   - [5.2. Bảng Phân tích 7 Điểm nghẽn Kiến trúc](#52-bảng-phân-tích-7-điểm-nghẽn-kiến-trúc--kế-hoạch-giải-quyết-architectural-bottlenecks)
   - [5.3. Kế hoạch Ưu tiên Tuần 4 theo Chỉ đạo GVHD](#-giai-đoạn-1-sprint-4-tuần-4---trọng-tâm-ưu-tiên-theo-chỉ-đạo-gvhd-ts-lê-thanh-lành)

---

## 1. THÔNG TIN ĐỀ TÀI & LỊCH SỬ BÁO CÁO

- **Tên đề tài tiếng Anh:** *Design and Implementation of an Autonomous Mobile AI Assistant Robot Using ROS 2, SLAM, and Large Language Models*
- **Tên đề tài tiếng Việt:** *Thiết kế và Hiện thực Robot Trợ lý Di động Tự hành Ứng dụng ROS 2, SLAM và Mô hình Ngôn ngữ Lớn*
- **Tiến độ báo cáo & Phản hồi từ Giảng viên Hướng dẫn:**
  - **Báo cáo Tuần 1 (Sprint 1):** Đã hoàn thành và nộp slide vào Thứ 4 (21/10/2026) theo file [`weekly report w1 Huynh Van Quang Chien.pptx`](file:///d:/Thesis/weekly%20report%20w1%20Huynh%20Van%20Quang%20Chien.pptx).
  - **Báo cáo Tuần 2 (Sprint 2):** Đã hoàn thành và nộp slide vào Thứ 4 (28/10/2026) theo file [`weekly report w2 Huynh Van Quang Chien.pptx`](file:///d:/Thesis/weekly%20report%20w2%20Huynh%20Van%20Quang%20Chien.pptx).
  - **Báo cáo Tuần 3 (Sprint 3 / Hướng 2):** Đã hoàn thành và nộp slide vào Chủ Nhật (08/11/2026) theo file [`weekly report w3 Huynh Van Quang Chien.pptx`](file:///d:/Thesis/weekly%20report%20w3%20Huynh%20Van%20Quang%20Chien.pptx).
  - **Báo cáo Tuần 4 (Sprint 4):** Đã hoàn thành và nộp báo cáo [`WEEK_4_PROGRESS_REPORT.md`](file:///d:/Thesis/reports/WEEK_4_PROGRESS_REPORT.md) cùng bộ benchmark TTFA, Circuit Breaker, tách câu 20 câu tiếng Việt và đặc tả IPC Bridge.
  - **Phản hồi Tuần 4 & Yêu cầu Tuần 5 từ GVHD (TS. Lê Thanh Lành):**
    - Ghi nhận tích cực các kết quả Tuần 4 về Streaming TTS, Circuit Breaker, tách câu tiếng Việt và đặc tả ROS 2.
    - *5 Nhiệm vụ thực thi & thẩm định thực nghiệm Tuần 5:* (1) Giao tiếp Windows AI $\leftrightarrow$ ROS 2 WSL 2; (2) Môi trường Gazebo + SLAM Toolbox & sinh bản đồ 2D; (3) Tích hợp khẩu lệnh + Nav2 tự hành $\ge 3$ mốc + Voice Feedback; (4) Đánh giá phanh khẩn cấp $\ge 30$ thử nghiệm thực tế (thời gian dừng & tỷ lệ thành công); (5) Đo hiệu năng toàn trình (Voice-to-Motion latency, tỷ lệ thành công, responsiveness, failure cases) & quay video demo khép kín.

---

## 2. PHÂN HỆ 1: AI ASSISTANT & ADAPTIVE RAG (WINDOWS PROTOTYPE)

Toàn bộ mã nguồn nằm tại thư mục [`d:\Thesis\prototype`](file:///d:/Thesis/prototype).

### Cấu trúc Thư mục Nâng cấp

```
prototype/
├── data/                    # Tài liệu hành chính nội bộ (.txt, .pdf)
├── vector_db/               # Cơ sở dữ liệu Vector SQLite (khoảng cách Cosine)
├── src/
│   ├── config.py            # Quản lý tham số tập trung (.env, đường dẫn, threshold=0.72, get_llm_adapter)
│   ├── llm_adapter.py       # [SPRINT 6] Adapter hợp nhất LLM & Multimodal Vision SDK
│   ├── pipeline.py          # Pipeline tích hợp toàn trình (Token-to-Speech + Barge-in + Vision + ROS 2)
│   ├── audio/
│   │   ├── recorder.py      # Thu âm mic tự động ngắt theo ngưỡng im lặng (VAD)
│   │   ├── stt.py           # Nhận dạng giọng nói (Faster-Whisper local)
│   │   ├── tts.py           # Token-to-Speech Streaming (`speak_from_token_stream`) + Stateful Circuit Breaker (CLOSED/OPEN/HALF_OPEN)
│   │   ├── local_tts.py     # [SPRINT 4] Động cơ Local Offline TTS (Piper ONNX VITS + Windows SAPI5 + Chime)
│   │   └── text_normalizer.py # Chuẩn hóa văn bản, đọc số tiền, ngày tháng, tẩy URL khi đọc
│   ├── rag/
│   │   ├── ingest.py        # Băm Điều/Khoản kèm Contextual Header Prepension (`[THỦ TỤC: ...]`) & nhúng ChromaDB
│   │   ├── retriever.py     # Truy xuất tài liệu + query_stream() (`chain.stream`) + Gemini Flash-Lite (`gemini-3.1-flash-lite`)
│   │   ├── guardrail.py     # Hàng rào An toàn, Lọc rác âm thanh, Tán gẫu & Lạc đề (< 0.1ms)
│   │   └── web_search.py    # Fallback tìm kiếm web qua Tavily AI API thuần requests
│   ├── vision/              # Module Thị giác Máy tính & Nhận diện
│   │   ├── camera.py        # Luồng đọc camera thời gian thực không trễ (Zero-lag thread)
│   │   ├── detector.py      # Bộ nhận diện YOLOv8n (53 FPS, phát hiện người, vật thể)
│   │   ├── tracker.py       # Bộ theo dõi đa đối tượng thuần Python (kèm bù trừ omega_z /odom)
│   │   ├── visual_context.py# Quản lý ngữ cảnh thị giác & Multimodal VQA với Gemini Vision
│   │   └── hud_renderer.py  # Kết xuất giao diện Developer Telemetry HUD OpenCV 960x720
│   └── ros/                 # [SPRINT 5] Cầu nối IPC Windows AI <-> Ubuntu WSL 2 ROS 2
│       ├── protocol.py      # Hợp đồng dữ liệu stdlib, 4 Semantic Waypoints & slug tiếng Việt
│       ├── ws_client.py     # WebSocket Client RFC 6455 thuần stdlib + dò IP WSL 2 NAT
│       ├── bridge_server.py # aiohttp.web REST + WebSocket Server (Port 8765)
│       ├── bridge_client.py # RobotIntentParser, RobotBackend (ROS2BridgeBackend/AlphaMiniAdapter) & ROSBridgeMonitor
│       └── ros2_bridge_node.py # Node ROS 2 (TRANSIENT_LOCAL /estop_lock, Comms Watchdog, auto_init_pose=False)
├── ros2_config/             # [SPRINT 5] Cấu hình SLAM Toolbox, Nav2, Launch & Maps
│   ├── config/              # slam_toolbox_online_async.yaml & nav2_waffle_params.yaml
│   ├── launch/              # robot_slam_mapping.launch.py & robot_nav2_navigation.launch.py
│   ├── maps/                # Bản đồ office_slam_map.yaml/.pgm vừa quét & ảnh preview
│   └── scripts/             # auto_slam_explorer.py (quét SLAM tự hành, lọc 0.0, Ctrl+C an toàn)
├── tests/                   # 24 Bộ kiểm thử tự động unittest (234 Tests)
│   ├── test_text_normalizer.py # 8 ca test: Chuẩn hóa số tiền VNĐ, ngày tháng, URL, viết tắt
│   ├── test_tracker_mot.py  # 10 ca test: MOT IoU Tracker (=1/3), TTL chào, ẩn ghost (>2), bù omega_z
│   ├── test_guardrail.py    # 8 ca test: Lọc rác, chửi thề, tán gẫu, lạc đề, Prompt Injection (<0.02ms)
│   ├── test_pipeline_guardrail.py # 6 ca test: Tích hợp Pipeline + Guardrail (cô lập vector_db/env, giữ slot khi đổi thủ tục)
│   ├── test_knowledge_extended.py # 6 ca test: CSDL 12 thủ tục, trích xuất slot 12/12, gọi RAG.query()
│   ├── test_visual_context.py # 7 ca test: Phân loại câu hỏi VQA thị giác, pause/resume chào, Gemini Vision 503
│   ├── test_multiturn_dialogue.py # 9 ca test: Bộ nhớ 2 tầng, bảo toàn nhóm thủ tục, AWAITING_CLARIFICATION & flush
│   ├── test_clarification.py # 7 ca test: Bộ lọc mơ hồ 2 lớp, Rule of Three, tái cấu trúc truy vấn
│   ├── test_streaming_tts.py # 10 ca test: Tách câu regex, Token-to-Speech stream, Circuit Breaker & Chime fallback
│   ├── test_direction2_integration.py # 7 ca test: Tích hợp Hướng 2 + Token-to-Speech & Open Circuit
│   ├── test_circuit_breaker_conditions.py # 6 ca test: Mock edge_tts.Communicate, lag 9.3s, _now_monotonic()
│   ├── test_vietnamese_segmentation_benchmark.py # 2 ca test: Benchmark 20 câu tiếng Việt + ca biên
│   ├── test_audio_recorder_stt.py # 17 ca test: Peak normalization, đệm ngắn, record_until_event, Whisper STT, beam/lock/warm_up
│   ├── test_ros2_ipc_bridge.py # 8 ca test: Giao thức ROS 2 IPC, Goal Pose, /cmd_vel E-Stop, /odom
│   ├── test_rag_advanced.py # 13 ca test: Lọc nhiễu, Contextual Header + dòng 2, Cosine, query_stream(), Web Fallback
│   ├── test_negative_and_stress.py # 7 ca test (1 xfail): Prompt Injection thuần, Stress 5.280 ký tự, NaN/Inf, Barge-in PASS
│   ├── test_local_tts.py    # 9 ca test: Piper ONNX, WAV Cache, SAPI5, Chime fallback trong TemporaryDirectory
│   ├── test_ros2_bridge_runtime.py # 13 ca test: Runtime E2E WS <50ms, Token Auth, Single-ros2, Fragment/WSL/NLU guards
│   ├── test_benchmark_week5_report.py # 4 ca test: Thống kê, request_id, map_xy & báo cáo Tuần 5
│   ├── test_ros2_bridge_node.py # 7 ca test: Node ROS 2 (stub rclpy) E-Stop 100Hz, twist_mux, cancel goal, watchdog
│   ├── test_startup_resilience.py # 10 ca test: Chống sập lúc khởi động & cleanup boot_pool khi khởi tạo lỗi
│   ├── test_web_search_rag.py # 13 ca test: TavilyWebSearch, BM25/Anaphora/Web Fallback hardening, RAG 3-tier Cache & warm_up
│   ├── test_pipeline_and_vision_modules.py # 11 ca test: Chọn làm rõ '1', VQA/ROS/cleanup, Detector, HUD, Camera, WS, AutoSLAM
│   └── test_sprint6_enhancements.py # 34 ca test: UnifiedLLMAdapter, SQLite WAL, Proactive DST, Barge-in <50ms, 12 thủ tục, Kalman 2D, vá lỗi 13/12
├── benchmark_e2e_swarm.py   # [SWARM E2E] Đo E2E Cold/Warm TTFA + Accuracy Gate (11 tiêu chí)
├── benchmark_system_baseline.py # [PHASE B] Đo đạc toàn hệ thống trước & sau tối ưu trên laptop
├── plot_system_baseline.py  # [PHASE B] Sinh 4 biểu đồ PNG Baseline/Pareto/Before-After tại docs/
├── benchmark_week5_ros2.py  # [SPRINT 5] Thực nghiệm tự động >=30 E-Stop, Nav2 E2E & Edge Cases
├── benchmark_week5_report.py# [SPRINT 5] Xuất CSV, vẽ đồ thị Matplotlib & Markdown Report Tuần 5
├── dev_mode.py              # Dashboard Telemetry HUD 960x720 & Phím tắt thử nghiệm
├── main.py                  # Vòng lặp đàm thoại đa phương thức ([1..6] + [0], --mode ptt/vad/text/auto/receptionist/dev)
└── requirements.txt         # Thư viện phụ thuộc
```

### Chi tiết Triển khai Hướng 2: 4 Giai đoạn (Hoàn thành)

#### Giai đoạn 1: Bộ nhớ Hội thoại Đa lượt 2 Tầng (2-Tier Memory Dialogue Manager)
- **Thiết kế 2 Tầng (2-Tier):**
  - **Tầng 1 - Khe thông tin cố định (Pinned Session Slots):** Lưu giữ các thực thể cốt lõi (`current_procedure`, `target_citizen`, `action_type`, `custom_attributes`) xuyên suốt toàn bộ phiên giao dịch. Không bao giờ bị trôi khi trò chuyện dài. Khi đổi thủ tục (ví dụ từ *Căn cước* sang *Đăng ký xe*), các slot phụ thuộc được tự động dọn sạch để tránh ô nhiễm ngữ cảnh.
  - **Tầng 2 - Bộ đệm trượt 3–5 lượt (Sliding Window History):** Lưu trữ 3–5 lượt hỏi - đáp gần nhất để giải quyết các câu hỏi nối tiếp và hiện tượng tỉnh lược/đại từ thay thế (*"Thế hết bao nhiêu tiền?"*, *"Làm ở đâu?"*, *"Mất mấy ngày?"*).
- **Gắn kết Định danh Thị giác (Track ID Binding):** Toàn bộ trạng thái phiên đàm thoại được gắn chặt với `Track ID` của người đang đứng trước camera.
- **Tự động làm sạch phiên (Session Auto-Flush):** Khi công dân rời khỏi khung hình camera vượt quá ngưỡng `max_missing_frames = 90` khung hình trong `PersonTracker` (cộng với `DialogueManager.session_timeout_sec = 300.0s`), `flush_inactive_sessions()` tự động giải phóng phiên hội thoại an toàn, sẵn sàng đón tiếp công dân tiếp theo mà không bị lẫn lộn dữ liệu cá nhân.

#### Giai đoạn 2: Bộ lọc Mơ hồ 2 Lớp & Triết lý Voice UI "Rule of Three"
- **Bộ lọc Mơ hồ 2 Lớp (2-Layer Ambiguity Filter):**
  - **Lớp 1 - Fast Rule Gate (<0.1ms):** Sử dụng máy trạng thái Regex quét các câu hỏi mơ hồ kinh điển (*"thủ tục cần gì"*, *"chi phí thế nào"*, *"làm giấy tờ"*) khi chưa xác định được tên thủ tục. Lập tức kích hoạt chế độ làm rõ mà không tốn chi phí gọi Vector DB hay LLM.
  - **Lớp 2 - Vector Entropy Divergence:** Khi câu hỏi chạm ngưỡng khoảng cách vector giữa 2 tài liệu pháp luật khác nhau với sai khác cực nhỏ ($\Delta \text{score} < 0.08$), hệ thống nhận diện đây là sự phân vân giữa các loại thủ tục (ví dụ: *Cấp mới* vs *Cấp đổi* Căn cước).
- **Triết lý Voice UI "Rule of Three":** Hạn chế tối đa việc liệt kê danh sách dài khiến người nghe quá tải âm thanh; chỉ đưa ra từ 2 đến 3 lựa chọn tập trung, rõ ràng nhất.
- **Tái cấu trúc truy vấn (Query Reconstruction):** Khi người dân phản hồi câu làm rõ (ví dụ: *"loại dưới 14 tuổi"*), hệ thống tự động ghép với slot đã ghim thành truy vấn đầy đủ (*"Làm thẻ căn cước cho trẻ em dưới 14 tuổi"*), gửi đến RAG để trả về câu trả lời chính xác 100%.

#### Giai đoạn 3: Sentence-Boundary Streaming TTS & Ngắt cứng Circuit Breaker
- **Sentence-Boundary Streaming TTS (<1.5s TTFA):**
  - Thay vì đợi LLM sinh xong toàn bộ đoạn văn bản 3–5 giây rồi mới tổng hợp giọng nói, hệ thống áp dụng kỹ thuật bóc tách theo ranh giới câu (Sentence-Boundary Splitting).
  - Ngay khi câu đầu tiên hoàn thành (chấm, hỏi, chấm than), câu này lập tức được đưa vào hàng đợi `tts_queue` và luồng ngầm `Synthesis Worker` tạo file âm thanh ngay lập tức.
  - **Thời gian cất lời đầu tiên (Time-to-First-Audio - TTFA):** Giảm ngoạn mục từ **$4.5\text{ s}$** xuống chỉ còn **$1.1\text{ -- }1.4\text{ s}$**, triệt tiêu cảm giác ngắt quãng khó chịu của người dân.
- **Bảo vệ Định dạng Văn bản:** Sử dụng regex Lookbehind/Lookahead thông minh bảo vệ tuyệt đối các dấu chấm trong số tiền (`50.000 VNĐ`), số thập phân (`1.5 ngày`) và ngày tháng (`01/07/2024`).
- **Cơ chế Ngắt cứng Circuit Breaker:** Đặt ngưỡng timeout nghiêm ngặt **$4.5\text{ s}$** kèm tối đa 2 lần thử lại cho kết nối WebSocket Edge-TTS, loại bỏ hoàn toàn nguy cơ treo luồng giao tiếp khi gặp sự cố mạng chập chờn.

#### Giai đoạn 4: Developer Telemetry HUD & Chế độ Dev Mode
- **Bảng điều khiển Telemetry HUD (`dev_mode.py`):**
  - Cửa sổ trực quan OpenCV 960x720 độ nét cao, tốc độ render $45\text{ -- }53\text{ FPS}$.
  - Hiển thị đầy đủ thông số đo đạc thời gian thực: FPS, Audio/STT latency, Dialogue & RAG latency, Streaming TTFA, Total Pipeline latency.
  - Hiển thị trạng thái máy đàm thoại: `LISTENING`, `THINKING`, `SPEAKING`, và đặc biệt là huy hiệu màu cam nổi bật `CLARIFYING (Rule-of-3)`.
  - Hiển thị định danh người dùng `Track ID`, số lượt hội thoại `Turn #N`, và thủ tục đang ghim `Pinned: [Tên thủ tục]`.
- **Hệ thống Phím tắt Thử nghiệm Tức thời (Hotkeys):**
  - `Space`: Nhấn để kích hoạt thu âm giọng nói Push-to-Talk (`mic`).
  - `1 - 6` (hoặc `a - f`): Bơm trực tiếp 6 kịch bản demo (`1/a`: Căn cước RAG, `2/b`: Visa Web Fallback, `3/c`: Tán gẫu Guardrail, `4/d`: Thị giác VQA, `5/e`: Thời tiết Web Search, `6/f`: Mơ hồ Rule of Three).
  - `L`: Bật chế độ Lễ tân chào hỏi (`receptionist`).
  - `P`: Tạm dừng / Tiếp tục lời chào chủ động (`pause_greeting`).
  - `Q` / `ESC`: Thoát ứng dụng an toàn (`pipeline.cleanup()`).
- **Khởi chạy linh hoạt:** Mở trực tiếp qua `python dev_mode.py`, hoặc từ Menu chính `python main.py` (`[6]`) / cờ dòng lệnh `python main.py --mode dev` (nhận `[Space]` Space-toggle không đụng `stdin` nhờ `record_until_event`, và bắt nút đóng `[X]` qua `WND_PROP_VISIBLE`).

### Kết quả Nghiệm thu Kiểm thử Tự động Toàn diện

Toàn bộ **234/234 ca kiểm thử tự động** (`24 suites`) qua công cụ `unittest` đều vượt qua (**`233 pass, 1 expected failure`**; gồm `23` bộ test offline chạy trong sandbox [`221 tests` — `220 pass, 1 expected failure`] + `test_ros2_bridge_runtime` chạy ngoài sandbox [`13 tests`]):
1. [`tests/test_text_normalizer.py`](file:///d:/Thesis/prototype/tests/test_text_normalizer.py): **8/8 tests PASS** (Chuẩn hóa số tiền VNĐ, link Markdown `[name](url)`, hộp cảnh báo Internet đầy đủ, năm/tháng, `"v.v."`, ký tự đặc biệt).
2. [`tests/test_tracker_mot.py`](file:///d:/Thesis/prototype/tests/test_tracker_mot.py): **10/10 tests PASS** (Thuật toán IoU `1/3`, chống gán trùng ID, TTL chào, ẩn ghost track `missing_frames > 2`, giữ biên bbox khi bù $\omega_z$).
3. [`tests/test_guardrail.py`](file:///d:/Thesis/prototype/tests/test_guardrail.py): **8/8 tests PASS** (Lọc rác âm thanh & biến thể test mic `"alo alo 123456"`, chửi thề không chặn `"đc"`/`"100000"`, Persona chit-chat, ngoài phạm vi, Prompt Injection & `< 0.02ms`).
4. [`tests/test_pipeline_guardrail.py`](file:///d:/Thesis/prototype/tests/test_pipeline_guardrail.py): **6/6 tests PASS** (Tích hợp Pipeline + Guardrail cô lập khỏi `vector_db`/`.env`: bypass RAG khi gặp chitchat/deflect/noise/profanity, chuyển tiếp hợp lệ sang RAG, bảo vệ `session.turns` & Pinned Slots khỏi câu từ chối/chưa rõ).
5. [`tests/test_knowledge_extended.py`](file:///d:/Thesis/prototype/tests/test_knowledge_extended.py): **6/6 tests PASS** (CSDL mở rộng 12 thủ tục, trích xuất slot 12/12, gọi `AdministrativeRAG.query()` anaphora & lọc nhiễu ngưỡng).
6. [`tests/test_visual_context.py`](file:///d:/Thesis/prototype/tests/test_visual_context.py): **7/7 tests PASS** (Phát hiện VQA, cận biên không giả dương, pause/resume greeting, xử lý lỗi Gemini Vision 503).
7. [`tests/test_multiturn_dialogue.py`](file:///d:/Thesis/prototype/tests/test_multiturn_dialogue.py): **9/9 tests PASS** (Slot ghim, `pin_procedure_if_empty`, chuẩn hóa động nhóm thủ tục, đại từ thay thế, `AWAITING_CLARIFICATION`, Auto-Flush).
8. [`tests/test_clarification.py`](file:///d:/Thesis/prototype/tests/test_clarification.py): **7/7 tests PASS** (Fast Rule Gate, Auto-Discovery thực thể mới, polysemous procedures, Rule of Three, tái cấu trúc truy vấn, Vector Entropy động).
9. [`tests/test_streaming_tts.py`](file:///d:/Thesis/prototype/tests/test_streaming_tts.py): **10/10 tests PASS** (Tách câu regex, bảo toàn số tiền/thập phân `"50,000"`, `iter_stream_sentences()`, `speak_from_token_stream()`, Token-to-Speech FIFO, Circuit Breaker & Chime fallback).
10. [`tests/test_direction2_integration.py`](file:///d:/Thesis/prototype/tests/test_direction2_integration.py): **7/7 tests PASS** (Tích hợp STT -> Clarification Gate [gồm high-score 0.78 không hỏi thừa] -> `AdministrativeRAG.query()` -> Token-to-Speech & Stateful Circuit Breaker).
11. [`tests/test_circuit_breaker_conditions.py`](file:///d:/Thesis/prototype/tests/test_circuit_breaker_conditions.py): **6/6 tests PASS** (Mock `edge_tts.Communicate`, mạng lag trần 9.3s, streaming Chime offline, đồng hồ `_now_monotonic()` chuyển trạng thái `CLOSED → OPEN → HALF_OPEN → CLOSED`, log `TimeoutError`).
12. [`tests/test_vietnamese_segmentation_benchmark.py`](file:///d:/Thesis/prototype/tests/test_vietnamese_segmentation_benchmark.py): **2/2 tests PASS** (Benchmark 20 câu hành chính công đạt 20/20 + kiểm tra ca biên chuỗi rỗng/khoảng trắng `"   "`, đa số thập phân, chấm lửng).
13. [`tests/test_audio_recorder_stt.py`](file:///d:/Thesis/prototype/tests/test_audio_recorder_stt.py): **17/17 tests PASS** (Peak normalization, padding ngắn `1.35s`, `record_until_event()`, WAV fast decode, Whisper STT `beam=3`/lock/`warm_up`).
14. [`tests/test_ros2_ipc_bridge.py`](file:///d:/Thesis/prototype/tests/test_ros2_ipc_bridge.py): **8/8 tests PASS** (Cầu nối điều hướng NavigateToPose, phanh khẩn cấp, waypoint lookup).
15. [`tests/test_rag_advanced.py`](file:///d:/Thesis/prototype/tests/test_rag_advanced.py): **13/13 tests PASS** (Lọc nhiễu ngưỡng, Contextual Header + dòng 2, Cosine, `query_stream()`, Auto-Discovery `_LocalFastIndex` + OOD động, Web Fallback).
16. [`tests/test_negative_and_stress.py`](file:///d:/Thesis/prototype/tests/test_negative_and_stress.py): **7/7 tests PASS / 1 xfail** (Prompt Injection thuần, Stress 5.280 ký tự kèm `normalize_for_tts` & `split_sentences`, `NaN`/`Inf` audio, Barge-in `<50ms` PASS, Điểm nghẽn 4 qua `VoiceAgentPipeline`).
17. [`tests/test_local_tts.py`](file:///d:/Thesis/prototype/tests/test_local_tts.py): **9/9 tests PASS** (Mô hình Piper ONNX VITS tiếng Việt, Windows SAPI5, Harmonic Chime, chuyển mạch Hybrid qua `edge_tts.Communicate`, WAV cache trong `TemporaryDirectory`).
18. [`tests/test_ros2_bridge_runtime.py`](file:///d:/Thesis/prototype/tests/test_ros2_bridge_runtime.py): **13/13 tests PASS** (Runtime E2E WebSocket `<50ms`, Token Auth `401`, Single-`ros2`, WS fragmentation/cap, NLU guards thủ tục mở rộng, Nav2 sync).
19. [`tests/test_benchmark_week5_report.py`](file:///d:/Thesis/prototype/tests/test_benchmark_week5_report.py): **4/4 tests PASS** (Thống kê mô tả, tương quan `request_id`, `map_xy` và xuất báo cáo Tuần 5).
20. [`tests/test_ros2_bridge_node.py`](file:///d:/Thesis/prototype/tests/test_ros2_bridge_node.py): **7/7 tests PASS** (`ros2_bridge_node.py` stubbed `rclpy`: E-Stop 100 Hz, `twist_mux` + `/estop_lock`, hủy goal đang bay, cô lập `goal_id`, non-blocking `server_is_ready()`).
21. [`tests/test_web_search_rag.py`](file:///d:/Thesis/prototype/tests/test_web_search_rag.py): **13/13 tests PASS** (`TavilyWebSearch`, `BM25Lite`/Anaphora/bỏ cảnh báo Internet khi Web Fallback hỏi lại, RAG 3-tier Cache & `warm_up()`).
22. [`tests/test_pipeline_and_vision_modules.py`](file:///d:/Thesis/prototype/tests/test_pipeline_and_vision_modules.py): **11/11 tests PASS** (`VoiceAgentPipeline` chọn làm rõ `"1"`, VQA/ROS/`process_audio`/`cleanup` idempotent, `ObjectDetector`, `DevHUDVisualizer` `None`-safe, `VideoCaptureThread`, `ws_client`, `auto_slam_explorer` `free_thresh=0.19`/`-inf`).
23. [`tests/test_startup_resilience.py`](file:///d:/Thesis/prototype/tests/test_startup_resilience.py): **10/10 tests PASS** (Chống fatal khi khởi động mic/STT/YOLO/Vision/ROS/SQLite/HUD & cleanup `boot_pool`).
24. [`tests/test_sprint6_enhancements.py`](file:///d:/Thesis/prototype/tests/test_sprint6_enhancements.py): **36/36 tests PASS** (`UnifiedLLMAdapter`, SQLite WAL, Proactive DST & HUD, Barge-in `<50ms`, Audit Fixes, Kalman 2D, `RobotBackend`, 12 thủ tục, hồi quy vá lỗi 13/12, hội thoại RAG đa lượt & dẫn đường ngữ cảnh ROS 2).

---

## 3. PHÂN HỆ 2: ROBOT AUTONOMOUS NAVIGATION (WSL 2 UBUNTU & ROS 2)

Hệ thống điều hướng chạy trong môi trường ảo hóa Linux:
- **OS:** Ubuntu 26.04 LTS (Resolute Raccoon) trên WSL 2.
- **Bản phân phối ROS:** `ROS 2 Lyrical` cài tại `/opt/ros/lyrical`.
- **Không gian làm việc:** `~/ros2_ws` (sử dụng công cụ `colcon`).

### Trạng thái Cấu hình Môi trường (`~/.bashrc`):
File `~/.bashrc` của user `chien` đã được cấu hình tự động nạp mỗi khi mở terminal:
```bash
source /opt/ros/lyrical/setup.bash
source ~/ros2_ws/install/setup.bash
export TURTLEBOT3_MODEL=waffle
```

### Các gói phần mềm & Cấu hình Tuần 5 đã kiểm tra và nghiệm thu:
1. **Mô phỏng 3D:** `turtlebot3_gazebo`, `ros-lyrical-ros-gz-sim`, `ros-lyrical-ros-gz-bridge` (Gazebo 10.5.0) - đã giải quyết tương thích `TwistStamped` trên `/cmd_vel`, đo `RTF ≈ 0.285` trên WSL 2 và đồng bộ `sim_time` từ `/odom`.
2. **2D SLAM & Khám phá Tự hành:** `slam_toolbox` kèm [slam_toolbox_online_async.yaml](file:///d:/Thesis/prototype/ros2_config/config/slam_toolbox_online_async.yaml) và [auto_slam_explorer.py](file:///d:/Thesis/prototype/ros2_config/scripts/auto_slam_explorer.py) đã quét sinh thành công bản đồ [office_slam_map.yaml](file:///d:/Thesis/prototype/ros2_config/maps/office_slam_map.yaml) (`112×103 px`, `0.050 m/px`, `19.59 m²` free space).
3. **Autonomous Navigation:** Bộ `nav2` với [nav2_waffle_params.yaml](file:///d:/Thesis/prototype/ros2_config/config/nav2_waffle_params.yaml) (tự định vị AMCL `(0.0, 0.0)`, đồng bộ `FollowPath.xy_goal_tolerance: 0.25` sửa triệt để vòng lặp `0.06m`) và 4 mốc ngữ nghĩa đã xác nhận tới đích phát **Voice Feedback**.
4. **Sửa lỗi đồ họa RViz2 WSLg:** Thêm `QT_QPA_PLATFORM=xcb` trong cả 2 launch files (`robot_slam_mapping.launch.py`, `robot_nav2_navigation.launch.py`) xử lý lỗi `GLXWindow::create` của Ogre.

### Lưu ý kỹ thuật & Cách xử lý sự cố trong WSL:
- **Dọn dẹp cảnh báo `not found local_setup.bash`:**
  Nếu terminal còn sót dòng nhắc này khi `source ~/.bashrc`, chỉ cần chạy 1 lệnh xóa thư mục sót:
  ```bash
  rm -rf ~/ros2_ws/install/turtlebot3_node
  ```
- **Lỗi OpenGL Shader trên WSLg:**
  Nếu gặp cảnh báo shader `indexed_8bit_image.vert` khiến hiển thị bản đồ trên RViz2 bị chớp nháy, chạy lệnh:
  ```bash
  export LIBGL_ALWAYS_SOFTWARE=1
  # Hoặc chỉ định adapter card rời NVIDIA:
  # export MESA_D3D12_DEFAULT_ADAPTER_NAME=NVIDIA
  ```

---

## 4. SỔ TAY LỆNH THƯỜNG DÙNG (QUICK REFERENCE SHEET)

### A. Phía Windows (Phân hệ AI Assistant)
Mở PowerShell tại thư mục `d:\Thesis\prototype`:
```powershell
# 1. Kích hoạt môi trường ảo
.\.venv\Scripts\Activate.ps1

# 2. Khởi chạy Ứng dụng Chính
python main.py                        # Menu tương tác chính (6 chế độ + [0] Thoát)
python main.py --ros-server           # Bật sẵn IPC Bridge Port 8765 kết nối ROS 2
python main.py --ros-server --mode text # Test khẩu lệnh điều hướng qua bàn phím
python dev_mode.py                    # Khởi chạy chế độ Dev Mode Telemetry HUD (hoặc main.py --mode dev)
python main.py --mode receptionist    # Khởi chạy thẳng Lễ tân đón khách
python benchmark_week5_ros2.py        # Chạy Benchmark Tuần 5 (>=30 E-Stop + Nav2 E2E + Edge)

# 3. Chạy Toàn bộ 209 ca Kiểm thử Tự động Chuẩn hóa (Unittest - 24 Suites)
python -m unittest discover -s tests -v
python benchmark_system_baseline.py --prefix benchmark_system_optimized  # Đo hiệu năng toàn hệ thống Phase B
```

### B. Phía WSL Ubuntu (Phân hệ ROS 2 & Robot)
Mở terminal Ubuntu:
```bash
# 1. Khởi chạy mô phỏng thế giới ảo TurtleBot3 trong Gazebo
ros2 launch turtlebot3_gazebo turtlebot3_world.launch.py

# 2. Quét bản đồ SLAM tự hành (không cần lái tay W-A-S-D):
ros2 launch /mnt/d/Thesis/prototype/ros2_config/launch/robot_slam_mapping.launch.py
python3 /mnt/d/Thesis/prototype/ros2_config/scripts/auto_slam_explorer.py --sim-duration 50

# 3. Sau khi có office_slam_map.yaml (tắt tab SLAM trước), chạy Nav2 + Cầu nối ROS 2:
ros2 launch /mnt/d/Thesis/prototype/ros2_config/launch/robot_nav2_navigation.launch.py
python3 /mnt/d/Thesis/prototype/src/ros/ros2_bridge_node.py
```

---

## 5. KẾ HOẠCH & NHIỆM VỤ TRỌNG TÂM TIẾP THEO (NEXT MILESTONES)

```mermaid
flowchart LR
    subgraph Windows_AI["Windows 11 (AI Subsystem) - ĐÃ HOÀN TẤT"]
        direction TB
        Mic["Microphone"] --> STT["Faster-Whisper"]
        STT --> Ambig{"Clarification Gate"}
        Ambig --> Memory[("2-Tier Session Memory")]
        Memory --> Brain["Adaptive RAG & LLM"]
        Brain --> StreamTTS["Streaming TTS (TTFA < 1.5s)"]
        StreamTTS --> Speaker["Loa ngoài"]
        Brain --> Decision{"Ý định điều hướng?"}
    end

    subgraph Communication_Bridge["Cầu nối Giao tiếp (Bridge Layer) - ĐÃ TRIỂN KHAI"]
        FastAPI["aiohttp REST + RFC6455 WebSocket (Port 8765)"]
    end

    subgraph WSL_ROS2["WSL 2 Ubuntu (Robot Subsystem) - ĐÃ TÍCH HỢP"]
        direction TB
        NavGoal["Nav2 Goal Pose"] --> PathPlanner["Global / Local Planner"]
        PathPlanner --> MotorCmd["/cmd_vel (TwistStamped Gazebo)"]
        SLAM["SLAM Toolbox"] -.-> StaticMap["office_slam_map.yaml"]
    end

    Decision -- "Có: 'Dẫn tôi tới phòng A'" --> FastAPI
    FastAPI --> NavGoal
```

## 5. KẾ HOẠCH & LỘ TRÌNH PHÁT TRIỂN TƯƠNG LAI (MASTER ROADMAP)

```mermaid
flowchart TD
    subgraph Wave1["GIAI ĐOẠN 1: SPRINT 4 (TUẦN 4) - TRỌNG TÂM TRƯỚC MẮT"]
        direction TB
        W1_1["1. Kiến trúc Tri thức Động (Auto-Discovery 10 Thủ tục)"]
        W1_2["2. Contextual Header Prepension (Chống 'Lost in Chunking')"]
        W1_3["3. Quét Bản đồ Tĩnh 2D SLAM (office_slam_map.yaml & Nav2 Costmap)"]
        W1_4["4. Cầu nối IPC Bridge Layer (FastAPI / WebSocket Windows - WSL 2)"]
        W1_5["5. LLM Tool Calling (Gemini ra lệnh điều hướng robot)"]
    end

    subgraph Wave2["GIAI ĐOẠN 2: SPRINT 5 (TUẦN 5 - ĐANG TRIỂN KHAI NGÀY 3/7)"]
        direction TB
        W2_1["1. [XONG] Cầu nối IPC, SLAM/Nav2 4 mốc & Bù trừ omega_z MOT"]
        W2_2["2. [XONG] Token-to-Speech, Stateful CB, TTS_ENGINE=local & 149/149 Tests"]
        W2_3["3. [XONG WAVE 1-3] Vá 16 module lõi, Dev HUD/Tracker/Clarify & ROS 2/Nav2"]
        W2_4["4. [XONG WAVE 4] ChromaDB Cosine (47 chunks, 0.70), live-piper 0.18s & 155/155 Tests"]
    end

    subgraph Wave3["GIAI ĐOẠN 3: SPRINT 6 (TUẦN 6) - ĐÃ TRIỂN KHAI LÕI & TỐI ƯU"]
        direction TB
        W3_1["1. [XONG] Full-Duplex Barge-in &lt;50ms + Mic Monitor + HUD Spacebar + Piper Prewarm"]
        W3_2["2. [XONG] UnifiedLLMAdapter, SQLite WAL, Proactive DST &amp; Hybrid BM25+Cosine"]
        W3_3["3. [XONG] Kalman 2D Tracker, HUD Cache, Idle Throttle &amp; 179/179 Tests"]
        W3_4["4. Demo Toàn trình &amp; Đóng gói Triển khai Phần cứng (Hardware Packaging)"]
    end

    Wave1 -->|Hạ tầng Robot & Tri thức thông suốt| Wave2
    Wave2 -->|Hệ thống bền bỉ, ổn định tuyệt đối| Wave3
```

---

### 5.1. Tổng kết các Hạng mục Đã Hoàn thành Toàn diện (Completed Milestones)

1. **[ĐÃ HOÀN THÀNH] Sprint 1: Não bộ Tri thức Hành chính RAG (Internal Administrative RAG):**
   - ChromaDB Vector Store, LangChain, Gemini Flash, lọc ngưỡng tương đồng nghiêm ngặt `Threshold = 0.55` trích dẫn chính xác Điều/Khoản luật. Vượt qua 5/5 ca test ban đầu.
2. **[ĐÃ HOÀN THÀNH] Sprint 2: Đôi tai STT & Hạ tầng Robot ROS 2 trên WSL 2:**
   - Faster-Whisper Base/Medium tăng tốc trên GPU CUDA RTX 3050 ($0.28\text{ -- }0.45\text{ s}$).
   - Thiết lập thành công hạ tầng ROS 2 Lyrical trên Ubuntu WSL 2, kết nối mô phỏng 3D Gazebo, điều khiển teleop kiểm chứng thông suốt luồng LiDAR `/scan`, Odometry `/odom` và cây biến đổi tọa độ TF.
3. **[ĐÃ HOÀN THÀNH] Sprint 3 (Tuần 2): Thị giác Máy tính MOT & Hàng rào An toàn Guardrail:**
   - Luồng camera không trễ (`VideoCaptureThread`), YOLOv8n ($53\text{ FPS}$), `PersonTracker` thuần Python gán Track ID chống spam chào lặp lại.
   - Hàng rào Guardrail 4 tầng ($0.09\text{ ms}$, 22/22 ca test PASS), đối đáp persona hóm hỉnh và Adaptive Web Fallback kèm Hộp cảnh báo pháp lý.
4. **[ĐÃ HOÀN THÀNH] Sprint 3 (Tuần 3 / Hướng 2): Nâng cấp Đa lượt, Hỏi Làm rõ & Giảm Trễ Giọng nói:**
   - **Giai đoạn 1:** Bộ nhớ Hội thoại 2 Tầng (`SessionSlots` ghim thực thể cốt lõi + `SlidingWindow` 3–5 lượt), gắn kết với `Track ID` camera, tự động flush giải phóng bộ nhớ khi người dùng rời đi.
   - **Giai đoạn 2:** Bộ lọc Mơ hồ 2 Lớp (Fast Rule Gate $<0.1\text{ ms}$ + Vector Entropy Divergence), triết lý Voice UI "Rule of Three" (2–3 lựa chọn súc tích), cơ chế tự động tái cấu trúc truy vấn hoàn chỉnh.
   - **Giai đoạn 3:** Sentence-Boundary Streaming TTS giảm TTFA từ $4.50\text{ s}$ xuống **$1.15\text{ -- }1.40\text{ s}$**, regex bảo toàn số tiền / ngày tháng, Circuit Breaker ngắt cứng $4.5\text{ s}$ chống nghẽn WebSocket (triệt tiêu sự cố trễ 80s).
   - **Giai đoạn 4:** Dashboard Telemetry HUD 960x720 (`dev_mode.py`), hiển thị trực quan FPS, latency, huy hiệu CLARIFYING và phím tắt thử nghiệm nhanh. Bộ kiểm thử từ mốc Hướng 2 ban đầu đã được mở rộng qua nhiều đợt lên **149/149 ca test (22 suites)**.

---

### 5.2. Bảng Phân Tích 7 Điểm Nghẽn Kiến Trúc & Kế Hoạch Giải Quyết (Architectural Bottlenecks)

| STT | Điểm nghẽn kiến trúc | Phân hệ ảnh hưởng | Mức độ nghiêm trọng | Hiện trạng & Hướng giải quyết kỹ thuật | Giai đoạn giải quyết |
| :---: | :--- | :---: | :---: | :--- | :---: |
| **1** | **Uncoupled LLM-TTS Streaming & Stateful CB** *(Nối LLM Stream $\to$ TTS)* | Audio & RAG | 🟢 **Đã khắc phục (Tuần 5 - Ngày 2)** | Đã triển khai `AdministrativeRAG.query_stream()` (`self.chain.stream`), `iter_stream_sentences()`, `TextToSpeech.speak_from_token_stream()` trong `VoiceAgentPipeline.process_text()`, kèm Stateful Circuit Breaker (`CLOSED → OPEN → HALF_OPEN`, `TTS_CB_COOLDOWN_SEC=180s`). | **Hoàn thành (Tuần 5)** |
| **2** | **Half-Duplex Audio** *(Không ngắt lời được - No Barge-in)* | Voice UI | 🟢 **Đã khắc phục (Sprint 6)** | Đã hiện thực Full-Duplex Barge-in `< 50 ms`: `TextToSpeech.interrupt()` (100Hz + `_mixer_lock`), `AudioRecorder.start_barge_in_monitor`, ngắt Spacebar HUD (`dev_mode.py`) & `VoiceAgentPipeline.interrupt_speaking_on_barge_in()` (`test_6` **PASS**). | **Hoàn thành (Sprint 6)** |
| **3** | **Context Fragmentation** *("Lost in Chunking" văn bản luật)* | Knowledge RAG | 🟢 Đã khắc phục | Đã bổ sung `extract_document_header()` và Contextual Header Prepension (`[THỦ TỤC: ...]` + `metadata["procedure_title"]`) trong `src/rag/ingest.py`, rebuild toàn bộ 47 chunks ChromaDB và kiểm chứng qua `test_rag_advanced.py`. | **Hoàn thành (Sprint 4-5)** |
| **4** | **Tracker thuần IoU mong manh khi Robot di chuyển** | Vision & ROS 2 | 🟢 Đã vá lõi (chờ demo live) | Đã bổ sung `set_angular_velocity()` bù trừ $\omega_z$ từ `/odom` vào `PersonTracker.update()` (kiểm chứng qua `test_ros2_bridge_runtime.py`). Còn thiếu Kalman Filter cho trường hợp mất `/odom` (`test_7` xfail). | **Sprint 5–6** |
| **5** | **Bất đồng bộ SDK Gemini** *(LangChain vs Google-GenAI)* | System Core | 🟢 **Đã khắc phục (Sprint 6)** | Đã hợp nhất qua `UnifiedLLMAdapter` trong `src/llm_adapter.py` & `src/config.py`, thống nhất khóa API, `timeout=25s, max_retries=2` cho cả RAG lẫn `VisionContextManager` VQA. | **Hoàn thành (Sprint 6)** |
| **6** | **Khối trễ tuần tự Web Search** *(6s + 6s = 12s)* | Web Fallback | 🟢 Đã khắc phục (Tuần 5) | Đã giảm HTTP timeout xuống `3.5s` trong `src/rag/web_search.py`. | **Hoàn thành (Tuần 5)** |
| **7** | **Lưu trữ Session thuần RAM không bền vững** | Dialogue Core | 🟢 **Đã khắc phục (Sprint 6)** | Đã hiện thực SQLite WAL trong `src/rag/dialogue_manager.py` (`SESSION_DB_PATH` khi chạy thật, `None` cô lập test), lưu Slots/Turns/Clarification/Facets & chịu lỗi JSON hỏng. | **Hoàn thành (Sprint 6)** |
| **8** | **Tranh chấp topic `/cmd_vel` ở E-Stop cấp 2** *(phát hiện Tuần 5)* | Nav2 & ROS 2 IPC | 🟢 **Đã khắc phục (19/11/2026)** | Đã cài `ros-lyrical-twist-mux`, cấu hình `twist_mux.yaml` (`cmd_vel_nav_out` `p=10`, `/estop_lock` `p=50`, `/cmd_vel_bridge` `p=100`) và auto-routing trong `ros2_bridge_node.py`. Benchmark Vòng 2 (`19/11 08:50:34`) nâng `nav2_interrupt` từ `6/10` lên **`10/10` (`30/30` E-Stop `100%`)**. | **Hoàn thành (Tuần 5)** |

---

### 5.3. Lộ Trình Phát Triển 3 Giai Đoạn Chi Tiết (Detailed Phased Roadmap)

#### 🚀 GIAI ĐOẠN 1: SPRINT 4 (TUẦN 4) - TRỌNG TÂM ƯU TIÊN THEO CHỈ ĐẠO CỦA GVHD (TS. LÊ THANH LÀNH)
*Định hướng cốt lõi: Tuyệt đối ưu tiên thẩm định thực nghiệm định lượng (Experimental Validation) và triển khai thực tế (Actual Implementation) theo đúng 5 yêu cầu chỉ đạo từ GVHD.*

1. **Nhiệm vụ 1: Thẩm định Thực nghiệm Định lượng 30 Lượt Chạy & Biểu đồ hóa (Validate Latency Improvement):**
   - Xây dựng kịch bản đo đạc tự động thực tế tối thiểu **30 lượt chạy** cho cả 2 phương thức: Truyền thống tuần tự (Sequential Blocking) vs Streaming TTS mới.
   - Đo lường và lưu trữ chi tiết: TTFA (Time-to-First-Audio), Tổng thời gian phản hồi (Total Response Time), và Độ trễ trung bình.
   - Xuất dữ liệu ra bảng đối sánh và vẽ đồ thị trực quan (Boxplot / Bar chart phân rã latency qua Matplotlib).
   - Làm rõ cơ sở toán học của con số cải thiện: Giảm từ $4.50\text{ s}$ xuống $1.35\text{ s}$ tương đương giảm $\sim 70.0\%$; nếu đo đạc thực tế câu ngắn xuống $1.0\text{ s}$ tương đương giảm $77.8\%$.
2. **Nhiệm vụ 2: Đánh giá & Kiểm chứng Thực nghiệm Cơ chế Circuit Breaker (Evaluate Circuit Breaker):**
   - Thiết lập môi trường thử nghiệm trên 3 điều kiện mạng:
     - *Mạng bình thường (Normal Network):* Đo đạc độ trễ cơ sở không có suy hao.
     - *Mạng lag/chậm (Slow Network with Injected Delay):* Đánh giá hành vi của watchdog timer và cơ chế thử lại (tối đa 2 lần).
     - *Mất mạng hoàn toàn (Disconnected Network):* Thẩm định khả năng kích hoạt âm thanh dự phòng cục bộ (Local Audio Fallback) và bảo đảm ứng dụng không bị treo đơ.
   - Giải thích tường minh cơ chế thực thi timeout $4.5\text{ s}$ khi bật retry (mỗi lần thử tối đa 4.5s $\to$ tổng thời gian ngắt cưỡng chế tối đa 9.0s trước khi fallback). Đo đạc thời gian tự phục hồi ($< 0.05\text{ s}$).
3. **Nhiệm vụ 3: Thẩm định Bộ 20 Câu Kiểm thử Tách câu Tiếng Việt (Verify Vietnamese Text Segmentation):**
   - Xây dựng tập dữ liệu benchmark gồm ít nhất 20 câu tiếng Việt hành chính thực tế chứa: Số tiền (`50.000 đồng`, `2.500.000 VNĐ`), ngày tháng (`01/07/2024`, `15/8/2025`), số thập phân (`1.5 ngày`), và từ viết tắt hành chính (`TP.HCM`, `UBND`, `NĐ-CP`, `CCCD`, `VNeID`, `BHYT`, `GPLX`).
   - So sánh định lượng giữa: Phương pháp bóc tách cũ (naive `split('.')`) vs Phương pháp mới (Regex Lookaround trong `src/audio/tts.py`).
   - Lập bảng báo cáo các ca lỗi tách nhầm của phương pháp cũ và minh chứng phương pháp mới xử lý chính xác 100%.
4. **Nhiệm vụ 4: Sơ đồ Luồng Chi tiết & Minh chứng Vận hành Streaming TTS (Demonstrate Streaming TTS Implementation):**
   - Cung cấp Sơ đồ Luồng Xử lý Toàn diện (Complete Flow Diagram / Sequence Diagram) từ lúc LLM nhả token $\to$ Active buffer $\to$ `tts_queue` $\to$ Background Synthesis Worker $\to$ Audio Mixer.
   - Chứng minh cơ chế tổng hợp bất đồng bộ và phát âm gối đầu liên tục không có khoảng lặng ngắt quãng.
   - Thẩm định tính bảo toàn thứ tự câu (Sentence Ordering qua FIFO Queue) và kiểm tra triệt tiêu hiện tượng ngắt quãng âm thanh.
   - Cung cấp mã nguồn hoàn chỉnh, ảnh chụp màn hình Telemetry HUD và quay video clip ngắn minh chứng vận hành thực tế.
5. **Nhiệm vụ 5: Làm rõ Giao diện Tích hợp với Hệ thống Robot Toàn trình (Clarify ROS 2 / SLAM / Nav2 Integration):**
   - Trình bày rõ phương thức truyền thông IPC giữa Phân hệ Giọng nói (Windows AI) và Phân hệ Robot (ROS 2 Lyrical trên WSL 2) qua Cầu nối Bridge (`bridge_server.py` aiohttp REST + WebSocket `:8765`).
   - Đặc tả chi tiết các Giao diện Lệnh (Interface Specifications):
     - Giao tiếp Điều hướng Nav2: Gọi Action `/navigate_to_pose` (`geometry_msgs/PoseStamped`) và hủy lệnh qua `/cancel_navigation`.
     - Giao tiếp Bản đồ SLAM: Đọc OccupancyGrid `/map` và định nghĩa danh sách Waypoints tọa độ các phòng ban.
     - Giao tiếp Trạng thái Robot: Đọc `/odom` (vận tốc góc $\omega_z$) và `/battery_state`.
   - Cập nhật Sơ đồ Kiến trúc Tổng thể và kế hoạch quét bản đồ `office_slam_map.yaml`.

*Sản phẩm Bàn giao Tuần 4 (Week 4 Deliverables - Đã hoàn thành):*
1. **Bản vẽ Sơ đồ Kiến trúc & Đặc tả Giao diện ROS 2 IPC:** Đã đóng gói trong file [`robot_ros2_system_integration_spec.md`](file:///d:/Thesis/prototype/docs/robot_ros2_system_integration_spec.md) (đặc tả Action `NavigateToPose`, `/map`, `/odom`, `/cmd_vel`).
2. **Bản Demo Vận hành Hoàn chỉnh Phân hệ Streaming TTS:** Kịch bản thực thi trực tiếp [`demo_streaming_tts.py`](file:///d:/Thesis/prototype/demo_streaming_tts.py) và cẩm nang minh chứng [`streaming_tts_demonstration_guide.md`](file:///d:/Thesis/prototype/docs/streaming_tts_demonstration_guide.md).
3. **Bảng Số liệu Thực nghiệm Định lượng & Đồ thị So sánh:** Báo cáo thẩm định [`latency_validation_report.md`](file:///d:/Thesis/prototype/docs/latency_validation_report.md), bộ dữ liệu 30 lượt [`benchmark_latency_30runs.csv`](file:///d:/Thesis/prototype/docs/benchmark_latency_30runs.csv), biểu đồ đối đầu [`latency_comparison_30runs.png`](file:///d:/Thesis/prototype/docs/latency_comparison_30runs.png) và biểu đồ phân phối [`latency_distribution_boxplot.png`](file:///d:/Thesis/prototype/docs/latency_distribution_boxplot.png) (mô hình phân tích `seed=42`, đã bổ sung chế độ `--mode live-piper`).
4. **Bộ Mã nguồn và Bộ Kịch bản Kiểm thử Chuẩn hóa:** Khởi đầu 106 tests ở Tuần 4, mở rộng lên 125 tests và nay nâng cấp qua kiểm toán khách quan lên **149 ca test tự động** (`22 suites`, `python -m unittest discover -s tests`), bao gồm kiểm thử phủ định, tiêm lỗi, phủ `ros2_bridge_node.py` / `web_search.py` / `pipeline.py` / Vision & 2 ca Expected Failures minh chứng Điểm nghẽn kiến trúc 2 & 4 (tracker thuần IoU khi không `/odom`). Kèm báo cáo thẩm định Circuit Breaker [`circuit_breaker_evaluation_report.md`](file:///d:/Thesis/prototype/docs/circuit_breaker_evaluation_report.md), báo cáo tách câu 20 tình huống [`vietnamese_segmentation_benchmark_report.md`](file:///d:/Thesis/prototype/docs/vietnamese_segmentation_benchmark_report.md) và báo cáo kiểm toán test [`test_objectivity_and_coverage_report.md`](file:///d:/Thesis/reports/technical_reports/test_objectivity_and_coverage_report.md).
5. **Kế hoạch Triển khai Chi tiết cho các tuần tiếp theo:** Đã cập nhật đầy đủ trong Chương 5 của tài liệu này.

---

#### ⚡ GIAI ĐOẠN 2: SPRINT 5 (TUẦN 5) - TÍCH HỢP ROS 2 IPC, SLAM, NAV2 & TỐI ƯU TTS (ĐANG TRIỂN KHAI — NGÀY 3/7)
*Mục tiêu cốt lõi theo phản hồi của TS. Lê Thanh Lành: Triển khai thực tế cầu nối Windows AI $\leftrightarrow$ ROS 2 WSL 2, Gazebo + SLAM Toolbox, điều hướng giọng nói $\ge 3$ mốc Nav2 + Voice Feedback, $\ge 30$ thử nghiệm dừng khẩn cấp và đo đạc hiệu năng toàn trình.*

1. **[ĐÃ HOÀN THÀNH] Chống treo LLM & Hiện thực hóa Cầu nối IPC Xuyên OS:**
   - Chuyển đổi `GEMINI_MODEL=gemini-flash-lite-latest`, bổ sung `timeout=25, max_retries=2` trong `src/config.py`.
   - Hoàn thiện bộ `src/ros/` (`protocol.py`, `ws_client.py`, `bridge_server.py`, `bridge_client.py`, `ros2_bridge_node.py`) và bù trừ vận tốc góc $\omega_z$ `/odom` cho `PersonTracker` (Giải quyết lõi Điểm nghẽn 4).
2. **[ĐÃ HOÀN THÀNH] Môi trường Gazebo, SLAM Toolbox & Tinh chỉnh Nav2 Stack:**
   - Tạo `ros2_config/` với `slam_toolbox_online_async.yaml`, `nav2_waffle_params.yaml`, hai tệp launch tích hợp `QT_QPA_PLATFORM=xcb`, và `auto_slam_explorer.py` tự hành sinh bản đồ `office_slam_map.yaml`.
   - Đồng bộ 4 semantic waypoints (`ban_huong_dan`, `phong_mot_cua`, `phong_cong_chung`, `tram_sac_pin`), xử lý vòng lặp `0.06m` DWB và bổ sung nhận diện khẩu lệnh trực tiếp (`"đến phòng công chứng"`, `"về trạm sạc pin"`).
3. **[ĐÃ HOÀN THÀNH VÒNG 2 (`19/11 08:50:34`)] Benchmark Định lượng ≥ 30 Lần Phanh Khẩn Cấp & Hiệu năng Tích hợp:**
   - Kết quả Vòng 2 trong [`week5_ros2_evaluation_report.md`](file:///d:/Thesis/prototype/docs/week5_ros2_evaluation_report.md) (`RTF ≈ 0.189`, sau khi gắn `twist_mux` + `TTS_ENGINE=local`): **`30/30` (`100.0%`) E-Stop** (`nav2_interrupt` **`10/10`**, Ack RTT `45.29 ms`, trôi `0.00 m`), **`8/8` (`100.0%`) Nav2 E2E** (sai số `0.24 m`, `Cmd→Motion 540.24 ms`, **`Voice Feedback TTS 357.11 ms`** nhanh hơn ~`20.2×` so với Vòng 1 `7,206.85 ms`), **`6/6` (`100%`) Edge Cases**.
   - **Tích hợp `twist_mux` & `156/156` Unit Tests (`19/11`):** Bổ sung `twist_mux.yaml`, chuyển `collision_monitor` sang `cmd_vel_nav_out`, thêm auto-routing `/cmd_vel_bridge` + `/estop_lock` trong `ros2_bridge_node.py` và `test_7` trong `tests/test_ros2_bridge_node.py` (`AST_OK 72`, `YAML_OK 4`, **`156/156` tests / `22` suites**). Cập nhật tại [`WEEK_5_PROGRESS_REPORT.md`](file:///d:/Thesis/reports/WEEK_5_PROGRESS_REPORT.md).
4. **[ĐÃ HOÀN THÀNH - NGÀY 2] Stateful Circuit Breaker & Token-to-Speech Streaming (`Điểm nghẽn 1`):**
   - `TextToSpeech` nhớ trạng thái lỗi Edge-TTS (`CLOSED → OPEN → HALF_OPEN`, `TTS_CB_COOLDOWN_SEC=180s`), triệt tiêu chờ timeout ~9s/lượt ở các câu kế tiếp và sửa báo cáo `is_fallback` trong `speak_streaming()`.
   - `AdministrativeRAG.query_stream()` (`self.chain.stream`) kết nối `iter_stream_sentences()` và `TextToSpeech.speak_from_token_stream()` ngay trong `VoiceAgentPipeline.process_text()`.
   - **[NGÀY 3 — 18/11] Kiểm chứng A/B Edge-TTS & Chuyển `.env` sang `TTS_ENGINE=local`:** Thực nghiệm đối chứng chứng minh Edge-TTS chậm bất thường theo độ dài câu (`0.61s` câu ngắn vs `10.72s` câu 90 ký tự > trần watchdog `4.5s`). Đã vá log `TimeoutError` + tổng `latency_sec` fallback trong `tts.py` và chuyển `.env` sang **`TTS_ENGINE=local`** (`2.59s` cold / `0.14s` warm) mà vẫn giữ nguyên luồng mã `edge-tts`/Hybrid ([`edge_tts_outage_and_local_switch_note.md`](file:///d:/Thesis/reports/technical_reports/edge_tts_outage_and_local_switch_note.md)).
   - **[NGÀY 3 — 18/11] Kiểm toán Khách quan & Mở rộng Bao phủ Unit Test (`149/149` — 22 Suites):** Siết chặt các mock/assertion lỏng trong 11 suite hiện có, phát hiện & vá 4 lỗi thực tế (`recorder.py` `NaN`/`Inf`, `guardrail.py` quy tắc Prompt Injection, `web_search.py` `api_key=""`, `tts.py` `split_sentences("   ")` + `_now_monotonic()` + `speak_streaming` chime-only guard), và bổ sung 3 suite mới (`test_ros2_bridge_node.py` [5], `test_web_search_rag.py` [4], `test_pipeline_and_vision_modules.py` [9]) nâng tổng lên **149/149 tests (`147 pass, 2 xfail`)** ([`test_objectivity_and_coverage_report.md`](file:///d:/Thesis/reports/technical_reports/test_objectivity_and_coverage_report.md)).
5. **[ĐÃ XONG - NGÀY 3 — 18/11] Vá Lỗi Độ Bền & An Toàn Xuyên Module (Kiểm toán Wave 1 — 16 files, `149/149` tests):**
   - Vá `bridge_server.py` (từ chối `NaN`/`Inf` HTTP 400, đồng bộ `/odom` qua `monitor_clients` `[XM-1]`, giải phóng `ws` khi đóng); `ws_client.py` (`_write_lock`, `asyncio.shield` giữ nguyên khung WebSocket); `pipeline.py` (khởi tạo `telemetry`/`_nav_lock` trước `vision_mgr` `[XM-4]`, re-entrant busy, anti-TOCTOU, truyền `session` vào `reconstruct_query`, TTFA & cleanup); `local_tts.py`/`tts.py`/`recorder.py`/`text_normalizer.py` (sửa escape PowerShell, Piper CLI fallback + timeout kill, FIFO cache 30s, lọc `NaN`/`Inf`, đồng bộ đồng hồ VAD, Markdown URL & `"v.v."`); `guardrail.py`/`visual_context.py`/`ambiguity_detector.py`/`dialogue_manager.py`/`web_search.py`/`camera.py`/`detector.py`/`benchmark_latency.py`/`demo_streaming_tts.py`.
6. **[ĐÃ HOÀN THÀNH - NGÀY 3 — 18/11] Triển Khai Wave 2–4 Tiền Kiểm Thử Toàn Trình (`155/155` Tests):**
   - **Wave 2 (AI/UI/MOT):** Bổ sung `record_until_event()` giúp `dev_mode.py` thu âm `[Space]` toggle không đụng `stdin` (`[XM-2]`), bắt nút `[X]`; bỏ số giả ở `hud_renderer.py` + vẽ BBox tiếng Việt bằng Pillow; thêm `RLock` & ẩn ghost track (`missing_frames > 2`) ở `tracker.py`; hỗ trợ chọn số `"1"/"2"/"3"` lúc `AWAITING_CLARIFICATION` (`[XM-3]`) + giữ slot cùng nhóm thủ tục; cập nhật `main.py` (`[6]` / `--mode dev`, `[0]` Thoát, tôn trọng `.env`, `--no-ros`/`--ros-server` mutex) và cấu hình `YOLO_DEVICE=cpu` trong `.env`.
   - **Wave 3 (ROS 2 / Nav2 / SLAM):** Sửa `ros2_bridge_node.py` (`server_is_ready()` non-blocking, cô lập `goal_id`, trả `"canceling"` khi goal đang bay, `shutdown()`); sửa `auto_slam_explorer.py` (`free_thresh: 0.19`, `use_sim_time=True`, phân biệt `-inf`/`<rmin` & bảo vệ `Ctrl+C`); sửa `nav2_waffle_params.yaml` (`navigate_through_poses` BT XML, bỏ `voxel_layer` trùng & `PolygonLimit`, `PolygonStop=0.16m`, `robot_radius=0.18m`, `source_timeout=0.5s`) và mặc định `TURTLEBOT3_MODEL=waffle` trong launch Nav2 *(kiểm tra `ros-lyrical-twist-mux` = `NOT_INSTALLED` trên WSL nên giữ `cmd_vel_out_topic: "cmd_vel"` chạy ngay)*.
   - **Wave 4 (ChromaDB Cosine, Threshold Calibration & Benchmark `live-piper`):** Ép tường minh `hnsw:space: cosine` trên `ingest.py`/`retriever.py`, giữ căn cứ dòng 2 qua mọi chunk và tách theo mục đánh số, rebuild `vector_db/` (**47 chunks**, `missing=0`), hiệu chuẩn **`SIMILARITY_THRESHOLD=0.70`** dựa trên đo kiểm Cosine (in-domain `0.7280–0.7896` vs OOD `0.5483–0.6532`); giảm Web Search `timeout=3.5s` (Điểm nghẽn 6); và hoàn tất benchmark `live-piper` 30 lượt đạt TTFA `0.18 s` (giảm `57.66%` so với `0.50 s`). Sẵn sàng cho vòng chạy thử live toàn hệ thống Windows + ROS 2 Gazebo.

---

#### 🏆 GIAI ĐOẠN 3: SPRINT 6+ (TUẦN 6 VÀ HOÀN THIỆN ĐỒ ÁN) - TÍNH NĂNG CAO CẤP & ĐÓNG GÓI TRIỂN KHAI
*Mục tiêu cốt lõi: Giải quyết dứt điểm 3 điểm nghẽn kiến trúc còn lại (2, 5, 7), nâng cấp gợi ý hội thoại chủ động và sẵn sàng trình diễn toàn trình bảo vệ khóa luận.*

1. **[ĐÃ HOÀN THÀNH] Đàm thoại Song công Toàn phần (Full-Duplex Barge-in `< 50 ms` - Điểm nghẽn 2):**
   - `TextToSpeech.interrupt()` (`_mixer_lock`, kiểm tra 100 Hz, xóa `_is_playing_event` cho `block=False`), `AudioRecorder.start_barge_in_monitor()` + `detect_barge_in_rms()`, phím `Space` ngắt loa trên Dev HUD (`dev_mode.py`) và `pipeline.interrupt_speaking_on_barge_in()` (`test_6` **PASS**).
2. **[ĐÃ HOÀN THÀNH] Hợp nhất LLM Adapter (`UnifiedLLMAdapter` - Điểm nghẽn 5), SQLite Session Store (Điểm nghẽn 7) & Proactive DST:**
   - `src/llm_adapter.py` thống nhất RAG (`langchain_google_genai`) và VQA (`google.genai`); SQLite WAL bền vững (`SESSION_DB_PATH`) chống JSON lỗi với `turn_id` đơn điệu; `suggest_next_questions()` (0 ms DST) gợi ý câu hỏi kế tiếp trên CLI & HUD.
   - Đã hoàn tất vá kiểm toán toàn hệ thống (`dev_mode`, `ambiguity_detector` ngưỡng `0.70`, `pipeline` busy/status, `ingest` `.bak`/`python-docx`, `detector` lazy `YOLO`), triển khai 5 tối ưu an toàn (**Piper ONNX Pre-warm**, **Vectorized HUD Canvas Cache**, **Hybrid BM25+Cosine RRF**, **Kalman 2D Tracker**, **YOLO Idle Throttle**), hoàn tất Demo offline trước GVHD, và vá hậu kiểm (`visual_context.py` từ khóa VQA, `stt.py` chống hallucination khoảng lặng, `recorder.py` phân vị `99.5%` + `AUDIO_INPUT_DEVICE`), nâng kiểm thử lên **`195/195` tests (`24 suites`: `166` non-asyncio + `29` asyncio)**.
3. **Định hướng Phần cứng Thực tế (`UBTECH Alpha Mini` — Dự kiến đầu năm sau) & Kế hoạch Phase B:**
   - **Đặc tả Phần cứng Mục tiêu:** **UBTECH Alpha Mini** (Humanoid mini nền Android, giao tiếp Wi-Fi LAN qua **`alphamini` Python SDK** / `mini.mini_sdk` với các API khớp servo cử chỉ, mắt LED biểu cảm, camera, micro/loa, cảm biến hồng ngoại, con quay hồi chuyển, chạm đầu; không có LiDAR 2D/bánh xe vi sai như TurtleBot3).
   - **Kết quả Phase B, Swarm E2E & Hậu kiểm thực tế (`03–05/12/2026` — Đã hợp nhất vào `main`):**
     - *Phase B Đợt 1 (`optimize` `v1.3-stable-baseline`):* Làm gọn RAG (`2.25` câu), gia cố `BM25Lite`/Web Fallback/Anaphora, đo hệ thống ([`system_baseline_benchmark_report.md`](file:///d:/Thesis/prototype/docs/system_baseline_benchmark_report.md)), tối ưu Cold-Start song song `-48%`, RAG 3-tier Cache `0.24 ms`, và gia cố **Đợt 1 Cầu nối ROS 2** (`ROS_BRIDGE_TOKEN`, Single-Active `ros2`, WS fragmentation/cap, NLU guards).
     - *Swarm E2E + Auto-Discovery + Hậu kiểm `05–13/12` ([`swarm_e2e_optimization_report.md`](file:///d:/Thesis/prototype/docs/swarm_e2e_optimization_report.md)):* Đạt **`11/11 PASS` Accuracy Gate** — Cold TTFA `2,562.6 -> 1,348.4 ms` (`-47.4%`), Warm TTFA `1,141.8 -> 388.6 ms` (`-66.0%`), Cold-Start `4,224.1 -> 2,481.3 ms` (`-41.3%`), RAG Cold Retrieval `408.6 -> 0.60 ms` (`-99.9%`). Tái cấu trúc Auto-Discovery không giới hạn số thủ tục và nạp thêm 2 văn bản thật (**Hộ kinh doanh**, **Cấp lại thẻ BHYT**) nâng KB lên **`12` thủ tục / `55` chunks**. Đợt hậu kiểm `05–13/12` đã chuyển LLM sang **`gemini-3.1-flash-lite`** (hạ Cold Turn-1 `7.79s -> 1.69s`), bỏ cảnh báo Internet khi Web Fallback hỏi lại, hiệu chuẩn **`SIMILARITY_THRESHOLD=0.72`** trên 33 mẫu (`Noise <= 0.6357`, `OOD <= 0.7085` vs `In-Domain >= 0.7358`), chặn test mic ở Guardrail, khóa BM25 OOD boost, bảo vệ `session.turns` khỏi câu từ chối, hoàn tất vá lỗi hồi quy **Đợt 2 ROS 2** (`ros2_bridge_node.py` / `ws_client.py` / `bridge_server.py` / `launch`), Vision/Audio/RAG/LLM Adapter, cùng đợt tối ưu **Hội thoại RAG & Dẫn đường Ngữ cảnh Động ROS 2** (chặn chào hỏi khả năng ở Guardrail/Layer 2, trả lời tổng quan đa Điều cho thủ tục mới, Anaphora `<=12` từ, `_FACET_ANSWER_CUES`, dẫn đường ngữ cảnh không hard-code qua `last_suggestion`/`last_answer`/`procedure_counter`, tách đồng hồ chờ phát TTS khỏi `RAG total_sec` trong `finalize()`), nâng kiểm thử lên **`234/234` tests / `24 suites`** (`233 PASS`, `1 expected failure`).
     - *Các điểm còn thiếu sót / giới hạn cần tiếp tục hoàn thiện (Mục 7 của `swarm_e2e_optimization_report.md`):* Cloud LLM TTFT (`~1.7–2.8s` lượt mới) và chia sẻ CPU khi chạy 4 terminal Gazebo+Nav2+YOLOv8n+Piper làm thực tế tốn `~4–5s`; mic thật cần tắt `Audio enhancements -> Off` và ưu tiên `medium`; còn kiểm thử thực tế Đợt 2 trên **Ubuntu WSL 2 + Gazebo/`twist_mux`** và **Offline 100%** (`bge-m3` `1024`-dim / VLM cục bộ).
   - **Tiếp theo (Kiểm thử thực địa WSL 2 & Phần cứng UBTECH Alpha Mini):** Chạy kiểm thử end-to-end ROS 2/`twist_mux` + `auto_slam_explorer` trên Ubuntu WSL 2 + Gazebo, hoàn thiện Offline 100% tùy chọn và triển khai trên phần cứng **UBTECH Alpha Mini**.
2. **Kiến trúc TTS Lai Đa tầng với Piper ONNX Cục bộ (Hybrid Dual-Engine TTS) - [ĐÃ HOÀN THÀNH SỚM TRONG SPRINT 4]:**
   - Đã tích hợp mô hình nơ-ron Piper ONNX VITS tiếng Việt (`vi_VN-vais1000-medium.onnx` ~60.3MB) chạy nội bộ trên CPU với thời gian tổng hợp chỉ ~0.10s/câu.
   - Cơ chế tự động chuyển mạch (Hybrid Auto-switch) kèm Khóa tính nhất quán giọng đọc (`Voice Consistency Lock`): Ưu tiên giọng online khi mạng mượt, tự động chuyển sang Piper TTS và khóa cố định phiên khi mạng chập chờn, loại bỏ triệt để hiện tượng đổi giọng giữa chừng.
   - Hỗ trợ chế độ thuần Offline `TTS_ENGINE=local` trong `.env` cho phép vận hành độc lập 100% không phụ thuộc internet.
3. **Kịch bản Trình diễn Thực tế Toàn trình (End-to-End Grand Demo):**
   - Khách bước tới $\rightarrow$ Robot chủ động nhận diện & chào hỏi $\rightarrow$ Khách hỏi thủ tục hành chính $\rightarrow$ Robot đối đáp đa lượt 10 thủ tục kèm hỏi làm rõ Rule-of-Three $\rightarrow$ Khách yêu cầu: *"Dẫn tôi tới quầy Căn cước"* $\rightarrow$ Robot tự động điều hướng lăn bánh tránh vật cản dẫn khách tới đúng vị trí $\rightarrow$ Chào tạm biệt.
4. **Đóng gói Triển khai Phần cứng (Hardware Packaging):**
   - Xây dựng Docker container hoặc script tự động hóa triển khai, sẵn sàng chuyển giao xuống máy tính mini / Raspberry Pi 4B gắn trên robot thực tế.
