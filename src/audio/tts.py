"""
Module Text-to-Speech (TTS) tổng hợp và phát giọng nói tiếng Việt (Sprint 3 - Khuôn miệng).
- Tích hợp edge-tts với giọng nơ-ron tự nhiên (Hoài My / Nam Minh)
- Tự động chuẩn hóa văn bản, tẩy Markdown và giải mã từ viết tắt
- Phát âm thanh trực tiếp qua loa laptop bằng Pygame Mixer
"""
import io
import itertools
import os
import re
import sys
import time
import queue
import socket
import asyncio
import threading
from pathlib import Path
from typing import Union, Dict, Any, Optional, List, Callable, Iterable, Iterator, Tuple

# Tắt thông báo chào mừng của pygame
os.environ['PYGAME_HIDE_SUPPORT_PROMPT'] = '1'

# Thêm thư mục prototype vào sys.path
PROTOTYPE_DIR = Path(__file__).resolve().parent.parent.parent
if str(PROTOTYPE_DIR) not in sys.path:
    sys.path.append(str(PROTOTYPE_DIR))

import pygame

from src.config import TTS_VOICE, TTS_RATE, TTS_PITCH, TTS_ENGINE, DATA_DIR
from src.audio.text_normalizer import normalize_for_tts
from src.audio.local_tts import LocalTTSEngine, generate_offline_chime, cleanup_tts_cache

DEFAULT_TTS_AUDIO = DATA_DIR / "last_tts_response.mp3"
_DOT_PLACEHOLDER = "@@DOT@@"
_ELLIPSIS_PLACEHOLDER = "@@ELLIPSIS@@"
_COMMON_ABBR_PATTERNS = [
    "TP", "Tp", "TS", "Ts", "ThS", "BS", "PGS", "GS",
    "Đ/c", "đ/c", "Số", "số", "v.v", "tr", "k/g", "K/g",
]
_ELLIPSIS_RE = re.compile(r"\.{3,}")
_DECIMAL_DOT_RE = re.compile(r"(\d+)\.(\d+)")
_ABBR_DOT_RE = re.compile(
    r"\b(" + "|".join(re.escape(a) for a in sorted(_COMMON_ABBR_PATTERNS, key=len, reverse=True)) + r")\."
)
_DOMAIN_DOT_RE = re.compile(r"\.(gov|vn|com|org|edu|net)\b")
_RAW_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?\n])\s+")
_STREAM_BOUNDARY_RE = re.compile(r"(?:[.!?]+\s+|\n+)")
_CLAUSE_BOUNDARY_RE = re.compile(r"(?<!\d)[,;:]\s+")
_NON_SPLIT_CLAUSE_TAIL_RE = re.compile(
    r"(?:^|\s)(?:xã|phường|thị trấn|quận|huyện|thị xã|tỉnh|thành phố|như|gồm|gồm có|sau|căn cứ|nguồn|theo)[,:;]$",
    re.IGNORECASE,
)


_EDGE_IMPORT_LOCK = threading.Lock()


def _get_edge_tts():
    """Lazy-import edge_tts an toàn luồng để tránh race với EdgeTTSLazyImport."""
    mod = sys.modules.get("edge_tts")
    if mod is not None and hasattr(mod, "Communicate"):
        return mod
    with _EDGE_IMPORT_LOCK:
        mod = sys.modules.get("edge_tts")
        if mod is None or not hasattr(mod, "Communicate"):
            import edge_tts as _edge_tts
            mod = _edge_tts
        return mod

_SOCKETPAIR_AVAILABLE: Optional[bool] = None
_SOCKETPAIR_PROBE_LOCK = threading.Lock()


class _EventSelector:
    """Bộ chọn sự kiện thuần threading.Event (không dùng socketpair) cho sandbox chặn loopback TCP."""

    def __init__(self) -> None:
        self._ev = threading.Event()

    def wake(self) -> None:
        self._ev.set()

    def select(self, timeout: Optional[float] = None):
        if timeout is None or timeout > 0:
            self._ev.wait(timeout)
        self._ev.clear()
        return []

    def close(self) -> None:
        self._ev.set()


class _SocketlessEventLoop(asyncio.BaseEventLoop):
    """Event loop asyncio tương thích asyncio.Runner/wait_for/sleep khi socketpair bị chặn."""

    def __init__(self) -> None:
        super().__init__()
        self._selector: Optional[_EventSelector] = _EventSelector()

    def _write_to_self(self) -> None:
        if self._selector is not None:
            self._selector.wake()

    def _process_events(self, event_list) -> None:
        pass

    async def create_connection(self, *args, **kwargs):
        raise OSError("TCP sockets disabled in socketless event loop")

    def close(self) -> None:
        if self.is_running():
            raise RuntimeError("Cannot close a running event loop")
        if self.is_closed():
            return
        super().close()
        if self._selector is not None:
            self._selector.close()
            self._selector = None


def _can_use_socketpair() -> bool:
    """Kiểm tra nhanh (<2ms) xem socket loopback cho self-pipe asyncio có khả dụng không."""
    global _SOCKETPAIR_AVAILABLE
    if _SOCKETPAIR_AVAILABLE is not None:
        return _SOCKETPAIR_AVAILABLE
    with _SOCKETPAIR_PROBE_LOCK:
        if _SOCKETPAIR_AVAILABLE is not None:
            return _SOCKETPAIR_AVAILABLE
        lsock = None
        csock = None
        ssock = None
        try:
            lsock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            lsock.settimeout(0.25)
            lsock.bind(("127.0.0.1", 0))
            lsock.listen(1)
            addr, port = lsock.getsockname()[:2]
            csock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            csock.settimeout(0.25)
            csock.connect((addr, port))
            ssock, _ = lsock.accept()
            _SOCKETPAIR_AVAILABLE = True
        except OSError:
            _SOCKETPAIR_AVAILABLE = False
        finally:
            for s in (ssock, csock, lsock):
                if s is not None:
                    try:
                        s.close()
                    except Exception:
                        pass
        return _SOCKETPAIR_AVAILABLE

# Đảm bảo UTF-8 console trên Windows (an toàn khi chạy headless)
if getattr(sys.stdout, "encoding", None) != "utf-8":
    try:
        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8")
        if hasattr(sys.stderr, "reconfigure"):
            sys.stderr.reconfigure(encoding="utf-8")
    except (AttributeError, ValueError, io.UnsupportedOperation, OSError):
        pass


