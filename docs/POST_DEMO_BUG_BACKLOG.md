# Danh sách Lỗi & Cải tiến Cần Xử lý Sau Demo (`POST_DEMO_BUG_BACKLOG`)

> **Ngày ghi nhận:** 2026-12-01  
> **Bối cảnh:** Tài liệu lưu lại toàn bộ các lỗi logic, race condition, rủi ro bảo mật/mạng, hạn chế chạy offline và khoảng trống kiểm thử đã phát hiện trong quá trình rà soát hệ thống trước demo — **chủ động hoãn sửa** để giữ ổn định nhánh chạy demo pre-thesis.
>
> **Đã xử lý trước demo (không nằm trong backlog sửa lại):** Các điểm chống crash/fatal ngay khi khởi động ở [`recorder.py`](file:///d:/Thesis/prototype/src/audio/recorder.py), [`stt.py`](file:///d:/Thesis/prototype/src/audio/stt.py), [`detector.py`](file:///d:/Thesis/prototype/src/vision/detector.py), [`hud_renderer.py`](file:///d:/Thesis/prototype/src/vision/hud_renderer.py), [`dev_mode.py`](file:///d:/Thesis/prototype/dev_mode.py), [`dialogue_manager.py`](file:///d:/Thesis/prototype/src/rag/dialogue_manager.py), [`pipeline.py`](file:///d:/Thesis/prototype/src/pipeline.py), [`bridge_server.py`](file:///d:/Thesis/prototype/src/ros/bridge_server.py#L586-L593), [`ros2_bridge_node.py`](file:///d:/Thesis/prototype/src/ros/ros2_bridge_node.py#L967-L999), [`main.py`](file:///d:/Thesis/prototype/main.py#L208-L210) (đã kiểm chứng bằng [`test_startup_resilience.py`](file:///d:/Thesis/prototype/tests/test_startup_resilience.py)).

---

## 1. Mức độ High — Cầu nối Windows 11 ↔ WSL 2 (`src/ros/`)

### 1.1. Bảo mật, đa kết nối `ros2` và vòng đời server trên `bridge_server.py`
* **Tệp:** [`bridge_server.py`](file:///d:/Thesis/prototype/src/ros/bridge_server.py)
* **Các điểm cần sửa:**
  1. **Thiếu xác thực REST & WebSocket (`L49`, `L248-L361`, `L421`, `L587`):** Server bind mặc định `0.0.0.0:8765`, không kiểm tra token hay shared secret cho `/ws` và toàn bộ endpoint điều khiển (`POST /api/stop`, `/api/cmd_vel`, `/api/navigate`, `/api/init_pose`, `/api/cancel`). Khi mở Windows Firewall cho WSL 2 NAT (`172.x.x.x -> host:8765`), các thiết bị cùng mạng LAN có thể gửi lệnh trực tiếp vào robot.
     * *Hướng sửa:* Thêm shared secret/bearer token tùy chọn qua biến môi trường (VD: `ROS_BRIDGE_TOKEN`) kiểm tra ở cả header REST và query/header `/ws`.
  2. **Cho phép nhiều client `role=ros2` đồng thời (`L49`, `L419-L425`, `L458-L466`):** `state.ros_clients` cho phép nhiều WebSocket `role=ros2` cùng tồn tại và `_broadcast_ws(state.ros_clients, ...)` phát lệnh vận động/Nav2 tới tất cả. Nếu socket cũ chưa kịp timeout `heartbeat=15.0` khi client mới reconnect, lệnh bị thực thi trùng lặp.
     * *Hướng sửa:* Áp dụng chính sách single-active-node (đá hoặc thay thế kết nối `role=ros2` cũ khi có kết nối mới hợp lệ, hoặc gắn `client_id`).
  3. **Nuốt exception & thiếu reset state (`L184`, `L455`, `L552-L573`):** `_emit_callback` và `handle_websocket` có `except Exception: pass` làm khó trace lỗi; `BridgeServerRunner.stop()` dừng `_loop` nhưng không reset `self._app` và `self._loop`.

### 1.2. QoS `/estop_lock`, quét đồ thị 100 Hz và race condition trong `ros2_bridge_node.py`
* **Tệp:** [`ros2_bridge_node.py`](file:///d:/Thesis/prototype/src/ros/ros2_bridge_node.py), [`twist_mux.yaml`](file:///d:/Thesis/prototype/ros2_config/config/twist_mux.yaml)
* **Các điểm cần sửa:**
  1. **QoS `VOLATILE` cho `/estop_lock` với `timeout: 0.0` (`ros2_bridge_node.py:86-88`, `L168-L174`, `L414-L431`, `twist_mux.yaml:1-17`):** Publisher `/estop_lock` dùng QoS `VOLATILE` (depth `10`) và `_publish_estop_lock` khử trùng lặp nên chỉ bắn `Bool(False)` đúng 1 lần khi mở khóa (và 1 lần lúc khởi động trước khi DDS discovery xong). Với `timeout: 0.0` trong `twist_mux.yaml`, nếu `twist_mux` lỡ gói `False` hoặc restart sau node cầu nối, `cmd_vel_nav_out` (`priority: 10 < 50`) bị khóa vĩnh viễn.
     * *Hướng sửa:* Dùng `QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL)` cho `/estop_lock` (kiểm tra tương thích trực tiếp với `twist_mux` trên ROS 2 Lyrical thật) hoặc phát nhắc lại trạng thái mở khóa một số chu kỳ.
  2. **Query đồ thị DDS ở 100 Hz & đổi publisher đột ngột (`L228-L255`, `L448-L449`):** Timer `_process_incoming_commands` (`10 ms = 100 Hz`) gọi `_publish_velocity(0.0, 0.0)` suốt thời gian giữ E-Stop, kéo theo `_maybe_switch_cmd_vel_type()` gọi `get_subscriptions_info_by_topic()` 100 lần/giây. Nếu chuyển `Twist` ↔ `TwistStamped`, publisher cũ bị hủy và publisher mới `publish()` ngay không chờ DDS endpoint matching.
     * *Hướng sửa:* Cache/throttle kiểm tra topology (VD: mỗi `0.5s–1.0s` hoặc khi đổi mode), không quét graph 100 Hz trong vòng lặp E-Stop.
  3. **Race condition giữa Goal A (đang hủy) và Goal B (đang gửi) (`L624-L660`, `L740-L797`):** `_send_nav2_goal` gán `self._current_goal_handle = None; self._active_goal_seq = None` trước khi Goal B hoàn tất `send_goal_async`. Nếu callback kết quả của Goal A về trong khoảng trống này, `_on_nav_result` check `self._active_goal_seq is None` và hiểu nhầm là `is_current = True`.
     * *Hướng sửa:* Theo dõi riêng `self._inflight_goal_seq` và chỉ xóa `_active_goal_seq` bằng cơ chế chuyển đổi nguyên tử theo số thứ tự goal.
  4. **Truy cập `rclpy` xuyên luồng & TX polling (`L390-L398`, `L850`, `L865-L882`):** `_ws_reconnect_loop` (trên `_ws_thread`) gọi `_push_bridge_status()` -> `self._nav_client.server_is_ready()` và cập nhật `_last_reported_nav2` / `_last_status_sent` song song với timer ROS main thread; `_sender()` poll `self._tx_queue.empty()` bằng `await asyncio.sleep(0.02)` gây jitter tới `20 ms`.

### 1.3. Hạn chế trong `ws_client.py`
* **Tệp:** [`ws_client.py`](file:///d:/Thesis/prototype/src/ros/ws_client.py)
* **Các điểm cần sửa:**
  1. **Mất state phân mảnh WebSocket khi `recv_text()` timeout (`L180-L225`):** `fragments` và `current_opcode` là biến cục bộ nên nếu timeout xảy ra sau frame đầu (`FIN=0`, `opcode=0x1`) và trước frame tiếp theo (`opcode=0x0`), dữ liệu mảnh trước bị vứt bỏ và frame sau bị bỏ qua (`L220`).
     * *Hướng sửa:* Đưa `self._fragments` và `self._current_opcode` thành thuộc tính của `StdlibWebSocketClient`.
  2. **Thiếu giới hạn kích thước payload (`L243`) & kiểm tra handshake lỏng (`L139`):** `_read_frame()` đọc trực tiếp payload 64-bit length qua `readexactly()` không có trần tối đa (`max_payload_bytes`); kiểm tra HTTP upgrade dùng `"101" not in status_line` thay vì parse chính xác mã trạng thái `101`.
  3. **Dò WSL gateway & thứ tự URL (`L21-L61`):** `get_wsl_gateway_ip()` chỉ đọc `/proc/net/route`, chưa fallback `/etc/resolv.conf` nếu VPN đổi bảng route; `build_candidate_bridge_urls()` thử `127.0.0.1` trước `wsl_gw` gây trễ thêm 1 nhịp TCP ở WSL 2 NAT mode.

---

## 2. Mức độ Medium — `bridge_client.py` (NLU, Đồng bộ trạng thái & Thread-safety)

* **Tệp:** [`bridge_client.py`](file:///d:/Thesis/prototype/src/ros/bridge_client.py)
* **Các điểm cần sửa:**
  1. **Lệch pha `nav2_ready` khi gọi dẫn đường (`bridge_client.py:329-L356` vs `bridge_server.py:352-L361`):** `POST /api/navigate` broadcast `navigate_to_pose` sang ROS 2 ngay lập tức, nhưng `bridge_client.py` lại đọc `nav2_ready` cache (~4s). Nếu cache stale `False`, robot nói *"Nav2 hiện chưa được bật"* trong khi goal thực tế đã chạy; ngược lại nếu stale `True`, robot mời đi theo trước khi ROS 2 báo `"unavailable"`.
  2. **False-positive NLU ở `MOTION_RULES` (`L41-L74`, `L183-L195`):** Các rule chuyển động (`tiến lên`, `lùi lại`, `rẽ trái`, `rẽ phải`, `quay phải`...) không có guard câu nghi vấn (`has_interrogative` / `starts_with_procedural`), nên câu hỏi như *"Có cần lùi lại xếp hàng không?"* vẫn kích hoạt lệnh `cmd_vel`.
  3. **Khớp alias kiểu chuỗi con (`L145-L148`):** `if alias in slug:` dễ dính nhầm alias ngắn trong cụm từ dài hơn (nên chuẩn hóa khớp ranh giới từ/cụm từ).
  4. **Thread-safety & nuốt lỗi Monitor (`L204`, `L427-L446`):** Dùng chung một `self._session = requests.Session()` không lock nếu nhiều luồng pipeline gọi đồng thời; `ROSBridgeMonitor._monitor_forever()` bắt `except Exception: pass` làm ẩn lỗi kết nối/URL.

---

## 3. Mức độ Medium / Low — Chạy Offline 100%, Tài liệu & Khoảng trống Kiểm thử

### 3.1. Cải thiện khả năng chạy Offline hoàn toàn (không 4G)
* **Mismatch chiều embedding giữa Gemini và Ollama ([`chroma.sqlite3`](file:///d:/Thesis/prototype/vector_db/chroma.sqlite3), [`ingest.py`](file:///d:/Thesis/prototype/src/rag/ingest.py)):** Vector DB hiện tại lưu `47` chunks với `3072` chiều (`gemini-embedding-001`). Nếu muốn chuyển `.env` sang `LLM_PROVIDER=ollama` (`bge-m3` = `1024` chiều) cho kịch bản không mạng, cần xây thêm cơ chế tự tách thư mục `vector_db` theo provider/model embedding hoặc tự cảnh báo sớm + hỗ trợ rebuild dễ dàng.
* **BM25 fallback khi mất mạng ([`retriever.py#L268-L271`](file:///d:/Thesis/prototype/src/rag/retriever.py#L268-L271)):** `_hybrid_bm25_fusion` hiện chỉ tự kéo tài liệu từ BM25 khi `has_code=True` (có số hiệu/từ khóa mã), khiến các câu hỏi thường mất cả dense retrieval khi Embedding API sập.
* **Multimodal VQA ([`visual_context.py`](file:///d:/Thesis/prototype/src/vision/visual_context.py#L210-L224)):** Hiện chỉ gọi `google.genai` (Gemini API), chưa có nhánh fallback sang Vision-Language Model cục bộ (như Ollama VLM) khi mất mạng.
* **STT cache offline ([`stt.py`](file:///d:/Thesis/prototype/src/audio/stt.py#L66-L85)):** Bổ sung tùy chọn `local_files_only` / kiểm tra cache HuggingFace trước khi load để không treo chờ mạng khi khởi động không Internet.

### 3.2. Tài liệu & Kiểm thử tự động còn thiếu
* **Đồng bộ tài liệu kiến trúc ROS 2:** [`robot_ros2_system_integration_spec.md`](file:///d:/Thesis/prototype/docs/robot_ros2_system_integration_spec.md#L29-L94) vẫn mô tả bản thiết kế cũ (`FastAPI Async / ZeroMQ`, `"action": "navigate_to_location"`, tọa độ `(12.45, 8.30)` thay vì `(3.80, 0.00)`, `/cmd_vel Twist` chưa có `TwistStamped` / `twist_mux`). Cần gắn nhãn lịch sử Week 4 và cập nhật đồng bộ với hiện thực `aiohttp.web` + WebSocket RFC 6455 như đã kiểm chứng trong [`week5_ros2_evaluation_report.md`](file:///d:/Thesis/prototype/docs/week5_ros2_evaluation_report.md).
* **Các test case cần viết bổ sung sau demo:**
  * Unit test cho `get_wsl_gateway_ip()` (parse hex từ `/proc/net/route`), frame WS phân mảnh qua timeout và frame `>= 65536` bytes trong `ws_client.py`.
  * Integration test va chạm nhiều client `role=ros2` trên `bridge_server.py`.
  * Kiểm thử E2E thực tế trên Ubuntu WSL 2 / ROS 2 Lyrical + `twist_mux` (với `rclpy` thật thay cho stub trong [`test_ros2_bridge_node.py`](file:///d:/Thesis/prototype/tests/test_ros2_bridge_node.py)) cho kịch bản `/estop_lock` `TRANSIENT_LOCAL` và chuỗi `emergency_stop -> navigate_to_pose`.
  * Kiểm thử luồng wiring CLI `main.py --mode dev --ros-server` / `--no-ros`.
