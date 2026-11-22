# 📊 BÁO CÁO THỰC NGHIỆM ĐÁNH GIÁ HỆ THỐNG ROBOT TỰ HÀNH TUẦN 5 (ROS 2 + NAV2 + GAZEBO)

> **Thời điểm chạy thực nghiệm:** 2026-11-19 08:50:34
> **Môi trường:** Windows 11 AI Subsystem ↔ WSL 2 Ubuntu ROS 2 Lyrical (`twist_stamped`), Gazebo Real-Time Factor quan sát trung bình: `RTF ≈ 0.189`
> **Bản đồ SLAM sử dụng:** `office_slam_map.yaml` (`4` semantic waypoints)

---

## 1. ĐÁNH GIÁ CƠ CHẾ PHANH DỪNG KHẨN CẤP (>= 30 LẦN THỬ THỰC TẾ)

- **Tổng số lượt thử nghiệm (Trials):** **30** (`cmd_vel_linear`, `cmd_vel_rotational`, `nav2_interrupt`)
- **Số lượt dừng thành công (Verified Settled & Hold):** **30/30** (**100.0%**)

| Chỉ số đo lường (Emergency Stop) | Mean | Median | Std Dev | Min | Max | P95 |
|---|:---:|:---:|:---:|:---:|:---:|:---:|
| **IPC + ROS 2 Stop Ack RTT (ms)** | 45.29 | 45.3 | ±8.79 | 27.59 | 74.29 | **57.71** |
| **Physical Stop Time - Wall Clock (ms)** | 275.99 | 179.06 | ±241.1 | 69.84 | 847.15 | **825.6** |
| **Physical Decel Time - Gazebo Sim Clock (ms)** | 75.33 | 50.0 | ±72.91 | 20.0 | 260.0 | **240.0** |
| **Quãng đường trôi sau phanh (m)** | 0.0 | 0.0 | ±0.01 | 0.0 | 0.03 | **0.03** |

### Chi tiết kết quả theo từng chế độ chuyển động

| Chế độ chuyển động | Số lượt | Thành công | Mean Stop Ack (ms) | Mean Physical Settle Sim (ms) | Mean Physical Settle Wall (ms) | Mean Braking Dist (m) |
|---|:---:|:---:|:---:|:---:|:---:|:---:|
| Cấp 1 - Tiến/Lùi (`cmd_vel`) | 10 | 10/10 | 45.91 | 134.0 | 476.92 | 0.01 |
| Cấp 1 - Xoay tại chỗ (`cmd_vel`) | 10 | 10/10 | 48.1 | 52.0 | 195.19 | 0.0 |
| Cấp 2 - Ngắt giữa lộ trình Nav2 | 10 | 10/10 | 41.85 | 40.0 | 155.85 | 0.0 |

---

## 2. HIỆU NĂNG HỆ THỐNG TÍCH HỢP (VOICE → AI → ROS 2 → NAV2 → VOICE FEEDBACK)

- **Tổng số lượt điều hướng tự hành Nav2:** **8**
- **Tỷ lệ điều hướng thành công (`succeeded`):** **8/8** (**100.0%**)
- **Chế độ Audio STT:** `faster_whisper_stt_and_tts`

| Chỉ số hiệu năng tích hợp | Mean | Median | Std Dev | Min | Max | P95 |
|---|:---:|:---:|:---:|:---:|:---:|:---:|
| **Command → First Motion (NLU + IPC + Nav2 Start, ms)** | 540.24 | 557.3 | ±128.53 | 343.87 | 697.4 | **697.4** |
| **End-to-End Voice (STT + NLU + IPC) → First Motion (ms)** | 1755.04 | 1555.27 | ±677.67 | 1360.59 | 3408.42 | **3408.42** |
| **Sai số vị trí đích Nav2 cuối hành trình (m)** | 0.24 | 0.25 | ±0.05 | 0.14 | 0.3 | **0.3** |
| **Thời gian tổng hợp Voice Feedback khi tới đích (ms)** | 357.11 | 335.61 | ±78.33 | 268.3 | 473.92 | **473.92** |

### Bảng chi tiết các lượt điều hướng toàn trình

