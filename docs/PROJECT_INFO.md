# 📌 THÔNG TIN ĐỀ TÀI & HỒ SƠ QUY CHUẨN (SINGLE SOURCE OF TRUTH)
> **Tài liệu Định danh Chuẩn mực (Canonical Metadata)**  
> Mọi tài liệu kỹ thuật, slide báo cáo, file Word/PDF nghiệm thu và mã nguồn phải đối chiếu thông tin từ tài liệu này.  
> *Cập nhật lần cuối: 15/12/2026 (Hoàn tất Kiểm toán Wave 1–5, Tối ưu Hội thoại RAG, Dẫn đường Ngữ cảnh ROS 2 & Vá STT lặp prompt — Bản neo `v1.4-pre-alphamini`: **`236/236` tests / 24 suites PASS**)*

---

## 🎓 1. THÔNG TIN SINH VIÊN & CÁN BỘ HƯỚNG DẪN

* **Sinh viên thực hiện:** Huỳnh Văn Quang Chiến
* **Tên tiếng Anh (Passport/Latin):** Huynh Van Quang Chien
* **Mã số sinh viên (MSSV):** `ITCSIU22022`
* **Ngành đào tạo:** Khoa học Máy tính (*Computer Science*)
* **Khoa chủ quản:** Khoa Công nghệ Thông tin (*Faculty of Computer Science and Engineering - CSE*)
* **Cơ sở đào tạo:** Trường Đại học Quốc tế – Đại học Quốc gia TP.HCM (*International University – Vietnam National University, HCMC / HCMIU - VNU-HCM*)
* **Cán bộ hướng dẫn (GVHD):** TS. Lê Thanh Lành (*Dr. Le Thanh Lanh*)

---

## 🤖 2. THÔNG TIN ĐỀ TÀI KHÓA LUẬN TỐT NGHIỆP

* **Tên đề tài chính thức (Tiếng Việt):**  
  > **Thiết kế và Hiện thực Robot Trợ lý Di động Tự hành Ứng dụng ROS 2, SLAM và Mô hình Ngôn ngữ Lớn**
* **Tên đề tài chính thức (Tiếng Anh):**  
  > **Design and Implementation of an Autonomous Mobile AI Assistant Robot Using ROS 2, SLAM, and Large Language Models**
* **Định hướng ứng dụng thực tiễn:**  
  *Nguyên Mẫu Robot AI Tư Vấn Dịch Vụ Hành Chính Công Tương Tác Đa Phương Thức & Giọng Nói 2 Chiều (Voice-to-Voice + Multimodal Vision).*
* **Bối cảnh triển khai:**  
  Bộ phận Tiếp nhận và Trả kết quả Một cửa tại các cơ quan hành chính nhà nước (UBND, Trung tâm hành chính công).

---

## ⚙️ 3. QUY CHUẨN CẤU HÌNH KỸ THUẬT & HẠ TẦNG HỆ THỐNG

