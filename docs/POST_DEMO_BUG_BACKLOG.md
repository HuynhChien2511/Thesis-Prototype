# Danh sách Lỗi & Cải tiến Cần Xử lý Sau Demo (`POST_DEMO_BUG_BACKLOG`)

> **Ngày ghi nhận:** 2026-12-01 (Cập nhật tiến độ: **2026-12-15** — Đợt 1 + Đợt 2 ROS 2 Safety, Wave 1–5 Audit, Dẫn đường Ngữ cảnh, Kháng lỗi STT ROS 2 & Vá lặp Whisper: **`236/236` tests / `24` suites**)  
> **Bối cảnh:** Toàn bộ các lỗi logic, race condition, bảo mật/mạng IPC, cấu hình Nav2/`twist_mux`, `RobotBackend` abstraction và cô lập test trong **Đợt 1** và **Đợt 2** (từ rà soát kiểm toán Wave 1–5 ngày `10–13/12/2026`) đã được khắc phục và kiểm chứng qua `unittest` (**`232/232`**). Hiện chỉ còn phần **kiểm nghiệm trực tiếp trên Gazebo/Robot thật** (khi bật WSL 2/phần cứng) và tùy chọn **Đợt 3 (Offline 100%)**.
>
> **Đã xử lý trước demo (không nằm trong backlog sửa lại):** Các điểm chống crash/fatal ngay khi khởi động ở [`recorder.py`](file:///d:/Thesis/prototype/src/audio/recorder.py), [`stt.py`](file:///d:/Thesis/prototype/src/audio/stt.py), [`detector.py`](file:///d:/Thesis/prototype/src/vision/detector.py), [`hud_renderer.py`](file:///d:/Thesis/prototype/src/vision/hud_renderer.py), [`dev_mode.py`](file:///d:/Thesis/prototype/dev_mode.py), [`dialogue_manager.py`](file:///d:/Thesis/prototype/src/rag/dialogue_manager.py), [`pipeline.py`](file:///d:/Thesis/prototype/src/pipeline.py), [`bridge_server.py`](file:///d:/Thesis/prototype/src/ros/bridge_server.py), [`ros2_bridge_node.py`](file:///d:/Thesis/prototype/src/ros/ros2_bridge_node.py#L967-L999), [`main.py`](file:///d:/Thesis/prototype/main.py#L208-L210) (đã kiểm chứng bằng [`test_startup_resilience.py`](file:///d:/Thesis/prototype/tests/test_startup_resilience.py)).

---

## 1. Mức độ High — Cầu nối Windows 11 ↔ WSL 2 (`src/ros/`)

### 1.1. [ĐÃ XỬ LÝ — Đợt 1 (`optimize`)] Bảo mật, đa kết nối `ros2` và vòng đời server trên `bridge_server.py`
* **Tệp:** [`bridge_server.py`](file:///d:/Thesis/prototype/src/ros/bridge_server.py)
* **Đã khắc phục (`2026-12-03`):**
  1. **Xác thực REST & WebSocket (`ROS_BRIDGE_TOKEN`):** Kiểm tra constant-time (`hmac.compare_digest`) qua `Authorization: Bearer ...`, `X-Bridge-Token` hoặc `?token=` cho tất cả endpoint `/api/*` và `/ws` (trả `401 Unauthorized` khi sai/thiếu token; giữ `/health` kèm `auth_required`).
  2. **Single-active `role=ros2`:** Thu hồi và đóng kết nối `ros2` cũ (code `4000`) khi có node mới kết nối, triệt tiêu phát trùng lệnh khi reconnect.
  3. **Log exception & reset state:** Bỏ `except Exception: pass` ở `_emit_callback` / `handle_websocket`; reset `_app`, `_runner`, `_loop`, `bound_port` sạch trong `BridgeServerRunner.stop()`.
  * **Kiểm chứng:** `test_10_bridge_token_auth_and_single_ros2_client_collision` trong [`test_ros2_bridge_runtime.py`](file:///d:/Thesis/prototype/tests/test_ros2_bridge_runtime.py).

### 1.2. [ĐÃ XỬ LÝ — Wave 4 (`2026-12-13`)] QoS `/estop_lock`, quét đồ thị 100 Hz, Goal Race, Comms Watchdog & `RobotBackend`
* **Tệp:** [`ros2_bridge_node.py`](file:///d:/Thesis/prototype/src/ros/ros2_bridge_node.py), [`twist_mux.yaml`](file:///d:/Thesis/prototype/ros2_config/config/twist_mux.yaml), [`nav2_waffle_params.yaml`](file:///d:/Thesis/prototype/ros2_config/config/nav2_waffle_params.yaml), [`robot_nav2_navigation.launch.py`](file:///d:/Thesis/prototype/ros2_config/launch/robot_nav2_navigation.launch.py), [`auto_slam_explorer.py`](file:///d:/Thesis/prototype/ros2_config/scripts/auto_slam_explorer.py)
* **Đã khắc phục (`2026-12-13`):**
  1. **QoS `TRANSIENT_LOCAL` & Priority `/estop_lock`:** Đổi publisher `/estop_lock` sang `DurabilityPolicy.TRANSIENT_LOCAL` và nâng `locks.estop.priority: 150` trong `twist_mux.yaml` (`> bridge p=100` & `navigation p=10`); bỏ `GroupAction(SetRemap)` toàn cục trong Nav2 launch để `controller_server → velocity_smoother → collision_monitor (PolygonStop)` phát đúng qua `cmd_vel_nav_out → twist_mux`.
  2. **Throttle quét đồ thị DDS & chống đổi publisher khi phanh:** Giới hạn `_maybe_switch_cmd_vel_type(force=False)` >= `1.0s` và bỏ qua khi đang giữ E-Stop.
  3. **Sửa race condition Goal A/B & an toàn `cmd_vel`:** Bảo vệ `_active_goal_seq`/`_inflight_goal_seq` trong `_on_nav_result()`, chặn phát `cmd_vel` vận tốc khác 0 với `duration_sec <= 0` (`protocol.py`, `bridge_server.py`, `ros2_bridge_node.py`), hủy Nav2 goal khi nhận `cmd_vel` di chuyển, bổ sung **Comms Watchdog** tự dừng xe nếu rớt kết nối bridge khi đang chạy, và đổi mặc định `auto_init_pose=False` (kèm `--auto-init-pose` cho sim).
  4. **Trừu tượng hóa `RobotBackend`:** Tách [`RobotIntentParser`](file:///d:/Thesis/prototype/src/ros/bridge_client.py), [`RobotBackend`](file:///d:/Thesis/prototype/src/ros/bridge_client.py), `ROS2BridgeBackend`, `AlphaMiniAdapter` và kênh HTTP E-Stop riêng không bị block bởi `navigate_to`; sửa nhận diện WSL thật vs Linux trong [`ws_client.py`](file:///d:/Thesis/prototype/src/ros/ws_client.py).
  * **Kiểm chứng:** `15/15` trong `test_ros2_ipc_bridge` + `test_ros2_bridge_node`, `13/13` live runtime trong `test_ros2_bridge_runtime`, YAML parse OK, và hồi quy `RobotBackend` trong `test_sprint6_enhancements.py`. *(Khuyến nghị chạy kiểm tra lại một lượt trên Ubuntu WSL 2 + Gazebo/RViz2 khi bật mô phỏng thực tế).*

### 1.3. [ĐÃ XỬ LÝ — Đợt 1 (`optimize`)] Hạn chế trong `ws_client.py`
* **Tệp:** [`ws_client.py`](file:///d:/Thesis/prototype/src/ros/ws_client.py)
* **Đã khắc phục (`2026-12-03`):**
  1. Đưa `self._fragments` và `self._current_opcode` thành thuộc tính của `StdlibWebSocketClient` (không mất mảnh đầu khi `recv_text()` timeout).
  2. Bổ sung `max_payload_bytes` (mặc định `4 MB`) chặn frame 64-bit quá cỡ trước `readexactly()`, parse chặt mã trạng thái HTTP `101`, và truyền token xác thực qua header khi có `ROS_BRIDGE_TOKEN`.
  3. Bổ sung fallback `/etc/resolv.conf` trong `get_wsl_gateway_ip()` và ưu tiên `wsl_gw` trước `127.0.0.1` trong `build_candidate_bridge_urls()`.
  * **Kiểm chứng:** `test_11_ws_client_fragmentation_timeout_payload_cap_and_wsl_gateway` trong [`test_ros2_bridge_runtime.py`](file:///d:/Thesis/prototype/tests/test_ros2_bridge_runtime.py).

---

## 2. [ĐÃ XỬ LÝ — Đợt 1 (`optimize`)] Mức độ Medium — `bridge_client.py` (NLU, Đồng bộ trạng thái & Thread-safety)

* **Tệp:** [`bridge_client.py`](file:///d:/Thesis/prototype/src/ros/bridge_client.py)
* **Đã khắc phục (`2026-12-03`):**
  1. **Đồng bộ `nav2_ready` khi gọi dẫn đường:** Kiểm tra lại `/health` nếu `navigate_to` báo `nav2_ready=False`, tránh báo nhầm khi trạng thái vừa lật `True`.
  2. **Chống False-positive `MOTION_RULES`:** Chặn lệnh `cmd_vel` khi `has_interrogative` hoặc `starts_with_procedural` là `True`.
  3. **Khớp alias theo ranh giới từ:** Thay `if alias in slug:` bằng regex `(?:^|_){alias}(?:$|_)`.
  4. **Thread-safety & log Monitor:** Bọc `requests.Session` bằng `self._session_lock` (kèm header `ROS_BRIDGE_TOKEN`), và thay `except Exception: pass` trong `ROSBridgeMonitor._monitor_forever()` bằng `_log_monitor_error()` có throttle 30s.
  * **Kiểm chứng:** `test_12_nlu_motion_question_guard_and_word_boundary_alias` trong [`test_ros2_bridge_runtime.py`](file:///d:/Thesis/prototype/tests/test_ros2_bridge_runtime.py).

---

## 3. Mức độ Medium / Low — Chạy Offline 100%, Tài liệu & Khoảng trống Kiểm thử

### 3.1. Cải thiện khả năng chạy Offline hoàn toàn (không 4G)
* **Mismatch chiều embedding giữa Gemini và Ollama ([`chroma.sqlite3`](file:///d:/Thesis/prototype/vector_db/chroma.sqlite3), [`ingest.py`](file:///d:/Thesis/prototype/src/rag/ingest.py)):** Vector DB hiện tại lưu `55` chunks (`12` thủ tục) với `3072` chiều (`gemini-embedding-001`). Nếu muốn chuyển `.env` sang `LLM_PROVIDER=ollama` (`bge-m3` = `1024` chiều) cho kịch bản không mạng, cần xây thêm cơ chế tự tách thư mục `vector_db` theo provider/model embedding hoặc tự cảnh báo sớm + hỗ trợ rebuild dễ dàng.
* **BM25 fallback khi mất mạng ([`retriever.py#L268-L271`](file:///d:/Thesis/prototype/src/rag/retriever.py#L268-L271)):** `_hybrid_bm25_fusion` hiện chỉ tự kéo tài liệu từ BM25 khi `has_code=True` (có số hiệu/từ khóa mã), khiến các câu hỏi thường mất cả dense retrieval khi Embedding API sập.
* **Multimodal VQA ([`visual_context.py`](file:///d:/Thesis/prototype/src/vision/visual_context.py#L210-L224) & [`llm_adapter.py`](file:///d:/Thesis/prototype/src/llm_adapter.py)):** Đã bổ sung nhánh gửi ảnh qua OpenAI/Ollama (`/v1` image_url) khi đổi `LLM_PROVIDER`, nhưng chưa tự fallback sang model cục bộ khi Gemini đang active và mất mạng.
* **STT cache offline ([`stt.py`](file:///d:/Thesis/prototype/src/audio/stt.py)):** Đã hỗ trợ nạp cache cục bộ (`local_files_only=True` fallback) khi offline hoàn toàn mà không treo mạng.

### 3.2. Tài liệu & Kiểm thử tự động còn thiếu
* **[ĐÃ XỬ LÝ] Đồng bộ tài liệu kiến trúc ROS 2:** Đã cập nhật [`robot_ros2_system_integration_spec.md`](file:///d:/Thesis/prototype/docs/robot_ros2_system_integration_spec.md) theo hiện thực `aiohttp.web` + WebSocket RFC 6455, `"action": "navigate_to_pose"`, 4 tọa độ `office_slam_map.yaml`, `twist_mux.yaml` và `ROS_BRIDGE_TOKEN`.
* **Các test case đã bổ sung & còn lại:**
  * ✅ **[ĐÃ BỔ SUNG (`test_10`, `test_11` trong `test_ros2_bridge_runtime.py`)]** Unit/runtime test `get_wsl_gateway_ip()` (parse hex + `/etc/resolv.conf`), frame WS phân mảnh qua timeout, `_encode_frame` `>= 65536` bytes, payload cap, xác thực token `401` và va chạm nhiều client `role=ros2`.
  * ✅ **[ĐÃ BỔ SUNG (`Wave 5`, `232/232` tests)]** Cô lập 100% SQLite/Audio/Chime test trong `TemporaryDirectory()`, bổ sung kiểm thử hồi quy 12 thủ tục (BHYT & Hộ kinh doanh), `UnifiedLLMAdapter`, `RobotBackend` / `AlphaMiniAdapter`, `protocol.py` `duration_sec <= 0`, hồi quy bản vá `13/12`, và kiểm tra sạch dữ liệu `data/`.
  * ⏳ **[Chờ chạy thật WSL 2]** Chạy kiểm chứng tích hợp live trên Ubuntu WSL 2 / ROS 2 Lyrical + `twist_mux` + Gazebo (với `rclpy` thật) cho kịch bản `/estop_lock` `TRANSIENT_LOCAL` (`p=150`) và `emergency_stop -> navigate_to_pose`.
  * ⏳ **[Tùy chọn]** Kiểm thử luồng wiring CLI `main.py --mode dev --ros-server` / `--no-ros`.

---

## 4. Ghi nhận ngày 2026-12-14 — Lỗi Whisper STT Lặp Prompt khi Có Khoảng Lặng Đầu Clip (`[ĐÃ XỬ LÝ — 2026-12-15]`)

* **Hiện tượng thực tế (`last_recording.wav` — `3.40s`, `16 kHz`, `peak=0.9799`):**
  * Âm thanh thật trong file (`1.75s – 3.00s`) nói rất rõ: *"Tôi muốn đăng ký giấy khai sinh"*, nhưng `SpeechToText.transcribe()` trả về chuỗi lặp sai kéo dài `5.19s`: `"Tập hỗ trợ của UBND là tập hỗ trợ của đăng ký, đăng ký, khai sinh, đăng ký khai sinh."` (khi tái kiểm chứng ra lặp `"Đăng ký kết hôn... phòng công chứng, phòng công chứng..."` mất `7.03s`).
* **Nguyên nhân gốc đã kiểm chứng bằng đo phổ & ablation:**
  1. `0.00s – 1.75s` đầu file là im lặng chờ (`rms <= 0.0066`): [`AudioRecorder.record_until_event()`](file:///d:/Thesis/prototype/src/audio/recorder.py#L348-L350) mới cắt khoảng lặng đuôi (`_trim_excess_tail_frames`), chưa cắt khoảng lặng đầu trước khi cất tiếng.
  2. `WHISPER_VAD_FILTER` đang `False` trong [`src/audio/stt.py`](file:///d:/Thesis/prototype/src/audio/stt.py#L315) nên decoder chạy qua toàn bộ `1.75s` im lặng đầu.
  3. [`DEFAULT_ADMIN_PROMPT`](file:///d:/Thesis/prototype/src/audio/stt.py#L58-L62) liệt kê chuỗi từ khóa dài trong `initial_prompt`, khiến Whisper `medium` bám token prompt trên đoạn im lặng đầu và rơi vào vòng lặp decoder.
* **Phương án sửa đã thử nghiệm đạt chuẩn ngay trên `last_recording.wav` (`7.03s -> 0.58s`, chính xác 100%):**
  1. **`src/audio/stt.py` + `src/config.py`:** Bật `vad_filter=True` mặc định (`threshold=0.5`, `min_silence_duration_ms=300`, `speech_pad_ms=250`), chuyển danh sách từ khóa hành chính từ `initial_prompt` sang **`hotwords=...`** của `faster-whisper`, bổ sung `repetition_penalty=1.15`, `no_repeat_ngram_size=3`, và bật `without_timestamps=True`. *(Kết quả đo trên `last_recording.wav`: `0.58s` → `"tôi muốn đăng ký giấy khai sinh"`, `avg_logprob = -0.21`).*
  2. **`src/audio/recorder.py`:** Bổ sung cắt khoảng lặng thừa ở đầu clip tương tự `_trim_excess_tail_frames` trong `record_until_event()` (giữ biên đệm `0.25s` trước khi giọng nói bắt đầu).
  3. **Kiểm thử:** Thêm ca test hồi quy Whisper chống lặp prompt / lọc khoảng lặng đầu vào [`tests/test_audio_recorder_stt.py`](file:///d:/Thesis/prototype/tests/test_audio_recorder_stt.py) và chạy lại toàn bộ 24 suite.
