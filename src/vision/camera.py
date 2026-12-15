"""
Module quản lý luồng hình ảnh Camera thời gian thực (Zero-lag Threaded Camera).
Sử dụng OpenCV với luồng nền (Daemon Thread) chuyên đọc frame mới nhất,
loại bỏ hoàn toàn tình trạng trễ bộ đệm (frame buffer lag).
"""
import time
import threading
from typing import Optional, Tuple
import numpy as np

try:
    import cv2
except ImportError:
    cv2 = None


class VideoCaptureThread:
    """
    Luồng thu nhận khung hình Camera thời gian thực.
    Đảm bảo get_frame() luôn trả về khung hình mới nhất tại thời điểm gọi.
    """
    def __init__(
        self,
        source: int | str = 0,
        width: int = 640,
        height: int = 480,
        fps: int = 30
    ):
        self.source = source
        self.width = width
        self.height = height
        self.fps = fps
        
        self.cap: Optional[object] = None
        self._is_running = False
        self._thread: Optional[threading.Thread] = None
        self._lock = threading.Lock()
        self._cap_use_lock = threading.Lock()
        
        self.current_frame: Optional[np.ndarray] = None
        self.last_update_time: float = 0.0
        self.is_connected = False

    def start(self) -> bool:
        """Khởi động camera và bắt đầu luồng đọc frame nền."""
        if cv2 is None:
            print("[❌ CAMERA ERROR] Thư viện opencv-python chưa được cài đặt!")
            return False

        if self._is_running:
            return True

        print(f"[📷 CAMERA] Đang mở nguồn thiết bị Camera (source={self.source})...")
        try:
            self.cap = cv2.VideoCapture(self.source)
        except Exception as e:
            print(f"[❌ CAMERA ERROR] Không thể mở camera {self.source}: {e}")
            return False

        if not self.cap or not self.cap.isOpened():
            print(f"[⚠️ CAMERA WARNING] Không thể kết nối tới Camera index {self.source}.")
            if self.cap:
                try:
                    self.cap.release()
                except Exception:
                    pass
                self.cap = None
            self.is_connected = False
            return False

        # Tối ưu hóa phần cứng: độ phân giải và bộ đệm
        self.cap.set(cv2.CAP_PROP_FRAME_WIDTH, self.width)
        self.cap.set(cv2.CAP_PROP_FRAME_HEIGHT, self.height)
        self.cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)

        # Đọc thử frame đầu tiên (thử tối đa 3 lần nhanh cho camera USB khởi động chậm)
        ret, frame = False, None
        for _ in range(3):
            ret, frame = self.cap.read()
            if ret and frame is not None:
                break
            time.sleep(0.05)
        if not ret or frame is None:
            print(f"[⚠️ CAMERA WARNING] Camera mở thành công nhưng không đọc được tín hiệu hình ảnh.")
            try:
                self.cap.release()
            except Exception:
                pass
            self.cap = None
            self.is_connected = False
            return False

        with self._lock:
            self.current_frame = frame.copy()
            self.last_update_time = time.time()
            self.is_connected = True

        self._is_running = True
        self._thread = threading.Thread(target=self._capture_loop, daemon=True)
        self._thread.start()
        print(f"[✅ CAMERA READY] Camera đã sẵn sàng (Độ phân giải: {self.width}x{self.height}).")
        return True

    def _capture_loop(self):
        """Vòng lặp đọc frame liên tục chạy trên luồng nền với cơ chế tự phục hồi và chống ảnh đóng băng."""
        consecutive_failures = 0
        while self._is_running:
            with self._lock:
                cap = self.cap

            if not cap or not cap.isOpened():
                time.sleep(0.5)
                if not self._is_running:
                    break
                try:
                    if cv2 is not None:
                        new_cap = cv2.VideoCapture(self.source)
                        if not new_cap or not new_cap.isOpened():
                            if new_cap:
                                try:
                                    new_cap.release()
                                except Exception:
                                    pass
                            continue
                        try:
                            new_cap.set(cv2.CAP_PROP_FRAME_WIDTH, self.width)
                            new_cap.set(cv2.CAP_PROP_FRAME_HEIGHT, self.height)
                            new_cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
                        except Exception:
                            try:
                                new_cap.release()
                            except Exception:
                                pass
                            continue
                        old_cap = None
                        with self._lock:
                            if self._is_running:
                                old_cap = self.cap
                                self.cap = new_cap
                                cap = new_cap
                                consecutive_failures = 0
                            else:
                                old_cap = new_cap
                        if old_cap:
                            with self._cap_use_lock:
                                try:
                                    old_cap.release()
                                except Exception:
                                    pass
                        if not self._is_running:
                            break
                except Exception:
                    continue

            try:
                with self._cap_use_lock:
                    with self._lock:
                        active_cap = self.cap if self._is_running else None
                    if not active_cap:
                        continue
                    ret, frame = active_cap.read()
            except Exception:
                ret, frame = False, None

            if not ret or frame is None:
                consecutive_failures += 1
                if consecutive_failures >= 15:
                    with self._lock:
                        self.current_frame = None  # Xóa ảnh đóng băng tránh nhận diện ảo
                        self.is_connected = False
                        old_cap = self.cap
                        self.cap = None
                    if old_cap:
                        with self._cap_use_lock:
                            try:
                                old_cap.release()
                            except Exception:
                                pass
                    consecutive_failures = 0
                    time.sleep(0.5)
                else:
                    time.sleep(0.02)
                continue

            consecutive_failures = 0
            with self._lock:
                if not self._is_running:
                    break
                self.current_frame = frame
                self.last_update_time = time.time()
                self.is_connected = True

            # Giới hạn tốc độ đọc theo fps mong muốn để tiết kiệm CPU
            time.sleep(1.0 / (self.fps * 1.5))

    def get_frame(self) -> Optional[np.ndarray]:
        """
        Lấy khung hình mới nhất (Thread-safe).
        Trả về bản sao numpy array (BGR) hoặc None nếu camera chưa sẵn sàng.
        """
        with self._lock:
            if self.current_frame is not None:
                return self.current_frame.copy()
            return None

    def stop(self):
        """Dừng luồng camera và giải phóng tài nguyên phần cứng (an toàn khỏi race C++ release/read)."""
        self._is_running = False
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=1.5)
        with self._lock:
            cap = self.cap
            self.cap = None
            self.current_frame = None
            self.is_connected = False
        if cap:
            with self._cap_use_lock:
                try:
                    cap.release()
                except Exception:
                    pass
        print("[📷 CAMERA] Đã đóng camera và giải phóng tài nguyên phần cứng.")

    def __enter__(self):
        self.start()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.stop()