| Phân hệ | Môi trường | Công nghệ & Phiên bản chuẩn |
| :--- | :--- | :--- |
| **Phân hệ 1: AI Đa phương thức** | Windows 11 (Host) | • Python 3.11, CUDA 12.0 (NVIDIA RTX 3050 4GB VRAM)<br>• **STT:** Faster-Whisper trên CUDA FP16 (`small` cho benchmark sạch; `.env` chạy mic thật dùng `medium`, `beam_size=2`, đệm clip ngắn `< 2.0s` tối thiểu `1.35s`, `_transcribe_lock`)<br>• **LLM / VQA:** Google Gemini (`gemini-3.1-flash-lite`, `reasoning_effort="minimal"`, `timeout=25s, max_retries=2`, `max_output_tokens=240`)<br>• **RAG:** ChromaDB (Vector Store tường minh `hnsw:space: cosine`, `SIMILARITY_THRESHOLD=0.72`, **12 thủ tục / 55 chunks** kèm `[THỦ TỤC: ...]` + căn cứ pháp lý, Auto-Discovery `_LocalFastIndex` + `BM25Lite` RRF khóa OOD boost + 3-tier Cache, Guardrail `_mic_test_noise_regex` + bảo vệ `session.turns` khỏi câu từ chối, hỗ trợ `chain.stream`)<br>• **TTS Hybrid & Token-to-Speech:** Microsoft Edge-TTS (`vi-VN-HoaiMyNeural`, lazy-import) + Local Piper ONNX (`vi_VN-vais1000-medium`, cached CLI probe, WAV in-RAM cache `128` mục), Stateful Circuit Breaker (`CLOSED/OPEN/HALF_OPEN`, `TTS_CB_COOLDOWN_SEC=180s`) & tách mệnh đề câu 1 `first_clause_min_chars=40` (`.env` tạm đặt `TTS_ENGINE=local`)<br>• **CV & MOT:** Zero-lag VideoCapture, YOLOv8n (`YOLO_DEVICE=cpu` nhường VRAM cho Whisper), Centroid+IoU + Kalman 2D PersonTracker (`RLock`, ẩn ghost track `missing_frames > 2`) kèm bù trừ $\omega_z$ (`/odom`)<br>• **Developer HUD:** OpenCV Telemetry 960x720 (Pillow UTF-8, `record_until_event` `[Space]` không đụng `stdin`, `--mode dev`) |
| **Phân hệ 2: Robot Tự hành** | Ubuntu trên WSL 2 | • **Nền tảng ROS 2:** ROS 2 Lyrical (Python 3.14)<br>• **Mô phỏng 3D:** Gazebo Sim 10.5.0 (`turtlebot3_world`, `QT_QPA_PLATFORM=xcb`)<br>• **Mẫu Robot:** TurtleBot3 Waffle (Vi sai 2 bánh, LiDAR 2D, `/cmd_vel TwistStamped`, TF tree)<br>• **Điều hướng & Trọng tài vận tốc:** SLAM Toolbox (`office_slam_map.yaml`, `112×103 px`) + Nav2 Stack (`nav2_waffle_params.yaml`: `robot_radius=0.22`, `PolygonStop=0.26m`, remap `/cmd_vel_nav_out`) + `twist_mux` (`twist_mux.yaml`: `cmd_vel_nav_out` p=10, `/cmd_vel_bridge` p=100, `/estop_lock` p=150 `TRANSIENT_LOCAL`) |
| **Cầu nối Giao tiếp IPC** | WSL 2 NAT ↔ Windows | • **Port:** `8765` (Server `0.0.0.0:8765`, WSL 2 Gateway `172.22.160.1`)<br>• **Giao thức:** `aiohttp.web` HTTP REST + Full-Duplex WebSocket (`StdlibWebSocketClient` RFC 6455, ROS_BRIDGE_TOKEN, WS Comms Watchdog)<br>• **Trừu tượng hóa điều khiển:** `RobotIntentParser` + `RobotBackend` (`ROS2BridgeBackend` / `AlphaMiniAdapter` scaffold) + kênh HTTP E-Stop riêng (`< 50 ms` Ack, giữ phanh 100 Hz) |
| **Phần cứng Robot Mục tiêu (Dự kiến đầu năm sau)** | **UBTECH Alpha Mini** (Humanoid) | • **Phân loại:** Robot Humanoid mini để bàn / tương tác lễ tân (firmware nhúng nền Android), **không** tích hợp sẵn bánh xe vi sai & LiDAR 2D như TurtleBot3<br>• **Giao tiếp & SDK:** Kết nối LAN Wi-Fi thông qua **`alphamini` Python SDK** (`mini.mini_sdk`, async coroutine)<br>• **Cảm biến & Cơ cấu chấp hành:** Khớp servo động tác/cử chỉ (vẫy tay, cúi chào, gật đầu), mắt LED biểu cảm, camera tích hợp, micro & loa, cảm biến khoảng cách hồng ngoại, con quay hồi chuyển, cảm biến chạm đầu (*head-touch*)<br>• **Chiến lược tích hợp:** Giữ nguyên **100% Phân hệ AI Windows** (`STT`, `RAG`, `DST`, `TTS`, `Vision`) và mở rộng tầng Adapter IPC để ánh xạ trạng thái hội thoại sang cử chỉ/biểu cảm mắt Alpha Mini |

