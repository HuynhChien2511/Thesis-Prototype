"""
Bộ kết xuất giao diện trực quan hóa thông số thời gian thực (Dev Mode HUD Renderer).
Hiển thị trực tiếp trên cửa sổ Camera:
  - Bounding Box người được theo dõi (Persistent Track ID, Trạng thái đã chào, Độ tin cậy, Tỷ lệ diện tích).
  - Bảng đồng hồ Telemetry đo lường hiệu năng: FPS, YOLO Latency, STT, RAG, Guardrail, TTS, Tổng thời gian phản hồi (TTFA).
  - Phụ đề đối thoại thời gian thực (Câu hỏi công dân & Lời đáp của Robot trợ lý).
  - Hỗ trợ hiển thị tiếng Việt có dấu sắc nét bằng Pillow và Windows TrueType Fonts.
"""
import textwrap
import time
from pathlib import Path
from typing import Dict, Any, Optional, List, Tuple
import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from .detector import DetectionResult
from .tracker import TrackedPerson


class DevHUDVisualizer:
    """
    Trình kết xuất Head-Up Display (HUD) chuyên nghiệp dành cho chế độ Dev Mode / Thuyết trình Demo.
    """
    def __init__(self, target_width: int = 960, target_height: int = 720):
        self.width = target_width
        self.height = target_height
        self._init_fonts()
        self.animation_step = 0
        self._synthetic_base_canvas = self._build_synthetic_base()

    def _init_fonts(self):
        """Khởi tạo font chữ tiếng Việt hỗ trợ đa nền tảng (Windows, Linux SBC, macOS)."""
        candidate_paths = [
            Path("C:/Windows/Fonts/segoeui.ttf"),
            Path("C:/Windows/Fonts/arial.ttf"),
            Path("C:/Windows/Fonts/tahoma.ttf"),
            Path("/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf"),
            Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
            Path("/usr/share/fonts/TTF/DejaVuSans.ttf"),
            Path("/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf"),
            Path("/System/Library/Fonts/Supplemental/Arial Unicode.ttf"),
        ]
        font_file = None
        for p in candidate_paths:
            if p.exists():
                font_file = str(p)
                break

        try:
            if font_file:
                self.font_header = ImageFont.truetype(font_file, 19)
                self.font_bold = ImageFont.truetype(font_file, 17)
                self.font_body = ImageFont.truetype(font_file, 15)
                self.font_small = ImageFont.truetype(font_file, 13)
                self.font_sub = ImageFont.truetype(font_file, 16)
            else:
                self.font_header = ImageFont.load_default()
                self.font_bold = self.font_header
                self.font_body = self.font_header
                self.font_small = self.font_header
                self.font_sub = self.font_header
        except Exception:
            self.font_header = ImageFont.load_default()
            self.font_bold = self.font_header
            self.font_body = self.font_header
            self.font_small = self.font_header
            self.font_sub = self.font_header

    @staticmethod
    def _safe_float(val: Any, default: float = 0.0) -> float:
        try:
            f = float(val if val is not None else default)
            return f if np.isfinite(f) else default
        except (TypeError, ValueError):
            return default

    @staticmethod
    def _safe_int(val: Any, default: int = 0) -> int:
        try:
            f = float(val if val is not None else default)
            return int(f) if np.isfinite(f) else default
        except (TypeError, ValueError, OverflowError):
            return default

    def _build_synthetic_base(self) -> np.ndarray:
        """Dựng sẵn nền gradient vector hóa và lưới tọa độ 1 lần để giảm tải CPU mỗi khung hình."""
        y_ratio = np.linspace(0.0, 1.0, self.height, dtype=np.float32)[:, None]
        canvas = np.empty((self.height, self.width, 3), dtype=np.uint8)
        canvas[:, :, 0] = (24.0 + 18.0 * y_ratio).astype(np.uint8)
        canvas[:, :, 1] = (28.0 + 14.0 * y_ratio).astype(np.uint8)
        canvas[:, :, 2] = (36.0 + 10.0 * y_ratio).astype(np.uint8)

        grid_size = 60
        for x in range(0, self.width, grid_size):
            cv2.line(canvas, (x, 0), (x, self.height), (45, 55, 70), 1)
        for y in range(0, self.height, grid_size):
            cv2.line(canvas, (0, y), (self.width, y), (45, 55, 70), 1)

        center_x, center_y = self.width // 2, self.height // 2 - 20
        notice_bg = canvas.copy()
        cv2.rectangle(notice_bg, (center_x - 300, center_y - 30), (center_x + 300, center_y + 30), (20, 30, 45), -1)
        cv2.addWeighted(notice_bg, 0.8, canvas, 0.2, 0, canvas)
        cv2.rectangle(canvas, (center_x - 300, center_y - 30), (center_x + 300, center_y + 30), (0, 180, 255), 1)
        return canvas

    def _generate_synthetic_frame(self) -> np.ndarray:
        """Tạo khung hình giả lập thẩm mỹ khi camera không mở được (dùng bản nền cache + radar động)."""
        self.animation_step += 1
        canvas = self._synthetic_base_canvas.copy()
        center_x, center_y = self.width // 2, self.height // 2 - 20
        radius = int(140 + 10 * np.sin(self.animation_step * 0.08))
        cv2.circle(canvas, (center_x, center_y), radius, (0, 180, 220), 1)
        cv2.circle(canvas, (center_x, center_y), 4, (0, 255, 255), -1)
        cv2.circle(canvas, (center_x, center_y), 70, (0, 120, 160), 1)
        return canvas

    def render(
        self,
        frame: Optional[np.ndarray],
        detection_result: Optional[DetectionResult],
        telemetry: Dict[str, Any]
    ) -> np.ndarray:
        """
        Kết xuất toàn bộ giao diện Dev HUD lên khung hình.
        """
        is_synthetic = (
            frame is None
            or not isinstance(frame, np.ndarray)
            or frame.size == 0
            or frame.ndim < 2
        )

        if not is_synthetic:
            if frame.ndim == 2:
                frame = cv2.cvtColor(frame, cv2.COLOR_GRAY2BGR)
            elif frame.shape[2] == 4:
                frame = cv2.cvtColor(frame, cv2.COLOR_BGRA2BGR)
            elif frame.shape[2] != 3:
                is_synthetic = True

        if is_synthetic:
            canvas = self._generate_synthetic_frame()
            orig_w, orig_h = 640, 480
        else:
            orig_h, orig_w = frame.shape[:2]
            canvas = cv2.resize(frame, (self.width, self.height))

        scale_x = self.width / orig_w
        scale_y = self.height / orig_h

        # -------------------------------------------------------------
        # 1. VẼ BOUNDING BOX CỦA NGƯỜI ĐƯỢC THEO DÕI (TRACKED PERSONS)
        # -------------------------------------------------------------
        tracked_persons: List[TrackedPerson] = []
        if detection_result and detection_result.tracked_persons:
            tracked_persons = detection_result.tracked_persons

        bbox_labels: List[Tuple[int, int, str, str]] = []
        for person in tracked_persons:
            bbox = person.bbox
            x1 = max(0, int(bbox[0] * scale_x))
            y1 = max(0, int(bbox[1] * scale_y))
            x2 = min(self.width - 1, int(bbox[2] * scale_x))
            y2 = min(self.height - 1, int(bbox[3] * scale_y))

            # Phân màu: Xanh lá nếu đã chào; Cam nếu là khách mới
            if person.is_greeted:
                color = (0, 225, 120)       # Emerald Green
                tag_bg = (10, 80, 40)
                status_txt = "ĐÃ CHÀO"
            else:
                color = (0, 165, 255)       # Amber Orange
                tag_bg = (20, 60, 100)
                status_txt = "KHÁCH MỚI"

            # Vẽ khung chữ nhật bo góc phong cách Robotics
            cv2.rectangle(canvas, (x1, y1), (x2, y2), color, 2)

            # Vẽ các góc nhọn (Corner Bracket Accents) tạo hiệu ứng hiện đại
            corner_len = min(22, max(8, int(max(1, x2 - x1) * 0.15)))
            cv2.line(canvas, (x1, y1), (x1 + corner_len, y1), color, 4)
            cv2.line(canvas, (x1, y1), (x1, y1 + corner_len), color, 4)
            cv2.line(canvas, (x2, y1), (x2 - corner_len, y1), color, 4)
            cv2.line(canvas, (x2, y1), (x2, y1 + corner_len), color, 4)
            cv2.line(canvas, (x1, y2), (x1 + corner_len, y2), color, 4)
            cv2.line(canvas, (x1, y2), (x1, y2 - corner_len), color, 4)
            cv2.line(canvas, (x2, y2), (x2 - corner_len, y2), color, 4)
            cv2.line(canvas, (x2, y2), (x2, y2 - corner_len), color, 4)

            # Thẻ thông tin phía trên BBox (chỉ blend vùng ROI, tránh copy toàn khung hình)
            tag_w = min(230, max(165, x2 - x1))
            tag_h = 42
            tag_y1 = max(65, y1 - tag_h - 4)
            tag_y2 = min(self.height - 1, tag_y1 + tag_h)
            tag_x1 = min(x1, max(0, self.width - tag_w - 10))
            tag_x2 = min(self.width - 10, tag_x1 + tag_w)

            if tag_x2 > tag_x1 and tag_y2 > tag_y1:
                roi = canvas[tag_y1:tag_y2, tag_x1:tag_x2]
                bg_patch = np.full_like(roi, tag_bg, dtype=np.uint8)
                cv2.addWeighted(bg_patch, 0.85, roi, 0.15, 0, roi)
                cv2.rectangle(canvas, (tag_x1, tag_y1), (tag_x2, tag_y2), color, 1)

                header_txt = f"TRACK ID #{person.track_id} | {status_txt}"
                sub_txt = f"Tin cậy: {person.confidence*100:.0f}% | Size: {person.area_ratio*100:.1f}%"
                bbox_labels.append((tag_x1 + 6, tag_y1 + 4, header_txt, sub_txt))

        # -------------------------------------------------------------
        # 2. VẼ THANH HEADER TRÊN CÙNG (TOP HUD BAR)
        # -------------------------------------------------------------
        header_h = 58
        hdr_roi = canvas[0:header_h, 0:self.width]
        hdr_bg = np.full_like(hdr_roi, (16, 20, 26), dtype=np.uint8)
        cv2.addWeighted(hdr_bg, 0.85, hdr_roi, 0.15, 0, hdr_roi)
        cv2.line(canvas, (0, header_h), (self.width, header_h), (40, 75, 110), 1)

        # Chuyển sang Pillow để vẽ text tiếng Việt sắc nét (bao gồm nhãn Bounding Box)
        pil_img = Image.fromarray(cv2.cvtColor(canvas, cv2.COLOR_BGR2RGB))
        draw = ImageDraw.Draw(pil_img)

        for lx, ly, h_txt, s_txt in bbox_labels:
            draw.text((lx, ly), h_txt, font=self.font_small, fill=(255, 255, 255))
            draw.text((lx, ly + 17), s_txt, font=self.font_small, fill=(210, 235, 255))

        # Đèn nhấp nháy LIVE
        self.animation_step += 1
        live_color = (0, 255, 120) if (self.animation_step // 15) % 2 == 0 else (0, 160, 80)
        draw.ellipse([(16, 20), (28, 32)], fill=live_color)

        draw.text((36, 17), "ROBOT TRỢ LÝ CÔNG VỤ", font=self.font_header, fill=(240, 245, 255))

        fps_val = self._safe_float(telemetry.get("fps"), 0.0)
        yolo_ms = self._safe_float(telemetry.get("yolo_latency_ms"), 0.0)
        res_str = "Không có Camera" if is_synthetic else f"{orig_w}x{orig_h}"
        cam_info = f"FPS: {fps_val:.1f}  |  YOLOv8: {yolo_ms:.1f}ms  |  {res_str}"
        draw.text((305, 20), cam_info, font=self.font_body, fill=(180, 220, 255))

        # Huy hiệu Trạng thái (Status Badge)
        status_key = str(telemetry.get("status") or "STANDBY").upper()
        status_map = {
            "STANDBY": ("SẴN SÀNG PHỤC VỤ", (30, 180, 90)),
            "LISTENING": ("ĐANG LẮNG NGHE MIC...", (0, 180, 240)),
            "THINKING_RAG": ("ĐANG SUY LUẬN RAG...", (240, 180, 20)),
            "AWAITING_CLARIFICATION": ("HỎI LÀM RÕ Ý ĐỊNH", (255, 120, 220)),
            "WEB_SEARCH": ("TRA CỨU INTERNET...", (220, 100, 240)),
            "SPEAKING": ("ĐANG PHÁT ÂM TTS...", (0, 230, 160)),
            "BARGE_IN_INTERRUPTED": ("ĐÃ NGẮT BỞI CÔNG DÂN", (255, 110, 80)),
            "PROACTIVE_GREETING": ("CHỦ ĐỘNG CHÀO ĐÓN...", (255, 140, 20)),
        }
        status_text, status_col = status_map.get(status_key, (status_key, (200, 200, 200)))

        badge_w = 220
        badge_x1 = self.width - badge_w - 14
        badge_y1 = 12
        draw.rounded_rectangle([(badge_x1, badge_y1), (badge_x1 + badge_w, badge_y1 + 34)], radius=6, fill=(25, 35, 50), outline=status_col, width=2)
        draw.text((badge_x1 + 14, badge_y1 + 7), status_text, font=self.font_bold, fill=status_col)

        # -------------------------------------------------------------
        # 3. BẢNG THỐNG KÊ ĐỘ TRỄ NỔI (RIGHT TELEMETRY PANEL)
        # -------------------------------------------------------------
        card_w = 325
        card_h = 296
        card_x1 = self.width - card_w - 16
        card_y1 = header_h + 16
        card_x2 = card_x1 + card_w
        card_y2 = card_y1 + card_h

        # Nền mờ kính tối
        draw.rounded_rectangle([(card_x1, card_y1), (card_x2, card_y2)], radius=8, fill=(15, 20, 30), outline=(0, 180, 220), width=1)

        # Tiêu đề bảng
        draw.text((card_x1 + 16, card_y1 + 12), "📊 THỐNG KÊ HIỆU NĂNG (TELEMETRY)", font=self.font_bold, fill=(0, 230, 255))
        draw.line([(card_x1 + 14, card_y1 + 38), (card_x2 - 14, card_y1 + 38)], fill=(40, 70, 95), width=1)

        # Các dòng số liệu (luôn hiển thị "—" khi chưa có số đo thực tế, không dùng số giả)
        stt_s = self._safe_float(telemetry.get("stt_sec"), 0.0)
        guard_ms = self._safe_float(telemetry.get("guardrail_ms"), 0.0)
        rag_s = self._safe_float(telemetry.get("rag_sec"), 0.0)
        tts_s = self._safe_float(telemetry.get("tts_sec"), 0.0)
        ttfa_s = self._safe_float(telemetry.get("ttfa_sec"), 0.0)
        src_t = str(telemetry.get("source_type") or "Chưa có")
        tracks_cnt = len(tracked_persons)
        turn_cnt = self._safe_int(telemetry.get("dialogue_turn"), 1)
        pinned_proc = str(telemetry.get("pinned_procedure") or "Chưa có")
        proc_disp = pinned_proc if len(pinned_proc) <= 13 else (pinned_proc[:11] + "..")

        ros_conn = bool(telemetry.get("ros_connected", False))
        nav_state = str(telemetry.get("nav_state") or "idle")
        bat_pct = telemetry.get("battery_pct")
        if ros_conn:
            bat_str = f"{self._safe_int(bat_pct, 100)}%" if bat_pct is not None else "—"
            ros_disp = f"ONLINE ({nav_state}) | {bat_str}"
        else:
            ros_disp = "OFFLINE"

        metrics = [
            ("• Nhận diện STT Whisper:", f"{stt_s:.2f} s" if stt_s > 0 else "—"),
            ("• Hàng rào Guardrail:", f"{guard_ms:.3f} ms" if guard_ms > 0 else "—"),
            ("• Suy luận Não bộ RAG:", f"{rag_s:.2f} s" if rag_s > 0 else "—"),
            ("• Tổng hợp giọng TTS:", f"{tts_s:.2f} s" if tts_s > 0 else "—"),
            ("• Tổng thời gian TTFA:", f"{ttfa_s:.2f} s" if ttfa_s > 0 else "—"),
            ("• Phiên đối thoại:", f"Lượt #{turn_cnt} | {proc_disp}"),
            ("• Nguồn dữ liệu trả lời:", src_t.upper()),
            ("• Đối tượng theo dõi:", f"{tracks_cnt} công dân"),
            ("• Robot ROS 2 / Pin:", ros_disp),
        ]

        curr_y = card_y1 + 46
        for label, val in metrics:
            if val == "—":
                val_col = (150, 165, 185)
            elif val.endswith(" ms"):
                try:
                    val_col = (0, 255, 140) if float(val.split()[0]) < 50.0 else (255, 215, 100)
                except ValueError:
                    val_col = (200, 215, 230)
            elif val.endswith(" s"):
                try:
                    val_col = (0, 255, 140) if float(val.split()[0]) < 2.0 else (255, 215, 100)
                except ValueError:
                    val_col = (200, 215, 230)
            elif label.startswith("• Robot ROS 2"):
                val_col = (0, 230, 160) if ros_conn else (175, 185, 200)
            else:
                val_col = (195, 225, 255)

            if label.startswith("• Tổng thời gian"):
                draw.text((card_x1 + 16, curr_y), label, font=self.font_bold, fill=(255, 230, 150))
                draw.text((card_x1 + 195, curr_y), val, font=self.font_bold, fill=(0, 255, 200) if val != "—" else (150, 165, 185))
            else:
                draw.text((card_x1 + 16, curr_y), label, font=self.font_small, fill=(200, 215, 230))
                draw.text((card_x1 + 195, curr_y), val, font=self.font_small, fill=val_col)
            curr_y += 26

        # -------------------------------------------------------------
        # 4. THANH PHỤ ĐỀ ĐỐI THOẠI THỜI GIAN THỰC (BOTTOM SUBTITLES)
        # -------------------------------------------------------------
        last_suggestion = str(telemetry.get("last_suggestion") or "").strip()
        sub_h = 142 if last_suggestion else 120
        sub_x1 = 16
        sub_y1 = self.height - sub_h - 14
        sub_x2 = self.width - 16
        sub_y2 = sub_y1 + sub_h

        draw.rounded_rectangle([(sub_x1, sub_y1), (sub_x2, sub_y2)], radius=8, fill=(14, 18, 25), outline=(50, 85, 120), width=1)

        # Lấy câu hỏi và câu trả lời gần nhất
        last_q = str(telemetry.get("last_question") or "").strip()
        last_a = str(telemetry.get("last_answer") or "").strip()

        if not last_q:
            last_q = "Chưa có lượt hỏi mới (Nhấn [Space] để nói hoặc gõ câu hỏi vào Terminal)"
        if not last_a:
            last_a = "Robot đang sẵn sàng lắng nghe và giải đáp thủ tục hành chính công..."

        if len(last_q) > 85:
            last_q = last_q[:82] + "..."

        wrapped_a = textwrap.wrap(last_a, width=84, max_lines=2, placeholder="...") or [""]
        ans_line1 = wrapped_a[0]
        ans_line2 = wrapped_a[1] if len(wrapped_a) > 1 else ""

        draw.text((sub_x1 + 16, sub_y1 + 10), f"👤 CÔNG DÂN:  \"{last_q}\"", font=self.font_bold, fill=(255, 215, 100))
        draw.text((sub_x1 + 16, sub_y1 + 36), f"🤖 TRỢ LÝ:   {ans_line1}", font=self.font_body, fill=(225, 240, 255))
        if ans_line2:
            draw.text((sub_x1 + 104, sub_y1 + 58), ans_line2, font=self.font_body, fill=(225, 240, 255))

        if last_suggestion:
            sug_disp = last_suggestion if len(last_suggestion) <= 88 else (last_suggestion[:85] + "...")
            draw.text((sub_x1 + 16, sub_y1 + 84), f"💡 GỢI Ý:   {sug_disp}", font=self.font_small, fill=(110, 235, 190))

        # Dòng hướng dẫn phím tắt ở đáy
        hint_text = "Phím tắt: [Space] Thu âm / Ngắt loa  |  [1-6] Demo mẫu  |  [L] Bật Lễ tân  |  [P] Tạm dừng chào  |  [Q] Thoát"
        draw.text((sub_x1 + 16, sub_y2 - 26), hint_text, font=self.font_small, fill=(120, 160, 200))

        # Nếu là synthetic frame, vẽ thêm nhãn thông báo thân thiện
        if is_synthetic:
            draw.text((self.width // 2 - 280, self.height // 2 - 12),
                      "⚠️ [MÔ PHỎNG CAMERA]: Không tìm thấy tín hiệu Camera (kiểm tra kết nối hoặc ứng dụng khác)",
                      font=self.font_body, fill=(255, 180, 0))

        # Chuyển ngược lại sang OpenCV BGR numpy array
        return cv2.cvtColor(np.array(pil_img), cv2.COLOR_RGB2BGR)