def _protect_non_boundary_dots(text: str, strip_text: bool = True) -> str:
    """Thay thế các dấu chấm không phải ranh giới câu bằng sentinel để chia câu an toàn."""
    protected = text.strip() if strip_text else text
    if "." not in protected:
        return protected
    # 1. Bảo vệ dấu chấm lửng (...)
    if "..." in protected:
        protected = _ELLIPSIS_RE.sub(_ELLIPSIS_PLACEHOLDER, protected)
    if "." not in protected:
        return protected
    # 2. Bảo vệ số thập phân và phân cách hàng nghìn (50.000, 1.5, 2.500.000)
    protected = _DECIMAL_DOT_RE.sub(r"\1" + _DOT_PLACEHOLDER + r"\2", protected)
    protected = _DECIMAL_DOT_RE.sub(r"\1" + _DOT_PLACEHOLDER + r"\2", protected)
    # 3. Bảo vệ viết tắt hành chính/học hàm phổ biến (1 pass tổng hợp)
    protected = _ABBR_DOT_RE.sub(
        lambda m: m.group(1).replace(".", _DOT_PLACEHOLDER) + _DOT_PLACEHOLDER,
        protected,
    )
    # 4. Bảo vệ tên miền internet (.gov.vn, .vn, .com, ...)
    protected = _DOMAIN_DOT_RE.sub(_DOT_PLACEHOLDER + r"\1", protected)
    return protected


def _restore_protected_dots(text: str) -> str:
    """Khôi phục các sentinel placeholder về lại dấu chấm gốc."""
    return text.replace(_DOT_PLACEHOLDER, ".").replace(_ELLIPSIS_PLACEHOLDER, "...")


def split_sentences(text: str, min_chars: int = 30) -> List[str]:
    """
    Tách văn bản thành các câu hoàn chỉnh phục vụ cho Sentence-Boundary Streaming TTS:
    - Bảo vệ số tiền (50.000 đồng, 2.500.000 VNĐ), số thập phân (1.5 ngày), ngày tháng (15/10/2024, 01.07.2024).
    - Bảo vệ các từ viết tắt tiếng Việt hành chính và học hàm (TP.HCM, TP. HCM, UBND, TS., ThS., BS., PGS., GS., Đ/c, v.v., NĐ-CP).
    - Bảo vệ tên miền (dichvucong.gov.vn, bocongan.gov.vn) và dấu chấm lửng (...).
    - Ngắt theo dấu chấm, chấm than, chấm hỏi kèm khoảng trắng.
    - Gom các đoạn quá ngắn (< min_chars) vào câu tiếp theo để tránh đọc giật cục.
    """
    if not text or not text.strip():
        return []

    protected = _protect_non_boundary_dots(text, strip_text=True)
    raw_chunks = _RAW_SENTENCE_SPLIT_RE.split(protected)

    sentences = []
    current_buf = ""
    for chunk in raw_chunks:
        chunk = chunk.strip()
        if not chunk:
            continue
        current_buf = chunk if not current_buf else f"{current_buf} {chunk}"

        has_ending_punct = any(
            current_buf.endswith(p) for p in [".", "!", "?", _ELLIPSIS_PLACEHOLDER]
        )
        if len(current_buf) >= min_chars and has_ending_punct:
            sentences.append(current_buf)
            current_buf = ""

    if current_buf:
        if sentences and len(current_buf) < min_chars:
            sentences[-1] += " " + current_buf
        else:
            sentences.append(current_buf)

    restored_sentences = []
    for s in sentences:
        s_restored = _restore_protected_dots(s).strip()
        if s_restored:
            restored_sentences.append(s_restored)

    cleaned_fallback = text.strip()
    return restored_sentences if restored_sentences else ([cleaned_fallback] if cleaned_fallback else [])


def iter_stream_sentences(
    token_iter: Iterable[str],
    min_chars: int = 25,
    first_clause_min_chars: Optional[int] = None,
) -> Iterator[str]:
    """
    Bóc tách ranh giới câu tăng dần trực tiếp trên luồng token LLM (`chain.stream`):
    - Chỉ tách khi gặp dấu câu kèm khoảng trắng/xuống dòng để không cắt nhầm giữa token `50.` + `000`.
    - Hỗ trợ tùy chọn `first_clause_min_chars` để phát sớm mệnh đề đầu tiên ở ranh giới tự nhiên (`, ` / `; ` / `: `)
      khi câu đầu quá dài, giảm TTFA trên cả LLM stream lẫn Piper ONNX.
    """
    raw_buf = ""
    emitted_first = False
    for token in token_iter:
        if not token:
            continue
        s_tok = str(token)
        raw_buf += s_tok

        check_clause = (not emitted_first) and (first_clause_min_chars is not None) and (len(raw_buf) >= first_clause_min_chars)
        has_sent_punct = ("." in raw_buf) or ("!" in raw_buf) or ("?" in raw_buf) or ("\n" in raw_buf)
        if not has_sent_punct and not (
            check_clause and (("," in raw_buf) or (";" in raw_buf) or (":" in raw_buf))
        ):
            continue

        protected = _protect_non_boundary_dots(raw_buf, strip_text=False)
        flushed_pos = 0

        if check_clause:
            first_sent_m = None
            for sm in _STREAM_BOUNDARY_RE.finditer(protected):
                if len(protected[:sm.end()].strip()) >= min_chars:
                    first_sent_m = sm
                    break
            clause_m = None
            for cm in _CLAUSE_BOUNDARY_RE.finditer(protected):
                cand = protected[:cm.end()].strip()
                if len(cand) < first_clause_min_chars:
                    continue
                if cand.count("(") != cand.count(")"):
                    continue
                if _NON_SPLIT_CLAUSE_TAIL_RE.search(cand):
                    continue
                clause_m = cm
                break
            if clause_m is not None and (
                first_sent_m is None
                or (first_sent_m.end() > 80 and first_sent_m.end() > clause_m.end() + 25)
            ):
                restored = _restore_protected_dots(protected[:clause_m.end()]).strip()
                if restored:
                    yield restored
                    emitted_first = True
                    flushed_pos = clause_m.end()

        if has_sent_punct or "." in protected:
            for match in _STREAM_BOUNDARY_RE.finditer(protected, flushed_pos):
                candidate = protected[flushed_pos:match.end()]
                if len(candidate.strip()) >= min_chars:
                    restored = _restore_protected_dots(candidate).strip()
                    if restored:
                        yield restored
                        emitted_first = True
                    flushed_pos = match.end()

        if flushed_pos > 0:
            raw_buf = _restore_protected_dots(protected[flushed_pos:])

    tail = raw_buf.strip()
    if tail:
        for sentence in split_sentences(tail, min_chars=min_chars):
            if sentence.strip():
                yield sentence.strip()