---

## 📂 4. KHO LƯU TRỮ MÃ NGUỒN (CODE REPOSITORY)

* **GitHub Repository:** [https://github.com/HuynhChien2511/Thesis-Prototype](https://github.com/HuynhChien2511/Thesis-Prototype)
* **Nhánh phát hành công khai:** `main` (Đã hợp nhất Phase B + Swarm E2E + Auto-Discovery `12` thủ tục + sửa hậu kiểm `05/12/2026`)
* **Nhánh ổn định nền (Golden Baseline):** `optimize` (Tag `v1.3-stable-baseline` tại `1b29502`, Phase B Đợt 1 + Bảo mật Cầu nối ROS 2 Đợt 1)
* **Nhánh tối ưu E2E & Mở rộng:** `perf/swarm-e2e-opt` (tách từ `optimize`, đã hợp nhất vào `main`)
* **Nhánh lưu trữ tiến trình cục bộ (Local):** `dev-backup-history`
* **Quy ước phát triển mới:** Tạo nhánh `feat/<feature-name>` $\to$ Kiểm thử $\to$ Merge vào `optimize` / `main`.

---

## 📊 5. CÁC MỐC TIẾN ĐỘ & BÁO CÁO THẨM ĐỊNH

* **Tuần 1 - Sprint 1:** Xây dựng Não bộ RAG (ChromaDB, Gemini Flash, trích dẫn chuẩn luật).
* **Tuần 2 - Sprint 2:** Đôi tai STT Faster-Whisper CUDA, Khuôn miệng TTS, Khởi tạo ROS 2 trên WSL 2.
* **Tuần 3 - Sprint 3:** Thị giác máy tính YOLOv8n, MOT Tracker, Guardrail 4 tầng, Web Fallback Tavily.
* **Tuần 4 - Sprint 4 (Đã hoàn thành):** 
  - 106 Unit Tests (17 Suites) đạt 100% chuẩn hóa.
  - Benchmark định lượng 30 lượt chạy: TTFA giảm từ $4.24\text{ s} \to 1.35\text{ s}$ (giảm $68.16\% \approx 70.0\%$, best case $1.15\text{ s} \approx 77.8\%$).
  - Báo cáo Circuit Breaker: Trần ngắt cứng $9.30\text{ s}$, chuyển mạch Chime/Piper offline $< 0.001\text{ s}$.
  - Benchmark bóc tách 20 câu tiếng Việt hành chính phức tạp: 100% chính xác.
  - Đặc tả kỹ thuật ROS 2 IPC Bridge (`robot_ros2_system_integration_spec.md`).
  - Bản phát hành tinh gọn Release v1.0.0 trên GitHub.
* **Tuần 5 - Sprint 5 (Đang triển khai — Ngày 4/7):**
  - Chuyển đổi LLM sang `gemini-flash-lite-latest` kèm `timeout=25s, max_retries=2` triệt tiêu treo gRPC/Ctrl+C.
  - Hiện thực hóa Cầu nối IPC xuyên hệ điều hành (`src/ros/bridge_server.py`, `bridge_client.py`, `ros2_bridge_node.py`) và bù trừ $\omega_z$ `/odom` cho `PersonTracker`.
  - Bổ sung Contextual Header Prepension (`[THỦ TỤC: ...]`) trong `src/rag/ingest.py`, rebuild ChromaDB `vector_db` (46/46 chunks), và vá lỗi an toàn/cleanup trên `pipeline.py`, `tts.py`, `local_tts.py`, `ros2_bridge_node.py`.
  - Quét sinh bản đồ SLAM tự hành (`auto_slam_explorer.py` $\to$ `office_slam_map.yaml`, `112×103 px`, `19.59 m²` free) và đồng bộ 4 mốc địa danh ngữ nghĩa an toàn (khoảng cách tâm pixel `>= 0.499 m` tới vật cản gần nhất).
  - Tích hợp trọn vẹn vòng kín **Voice Command → AI → ROS 2 → Nav2 → Robot Navigation → Voice Feedback**, tối ưu DWB `xy_goal_tolerance: 0.25`, tinh chỉnh `nav2_waffle_params.yaml` và bộ phân tích khẩu lệnh trực tiếp (`đến ...`, `về ...`).
  - Hoàn tất **Benchmark Thực nghiệm Tuần 5 Vòng 1 (`17/11 20:57:28`)** & **Vòng 2 (`19/11 08:50:34`, Gazebo `RTF ≈ 0.189` sau khi tích hợp `twist_mux` + `TTS_ENGINE=local`)**: nâng E-Stop lên **`30/30 (100.0%)`** (`nav2_interrupt` **`10/10`**, Ack RTT `45.29 ms`, trôi `0.00 m`), **`8/8 (100.0%)`** Nav2 E2E (sai số `0.24 m`, `Voice Feedback TTS` giảm từ `7,206.85 ms` xuống **`357.11 ms`** = nhanh hơn ~`20.2×`), **`6/6 (100%)`** Edge Cases (`week5_ros2_evaluation_report.md`).
  - Xử lý dứt điểm 2 điểm nghẽn TTS: **Stateful Circuit Breaker nhớ trạng thái lỗi (`CLOSED → OPEN → HALF_OPEN`, cooldown `TTS_CB_COOLDOWN_SEC=180s`)** bỏ qua Edge lỗi tức thì sang Local TTS, và **Token-to-Speech Streaming toàn phần (`AdministrativeRAG.query_stream()` → `iter_stream_sentences()` → `TextToSpeech.speak_from_token_stream()` tích hợp trong `VoiceAgentPipeline.process_text()`)**.
  - Kiểm chứng A/B Edge-TTS ngày 18/11 ([`edge_tts_outage_and_local_switch_note.md`](file:///d:/Thesis/reports/technical_reports/edge_tts_outage_and_local_switch_note.md)): Edge-TTS câu ngắn `0.61 s` nhưng câu 90 ký tự mất `10.72 s` (`> 4.5s` watchdog); vá log `'TimeoutError'` + tổng `latency_sec` fallback trong `tts.py` và chuyển `.env` sang **`TTS_ENGINE=local`** (`2.59 s` cold / `0.14 s` warm) mà vẫn giữ nguyên luồng mã `edge-tts`/Hybrid.
  - Rà soát tính khách quan và nâng cấp toàn bộ hệ thống kiểm thử tự động lên **149/149 ca Unit Test (22 Suites)** (`147 pass, 2 expected failures`): vá 4 lỗi/khoảng trống sản phẩm lộ ra khi siết mock (`recorder.py` lọc `NaN`/`Inf`, `guardrail.py` thêm quy tắc `Prompt Injection`, `web_search.py` sửa `api_key=""`, `tts.py` sửa `split_sentences("   ")` + đồng bộ đồng hồ Circuit Breaker `_now_monotonic()` & `speak_streaming` chime-only guard), bổ sung 3 suite mới (`test_ros2_bridge_node.py` [5], `test_web_search_rag.py` [4], `test_pipeline_and_vision_modules.py` [9]) — chi tiết tại [`test_objectivity_and_coverage_report.md`](file:///d:/Thesis/reports/technical_reports/test_objectivity_and_coverage_report.md).
  - Kiểm toán toàn dự án Lần 2 — **Wave 1 (16 module lõi, 149/149 tests PASS):** vá truyền phát `/odom` lên `monitor_clients` & từ chối `NaN`/`Inf` HTTP 400 (`bridge_server.py`), khóa ghi RFC 6455 & `asyncio.shield` giữ nguyên khung WebSocket (`ws_client.py`), sửa thứ tự khởi tạo & khóa luồng chống race condition `[XM-4]` / re-entrant busy / anti-TOCTOU (`pipeline.py`), sửa chuẩn hóa chữ/số/link (`text_normalizer.py`, `guardrail.py`, `visual_context.py`, `ambiguity_detector.py`, `dialogue_manager.py`, `web_search.py`), tối ưu thu âm/local TTS (`recorder.py`, `local_tts.py`, `tts.py`), và ổn định camera/YOLO (`camera.py`, `detector.py`).
  - **Tích hợp `twist_mux` (`ros-lyrical-twist-mux`, 19/11):** Cấu hình `twist_mux.yaml` (`use_stamped: true`), chuyển `collision_monitor` sang `cmd_vel_nav_out` (`p=10`), `ros2_bridge_node.py` tự chuyển `/cmd_vel_bridge` (`p=100`) và phát `/estop_lock` (`p=50`), nâng tổng kiểm thử lên **`156/156` (`22` suites: `154 pass, 2 expected failures`, `AST_OK 72`, `YAML_OK 4`)** và lập bản mẫu báo cáo Tuần 5 [`WEEK_5_PROGRESS_REPORT.md`](file:///d:/Thesis/reports/WEEK_5_PROGRESS_REPORT.md).
    * *Wave 2 (Dev HUD / MOT / Clarification / CLI):* Bổ sung `record_until_event()` thu âm Space-toggle không đụng `stdin` (`recorder.py` + `dev_mode.py`), bắt nút `[X]` đóng cửa sổ HUD; bỏ số liệu giả trong `hud_renderer.py` + vẽ BBox tiếng Việt bằng Pillow + hiển thị ROS 2/Pin + ngắt 2 dòng; thêm `RLock` & ẩn ghost track `missing_frames > 2` ở `tracker.py`; hỗ trợ chọn số `"1"/"2"/"3"` khi `AWAITING_CLARIFICATION` (`pipeline.py` + `guardrail.evaluate_safety_only` + đồng bộ nhóm thủ tục ở `dialogue_manager.py`); tích hợp `[6] Developer Telemetry HUD` & `--mode dev` / `[0] Thoát`, tôn trọng `.env` ở `main.py` và cấu hình `YOLO_DEVICE=cpu` trong `.env`.
    * *Wave 3 (ROS 2 / Nav2 / SLAM):* Dùng `server_is_ready()` non-blocking, cô lập `goal_id`, trả `"canceling"` khi hủy goal đang bay, khóa `RLock` & cleanup trong `ros2_bridge_node.py`; sửa `free_thresh: 0.19`, bật `use_sim_time`, phân biệt `-inf`/`<rmin` & bảo vệ `Ctrl+C` ở `auto_slam_explorer.py`; sửa `default_nav_through_poses_bt_xml`, bỏ `voxel_layer` trùng & `PolygonLimit`, nâng `PolygonStop=0.16m` & `source_timeout=0.5s` trong `nav2_waffle_params.yaml` (kiểm tra `ros-lyrical-twist-mux` = `NOT_INSTALLED` trên WSL nên giữ nguyên `cmd_vel_out_topic: "cmd_vel"` chạy ngay không lỗi); mặc định `TURTLEBOT3_MODEL=waffle` trong `robot_nav2_navigation.launch.py`.
  - **Wave 4 (ChromaDB Cosine & Web Search):** Ép tường minh `collection_metadata={"hnsw:space": "cosine"}` ở `ingest.py` & `retriever.py`, giữ dòng 2 căn cứ pháp lý trên mọi chunk và tách theo mục đánh số, rebuild `vector_db/` (**47 chunks**, `missing=0`), đo thực nghiệm điểm Cosine (in-domain `0.7280–0.7896` vs OOD `0.5483–0.6532`) để hiệu chuẩn **`SIMILARITY_THRESHOLD=0.70`** (`.env`, `.env.example`, `config.py`), giảm Web Fallback `timeout=3.5s` (`web_search.py`), và đo benchmark `live-piper` 30 lượt đạt TTFA `0.18 s` (giảm `57.66%` vs `0.50 s`). Sẵn sàng chạy kiểm thử toàn trình Windows + ROS 2 Gazebo.
* **Tuần 6 - Sprint 6 (Đang triển khai — Giải quyết Điểm nghẽn 2, 5, 7 + Proactive Suggestions):**
  - **Điểm nghẽn 2 (Full-Duplex Barge-in `< 50 ms`):** Ngắt tức thì TTS (`TextToSpeech.interrupt()`, kiểm tra 100Hz + `_mixer_lock` và xóa `_is_playing_event` cho `block=False`), giám sát micro khi phát (`AudioRecorder.start_barge_in_monitor` + `detect_barge_in_rms`), phím `Space` ngắt loa trên Dev HUD (`dev_mode.py`) và `VoiceAgentPipeline.interrupt_speaking_on_barge_in()` (`test_6` trong `test_negative_and_stress.py` chuyển sang **PASS**).
  - **Điểm nghẽn 5 (Unified LLM & Vision SDK Adapter):** Tạo `src/llm_adapter.py` (`UnifiedLLMAdapter`) hợp nhất `GOOGLE_API_KEY`/`GEMINI_API_KEY`, `timeout=25s, max_retries=2` và `google.genai` VQA (`src/config.py`, `src/vision/visual_context.py`).
  - **Điểm nghẽn 7 (Persistent SQLite Session Storage):** Lưu bền vững `SessionSlots`, `DialogueTurn` (đơn điệu `turn_id`), `AWAITING_CLARIFICATION` và `asked_facets`/`suggested_facets` bằng SQLite WAL an toàn trước JSON lỗi (`SESSION_DB_PATH` khi chạy thật, `None` để cô lập unit test) trong `src/rag/dialogue_manager.py`.
  - **Proactive Next-Question Suggestion & Tối ưu hệ thống:** Bổ sung `DialogueSessionManager.suggest_next_questions()` (0 ms DST) trên `process_text()`, CLI và Dev HUD (`hud_renderer.py`); vá kiểm toán toàn hệ thống (`dev_mode` `Optional`/`--ros-server`, đồng bộ `AmbiguityDetector` `0.70`, khóa bận/trạng thái `pipeline`, fallback `.docx` & `.bak` `ingest`, lazy `YOLO`); triển khai tối ưu **Piper ONNX Pre-warm** (`local_tts.py`/`tts.py`), **Vectorized HUD Canvas Cache** (`hud_renderer.py`), **Hybrid BM25+Cosine RRF** (`BM25Lite` trong `retriever.py`), **Kalman 2D** cho `PersonTracker` (`tracker.py`), và **YOLO Idle Throttle** khi tạm dừng chào (`visual_context.py`).
  - **Hậu kiểm Demo & Vá Audio/VQA (`01–02/12`):** Hoàn tất báo cáo & demo offline toàn trình trước GVHD; bổ sung từ khóa VQA (`thấy tôi`, `thấy rõ`, `nhìn rõ` trong `visual_context.py`); vá chống Whisper lặp `initial_prompt`/bịa câu khoảng lặng (`condition_on_previous_text=False`, `hallucination_silence_threshold=0.8`, lọc `no_speech_prob > 0.65` / `avg_logprob < -1.1` trong `stt.py`); thêm `AUDIO_INPUT_DEVICE` & Auto-Gain phân vị `99.5%` chống click phím (`recorder.py`, `config.py`).
  - **Kiểm chuẩn ổn định tiền Swarm (`03/12/2026` — Nhánh `optimize`, tag `v1.3-stable-baseline`):** Hoàn tất Phase B Đợt 1 (rút gọn RAG 2–4 câu, song song Cold-Start `-48%`, RAG 3-tier Cache `0.24 ms` Warm P50) + Cầu nối ROS 2 Đợt 1 (`ROS_BRIDGE_TOKEN`, Single-Active `ros2`, WS fragmentation/cap, NLU guards) đạt `206/206` Unit Tests (`24` suites).
  - **Tối ưu E2E bằng Swarm, Auto-Discovery N Thủ tục & Hậu kiểm thực tế (`03–05/12/2026` — Đã merge `main`):**
    - Đạt `11/11 PASS` Accuracy Gate (`benchmark_e2e_swarm_optimized.md`): **E2E Cold-Miss TTFA `2,562.6 ms -> 1,348.4 ms` (`-47.4%`)**, **E2E Warm-Cache TTFA `1,141.8 ms -> 388.6 ms` (`-66.0%`)**, **Cold-Start `4,224.1 ms -> 2,481.3 ms` (`-41.3%`)**, **RAG Cold Retrieval `408.6 ms -> 0.60 ms` (`-99.9%`)**, **STT Core-6 CER `0.0%`** & **All-7 Non-Empty `100.0%`**.
    - Tái cấu trúc Auto-Discovery không giới hạn số thủ tục (`retriever.py`, `ambiguity_detector.py`, `dialogue_manager.py`, `pipeline.py`, `bridge_client.py`), nạp thêm 2 tài liệu hành chính thật (**Đăng ký hộ kinh doanh** & **Cấp lại thẻ BHYT**) nâng KB lên **12 thủ tục / 55 chunks**, hiệu chuẩn **`SIMILARITY_THRESHOLD=0.72`** trên 33 mẫu (`Noise <= 0.6357`, `OOD <= 0.7085` vs `In-Domain >= 0.7358`), chặn câu test mic tại Guardrail & không ghi câu từ chối vào `session.turns`, nâng tổng kiểm thử lên **`227/227` Unit Tests (`24 suites`: `214` offline sandbox + `13` ROS 2 runtime; `226 PASS`, `1 expected failure`)**.
    - Hậu kiểm thực tế `05/12`: Chuyển LLM sang `gemini-3.1-flash-lite` (`Cold Turn-1 7.79s -> 1.69s`), bỏ cảnh báo Internet khi Web Fallback không hiểu nội dung, sửa đọc loa hộp cảnh báo, chuyển `.env` sang `medium` cho mic thật; đồng thời ghi nhận rõ giới hạn thực tế tại Mục 7 của [`swarm_e2e_optimization_report.md`](file:///d:/Thesis/prototype/docs/swarm_e2e_optimization_report.md) (Cloud TTFT `~1.7–2.8s`, tranh chấp CPU khi bật đồng thời Gazebo/Nav2/YOLO/Piper làm tổng độ trễ lên `~4–5s`, backlog ROS 2 Đợt 2 & kịch bản Offline 100%).
* **Kế hoạch Tiếp theo (Kiểm chứng live ROS 2 WSL 2 & Phần cứng UBTECH Alpha Mini đầu năm sau):**
  - **Đã hoàn tất Kiểm toán Wave 1–5, Tối ưu Hội thoại & Vá STT (`13–15/12/2026` — Bản neo `v1.4-pre-alphamini`):** Sửa toàn bộ lỗi liên module `CM-1..CM-7`, an toàn ROS 2 Đợt 2 (`/estop_lock` `TRANSIENT_LOCAL` + `p=150`, Goal A/B race, Comms Watchdog, `RobotBackend`/`AlphaMiniAdapter`, `auto_init_pose=False` + `--auto-init-pose`, `PolygonStop=0.26m`, `auto_slam_explorer` LiDAR `0.0` & SIGINT), tối ưu hội thoại & dẫn đường thực chiến (Guardrail/Layer 2 câu chào hỏi khả năng, tổng quan RAG đa Điều, Anaphora `<= 12` từ, `_FACET_ANSWER_CUES`, dẫn đường ngữ cảnh động ROS 2 không hard-code qua `last_suggestion`/`last_answer`/`procedure_counter`, tách đồng hồ LLM khỏi chờ phát TTS trong `finalize()`), vá Whisper STT (`vad_filter=True`, `hotwords`, `repetition_penalty=1.15`, `without_timestamps=True`, `_trim_excess_edge_frames` cắt lặng 2 đầu), cô lập 100% SQLite/Audio/Chime khỏi `prototype/data/`, đạt **`236/236` Unit Tests (`24` suites: `222` offline [`221 PASS, 1 expected failure`] + `14` ROS 2 runtime PASS)**.
  - Bước tiếp theo: chạy kiểm thử tích hợp live khi bật Ubuntu WSL 2 + Gazebo/Nav2, và gắn SDK thật vào `AlphaMiniAdapter` khi có robot UBTECH Alpha Mini.