| Run | Câu lệnh | Đích (`target_key`) | STT (ms) | NLU+IPC (ms) | Cmd→Motion (ms) | Trạng thái Nav2 | Thời gian đi Wall/Sim (s) | Sai số đích (m) | TTS Feedback (ms) |
|:---:|---|---|---:|---:|---:|:---:|:---:|---:|---:|
| 1 | `Dẫn tôi tới bàn hướng dẫn.` | `ban_huong_dan` | 3064.55 | 0.4 | 343.87 | `succeeded` | 63.44 / 12.62 | 0.292 | 473.92 |
| 2 | `Qua phòng một cửa.` | `phong_mot_cua` | 981.06 | 0.52 | 587.37 | `succeeded` | 86.86 / 17.16 | 0.267 | 387.17 |
| 3 | `Đến phòng công chứng` | `phong_cong_chung` | 833.37 | 0.51 | 527.22 | `succeeded` | 72.16 / 13.94 | 0.14 | 278.87 |
| 4 | `Về trạm sạc pin` | `tram_sac_pin` | 861.29 | 0.67 | 680.82 | `succeeded` | 56.97 / 11.08 | 0.238 | 268.3 |
| 5 | `Dẫn tôi tới bàn hướng dẫn.` | `ban_huong_dan` | 1047.74 | 0.32 | 604.76 | `succeeded` | 67.51 / 12.96 | 0.298 | 324.75 |
| 6 | `Qua phòng một cửa.` | `phong_mot_cua` | 1015.76 | 1.07 | 385.23 | `succeeded` | 92.78 / 16.94 | 0.245 | 346.46 |
| 7 | `Đến phòng công chứng` | `phong_cong_chung` | 939.49 | 0.39 | 495.21 | `succeeded` | 72.97 / 14.04 | 0.203 | 313.73 |
| 8 | `Về trạm sạc pin` | `tram_sac_pin` | 975.21 | 0.54 | 697.4 | `succeeded` | 57.04 / 11.16 | 0.252 | 463.67 |

---

## 3. KIỂM THỬ BIÊN & TRƯỜNG HỢP LỖI (EDGE CASES & FAILURE CASES)

| Case ID | Tình huống kiểm thử | Khẩu lệnh / Tọa độ | Kết quả kỳ vọng | Kết quả thực tế quan sát | Đạt |
|:---:|---|---|---|---|:---:|
| EC-01 | Địa danh lạ không có trong bản đồ | `Dẫn tôi tới căn tin tầng 5` | NLU trả unknown_waypoint & HTTP 404 (không gửi goal) | intent=unknown_waypoint, HTTP=404 | ✅ |
| EC-02 | Bảo vệ không bắt nhầm câu hỏi RAG thành lệnh đi | `Thủ tục chứng thực bản sao ở phòng công chứng gồm những gì?` | parse_robot_voice_command -> None (định tuyến vào RAG) | None (routed to RAG) | ✅ |
| EC-03 | Bảo vệ không bắt nhầm câu hỏi RAG thành lệnh đi | `Hồ sơ nộp đến phòng một cửa gồm những gì?` | parse_robot_voice_command -> None (định tuyến vào RAG) | None (routed to RAG) | ✅ |
| EC-04 | Bảo vệ không bắt nhầm câu hỏi RAG thành lệnh đi | `Tôi muốn hỏi về phòng một cửa` | parse_robot_voice_command -> None (định tuyến vào RAG) | None (routed to RAG) | ✅ |
| EC-05 | Mục tiêu ngoài bản đồ (Nav2 failure case) | `x=12.0, y=12.0` | Nav2 từ chối/aborted và phát cảnh báo trung thực | http=200, nav_state=aborted, voice_alert='Dạ, lộ trình tới oob_failure_probe hiện đang gặp...' | ✅ |
| EC-06 | Hủy điều hướng Nav2 giữa hành trình | `nav->ban_huong_dan rồi 'Hủy lộ trình'` | Nav2 dừng & trả state=canceled | state=canceled, stopped=True | ✅ |

### Ghi nhận Failure Cases thực tế trong đợt chạy

- Không ghi nhận sự cố rơi gói hoặc lỗi ngoài dự kiến trong toàn bộ 30 lượt Emergency Stop và các lượt điều hướng Nav2 (nhóm trường hợp cố tình tạo lỗi out-of-bounds và địa danh lạ đều được xử lý an toàn ở mục 3).

---

## 4. BIỂU ĐỒ TRỰC QUAN HÓA

### 4.1. Phân phối độ trễ Phanh Khẩn Cấp (>= 30 lượt)
![Emergency Stop 30 Runs](file:///D:/Thesis/prototype/docs/week5_estop_30runs.png)

### 4.2. Phân tích độ trễ Voice-to-Motion & Sai số Điều hướng Nav2
![Nav2 E2E Performance](file:///D:/Thesis/prototype/docs/week5_nav_e2e_performance.png)
