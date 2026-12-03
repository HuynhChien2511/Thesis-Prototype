# 🤖 ĐẶC TẢ GIAO DIỆN TÍCH HỢP HỆ THỐNG ROBOT ROS 2 VÀ TRỢ LÝ THOẠI (TASK 5)

> **Tài liệu khởi tạo:** Tuần 4 (Sprint 4) theo chỉ đạo của GVHD TS. Lê Thanh Lành  
> **Đồng bộ hiện trạng thực tế:** `2026-12-03` (Nhánh `optimize` — khớp hiện thực [`src/ros/`](file:///d:/Thesis/prototype/src/ros/) và [`ros2_config/`](file:///d:/Thesis/prototype/ros2_config/) đã kiểm chứng trong [`week5_ros2_evaluation_report.md`](file:///d:/Thesis/prototype/docs/week5_ros2_evaluation_report.md))
>
> *Ghi chú lịch sử (Week 4 → Hiện tại):* Bản nháp thiết kế Tuần 4 từng đề xuất `FastAPI Async / ZeroMQ`, `"action": "navigate_to_location"`, tọa độ giả định `(12.45, 8.30)` và topic `/cmd_vel Twist`. Từ Sprint 5–6 trở đi, hệ thống đã hiện thực thống nhất trên **`aiohttp.web` REST + RFC 6455 WebSocket (`:8765`)**, chuẩn **`"action": "navigate_to_pose"`**, tọa độ SLAM thật (`office_slam_map.yaml`), và trọng tài **`twist_mux` (`/cmd_vel_nav_out` + `/cmd_vel_bridge` + `/estop_lock`)** hỗ trợ tự động cả `TwistStamped` lẫn `Twist`.

---

## 1. MÔ HÌNH TRUYỀN THÔNG LIÊN TIẾN TRÌNH IPC (WINDOWS AI <-> WSL 2 ROS 2)

Hệ thống được tổ chức theo kiến trúc **Heterogeneous Multi-OS Bridge (Cầu nối Đa hệ điều hành Lai)**:
- **Phía Windows 11 (AI Subsystem):** Chạy thu âm Microphone (`AudioRecorder`), Faster-Whisper STT (CUDA FP16), Guardrail + Dialogue Manager (SQLite WAL), RAG (ChromaDB Cosine `0.70` + BM25 + 3-tier Cache), Local Piper / Hybrid TTS và Computer Vision (YOLOv8n + Kalman 2D MOT).
- **Phía WSL 2 Ubuntu (Robotics Subsystem):** Chạy `ROS 2 Lyrical`, Gazebo Sim 10.5.0, `slam_toolbox`, `nav2`, `twist_mux` và [`ros2_bridge_node.py`](file:///d:/Thesis/prototype/src/ros/ros2_bridge_node.py) qua [`StdlibWebSocketClient`](file:///d:/Thesis/prototype/src/ros/ws_client.py) (thuần thư viện chuẩn Python, tự dò Gateway WSL 2 NAT qua `/proc/net/route` và `/etc/resolv.conf`).

```mermaid
graph TB
    subgraph Windows_AI["Phân hệ Trợ lý Thông minh (Windows 11 Prototype)"]
        Mic["🎤 Microphone (PTT / VAD / Barge-in <50ms)"] --> Whisper["🎧 Faster-Whisper STT (CUDA)"]
        Whisper --> NLU["🛡️ Guardrail (<0.1ms) + Voice Router"]
        NLU -- "Câu hỏi nghiệp vụ" --> RAG["🧠 RAG (ChromaDB + BM25 + Cache) & Gemini"]
        RAG --> StreamingTTS["🗣️ Token-to-Speech Streaming (Piper / Circuit Breaker)"]
        NLU -- "Khẩu lệnh Robot" --> BridgeClient["🔌 ROSBridgeClient + ROSBridgeMonitor"]
    end

    subgraph IPC_Bridge["Cầu nối Giao tiếp Độ trễ thấp (Port: 8765)"]
        Bridge["⚡ bridge_server.py<br/>(aiohttp REST + RFC 6455 WebSocket)<br/>ROS_BRIDGE_TOKEN + Single Active ros2"]
    end

    subgraph ROS2_WSL["Phân hệ Robot Tự hành (WSL 2 Ubuntu - ROS 2 Lyrical)"]
        ROS_Node["🌉 ros2_bridge_node.py (StdlibWebSocketClient)"]
        TwistMux["🚦 twist_mux<br/>(/cmd_vel_nav_out p=10, /estop_lock p=50, /cmd_vel_bridge p=100)"]
        Nav2["🧭 Nav2 Stack (NavigateToPose + AMCL)"]
        SLAM["🗺️ SLAM Toolbox (office_slam_map.yaml)"]
        Odom["📊 Odometry (/odom) & Battery (/battery_state)"]
    end

    BridgeClient <-->|REST /api/* & WS /ws?role=monitor| Bridge
    Bridge <-->|RFC 6455 WebSocket /ws?role=ros2| ROS_Node
    ROS_Node <-->|Action: /navigate_to_pose| Nav2
    Nav2 -->|"/cmd_vel_nav_out"| TwistMux
    ROS_Node -->|"/cmd_vel_bridge & /estop_lock"| TwistMux
    ROS_Node <-->|Topic: /map| SLAM
    Odom -->|"/odom omega_z & /battery_state"| ROS_Node
```

---

## 2. ĐỊNH NGHĨA CHI TIẾT CÁC GIAO DIỆN (INTERFACE SPECIFICATIONS)

### 2.1. Kênh truyền & Chính sách Bảo mật (`bridge_server.py` & `ws_client.py`)
- **HTTP REST (`http://0.0.0.0:8765`):** `/health` (kiểm tra sống và trạng thái `auth_required`), `/api/telemetry`, `/api/waypoints`, `/api/stop`, `/api/cmd_vel`, `/api/navigate`, `/api/init_pose`, `/api/cancel`.
- **WebSocket (`ws://<host>:8765/ws?role=ros2|monitor`):**
  - **Xác thực tùy chọn (`ROS_BRIDGE_TOKEN`):** Kiểm tra constant-time (`hmac.compare_digest`) qua header `Authorization: Bearer <token>`, `X-Bridge-Token` hoặc query `?token=` cho mọi endpoint `/api/*` và `/ws`.
  - **Single-Active `role=ros2`:** Khi node `ros2` mới kết nối, kết nối cũ bị thu hồi và đóng (mã `4000`) nhằm chống phát trùng lệnh vận động/Nav2.
  - **Độ bền `StdlibWebSocketClient`:** Giữ trạng thái frame phân mảnh qua `timeout`, áp dụng trần `max_payload_bytes` (mặc định `4 MB`), kiểm tra HTTP status `101` chặt chẽ, và fallback `/etc/resolv.conf` khi dò IP WSL Gateway.

### 2.2. Giao diện Tương tác Thoại → Điều hướng tự hành (`navigate_to_pose`)

Khi người dân ra lệnh dẫn đường hợp lệ (đã qua guard chống câu nghi vấn và khớp alias theo ranh giới từ trên [`bridge_client.py`](file:///d:/Thesis/prototype/src/ros/bridge_client.py)), Windows AI gửi `POST /api/navigate`, server đóng gói goal theo [`serialize_nav2_goal()`](file:///d:/Thesis/prototype/src/ros/protocol.py#L80) và phát qua WebSocket tới `ros2_bridge_node.py`:

- **ROS 2 Action:** `/navigate_to_pose` (`nav2_msgs/action/NavigateToPose`)
- **Cấu trúc Goal Payload thực tế:**
```json
{
  "action": "navigate_to_pose",
  "target_name": "phong_mot_cua",
  "timestamp": 1732000000.123,
  "pose": {
    "header": {
      "frame_id": "map"
    },
    "pose": {
      "position": { "x": 3.8, "y": 0.0, "z": 0.0 },
      "orientation": { "x": 0.0, "y": 0.0, "z": 0.0, "w": 1.0 }
    }
  }
}
```
- **Phản hồi thời gian thực (`nav_feedback` / `nav_result`):** Trả `state`, `target_name`, `distance_remaining`, `estimated_time_remaining` qua `monitor_clients` để kích hoạt `build_navigation_feedback_text()` đọc xác nhận khi tới đích.

### 2.3. Bản đồ SLAM & 4 Semantic Waypoints ([`protocol.py`](file:///d:/Thesis/prototype/src/ros/protocol.py#L16-L21))

Bản đồ chuẩn `ros2_config/maps/office_slam_map.yaml` (`0.05 m/px`, `112×103 px`, `19.59 m²` free space) định nghĩa **4 mốc ngữ nghĩa đã kiểm chứng**:
- `phong_mot_cua`: `(x = 3.80, y = 0.00, theta = 0.0)`
- `ban_huong_dan`: `(x = 1.50, y = 2.30, theta = 1.57)`
- `phong_cong_chung`: `(x = 1.50, y = -1.35, theta = -1.57)`
- `tram_sac_pin`: `(x = 0.00, y = 0.00, theta = 0.0)`

### 2.4. Telemetry (`/odom`, `/battery_state`, `/amcl_pose`) & Bù trừ Thị giác
- `/odom` (`nav_msgs/msg/Odometry`): trích xuất `linear_v`, `angular_w` ($\omega_z$) và `sim_time`, truyền xuống `PersonTracker` (kết hợp Kalman 2D) để giữ `Track ID` khi khung gầm robot quay.
- `/battery_state` (`sensor_msgs/msg/BatteryState`): phát cảnh báo khi pin `< 20%`.
- `/amcl_pose` & `bridge_status`: đồng bộ cờ `nav2_ready`, `amcl_localized`, `cmd_vel_type` theo thời gian thực.

### 2.5. Phanh Khẩn cấp (`emergency_stop`) & Trọng tài `twist_mux`
- **Khẩu lệnh ưu tiên cao nhất:** *"Dừng lại"*, *"Đứng yên"*, *"Dừng xe"*, *"Khoan đã"*, *"Stop"*.
- **Cấu trúc Payload thực tế:**
```json
{
  "action": "emergency_stop",
  "command": "emergency_stop",
  "topic": "/cmd_vel",
  "twist": {
    "linear": { "x": 0.0, "y": 0.0, "z": 0.0 },
    "angular": { "x": 0.0, "y": 0.0, "z": 0.0 }
  }
}
```
- **Kiến trúc `twist_mux` ([`twist_mux.yaml`](file:///d:/Thesis/prototype/ros2_config/config/twist_mux.yaml)):**
  - `navigation` (`/cmd_vel_nav_out`, `priority: 10`, `timeout: 0.5`)
  - `estop` (`/estop_lock`, `priority: 50`, `timeout: 0.0`)
  - `bridge` (`/cmd_vel_bridge`, `priority: 100`, `timeout: 0.5`)
  - Hỗ trợ `use_stamped: true` (`TwistStamped` cho Gazebo/Nav2 mới) kèm khả năng tự chuyển đổi `Twist` / `TwistStamped` trong `ros2_bridge_node.py`.

---

## 3. TRẠNG THÁI TÍCH HỢP & LỘ TRÌNH TIẾP THEO

| Giai đoạn | Hạng mục | Trạng thái & Kết quả thực tế |
| :---: | :--- | :--- |
| **Sprint 4 (Tuần 4)** | Đặc tả IPC Bridge & Thẩm định Streaming TTS / CB / Tách câu | ✅ **Hoàn thành** (`106` tests, báo cáo Tuần 4) |
| **Sprint 5 (Tuần 5)** | `bridge_server` (`aiohttp`), SLAM `office_slam_map`, Nav2 4 mốc, `twist_mux` | ✅ **Hoàn thành** (`30/30` E-Stop `100%`, `8/8` Nav2 E2E, `6/6` Edge) |
| **Sprint 6 (Tuần 6)** | Full-Duplex Barge-in `<50ms`, SQLite WAL DST, `UnifiedLLMAdapter`, Kalman 2D | ✅ **Hoàn thành** (Baseline `195/195` tests, tag `v1.2-pre-hardware`) |
| **Phase B — Đợt 1 (Laptop & Bridge IPC)** | Gọn câu RAG, gia cố `BM25Lite`/Web Fallback, song song boot `-48%`, RAG 3-tier Cache, `ROS_BRIDGE_TOKEN`, Single-Active `ros2`, WS fragmentation/cap, NLU guards | ✅ **Hoàn thành trên nhánh `optimize`** (`209/209` tests / `24 suites`) |
| **Phase B — Đợt 2 (WSL 2 Live E2E)** | QoS `TRANSIENT_LOCAL` `/estop_lock`, bỏ quét đồ thị 100 Hz trong E-Stop, race goal A/B, `_sender()` `asyncio.Event` trên `ros2_bridge_node.py` | ⏳ **Chờ chạy thử trực tiếp Ubuntu WSL 2 + Gazebo/Nav2** |
| **Phase C (Phần cứng thật)** | Chuyển giao xuống robot thật (`UBTECH Alpha Mini` / khung gầm phần cứng) & tùy chọn Offline 100% | 📋 **Kế hoạch sau khi chốt Phase B** |
