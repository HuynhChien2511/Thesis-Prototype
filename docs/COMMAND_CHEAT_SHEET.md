# 📜 SỔ TAY LỆNH THƯỜNG DÙNG (COMMAND CHEAT SHEET)
## Đề tài: Autonomous Mobile AI Assistant Robot (ROS 2 + SLAM + LLM)
> **Sinh viên:** Huỳnh Văn Quang Chiến | **GVHD:** Thầy Lành  
> **Lưu trữ tại:** `D:\Thesis\prototype\docs\COMMAND_CHEAT_SHEET.md`  

---

## 📑 MỤC LỤC
1. [Phân hệ 1: AI Assistant & Prototype (Windows PowerShell)](#1-phân-hệ-1-ai-assistant--prototype-windows-powershell)
   - [Thao tác Chạy Chương trình Chính](#11-thao-tác-chạy-chương-trình-chính)
   - [Nạp Dữ liệu Pháp luật vào Vector DB](#12-nạp-dữ-liệu-pháp-luật-vào-vector-db)
   - [Chạy các Bộ Kiểm thử Tự động (Test Suites)](#13-chạy-các-bộ-kiểm-thử-tự-động-test-suites)
   - [Thao tác Đồng bộ Git & GitHub](#14-thao-tác-đồng-bộ-git--github)
2. [Phân hệ 2: Robot Autonomous Navigation (WSL 2 Ubuntu / Bash)](#2-phân-hệ-2-robot-autonomous-navigation-wsl-2-ubuntu--bash)
   - [Khởi chạy Mô phỏng 3D Gazebo](#21-khởi-chạy-mô-phỏng-3d-gazebo)
   - [Điều khiển Robot bằng Bàn phím (Teleop)](#22-điều-khiển-robot-bằng-bàn-phím-teleop)
   - [Quét & Lưu trữ Bản đồ 2D (SLAM)](#23-quét--lưu-trữ-bản-đồ-2d-slam)
   - [Dẫn đường Tự hành (Nav2)](#24-dẫn-đường-tự-hành-nav2)
   - [Lệnh Chẩn đoán ROS 2 & Phần cứng](#25-lệnh-chẩn-đoán-ros-2--phần-cứng)
   - [Lệnh Tối ưu Đồ họa GPU & Sửa lỗi](#26-lệnh-tối-ưu-đồ-họa-gpu--sửa-lỗi)
3. [Phím tắt & Xử lý Tình huống Khẩn cấp](#3-phím-tắt--xử-lý-tình-huống-khẩn-cấp)

---

## 1. PHÂN HỆ 1: AI ASSISTANT & PROTOTYPE (WINDOWS POWERSHELL)

> **Vị trí làm việc:** Mở PowerShell tại thư mục `d:\Thesis\prototype`

```powershell
cd d:\Thesis\prototype
```

### 1.1. Thao tác Chạy Chương trình Chính

| Mục đích | Lệnh PowerShell | Ghi chú |
| :--- | :--- | :--- |
| **Chạy Hệ thống kèm Cầu nối ROS 2** | `python main.py --ros-server --mode text` | **Mở sẵn IPC Bridge `0.0.0.0:8765` nhận khẩu lệnh điều khiển Robot** |
| **Chạy Hệ thống hoàn chỉnh (Chính thức)** | `python main.py` | **Menu tương tác 6 chế độ (`[1..6]`) + Thoát (`[0]`)** |
| **Khởi chạy Developer Telemetry HUD** | `python dev_mode.py` *(hoặc `python main.py --mode dev --ros-server`)* | **Mở Dashboard 960x720, Space-toggle mic/Barge-in `<50ms` không đụng `stdin`, hotkey test nhanh** |
| **Khởi chạy thẳng Lễ tân** | `python main.py --mode receptionist` | Đứng quầy quan sát và chào đón khách tự động |
| **Khởi chạy thẳng Push-to-Talk** | `python main.py --mode ptt` | Chế độ giọng nói chuẩn (nhấn Enter để nói) |
| **Khởi chạy thẳng VAD** | `python main.py --mode vad` | Tự động phát hiện khi cất lời |
| **Khởi chạy thẳng Gõ phím** | `python main.py --mode text` | Chế độ text dự phòng khi phòng ồn |
| **Chạy Demo tự động** | `python main.py --mode auto` | Chạy 1 câu hỏi mẫu kiểm tra loa và độ trễ |
| **Chạy trực tiếp bằng Python venv** | `.\.venv\Scripts\python.exe main.py` | Chạy thẳng không cần gõ Activate |

* **Bảng Phím tắt Thao tác Nhanh trong Dev Mode (`python dev_mode.py`):**

| Phím tắt | Chức năng kiểm thử | Hành động hệ thống |
| :---: | :--- | :--- |
| `Space` | **Push-to-Talk Toggle / Barge-in** | Ngắt tức thì TTS (`<50ms`) nếu robot đang nói; ngược lại bắt đầu/dừng thu âm Mic qua Faster-Whisper |
| `1` hoặc `a` | **Demo: Thủ tục Căn cước** | Bơm câu hỏi: *"Làm thẻ căn cước công dân cần giấy tờ gì?"* (RAG nội bộ) |
| `2` hoặc `b` | **Demo: Adaptive Web Fallback** | Bơm câu hỏi thủ tục Visa (vượt ngưỡng RAG nội bộ $\rightarrow$ Tavily Web Search) |
| `3` hoặc `c` | **Demo: Persona Chit-chat** | Bơm câu hỏi: *"Có người yêu chưa?"* $\rightarrow$ Guardrail phản hồi $<0.1\text{ ms}$ |
| `4` hoặc `d` | **Demo: Thị giác VQA** | Bơm câu hỏi: *"Trước mặt tôi có gì?"* (Chụp webcam + Gemini Vision) |
| `5` hoặc `e` | **Demo: Web Search Thời tiết** | Bơm câu hỏi tra cứu thời tiết hôm nay |
| `6` hoặc `f` | **Demo: Hỏi Mơ hồ (Rule-of-3)** | Bơm câu hỏi: *"Làm cái này hết bao nhiêu tiền?"* $\rightarrow$ Kích hoạt `CLARIFYING` |
| `L` | **Bật Chế độ Lễ tân (`receptionist`)** | Chuyển sang chế độ Lễ tân trực quầy quan sát và chào đón khách |
| `P` | **Tạm dừng / Tiếp tục Chào (`pause_greeting`)** | Bật / tắt trạng thái tạm dừng lời chào chủ động |
| `Q` hoặc `ESC` | **Thoát ứng dụng** | Đóng cửa sổ HUD, `pipeline.cleanup()` và kết thúc chương trình |

---

### 1.2. Nạp Dữ liệu Pháp luật vào Vector DB

Mỗi khi bạn thêm hoặc sửa đổi file văn bản thủ tục (.txt, .pdf) trong thư mục `prototype/data/`:

```powershell
# Chạy băm nhỏ văn bản theo Điều/Khoản luật và lưu vào ChromaDB
python src/rag/ingest.py
```
*(Chạy mất khoảng 3–5 giây, tự động cập nhật kho tri thức nội bộ).*

---

### 1.3. Chạy các Bộ Kiểm thử Tự động Chuẩn hóa (Unittest Suites)

Toàn bộ hệ thống kiểm thử đã được chuẩn hóa sang thư viện tiêu chuẩn `unittest` của Python, hiện gồm **234 ca kiểm thử tự động trên 24 module** (`233 pass, 1 expected failure` — cô lập 100% khỏi `data/`):

```powershell
# Chạy 23 suite offline + test_ros2_bridge_runtime.py (233 PASS / 1 Expected Failure)
python -m unittest discover -s tests
```

#### Bảng Danh mục 24 Bộ Kiểm thử Toàn diện (234 Tests):
| STT | Phân hệ kiểm thử | Lệnh thực thi chuyên biệt | Mục tiêu kiểm tra | Kết quả |
| :---: | :--- | :--- | :--- | :---: |
| **1** | **Chuẩn hóa Văn bản Tiếng Việt** | `python -m unittest tests/test_text_normalizer.py` | Tẩy Markdown, bảo vệ số tiền (`50.000 đồng`), ngày tháng, viết tắt (`CCCD`, `VNeID`, `UBND`). | **8/8 PASS** |
| **2** | **Bộ theo dõi Thị giác MOT** | `python -m unittest tests/test_tracker_mot.py` | Tính IoU (`1/3`), chống gán trùng ID, TTL lịch sử chào, ẩn ghost track `missing_frames > 2`, giữ biên bbox. | **10/10 PASS** |
| **3** | **Hàng rào An toàn Guardrail** | `python -m unittest tests/test_guardrail.py` | Lọc rác âm thanh, chửi thề (không chặn `"đc"`/`"100000"`), tán gẫu, lạc đề, Prompt Injection & `<0.02ms`. | **8/8 PASS** |
| **4** | **Tích hợp Pipeline Guardrail** | `python -m unittest tests/test_pipeline_guardrail.py` | Kiểm tra luồng Process Text $\rightarrow$ Guardrail bypass RAG thông minh & bảo vệ slot khi chuyển thủ tục bị từ chối. | **6/6 PASS** |
| **5** | **CSDL Mở rộng 12 Thủ tục** | `python -m unittest tests/test_knowledge_extended.py` | Kiểm tra 12 file luật, slot 12/12, gọi `AdministrativeRAG.query()` anaphora & lọc nhiễu. | **6/6 PASS** |
| **6** | **Ngữ cảnh Thị giác & VQA** | `python -m unittest tests/test_visual_context.py` | Phân loại câu hỏi thị giác, pause/resume chào hỏi, cận biên & xử lý ngoại lệ Gemini Vision. | **7/7 PASS** |
| **7** | **Bộ nhớ Đa lượt 2 Tầng** | `python -m unittest tests/test_multiturn_dialogue.py` | Kiểm tra Pinned Slots, bảo toàn nhóm thủ tục, `AWAITING_CLARIFICATION` & Auto-Flush. | **9/9 PASS** |
| **8** | **Bộ lọc Mơ hồ 2 Lớp** | `python -m unittest tests/test_clarification.py` | Kiểm tra Fast Rule Gate ($<0.1\text{ ms}$), Auto-Discovery thủ tục mới, Rule of Three và Query Reconstruction. | **7/7 PASS** |
| **9** | **Streaming TTS & Token Stream** | `python -m unittest tests/test_streaming_tts.py` | Tách câu Regex Lookaround (`split_sentences` & `iter_stream_sentences`), `speak_from_token_stream()`, Local chime. | **10/10 PASS** |
| **10** | **Tích hợp Toàn trình Hướng 2** | `python -m unittest tests/test_direction2_integration.py` | STT $\rightarrow$ Clarification (gồm high-score pass) $\rightarrow$ `AdministrativeRAG.query()` & Token-to-Speech. | **7/7 PASS** |
| **11** | **Circuit Breaker Có Trí Nhớ** | `python -m unittest tests/test_circuit_breaker_conditions.py` | Mock `edge_tts.Communicate`, lag trần 9.3s, streaming Chime offline, đồng hồ `_now_monotonic()` & log `TimeoutError`. | **6/6 PASS** |
| **12** | **Benchmark Bóc tách 20 Câu** | `python -m unittest tests/test_vietnamese_segmentation_benchmark.py` | Benchmark 20 câu hành chính công + ca biên (`""`, `"   "`, đa số thập phân, chấm lửng dài). | **2/2 PASS (20/20)** |
| **13** | **Thu âm & Whisper STT** | `python -m unittest tests/test_audio_recorder_stt.py` | Peak normalization, padding 0.3s, `record_until_event` không đụng `stdin`, Whisper STT, `beam_size`/`warm_up`/`_transcribe_lock`. | **17/17 PASS** |
| **14** | **Cầu nối Robot ROS 2 IPC** | `python -m unittest tests/test_ros2_ipc_bridge.py` | Action goal `NavigateToPose`, waypoint lookup, phanh khẩn cấp `/cmd_vel`, `/odom` $\omega_z$, `/battery_state`. | **8/8 PASS** |
| **15** | **RAG Nâng cao & Token Stream** | `python -m unittest tests/test_rag_advanced.py` | Lọc ngưỡng, Contextual Header + căn cứ dòng 2, `hnsw:space=cosine`, `query_stream()`, Web Fallback. | **13/13 PASS** |
| **16** | **Kiểm thử Phủ định & Giới hạn** | `python -m unittest tests/test_negative_and_stress.py` | Prompt Injection thuần, Stress 5.280 ký tự + `split_sentences`, `NaN`/`Inf` audio, Barge-in `<50ms` PASS, 1 xfail. | **7/7 PASS (1 xfail)** |
| **17** | **Động cơ Local Offline TTS** | `python -m unittest tests/test_local_tts.py` | Local TTS trong `TemporaryDirectory`, siết Piper/SAPI, WAV Cache & Hybrid fallback. | **9/9 PASS** |
| **18** | **Runtime ROS 2 IPC & Voice Router** | `python -m unittest tests/test_ros2_bridge_runtime.py` | E2E WS `<50ms`, Token Auth `401`, Single-`ros2`, WS fragmentation/cap/WSL, NLU guards & Nav2 sync. | **13/13 PASS** |
| **19** | **Benchmark Tooling Tuần 5** | `python -m unittest tests/test_benchmark_week5_report.py` | Toán học thống kê mô tả, tương quan `request_id`, `map_xy` & báo cáo Tuần 5. | **4/4 PASS** |
| **20** | **Node ROS 2 Bridge (Stubbed `rclpy`)** | `python -m unittest tests/test_ros2_bridge_node.py` | E-Stop 100 Hz, `twist_mux` + `/estop_lock`, hủy goal, cô lập `goal_id`, `server_is_ready()`. | **7/7 PASS** |
| **21** | **Web Search Fallback (`Tavily`)** | `python -m unittest tests/test_web_search_rag.py` | `TavilyWebSearch`, `BM25Lite`/Anaphora/Web Fallback hardening, RAG 3-tier Cache & `warm_up()`. | **13/13 PASS** |
| **22** | **Pipeline & Vision Modules mở rộng** | `python -m unittest tests/test_pipeline_and_vision_modules.py` | Chọn làm rõ `"1"`, VQA/ROS/`cleanup`, `detector`, HUD `None`-safe, `camera`, `ws_client`, SLAM `0.19`/`-inf`. | **11/11 PASS** |
| **23** | **Khởi động An toàn & Resilience** | `python -m unittest tests/test_startup_resilience.py` | Chống fatal khi khởi động mic/STT/YOLO/Vision/ROS/SQLite/HUD & cleanup `boot_pool`. | **10/10 PASS** |
| **24** | **Sprint 6, Audit, Hội thoại & ROS 2 Ngữ cảnh** | `python -m unittest tests/test_sprint6_enhancements.py` | `UnifiedLLMAdapter`, SQLite WAL, Proactive DST, Barge-in `<50ms`, Audit Wave 1–5, Hội thoại RAG đa lượt & Dẫn đường Ngữ cảnh ROS 2. | **36/36 PASS** |
| — | **TỔNG HỢP TOÀN BỘ HỆ THỐNG** | `python -m unittest discover -s tests` | **23 suites offline (`221`) + `test_ros2_bridge_runtime` (`13`)** | **234/234 (1 xfail)** |

---

### 1.4. Công cụ Đo lường Thực nghiệm & Demo Vận hành (Yêu cầu GVHD Tuần 4)

```powershell
# 1. Tải mô hình giọng nói nơ-ron Piper ONNX tiếng Việt (~60MB, chạy hoàn toàn offline):
python src/audio/download_piper_model.py

# 2. Thử nghiệm trực tiếp giọng đọc nơ-ron Piper phát ra loa ngoài:
python -c "from src.audio.tts import TextToSpeech; tts = TextToSpeech(engine_mode='local'); tts.speak('Xin chào quý công dân. Tôi là trợ lý ảo hành chính công Việt Nam.')"

# 3. Chạy đo đạc định lượng 30 lượt test (chế độ mô hình phân tích seed=42 hoặc đo thực tế Local TTS)
python benchmark_latency.py --mode analytical
python benchmark_latency.py --mode live-piper

# 4. Chạy kịch bản mô phỏng kiểm chuẩn nhanh luồng Streaming TTS (không phụ thuộc mạng)
python demo_streaming_tts.py --simulate

# 5. Chạy kịch bản phát trực tiếp ra loa để quay video demo cho Thầy xem
python demo_streaming_tts.py --play

# 6. Chạy Benchmark Tuần 5 trực tiếp trên ROS 2 + Gazebo + Nav2 thật (>= 30 E-Stop + E2E + Edge Cases)
python benchmark_week5_ros2.py
# Tùy chọn chạy riêng từng nhóm hoặc bỏ STT âm thanh:
python benchmark_week5_ros2.py --suite estop --estop-trials 30
python benchmark_week5_ros2.py --suite e2e --nav-laps 2 --no-audio
```

---

### 1.5. Thao tác Đồng bộ Git & GitHub

```powershell
# 1. Kiểm tra trạng thái các tệp đã sửa đổi
git status

# 2. Thêm tất cả tệp vào khu vực chờ commit (đã lọc qua .gitignore)
git add .

# 3. Đóng gói commit với thông điệp rõ ràng
git commit -m "feat: cập nhật tính năng mới cho prototype"

# 4. Đẩy mã nguồn lên GitHub (cần mạng Internet)
git push origin main
```

---

## 2. PHÂN HỆ 2: ROBOT AUTONOMOUS NAVIGATION (WSL 2 UBUNTU / BASH)

> **Vị trí làm việc:** Mở ứng dụng **Ubuntu** (hoặc mở tab Ubuntu trên Windows Terminal)

### 2.1. Khởi chạy Mô phỏng 3D Gazebo
Mở **Tab Terminal 1 (Ubuntu)**:
```bash
ros2 launch turtlebot3_gazebo turtlebot3_world.launch.py
```
*(Hiển thị thế giới ảo 3D `turtlebot3_world` với mẫu robot `waffle` ở giữa phòng).*

---

### 2.2. Điều khiển Robot bằng Bàn phím (Teleop)
Mở thêm **Tab Terminal 2 (Ubuntu)**:
```bash
ros2 run turtlebot3_teleop teleop_keyboard
```
* **Bảng phím điều khiển:**
  - `w`: Tăng tốc tiến thẳng
  - `x`: Giảm tốc / lùi lại
  - `a`: Xoay vòng sang trái (ngược chiều kim đồng hồ)
  - `d`: Xoay vòng sang phải (cùng chiều kim đồng hồ)
  - `s` hoặc `Phím Cách (Space)`: Dừng khẩn cấp

---

### 2.3. Quét & Lưu trữ Bản đồ 2D (SLAM Tự hành hoặc Thủ công)

```bash
# Cách khuyên dùng (Tự hành né cột, phù hợp WSL 2 Gazebo RTF < 1.0):
# Tab 1: Gazebo
ros2 launch turtlebot3_gazebo turtlebot3_world.launch.py
# Tab 2: SLAM Toolbox + RViz2 (đã ép QT_QPA_PLATFORM=xcb cho WSLg)
ros2 launch /mnt/d/Thesis/prototype/ros2_config/launch/robot_slam_mapping.launch.py
# Tab 3: Tự lái & tự động lưu bản đồ office_slam_map.yaml/.pgm
python3 /mnt/d/Thesis/prototype/ros2_config/scripts/auto_slam_explorer.py --sim-duration 50

# Hoặc dùng SLAM Toolbox gốc + teleop tay:
ros2 launch slam_toolbox online_async_launch.py use_sim_time:=true
ros2 run nav2_map_server map_saver_cli -f /mnt/d/Thesis/prototype/ros2_config/maps/office_slam_map
```
*(Kết quả tạo 2 tệp bản đồ chuẩn: `ros2_config/maps/office_slam_map.yaml` và `office_slam_map.pgm`).*

---

### 2.4. Dẫn đường Tự hành (Nav2) & Cầu nối ROS 2 IPC

Sau khi đã có bản đồ `office_slam_map.yaml` (hoặc sau khi `Ctrl+C` tắt các tab SLAM):
```bash
# Tab 1: Gazebo World
ros2 launch turtlebot3_gazebo turtlebot3_world.launch.py

# Tab 2: Khởi chạy Nav2 Stack chuẩn dự án (tự ưu tiên office_slam_map.yaml & AMCL initial_pose 0,0)
ros2 launch /mnt/d/Thesis/prototype/ros2_config/launch/robot_nav2_navigation.launch.py

# Tab 3: Khởi chạy Node Cầu nối giao tiếp sang Windows 11 (tự dò IP Gateway & TwistStamped)
python3 /mnt/d/Thesis/prototype/src/ros/ros2_bridge_node.py
```
*(Khi bật cùng Terminal 4 `python main.py --ros-server --mode text` phía Windows, chỉ cần ra lệnh: `"Dẫn tôi tới bàn hướng dẫn"`, `"Qua phòng một cửa"`, `"Đến phòng công chứng"`, `"Về trạm sạc pin"`, hoặc `"Dừng lại"`).*

---

### 2.5. Lệnh Chẩn đoán ROS 2 & Phần cứng

```bash
# Liệt kê tất cả các Topic đang hoạt động
ros2 topic list

# Xem dữ liệu quét laser LiDAR thời gian thực
ros2 topic echo /scan

# Xem vận tốc bánh xe đang nhận
ros2 topic echo /cmd_vel

# Liệt kê tất cả các Node đang chạy
ros2 node list

# Kiểm tra cây biến đổi tọa độ TF giữa các bộ phận robot
ros2 run tf2_tools view_frames

# Kiểm tra card đồ họa NVIDIA trong WSL
nvidia-smi
```

---

### 2.6. Lệnh Tối ưu Đồ họa GPU & Sửa lỗi

```bash
# Cài đặt bộ công cụ kiểm tra đồ họa OpenGL trong WSL 2
sudo apt update && sudo apt install -y mesa-utils

# Ép WSLg sử dụng trực tiếp card đồ họa rời NVIDIA (chạy trước khi launch Gazebo)
export MESA_D3D12_DEFAULT_ADAPTER_NAME=NVIDIA

# Kiểm tra bộ dựng hình đồ họa đang dùng (phải ra D3D12 NVIDIA)
glxinfo -B | grep "OpenGL renderer"

# Sửa lỗi RViz2 crash GLXWindow::create trên WSLg Qt6 Wayland
export QT_QPA_PLATFORM=xcb

# Sửa lỗi màn hình bị chớp nháy hoặc lỗi shader OpenGL trên WSLg
export LIBGL_ALWAYS_SOFTWARE=1

# Dọn dẹp cảnh báo 'not found local_setup.bash' khi mở terminal
rm -rf ~/ros2_ws/install/turtlebot3_node
```

---

## 3. PHÍM TẮT & XỬ LÝ TÌNH HUỐNG KHẨN CẤP

| Tình huống | Phím tắt / Lệnh | Hành động |
| :--- | :--- | :--- |
| **Dừng chương trình / Tắt tiến trình** | `Ctrl + C` | Ngắt an toàn luồng đang chạy mà không làm treo terminal. |
| **Xóa sạch màn hình console** | `cls` (PowerShell) / `clear` (Ubuntu) | Dọn màn hình cho gọn gàng. |
| **Mở thêm tab mới trong Windows Terminal** | `Ctrl + Shift + T` | Mở nhanh 1 tab mới. |
| **Dừng khẩn cấp robot khi đang chạy** | Phím `s` hoặc `Space` | Gửi vận tốc $0\text{ m/s}$ về bánh xe robot. |
| **Lỗi mic không ghi âm được (Windows)** | Kiểm tra Privacy Settings | Vào Settings $\rightarrow$ Privacy & Security $\rightarrow$ Microphone $\rightarrow$ Bật cho phép App truy cập. |
| **Chạy ngầm tốn tài nguyên máy tính** | `wsl --shutdown` (chạy từ PowerShell) | Tắt toàn bộ máy ảo WSL 2 để giải phóng RAM/CPU khi nghỉ làm việc. |