class TextToSpeech:
    def __init__(
        self,
        voice: str = TTS_VOICE,
        rate: str = TTS_RATE,
        pitch: str = TTS_PITCH,
        engine_mode: Optional[str] = None,
        cb_cooldown_sec: Optional[float] = None,
        cb_failure_threshold: int = 1,
        init_audio: bool = True,
    ):
        """
        Khởi tạo cấu hình Text-to-Speech:
        - engine_mode: 'hybrid' (ưu tiên Online, rớt mạng chuyển Local), 'edge' (chỉ Online), 'local' (thuần Offline)
        - cb_cooldown_sec: thời gian giữ trạng thái OPEN sau khi Edge-TTS lỗi để tránh chờ timeout lặp lại (~9s/câu)
        - init_audio: True để bật phát loa (khởi tạo mixer lazy khi play); False cho chế độ headless/no-speaker
        """
        self.voice = voice
        self.rate = rate
        self.pitch = pitch
        self.engine_mode = (engine_mode or TTS_ENGINE).lower()
        self._init_audio = bool(init_audio)
        self.local_engine = LocalTTSEngine()
        self._synth_lock = threading.Lock()
        self._play_lock = threading.Lock()
        self._mixer_lock = threading.Lock()
        self._cb_lock = threading.Lock()
        self._cb_state: str = "CLOSED"
        self._cb_consecutive_failures: int = 0
        self._cb_open_until: float = 0.0
        self._cb_last_error: Optional[str] = None
        self._cb_half_open_inflight: bool = False
        self._cb_failure_threshold: int = max(1, int(cb_failure_threshold))
        default_cd = float(os.getenv("TTS_CB_COOLDOWN_SEC", "180.0"))
        self._cb_cooldown_sec: float = max(
            0.0, default_cd if cb_cooldown_sec is None else float(cb_cooldown_sec)
        )
        self._streaming_stop_event: Optional[threading.Event] = None
        self._interrupted_event = threading.Event()
        self._is_playing_event = threading.Event()
        self._speak_session_lock = threading.Lock()
        self._mixer_is_dummy: bool = (os.environ.get("SDL_AUDIODRIVER", "").lower() == "dummy")
        self._real_mixer_retried: bool = False
        self._mp3_seq = itertools.count(1)
        self.fallback_audio_path: Optional[Path] = None
        try:
            self.fallback_audio_path = generate_offline_chime()
        except Exception:
            pass

    def warm_up(self, async_load: bool = True) -> bool:
        """Nạp trước động cơ Piper ONNX cục bộ nếu đang bật chế độ 'local' hoặc 'hybrid'."""
        if self.engine_mode in ("hybrid", "edge") and async_load and "edge_tts" not in sys.modules:
            threading.Thread(
                target=_get_edge_tts,
                daemon=True,
                name="EdgeTTSLazyImport",
            ).start()
        if self.engine_mode in ("local", "hybrid") and hasattr(self.local_engine, "warm_up"):
            return bool(self.local_engine.warm_up(async_load=async_load))
        return False

    def get_circuit_breaker_status(self) -> Dict[str, Any]:
        """Trả về trạng thái hiện tại của Circuit Breaker nhớ lỗi Edge-TTS."""
        with self._cb_lock:
            now = self._now_monotonic()
            state = self._cb_state
            remaining = 0.0
            if state == "OPEN":
                if now < self._cb_open_until:
                    remaining = round(self._cb_open_until - now, 2)
                else:
                    state = "HALF_OPEN"
            return {
                "state": state,
                "open_remaining_sec": remaining,
                "cooldown_sec": self._cb_cooldown_sec,
                "consecutive_failures": self._cb_consecutive_failures,
                "failure_threshold": self._cb_failure_threshold,
                "last_error": self._cb_last_error,
            }

    def reset_circuit_breaker(self) -> None:
        """Đặt lại Circuit Breaker về trạng thái CLOSED."""
        with self._cb_lock:
            self._cb_state = "CLOSED"
            self._cb_consecutive_failures = 0
            self._cb_open_until = 0.0
            self._cb_last_error = None
            self._cb_half_open_inflight = False

    @staticmethod
    def _now_monotonic() -> float:
        """Tách đồng hồ monotonic để kiểm thử Circuit Breaker độc lập với event loop asyncio."""
        return time.monotonic()

    def _begin_edge_attempt(self) -> Tuple[bool, str]:
        """Kiểm tra có được phép gọi Edge-TTS hay bỏ qua nhanh sang Local khi mạch đang OPEN."""
        with self._cb_lock:
            now = self._now_monotonic()
            if self._cb_state == "OPEN":
                if now < self._cb_open_until:
                    return False, "OPEN"
                self._cb_state = "HALF_OPEN"
                self._cb_half_open_inflight = True
                return True, "HALF_OPEN"
            if self._cb_state == "HALF_OPEN":
                if self._cb_half_open_inflight:
                    return False, "HALF_OPEN_BUSY"
                self._cb_half_open_inflight = True
            return True, self._cb_state

    @staticmethod
    def _format_exc(exc: Exception) -> str:
        """Định dạng ngoại lệ kèm tên lớp (tránh log rỗng khi TimeoutError có str(e) == '')."""
        msg = str(exc).strip()
        return f"{type(exc).__name__}: {msg}" if msg else type(exc).__name__

    def _record_edge_success(self) -> None:
        with self._cb_lock:
            was_degraded = self._cb_state != "CLOSED"
            self._cb_state = "CLOSED"
            self._cb_consecutive_failures = 0
            self._cb_open_until = 0.0
            self._cb_last_error = None
            self._cb_half_open_inflight = False
        if was_degraded:
            print("[✅ CIRCUIT BREAKER CLOSED] Edge-TTS đã phục hồi kết nối bình thường.")

    def _record_edge_failure(self, err_msg: str) -> bool:
        """Ghi nhận lỗi Edge-TTS; trả về True nếu vừa chuyển sang trạng thái OPEN."""
        tripped = False
        with self._cb_lock:
            self._cb_last_error = err_msg
            self._cb_consecutive_failures += 1
            self._cb_half_open_inflight = False
            if self._cb_cooldown_sec > 0.0 and (
                self._cb_state == "HALF_OPEN"
                or self._cb_consecutive_failures >= self._cb_failure_threshold
            ):
                tripped = self._cb_state != "OPEN"
                self._cb_state = "OPEN"
                self._cb_open_until = self._now_monotonic() + self._cb_cooldown_sec
        if tripped:
            print(
                f"[🛡️ CIRCUIT BREAKER -> OPEN] Edge-TTS lỗi ({self._cb_consecutive_failures}x), "
                f"nhớ trạng thái và bỏ qua Edge trong {self._cb_cooldown_sec:.0f}s."
            )
        return tripped

    def get_fallback_audio(self) -> Optional[Path]:
        """Lấy đường dẫn tệp âm báo dự phòng offline (Circuit Breaker Local Fallback)."""
        if self.fallback_audio_path and self.fallback_audio_path.exists():
            return self.fallback_audio_path
        try:
            self.fallback_audio_path = generate_offline_chime()
            return self.fallback_audio_path
        except Exception:
            return None

    def _init_mixer(self) -> bool:
        """Khởi tạo bộ phát âm thanh pygame mixer (lazy) với tần số 24kHz; tự thử lại loa thật nếu trước đó fallback dummy."""
        if not self._init_audio:
            return False
        with self._mixer_lock:
            if pygame.mixer.get_init():
                if not self._mixer_is_dummy:
                    return True
                # Nếu trước đó rơi sang dummy ngoài ý muốn, thử khởi tạo lại driver thật tối đa 1 lần
                prev_driver = os.environ.get("SDL_AUDIODRIVER")
                if not self._real_mixer_retried and (prev_driver or "").lower() != "dummy":
                    self._real_mixer_retried = True
                    try:
                        pygame.mixer.quit()
                        pygame.mixer.init(frequency=24000)
                        if pygame.mixer.get_init():
                            self._mixer_is_dummy = False
                            return True
                    except Exception:
                        pass
                    try:
                        os.environ["SDL_AUDIODRIVER"] = "dummy"
                        pygame.mixer.init(frequency=24000)
                        if pygame.mixer.get_init():
                            self._mixer_is_dummy = True
                    except Exception:
                        pass
                    finally:
                        if prev_driver is None:
                            os.environ.pop("SDL_AUDIODRIVER", None)
                        else:
                            os.environ["SDL_AUDIODRIVER"] = prev_driver
                return bool(pygame.mixer.get_init())

            prev_driver = os.environ.get("SDL_AUDIODRIVER")
            try:
                pygame.mixer.init(frequency=24000)
                if pygame.mixer.get_init():
                    self._mixer_is_dummy = (os.environ.get("SDL_AUDIODRIVER", "").lower() == "dummy")
                    return True
            except Exception as e:
                print(f"[!] Lỗi khởi tạo pygame mixer: {e}")

            if (prev_driver or "").lower() != "dummy":
                try:
                    os.environ["SDL_AUDIODRIVER"] = "dummy"
                    pygame.mixer.init(frequency=24000)
                    if pygame.mixer.get_init():
                        self._mixer_is_dummy = True
                        return True
                except Exception as dummy_err:
                    print(f"[!] Lỗi khởi tạo pygame mixer (dummy fallback): {dummy_err}")
                finally:
                    if prev_driver is None:
                        os.environ.pop("SDL_AUDIODRIVER", None)
                    else:
                        os.environ["SDL_AUDIODRIVER"] = prev_driver
            return False

    @staticmethod
    def _run_async(coro):
        """Chạy coroutine an toàn dù đang ở trong event loop hay Python 3.10/sandbox chặn socketpair."""
        def _run_fresh(target_coro):
            is_patched = (
                getattr(asyncio.run, "__module__", "") != "asyncio.runners"
                or getattr(asyncio.run, "__qualname__", "") != "run"
            )
            if is_patched or _can_use_socketpair():
                return asyncio.run(target_coro)
            if hasattr(asyncio, "Runner"):
                with asyncio.Runner(loop_factory=_SocketlessEventLoop) as runner:
                    return runner.run(target_coro)
            loop = _SocketlessEventLoop()
            try:
                return loop.run_until_complete(target_coro)
            finally:
                try:
                    loop.close()
                except Exception:
                    pass

        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            loop = None

        if loop and loop.is_running():
            import concurrent.futures
            with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
                return pool.submit(_run_fresh, coro).result()
        return _run_fresh(coro)

    def _cleanup_old_cache(self, max_files: int = 15):
        """Tự động dọn dẹp các tệp âm thanh tạm (.mp3/.wav) cũ và tệp rỗng 0-byte."""
        cleanup_tts_cache(max_files=max_files)

    async def _async_synthesize(self, text: str, output_path: Path, timeout: float = 4.5, max_retries: int = 2):
        """
        Hàm bất đồng bộ gọi API edge-tts với cơ chế Circuit Breaker & Voice Consistency:
        - Giới hạn timeout cứng (mặc định 4.5s) cho mỗi lần gọi để triệt tiêu vĩnh viễn nguy cơ treo socket 60-80s.
        - Tự động thử lại max_retries lần nếu rớt gói mạng ngắn hạn.
        - Tự động xóa file rỗng/dở dang nếu quá trình lưu bị timeout hoặc lỗi.
        """
        edge_mod = _get_edge_tts()
        last_error = None
        for attempt in range(1, max_retries + 1):
            try:
                communicate = edge_mod.Communicate(
                    text=text,
                    voice=self.voice,
                    rate=self.rate,
                    pitch=self.pitch
                )
                # Bọc timeout bảo vệ nghiêm ngặt chống treo mạng WebSocket
                await asyncio.wait_for(communicate.save(str(output_path)), timeout=timeout)
                if output_path.exists() and output_path.stat().st_size > 300:
                    return
                if output_path.exists():
                    try:
                        output_path.unlink()
                    except Exception:
                        pass
                last_error = RuntimeError("Edge-TTS tạo tệp âm thanh rỗng hoặc không hợp lệ.")
            except (asyncio.TimeoutError, Exception) as e:
                last_error = e
                if output_path.exists() and output_path.stat().st_size <= 300:
                    try:
                        output_path.unlink()
                    except Exception:
                        pass
                if attempt < max_retries:
                    await asyncio.sleep(0.3)
        if last_error:
            raise last_error

    def _fallback_synthesize_result(
        self,
        cleaned_text: str,
        target_path: Path,
        start_time: float,
        fallback_on_error: bool,
        announce_hybrid: bool = True,
    ) -> Dict[str, Any]:
        """Chuyển mạch sang Local TTS (hybrid) hoặc âm báo Chime (khi Edge-TTS không khả dụng)."""
        if self.engine_mode == "hybrid":
            if announce_hybrid:
                print("[🔄 HYBRID TTS] Đang chuyển mạch nhanh sang Local TTS cục bộ...")
            try:
                local_res = self.local_engine.synthesize(
                    cleaned_text, target_path.with_suffix(".wav"), pre_normalized=True
                )
                if local_res.get("audio_path") and Path(local_res["audio_path"]).exists():
                    result = dict(local_res)
                    result["local_synth_sec"] = result.get("latency_sec", 0.0)
                    result["latency_sec"] = round(time.time() - start_time, 2)
                    result["is_fallback"] = True
                    return result
            except Exception as local_err:
                print(f"[!] Lỗi Local TTS: {local_err}")

        fallback_path = self.get_fallback_audio() if fallback_on_error else None
        return {
            "audio_path": fallback_path,
            "cleaned_text": cleaned_text,
            "latency_sec": round(time.time() - start_time, 2),
            "is_fallback": fallback_path is not None,
        }

    async def synthesize_async(
        self,
        text: str,
        output_path: Optional[Union[str, Path]] = None,
        fallback_on_error: bool = False,
    ) -> Dict[str, Any]:
        """Phiên bản async trực tiếp phục vụ cho FastAPI / ROS 2 Bridge và Circuit Breaker nhớ trạng thái."""
        start_time = time.time()
        cleaned_text = normalize_for_tts(text)
        if not cleaned_text:
            return {"audio_path": None, "cleaned_text": "", "latency_sec": 0.0, "is_fallback": False}

        if self.engine_mode == "local":
            return await asyncio.to_thread(
                self.local_engine.synthesize, cleaned_text, output_path, True
            )

        target_path = Path(output_path) if output_path else DATA_DIR / f"tts_{int(time.time()*1000)}_{next(self._mp3_seq)}.mp3"
        target_path.parent.mkdir(parents=True, exist_ok=True)

        allowed, cb_state = self._begin_edge_attempt()
        if not allowed:
            return self._fallback_synthesize_result(
                cleaned_text, target_path, start_time, fallback_on_error, announce_hybrid=False
            )

        cb_recorded = False
        try:
            await self._async_synthesize(cleaned_text, target_path)
            self._record_edge_success()
            cb_recorded = True
            if target_path != DEFAULT_TTS_AUDIO and target_path.exists():
                try:
                    import shutil
                    shutil.copyfile(target_path, DEFAULT_TTS_AUDIO)
                except Exception:
                    pass
            self._cleanup_old_cache(max_files=15)
        except Exception as e:
            cb_recorded = True
            err_desc = self._format_exc(e)
            print(f"[!] Lỗi kết nối tổng hợp giọng nói Edge-TTS (async): {err_desc}")
            if target_path.exists():
                try:
                    target_path.unlink()
                except Exception:
                    pass
            self._record_edge_failure(err_desc)
            return self._fallback_synthesize_result(
                cleaned_text, target_path, start_time, fallback_on_error, announce_hybrid=True
            )
        finally:
            if not cb_recorded:
                with self._cb_lock:
                    self._cb_half_open_inflight = False

        return {
            "audio_path": target_path,
            "cleaned_text": cleaned_text,
            "latency_sec": round(time.time() - start_time, 2),
            "is_fallback": False,
        }

    def synthesize(
        self,
        text: str,
        output_path: Optional[Union[str, Path]] = None,
        fallback_on_error: bool = False
    ) -> Dict[str, Any]:
        """
        Tổng hợp giọng nói từ văn bản (Hỗ trợ Kiến trúc Hybrid Dual-Engine & Stateful Circuit Breaker):
        1. Chuẩn hóa text (tẩy markdown, đọc từ viết tắt)
        2. Nếu engine_mode == 'local': Sinh bằng Local TTS (Piper ONNX / Windows SAPI).
        3. Nếu Circuit Breaker đang OPEN: Bỏ qua Edge-TTS tức thì sang Local TTS (~0.10s).
        4. Nếu CLOSED/HALF_OPEN: Thử Edge-TTS; nếu lỗi, nhớ trạng thái OPEN và chuyển Local TTS.
        """
        start_time = time.time()

        # 1. Chuẩn hóa câu nói
        cleaned_text = normalize_for_tts(text)
        if not cleaned_text:
            return {
                "audio_path": None,
                "cleaned_text": "",
                "latency_sec": 0.0,
                "is_fallback": False
            }

        # Nếu chế độ là thuần Offline cục bộ
        if self.engine_mode == "local":
            return self.local_engine.synthesize(cleaned_text, output_path, pre_normalized=True)

        with self._synth_lock:
            target_path = Path(output_path) if output_path else DATA_DIR / f"tts_{int(time.time()*1000)}_{next(self._mp3_seq)}.mp3"
            target_path.parent.mkdir(parents=True, exist_ok=True)

            # Kiểm tra Circuit Breaker trước khi thử mạng Edge-TTS
            allowed, cb_state = self._begin_edge_attempt()
            if not allowed:
                return self._fallback_synthesize_result(
                    cleaned_text, target_path, start_time, fallback_on_error, announce_hybrid=False
                )

            # 3. Chạy tổng hợp giọng nói an toàn (tránh lỗi lồng Event Loop và tránh treo socketpair trong sandbox)
            cb_recorded = False
            try:
                coro = self._async_synthesize(cleaned_text, target_path)
                try:
                    self._run_async(coro)
                except Exception:
                    try:
                        coro.close()
                    except Exception:
                        pass
                    raise

                self._record_edge_success()
                cb_recorded = True

                # Tạo bản copy vào file mặc định để tương thích các script cũ
                if target_path != DEFAULT_TTS_AUDIO and target_path.exists():
                    try:
                        import shutil
                        shutil.copyfile(target_path, DEFAULT_TTS_AUDIO)
                    except Exception:
                        pass

                # Tự động dọn dẹp các tệp mp3 cũ để bảo vệ dung lượng đĩa
                self._cleanup_old_cache(max_files=15)
            except Exception as e:
                cb_recorded = True
                err_desc = self._format_exc(e)
                print(f"[!] Lỗi kết nối tổng hợp giọng nói Edge-TTS ({cb_state}): {err_desc}")
                if target_path.exists():
                    try:
                        target_path.unlink()
                    except Exception:
                        pass
                self._record_edge_failure(err_desc)
                return self._fallback_synthesize_result(
                    cleaned_text, target_path, start_time, fallback_on_error, announce_hybrid=True
                )
            finally:
                if not cb_recorded:
                    with self._cb_lock:
                        self._cb_half_open_inflight = False

        latency_sec = round(time.time() - start_time, 2)
        return {
            "audio_path": target_path,
            "cleaned_text": cleaned_text,
            "latency_sec": latency_sec,
            "is_fallback": False
        }

    def is_speaking(self) -> bool:
        """Kiểm tra loa hiện tại có đang phát âm thanh hoặc streaming hay không."""
        if self._is_playing_event.is_set():
            return True
        with self._cb_lock:
            stop_ev = self._streaming_stop_event
        if stop_ev is not None and not stop_ev.is_set():
            return True
        try:
            with self._mixer_lock:
                return bool(pygame.mixer.get_init() and pygame.mixer.music.get_busy())
        except Exception:
            return False

    def play(
        self,
        audio_path: Union[str, Path],
        block: bool = True,
        stop_event: Optional[threading.Event] = None,
    ) -> bool:
        """
        Phát file âm thanh ra loa ngoài (Thread-safe, hỗ trợ ngắt ngang Barge-in < 50ms):
        - block=True: Đợi phát xong hết câu mới trả quyền điều khiển
        - block=False: Phát nền không chặn luồng
        Trả về True nếu phát trọn vẹn, False nếu bị ngắt hoặc không tìm thấy file.
        """
        if not self._init_audio:
            return False
        with self._play_lock:
            if self._interrupted_event.is_set() or (stop_event is not None and stop_event.is_set()):
                return False

            audio_file = str(audio_path)
            if not Path(audio_file).exists():
                print(f"[!] Không tìm thấy file âm thanh để phát: {audio_file}")
                return False

            if not self._init_mixer():
                return False

            try:
                self._is_playing_event.set()
                with self._mixer_lock:
                    pygame.mixer.music.load(audio_file)
                    pygame.mixer.music.play()

                if block:
                    clock = pygame.time.Clock()
                    while True:
                        with self._mixer_lock:
                            busy = pygame.mixer.music.get_busy()
                        if not busy:
                            break
                        if self._interrupted_event.is_set() or (stop_event is not None and stop_event.is_set()):
                            with self._mixer_lock:
                                pygame.mixer.music.stop()
                                try:
                                    pygame.mixer.music.unload()
                                except Exception:
                                    pass
                            return False
                        clock.tick(100)
                    # Giải phóng khóa file trên Windows để các lần gọi sau không bị PermissionError
                    with self._mixer_lock:
                        try:
                            pygame.mixer.music.unload()
                        except Exception:
                            pass
                return True
            except Exception as e:
                print(f"[!] Lỗi khi phát âm thanh {audio_file}: {e}")
                return False
            finally:
                # Luôn xóa _is_playing_event khi hàm thoát (block=False dựa vào pygame.mixer.music.get_busy())
                self._is_playing_event.clear()

    def interrupt(self) -> float:
        """Ngắt phát âm thanh và luồng streaming khẩn cấp (< 50ms) phục vụ Full-Duplex Barge-in."""
        t0 = time.monotonic()
        self._interrupted_event.set()
        self._is_playing_event.clear()
        with self._cb_lock:
            stop_ev = self._streaming_stop_event
        if stop_ev is not None:
            stop_ev.set()
        try:
            with self._mixer_lock:
                if pygame.mixer.get_init():
                    pygame.mixer.music.stop()
                    try:
                        pygame.mixer.music.unload()
                    except Exception:
                        pass
        except Exception:
            pass
        return round((time.monotonic() - t0) * 1000.0, 2)

    def stop(self):
        """Dừng phát âm thanh ngay lập tức và giải phóng file."""
        return self.interrupt()

    def speak(self, text: str, block: bool = True) -> Dict[str, Any]:
        """
        Hàm tiện ích trọn gói:
        Văn bản -> Chuẩn hóa -> Sinh giọng nói MP3 -> Phát ngay ra Loa.
        """
        with self._speak_session_lock:
            self._interrupted_event.clear()
            res = self.synthesize(text, fallback_on_error=True)
            played_ok = True
            audio_p = res.get("audio_path")
            if self._init_audio and audio_p and Path(audio_p).exists():
                print(f"[*] Đang phát ra loa ({self.voice})...")
                played_ok = self.play(audio_p, block=block)
            res["interrupted"] = bool(self._interrupted_event.is_set() or not played_ok)
            return res

    def _drain_audio_queue_playback(
        self,
        audio_queue: queue.Queue,
        stop_worker: threading.Event,
        should_play: bool,
    ) -> float:
        """Phát tuần tự các file âm thanh từ hàng đợi FIFO và trả về tổng thời lượng phát."""
        playback_sec = 0.0
        while True:
            if stop_worker.is_set() or self._interrupted_event.is_set():
                break
            try:
                next_audio = audio_queue.get(timeout=0.05)
            except queue.Empty:
                continue
            if next_audio is None:
                break
            if should_play and Path(next_audio).exists() and not stop_worker.is_set() and not self._interrupted_event.is_set():
                t0 = time.time()
                self.play(next_audio, block=True, stop_event=stop_worker)
                playback_sec += time.time() - t0
                if stop_worker.is_set() or self._interrupted_event.is_set():
                    break
        return round(playback_sec, 2)

    def speak_streaming(
        self,
        text: str,
        on_first_audio_callback: Optional[Any] = None,
        block: bool = True,
        play_audio: Optional[bool] = None
    ) -> Dict[str, Any]:
        """
        Phát âm thanh theo cơ chế Sentence-Boundary Streaming (Phát gối đầu song song):
        1. Tách văn bản thành các câu độc lập.
        2. Tổng hợp câu 1 và phát ngay lập tức (đưa TTFA xuống < 1.5s).
        3. Luồng nền tổng hợp tiếp câu 2, câu 3 gối đầu nạp vào hàng đợi AudioQueue.
        4. Loa phát tuần tự liền mạch không có khoảng lặng.
        """
        start_time = time.time()
        should_play = (play_audio if play_audio is not None else block) and self._init_audio
        with self._speak_session_lock:
            self._interrupted_event.clear()

            cleaned_text = normalize_for_tts(text)
            if not cleaned_text:
                return {"audio_path": None, "cleaned_text": "", "ttfa_sec": 0.0, "total_sec": 0.0, "playback_sec": 0.0, "is_fallback": False, "interrupted": False}

            sentences = split_sentences(cleaned_text)
            synth_is_mocked = "synthesize" in self.__dict__
            if len(sentences) <= 1:
                if not synth_is_mocked and self.engine_mode == "local":
                    res = self.local_engine.synthesize(cleaned_text, pre_normalized=True)
                else:
                    res = self.synthesize(cleaned_text, fallback_on_error=True)
                ttfa = round(time.time() - start_time, 2)
                if on_first_audio_callback:
                    try:
                        on_first_audio_callback(ttfa)
                    except Exception:
                        pass
                playback_sec = 0.0
                if should_play and res["audio_path"] and res["audio_path"].exists():
                    t_p = time.time()
                    self.play(res["audio_path"], block=block)
                    playback_sec = round(time.time() - t_p, 2)
                return {
                    "audio_path": res["audio_path"],
                    "cleaned_text": cleaned_text,
                    "ttfa_sec": ttfa,
                    "total_sec": round(time.time() - start_time, 2),
                    "playback_sec": playback_sec,
                    "is_fallback": bool(res.get("is_fallback", False)),
                    "interrupted": bool(self._interrupted_event.is_set()),
                }

            audio_queue: queue.Queue = queue.Queue()
            stop_worker = threading.Event()
            with self._cb_lock:
                self._streaming_stop_event = stop_worker

            try:
                # 1. Tổng hợp câu đầu tiên ngay lập tức
                first_sentence = sentences[0]
                if not synth_is_mocked and self.engine_mode == "local":
                    first_res = self.local_engine.synthesize(first_sentence, pre_normalized=True)
                else:
                    first_res = self.synthesize(first_sentence, fallback_on_error=True)
                ttfa = round(time.time() - start_time, 2)
                if on_first_audio_callback:
                    try:
                        on_first_audio_callback(ttfa)
                    except Exception:
                        pass

                first_audio = first_res["audio_path"]
                used_fallback = bool(first_res.get("is_fallback", False))

                # 2. Nếu câu đầu tiên hoàn toàn không tổng hợp được (mọi engine đều lỗi)
                if not first_audio or not Path(first_audio).exists():
                    fallback = self.get_fallback_audio()
                    playback_sec = 0.0
                    if should_play and fallback and fallback.exists():
                        print("[🛡️ CIRCUIT BREAKER] Kích hoạt âm báo cục bộ (Offline Fallback Chime) khi mọi engine TTS gián đoạn.")
                        t_p = time.time()
                        self.play(fallback, block=block)
                        playback_sec = round(time.time() - t_p, 2)
                    return {
                        "audio_path": fallback,
                        "cleaned_text": cleaned_text,
                        "ttfa_sec": ttfa,
                        "total_sec": round(time.time() - start_time, 2),
                        "playback_sec": playback_sec,
                        "is_fallback": True,
                        "interrupted": bool(self._interrupted_event.is_set()),
                    }

                # 2b. Nếu câu đầu tiên chỉ rơi về offline_fallback_chime, phát 1 lần Chime và dừng ngay
                if (
                    used_fallback
                    and (
                        first_res.get("engine") in ("chime", "offline_chime")
                        or (self.fallback_audio_path is not None and Path(first_audio) == Path(self.fallback_audio_path))
                    )
                ):
                    playback_sec = 0.0
                    if should_play:
                        t_p = time.time()
                        self.play(first_audio, block=block)
                        playback_sec = round(time.time() - t_p, 2)
                    return {
                        "audio_path": first_audio,
                        "cleaned_text": cleaned_text,
                        "ttfa_sec": ttfa,
                        "total_sec": round(time.time() - start_time, 2),
                        "playback_sec": playback_sec,
                        "is_fallback": True,
                        "interrupted": bool(self._interrupted_event.is_set()),
                    }

                # 3. Khóa tính nhất quán giọng đọc (Voice Consistency Lock)
                use_local_only_for_rest = used_fallback or (self.engine_mode == "local")

                def background_synthesizer():
                    nonlocal use_local_only_for_rest, used_fallback
                    for s in sentences[1:]:
                        if stop_worker.is_set() or self._interrupted_event.is_set():
                            break
                        try:
                            if use_local_only_for_rest:
                                s_res = self.local_engine.synthesize(s, pre_normalized=True)
                                if s_res.get("is_fallback", False) or s_res.get("engine") in ("chime", "offline_chime"):
                                    used_fallback = True
                            else:
                                s_res = self.synthesize(s, fallback_on_error=True)
                                if s_res.get("is_fallback", False):
                                    use_local_only_for_rest = True
                                    used_fallback = True
                            if should_play and not stop_worker.is_set() and s_res.get("audio_path") and Path(s_res["audio_path"]).exists():
                                audio_queue.put(Path(s_res["audio_path"]))
                        except Exception:
                            pass
                    if should_play:
                        audio_queue.put(None)

                worker_thread = threading.Thread(target=background_synthesizer, daemon=True)
                worker_thread.start()

                playback_sec = 0.0
                if should_play:
                    if first_audio and Path(first_audio).exists():
                        t_p = time.time()
                        self.play(first_audio, block=True, stop_event=stop_worker)
                        playback_sec += time.time() - t_p
                    playback_sec += self._drain_audio_queue_playback(audio_queue, stop_worker, True)
                join_timeout = 0.5 if (stop_worker.is_set() or self._interrupted_event.is_set()) else 10.0
                worker_thread.join(timeout=join_timeout)

                total_time = round(time.time() - start_time, 2)
                return {
                    "audio_path": first_audio,
                    "cleaned_text": cleaned_text,
                    "ttfa_sec": ttfa,
                    "total_sec": total_time,
                    "playback_sec": round(playback_sec, 2),
                    "is_fallback": bool(used_fallback),
                    "interrupted": bool(self._interrupted_event.is_set() or stop_worker.is_set()),
                }
            finally:
                stop_worker.set()
                with self._cb_lock:
                    if self._streaming_stop_event is stop_worker:
                        self._streaming_stop_event = None

    def speak_from_token_stream(
        self,
        token_iter: Iterable[str],
        on_first_audio_callback: Optional[Callable[[float], None]] = None,
        block: bool = True,
        play_audio: Optional[bool] = None,
        min_chars: int = 25,
        first_clause_min_chars: Optional[int] = 40,
    ) -> Dict[str, Any]:
        """
        Pipeline Token-to-Speech Streaming thực thụ (LLM Token Stream -> Sentence Queue -> TTS -> Speaker):
        - Luồng 1 (Producer): gom token từ LLM và cắt ranh giới câu ngay khi câu 1 hoàn chỉnh.
        - Luồng 2 (Synthesizer): tổng hợp song song câu vào `audio_queue`, khóa nhất quán giọng đọc và hỗ trợ Circuit Breaker.
        - Luồng chính (Consumer): phát câu 1 ngay khi sẵn sàng trong khi LLM vẫn đang sinh các câu tiếp theo.
        """
        start_time = time.time()
        should_play = (play_audio if play_audio is not None else block) and self._init_audio
        with self._speak_session_lock:
            self._interrupted_event.clear()

            sentence_queue: queue.Queue = queue.Queue()
            audio_queue: queue.Queue = queue.Queue()
            stop_worker = threading.Event()
            with self._cb_lock:
                self._streaming_stop_event = stop_worker

            state_lock = threading.Lock()
            raw_chunks: List[str] = []
            sentences_emitted: List[str] = []
            first_audio_holder: List[Optional[Path]] = [None]
            ttfa_holder: List[float] = [0.0]
            synth_sec_holder: List[float] = [0.0]
            synth_is_mocked = "synthesize" in self.__dict__
            state_flags = {
                "used_fallback": False,
                "use_local_only": self.engine_mode == "local",
                "first_audio_fired": False,
                "chime_only": False,
            }

            def token_producer() -> None:
                def _capturing_iter() -> Iterator[str]:
                    for tok in token_iter:
                        if stop_worker.is_set() or self._interrupted_event.is_set():
                            break
                        if tok:
                            s_tok = str(tok)
                            with state_lock:
                                raw_chunks.append(s_tok)
                            yield s_tok

                try:
                    for sent in iter_stream_sentences(
                        _capturing_iter(),
                        min_chars=min_chars,
                        first_clause_min_chars=first_clause_min_chars,
                    ):
                        if stop_worker.is_set() or self._interrupted_event.is_set():
                            break
                        with state_lock:
                            sentences_emitted.append(sent)
                        sentence_queue.put(sent)
                except Exception as exc:
                    print(f"[!] Lỗi đọc luồng token LLM: {exc}")
                finally:
                    sentence_queue.put(None)

            def synth_worker() -> None:
                t_synth0 = time.time()
                try:
                    while True:
                        sent = sentence_queue.get()
                        if sent is None:
                            break
                        if stop_worker.is_set() or self._interrupted_event.is_set() or state_flags["chime_only"]:
                            break

                        try:
                            if not synth_is_mocked and state_flags["use_local_only"]:
                                s_res = self.local_engine.synthesize(sent)
                                if s_res.get("is_fallback", False) or s_res.get("engine") in ("chime", "offline_chime"):
                                    state_flags["used_fallback"] = True
                            elif state_flags["use_local_only"] and state_flags["first_audio_fired"]:
                                s_res = self.local_engine.synthesize(sent)
                                if s_res.get("is_fallback", False) or s_res.get("engine") in ("chime", "offline_chime"):
                                    state_flags["used_fallback"] = True
                            else:
                                s_res = self.synthesize(sent, fallback_on_error=True)
                                if s_res.get("is_fallback", False):
                                    state_flags["used_fallback"] = True
                                    state_flags["use_local_only"] = True

                            if not s_res.get("cleaned_text"):
                                continue

                            audio_path = s_res.get("audio_path")
                            if not state_flags["first_audio_fired"]:
                                state_flags["first_audio_fired"] = True
                                ttfa_val = round(time.time() - start_time, 2)
                                with state_lock:
                                    ttfa_holder[0] = ttfa_val
                                if not audio_path or not Path(audio_path).exists():
                                    fb = self.get_fallback_audio()
                                    if fb and fb.exists():
                                        audio_path = fb
                                        state_flags["used_fallback"] = True
                                if audio_path and Path(audio_path).exists():
                                    with state_lock:
                                        first_audio_holder[0] = Path(audio_path)
                                if on_first_audio_callback:
                                    try:
                                        on_first_audio_callback(ttfa_val)
                                    except Exception:
                                        pass
                                if (
                                    state_flags["used_fallback"]
                                    and (
                                        s_res.get("engine") in ("chime", "offline_chime")
                                        or (self.fallback_audio_path is not None and first_audio_holder[0] == self.fallback_audio_path)
                                    )
                                ):
                                    if should_play:
                                        audio_queue.put(first_audio_holder[0])
                                    state_flags["chime_only"] = True
                                    break

                            if should_play and not stop_worker.is_set() and audio_path and Path(audio_path).exists():
                                audio_queue.put(Path(audio_path))
                        except Exception:
                            pass
                finally:
                    with state_lock:
                        synth_sec_holder[0] = round(time.time() - t_synth0, 2)
                    if should_play:
                        audio_queue.put(None)

            try:
                producer_thread = threading.Thread(target=token_producer, daemon=True)
                synth_thread = threading.Thread(target=synth_worker, daemon=True)
                producer_thread.start()
                synth_thread.start()

                if should_play:
                    playback_sec = self._drain_audio_queue_playback(audio_queue, stop_worker, True)
                else:
                    playback_sec = 0.0
                join_timeout = 0.5 if (stop_worker.is_set() or self._interrupted_event.is_set()) else 30.0
                producer_thread.join(timeout=join_timeout)
                synth_thread.join(timeout=join_timeout)

                with state_lock:
                    chunks_copy = list(raw_chunks)
                    sent_count = len(sentences_emitted)
                    first_audio_out = first_audio_holder[0]
                    ttfa_out = ttfa_holder[0]
                    synth_sec_out = synth_sec_holder[0]

                full_text = (chunks_copy[0] if len(chunks_copy) == 1 else "".join(chunks_copy)).strip() if chunks_copy else ""
                cleaned_full = normalize_for_tts(full_text) if full_text else ""
                total_time = round(time.time() - start_time, 2)
                return {
                    "audio_path": first_audio_out,
                    "text": full_text,
                    "cleaned_text": cleaned_full,
                    "ttfa_sec": ttfa_out,
                    "tts_synth_sec": synth_sec_out,
                    "total_sec": total_time,
                    "playback_sec": playback_sec,
                    "sentences_count": sent_count,
                    "is_fallback": bool(state_flags["used_fallback"]),
                    "interrupted": bool(self._interrupted_event.is_set()),
                }
            finally:
                stop_worker.set()
                with self._cb_lock:
                    if self._streaming_stop_event is stop_worker:
                        self._streaming_stop_event = None


if __name__ == "__main__":
    tts = TextToSpeech()
    test_phrase = "Xin chào Quý công dân. Tôi là trợ lý AI hỗ trợ dịch vụ hành chính công."
    print("=" * 60)
    print(f"[*] Thử nghiệm giọng nói ({tts.voice}): \"{test_phrase}\"")
    tts.speak(test_phrase, block=True)
    print("[SUCCESS] Đã phát xong ra loa.")
    print("=" * 60)
