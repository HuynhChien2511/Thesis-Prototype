"""
Bộ theo dõi Đa đối tượng thuần Python (Lightweight IoU + Centroid Person Tracker).
Không phụ thuộc vào các thư viện C++ ngoài (như lap hay scipy).
Chuyên trách:
  1. Gán Track ID ổn định cho từng người trong khung hình.
  2. Phân biệt người cũ và người mới đến thế chỗ.
  3. Theo dõi trạng thái đã chào (greeted) để chống chào lặp lại.
"""
import time
import threading
from typing import List, Dict, Any, Optional, Tuple
from dataclasses import dataclass, field


def compute_iou(box1: List[float], box2: List[float]) -> float:
    """Tính Intersection over Union (IoU) giữa 2 bounding box [x1, y1, x2, y2]."""
    xA = max(box1[0], box2[0])
    yA = max(box1[1], box2[1])
    xB = min(box1[2], box2[2])
    yB = min(box1[3], box2[3])

    inter_w = max(0.0, xB - xA)
    inter_h = max(0.0, yB - yA)
    inter_area = inter_w * inter_h

    area1 = max(0.0, box1[2] - box1[0]) * max(0.0, box1[3] - box1[1])
    area2 = max(0.0, box2[2] - box2[0]) * max(0.0, box2[3] - box2[1])
    union_area = area1 + area2 - inter_area

    if union_area <= 0:
        return 0.0
    return inter_area / union_area


@dataclass
class TrackedPerson:
    """Thông tin một người đang được theo dõi (kèm trạng thái vận tốc Kalman 2D)."""
    track_id: int
    bbox: List[float]               # [x1, y1, x2, y2]
    area_ratio: float               # Tỷ lệ diện tích so với khung hình
    confidence: float
    last_seen_time: float
    missing_frames: int = 0
    is_greeted: bool = False
    _vx: float = 0.0                # Vận tốc tâm X (px/s) ước lượng bởi bộ lọc Kalman 2D
    _vy: float = 0.0                # Vận tốc tâm Y (px/s)
    _kf_updates: int = 0            # Số lần cập nhật vị trí (tránh ngoại suy khi mới thấy 1 frame)
    _pred_bbox: Optional[List[float]] = None
    _last_obs_cx: Optional[float] = None
    _last_obs_cy: Optional[float] = None
    _last_obs_time: Optional[float] = None


