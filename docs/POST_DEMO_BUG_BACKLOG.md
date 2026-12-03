# Danh sách Lỗi & Cải tiến Cần Xử lý Sau Demo (`POST_DEMO_BUG_BACKLOG`)

> **Ngày ghi nhận:** 2026-12-01 (Cập nhật tiến độ: **2026-12-03** trên nhánh `optimize`)  
> **Bối cảnh:** Tài liệu lưu lại toàn bộ các lỗi logic, race condition, rủi ro bảo mật/mạng, hạn chế chạy offline và khoảng trống kiểm thử đã phát hiện trước demo. **Đợt 1 (Pure Python `bridge_server.py`, `ws_client.py`, `bridge_client.py` + đồng bộ đặc tả ROS 2 + test bổ sung) đã được xử lý và kiểm chứng hoàn tất trên nhánh `optimize` (`209/209` tests / `24` suites).** Còn lại **Đợt 2** (chờ test trực tiếp trên Ubuntu WSL 2 + `twist_mux`/Gazebo thật) và **Đợt 3** (tùy chọn Offline 100%).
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

### 1.2. [ĐỢT 2 — Chờ WSL 2 / Gazebo] QoS `/estop_lock`, quét đồ thị 100 Hz và race condition trong `ros2_bridge_node.py`
* **Tệp:** [`ros2_bridge_node.py`](file:///d:/Thesis/prototype/src/ros/ros2_bridge_node.py), [`twist_mux.yaml`](file:///d:/Thesis/prototype/ros2_config/config/twist_mux.yaml)
* **Các điểm cần sửa:**
  1. **QoS `VOLATILE` cho `/estop_lock` với `timeout: 0.0` (`ros2_bridge_node.py:86-88`, `L168-L174`, `L414-L431`, `twist_mux.yaml:1-17`):** Publisher `/estop_lock` dùng QoS `VOLATILE` (depth `10`) và `_publish_estop_lock` khử trùng lặp nên chỉ bắn `Bool(False)` đúng 1 lần khi mở khóa (và 1 lần lúc khởi động trước khi DDS discovery xong). Với `timeout: 0.0` trong `twist_mux.yaml`, nếu `twist_mux` lỡ gói `False` hoặc restart sau node cầu nối, `cmd_vel_nav_out` (`priority: 10 < 50`) bị khóa vĩnh viễn.
     * *Hướng sửa:* Dùng `QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL)` cho `/estop_lock` (kiểm tra tương thích trực tiếp với `twist_mux` trên ROS 2 Lyrical thật) hoặc phát nhắc lại trạng thái mở khóa một số chu kỳ.
  2. **Query đồ thị DDS ở 100 Hz & đổi publisher đột ngột (`L228-L255`, `L448-L449`):** Timer `_process_incoming_commands` (`10 ms = 100 Hz`) gọi `_publish_velocity(0.0, 0.0)` suốt thời gian giữ E-Stop, kéo theo `_maybe_switch_cmd_vel_type()` gọi `get_subscriptions_info_by_topic()` 100 lần/giây. Nếu chuyển `Twist` ↔ `TwistStamped`, publisher cũ bị hủy và publisher mới `publish()` ngay không chờ DDS endpoint matching.
     * *Hướng sửa:* Cache/throttle kiểm tra topology (VD: mỗi `0.5s–1.0s` hoặc khi đổi mode), không quét graph 100 Hz trong vòng lặp E-Stop.
  3. **Race condition giữa Goal A (đang hủy) và Goal B (đang gửi) (`L624-L660`, `L740-L797`):** `_send_nav2_goal` gán `self._current_goal_handle = None; self._active_goal_seq = None` trước khi Goal B hoàn tất `send_goal_async`. Nếu callback kết quả của Goal A về trong khoảng trống này, `_on_nav_result` check `self._active_goal_seq is None` và hiểu nhầm là `is_current = True`.
     * *Hướng sửa:* Theo dõi riêng `self._inflight_goal_seq` và chỉ xóa `_active_goal_seq` bằng cơ chế chuyển đổi nguyên tử theo số thứ tự goal.
  4. **Truy cập `rclpy` xuyên luồng & TX polling (`L390-L398`, `L850`, `L865-L882`):** `_ws_reconnect_loop` (trên `_ws_thread`) gọi `_push_bridge_status()` -> `self._nav_client.server_is_ready()` và cập nhật `_last_reported_nav2` / `_last_status_sent` song song với timer ROS main thread; `_sender()` poll `self._tx_queue.empty()` bằng `await asyncio.sleep(0.02)` gây jitter tới `20 ms`.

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
* **Mismatch chiều embedding giữa Gemini và Ollama ([`chroma.sqlite3`](file:///d:/Thesis/prototype/vector_db/chroma.sqlite3), [`ingest.py`](file:///d:/Thesis/prototype/src/rag/ingest.py)):** Vector DB hiện tại lưu `47` chunks với `3072` chiều (`gemini-embedding-001`). Nếu muốn chuyển `.env` sang `LLM_PROVIDER=ollama` (`bge-m3` = `1024` chiều) cho kịch bản không mạng, cần xây thêm cơ chế tự tách thư mục `vector_db` theo provider/model embedding hoặc tự cảnh báo sớm + hỗ trợ rebuild dễ dàng.
* **BM25 fallback khi mất mạng ([`retriever.py#L268-L271`](file:///d:/Thesis/prototype/src/rag/retriever.py#L268-L271)):** `_hybrid_bm25_fusion` hiện chỉ tự kéo tài liệu từ BM25 khi `has_code=True` (có số hiệu/từ khóa mã), khiến các câu hỏi thường mất cả dense retrieval khi Embedding API sập.
* **Multimodal VQA ([`visual_context.py`](file:///d:/Thesis/prototype/src/vision/visual_context.py#L210-L224)):** Hiện chỉ gọi `google.genai` (Gemini API), chưa có nhánh fallback sang Vision-Language Model cục bộ (như Ollama VLM) khi mất mạng.
* **STT cache offline ([`stt.py`](file:///d:/Thesis/prototype/src/audio/stt.py#L66-L85)):** Bổ sung tùy chọn `local_files_only` / kiểm tra cache HuggingFace trước khi load để không treo chờ mạng khi khởi động không Internet.

### 3.2. Tài liệu & Kiểm thử tự động còn thiếu
* **[ĐÃ XỬ LÝ] Đồng bộ tài liệu kiến trúc ROS 2:** Đã cập nhật [`robot_ros2_system_integration_spec.md`](file:///d:/Thesis/prototype/docs/robot_ros2_system_integration_spec.md) theo hiện thực `aiohttp.web` + WebSocket RFC 6455, `"action": "navigate_to_pose"`, 4 tọa độ `office_slam_map.yaml`, `twist_mux.yaml` và `ROS_BRIDGE_TOKEN`.
* **Các test case đã bổ sung & còn lại:**
  * ✅ **[ĐÃ BỔ SUNG (`test_10`, `test_11` trong `test_ros2_bridge_runtime.py`)]** Unit/runtime test `get_wsl_gateway_ip()` (parse hex + `/etc/resolv.conf`), frame WS phân mảnh qua timeout, `_encode_frame` `>= 65536` bytes, payload cap, xác thực token `401` và va chạm nhiều client `role=ros2`.
  * ⏳ **[ĐỢT 2 — Chờ WSL 2]** Kiểm thử E2E thực tế trên Ubuntu WSL 2 / ROS 2 Lyrical + `twist_mux` (với `rclpy` thật thay cho stub trong [`test_ros2_bridge_node.py`](file:///d:/Thesis/prototype/tests/test_ros2_bridge_node.py)) cho kịch bản `/estop_lock` `TRANSIENT_LOCAL` và chuỗi `emergency_stop -> navigate_to_pose`.
  * ⏳ **[Tùy chọn]** Kiểm thử luồng wiring CLI `main.py --mode dev --ros-server` / `--no-ros`.