class PersonTracker:
    """
    Bộ theo dõi vị trí người qua các khung hình liên tiếp.
    Duy trì ID duy nhất cho mỗi người và tự động dọn dẹp khi người rời đi.
    """
    def __init__(
        self,
        iou_threshold: float = 0.25,
        max_missing_frames: int = 90,  # ~2.5 - 3.0 giây vắng mặt thì mới coi như đã rời đi hoàn toàn
        history_expiry_sec: float = 120.0  # Sau 2 phút mới quên lịch sử chào cũ
    ):
        self.iou_threshold = iou_threshold
        self.max_missing_frames = max_missing_frames
        self.history_expiry_sec = history_expiry_sec
        
        self._next_id: int = 1
        self.active_tracks: Dict[int, TrackedPerson] = {}
        # Lưu lịch sử vị trí các người đã chào: {track_id: {"last_seen_time": float, "bbox": List[float]}}
        self.greeted_history: Dict[int, Dict[str, Any]] = {}
        self._angular_velocity_rad_s: float = 0.0
        self._last_odom_time: float = 0.0
        self._last_update_time: float = time.time()
        self._lock = threading.RLock()

    def set_angular_velocity(self, omega_z: float) -> None:
        """Cập nhật vận tốc góc omega_z (rad/s) từ ROS 2 /odom để bù trừ trượt khung hình khi robot quay."""
        with self._lock:
            self._angular_velocity_rad_s = float(omega_z)
            self._last_odom_time = time.time()

    def _compensate_bbox_for_rotation(
        self,
        bbox: List[float],
        delta_x: float,
        frame_width: int,
    ) -> List[float]:
        """Dịch chuyển dự đoán BBox theo góc quay robot nhằm tránh rớt Track ID (không làm bẹp width ở biên)."""
        if abs(delta_x) < 1e-3:
            return bbox
        x1, y1, x2, y2 = bbox
        orig_w = max(1.0, x2 - x1)
        nx1 = x1 + delta_x
        nx2 = x2 + delta_x
        # Chỉ kẹp vào khung hình nếu phần còn lại đủ rộng (>= 50% độ rộng gốc), tránh ép dẹt xuống vài pixel
        if nx2 > 0.0 and nx1 < float(frame_width):
            cx1 = max(0.0, nx1)
            cx2 = min(float(frame_width), nx2)
            if (cx2 - cx1) >= 0.5 * orig_w:
                return [cx1, y1, cx2, y2]
        return [nx1, y1, nx2, y2]

    def update(
        self,
        detected_persons: List[Dict[str, Any]],
        frame_area: float,
        angular_velocity_rad_s: Optional[float] = None,
        frame_width: int = 640,
        hfov_rad: float = 1.047,  # ~60 deg horizontal FOV
    ) -> List[TrackedPerson]:
        """
        Cập nhật danh sách người được theo dõi từ kết quả detection của YOLO.
        detected_persons: Danh sách dict [{'bbox': [...], 'confidence': ..., 'area_ratio': ...}]
        Chỉ trả về các track hiện diện gần đây (`missing_frames <= 2`) để tránh vẽ bóng ma lên HUD,
        trong khi vẫn giữ ID nội bộ tối đa `max_missing_frames`.
        """
        with self._lock:
            now = time.time()
            dt = max(0.0, min(0.5, now - self._last_update_time))
            self._last_update_time = now
            if angular_velocity_rad_s is not None:
                omega_z = float(angular_velocity_rad_s)
            else:
                if self._angular_velocity_rad_s != 0.0 and self._last_odom_time > 0.0 and (now - self._last_odom_time) > 0.6:
                    self._angular_velocity_rad_s = 0.0
                omega_z = self._angular_velocity_rad_s
            # Trong hệ tọa độ ROS: quay trái (omega_z > 0) làm đối tượng tĩnh dịch sang phải (+delta_x)
            delta_x = omega_z * dt * (frame_width / max(0.1, hfov_rad))

            if abs(delta_x) >= 0.25:
                for track in self.active_tracks.values():
                    track.bbox = self._compensate_bbox_for_rotation(track.bbox, delta_x, frame_width)
                    if track._last_obs_cx is not None:
                        track._last_obs_cx = track._last_obs_cx + delta_x

            # Bước dự đoán Kalman 2D (Constant-Velocity) trước khi ghép cặp IoU
            eff_dt = dt if dt >= 0.015 else (1.0 / 30.0)
            for track in self.active_tracks.values():
                if track._kf_updates >= 2 and (abs(track._vx) >= 1.0 or abs(track._vy) >= 1.0):
                    tx1, ty1, tx2, ty2 = track.bbox
                    tw = tx2 - tx1
                    th = ty2 - ty1
                    shift_x = track._vx * eff_dt
                    shift_y = track._vy * eff_dt
                    nx1 = tx1 + shift_x
                    ny1 = ty1 + shift_y
                    track._pred_bbox = [nx1, ny1, nx1 + tw, ny1 + th]
                else:
                    track._pred_bbox = list(track.bbox)
            
            # Nếu không có người nào trong khung hình hiện tại
            if not detected_persons:
                for t in list(self.active_tracks.values()):
                    t.missing_frames += 1
                    if t._kf_updates >= 2 and t._pred_bbox is not None and t.missing_frames <= 3:
                        # Giữ ước lượng vị trí trượt mượt trong lúc mất dấu ngắn, giảm dần vận tốc
                        t.bbox = t._pred_bbox
                        t._vx *= 0.85
                        t._vy *= 0.85
                    if t.missing_frames > self.max_missing_frames:
                        # Người đã rời khỏi khung hình
                        del self.active_tracks[t.track_id]
                self._cleanup_history(now)
                return [t for t in self.active_tracks.values() if t.missing_frames <= 2]

            # Ma trận IoU (kết hợp bbox thực và bbox dự đoán Kalman) giữa các Track và Detection
            active_ids = list(self.active_tracks.keys())
            matched_tracks = set()
            matched_detections = set()

            if active_ids:
                iou_matches = []
                for d_idx, det in enumerate(detected_persons):
                    d_box = det["bbox"]
                    d_cx = 0.5 * (d_box[0] + d_box[2])
                    d_cy = 0.5 * (d_box[1] + d_box[3])
                    d_w = max(1.0, d_box[2] - d_box[0])
                    d_h = max(1.0, d_box[3] - d_box[1])
                    for t_id in active_ids:
                        trk = self.active_tracks[t_id]
                        p_box = trk._pred_bbox if trk._pred_bbox is not None else trk.bbox
                        iou_raw = compute_iou(d_box, trk.bbox)
                        iou_pred = compute_iou(d_box, p_box)
                        best_iou = max(iou_raw, iou_pred)
                        if best_iou < self.iou_threshold and trk._kf_updates >= 2 and (abs(trk._vx) > 20.0 or abs(trk._vy) > 20.0):
                            # Cổng dự phòng theo khoảng cách chuẩn hóa tới tâm dự đoán Kalman khi người quét ngang cực nhanh
                            p_cx = 0.5 * (p_box[0] + p_box[2])
                            p_cy = 0.5 * (p_box[1] + p_box[3])
                            p_w = max(1.0, p_box[2] - p_box[0])
                            p_h = max(1.0, p_box[3] - p_box[1])
                            norm_dist = (((d_cx - p_cx) / max(d_w, p_w)) ** 2 + ((d_cy - p_cy) / max(d_h, p_h)) ** 2) ** 0.5
                            size_ratio = (d_w * d_h) / max(1.0, p_w * p_h)
                            if norm_dist <= 0.65 and 0.4 <= size_ratio <= 2.5:
                                best_iou = max(best_iou, self.iou_threshold + (0.65 - norm_dist) * 0.15)
                        if best_iou >= self.iou_threshold:
                            iou_matches.append((best_iou, d_idx, t_id))

                # Sắp xếp điểm khớp giảm dần (ưu tiên ghép cặp khớp nhất)
                iou_matches.sort(key=lambda x: x[0], reverse=True)

                for iou, d_idx, t_id in iou_matches:
                    if d_idx in matched_detections or t_id in matched_tracks:
                        continue
                    # Cập nhật thông tin & bộ lọc vận tốc Kalman 2D cho Track đã khớp
                    det = detected_persons[d_idx]
                    track = self.active_tracks[t_id]
                    prev_cx = track._last_obs_cx if track._last_obs_cx is not None else 0.5 * (track.bbox[0] + track.bbox[2])
                    prev_cy = track._last_obs_cy if track._last_obs_cy is not None else 0.5 * (track.bbox[1] + track.bbox[3])
                    new_box = det["bbox"]
                    new_cx = 0.5 * (new_box[0] + new_box[2])
                    new_cy = 0.5 * (new_box[1] + new_box[3])
                    raw_elapsed = (now - track._last_obs_time) if track._last_obs_time is not None else 0.0
                    step_dt = min(1.0, raw_elapsed) if raw_elapsed >= 0.015 else max(eff_dt, eff_dt * (track.missing_frames + 1))
                    meas_vx = (new_cx - prev_cx) / step_dt
                    meas_vy = (new_cy - prev_cy) / step_dt
                    alpha_v = 0.65 if track._kf_updates >= 1 else 1.0
                    track._vx = (1.0 - alpha_v) * track._vx + alpha_v * meas_vx
                    track._vy = (1.0 - alpha_v) * track._vy + alpha_v * meas_vy
                    track._kf_updates += 1
                    track._pred_bbox = None
                    track._last_obs_cx = new_cx
                    track._last_obs_cy = new_cy
                    track._last_obs_time = now

                    track.bbox = new_box
                    track.area_ratio = det.get("area_ratio", 0.0)
                    track.confidence = det.get("confidence", 0.0)
                    track.last_seen_time = now
                    track.missing_frames = 0
                    
                    # Cập nhật vào lịch sử greeted nếu đã từng chào
                    if track.is_greeted:
                        self.greeted_history[t_id] = {
                            "last_seen_time": now,
                            "bbox": track.bbox
                        }

                    matched_tracks.add(t_id)
                    matched_detections.add(d_idx)

            # Xử lý các Track cũ không tìm thấy trong khung hình này (vẫn Kalman coasting dù còn người khác)
            for t_id, track in list(self.active_tracks.items()):
                if t_id not in matched_tracks:
                    track.missing_frames += 1
                    if track._kf_updates >= 2 and track._pred_bbox is not None and track.missing_frames <= 3:
                        track.bbox = track._pred_bbox
                        track._vx *= 0.85
                        track._vy *= 0.85
                    if track.missing_frames > self.max_missing_frames:
                        del self.active_tracks[t_id]

            # Khởi tạo Track mới cho các Detection chưa được ghép cặp
            for d_idx, det in enumerate(detected_persons):
                if d_idx not in matched_detections:
                    new_id = self._next_id
                    self._next_id += 1
                    
                    # Kiểm tra xem vị trí này trong 15s gần nhất đã từng có người được chào hay chưa (chống chào lại khi quay mặt)
                    is_already_greeted = False
                    for past_id, info in self.greeted_history.items():
                        if (now - info["last_seen_time"]) <= 15.0:
                            if compute_iou(det["bbox"], info["bbox"]) >= 0.20:
                                is_already_greeted = True
                                break
                    
                    d_box = det["bbox"]
                    new_track = TrackedPerson(
                        track_id=new_id,
                        bbox=d_box,
                        area_ratio=det.get("area_ratio", 0.0),
                        confidence=det.get("confidence", 0.0),
                        last_seen_time=now,
                        missing_frames=0,
                        is_greeted=is_already_greeted,
                        _last_obs_cx=0.5 * (d_box[0] + d_box[2]),
                        _last_obs_cy=0.5 * (d_box[1] + d_box[3]),
                        _last_obs_time=now,
                    )
                    self.active_tracks[new_id] = new_track

            self._cleanup_history(now)
            return [t for t in self.active_tracks.values() if t.missing_frames <= 2]

    def mark_as_greeted(self, track_ids: List[int]):
        """Đánh dấu danh sách các track_id là đã được cất lời chào đón."""
        with self._lock:
            now = time.time()
            for t_id in track_ids:
                if t_id in self.active_tracks:
                    self.active_tracks[t_id].is_greeted = True
                    self.greeted_history[t_id] = {
                        "last_seen_time": now,
                        "bbox": self.active_tracks[t_id].bbox
                    }
                elif t_id in self.greeted_history:
                    self.greeted_history[t_id]["last_seen_time"] = now

    def _cleanup_history(self, now: float):
        """Dọn dẹp các ID cũ đã rời đi quá lâu khỏi bộ nhớ."""
        expired = [
            t_id for t_id, info in self.greeted_history.items()
            if (now - info["last_seen_time"]) > self.history_expiry_sec
        ]
        for t_id in expired:
            del self.greeted_history[t_id]
