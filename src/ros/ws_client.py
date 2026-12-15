"""
WebSocket Client thuần thư viện chuẩn Python (RFC 6455).

Không phụ thuộc gói ngoài (`websockets` / `aiohttp`) nên có thể chạy trực tiếp
trên hệ thống ROS 2 Linux/Ubuntu với Python hệ thống mà không gặp lỗi PEP 668.
Đồng thời hỗ trợ tự động dò tìm địa chỉ IP của Windows Host từ bên trong WSL 2.
"""
import asyncio
import base64
import hashlib
import json
import os
import socket
import struct
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

_WS_MAGIC_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


def _is_wsl_environment() -> bool:
    """Kiểm tra đang chạy bên trong WSL2/WSL thay vì Linux thuần trên robot thật."""
    try:
        if os.path.exists("/proc/version"):
            with open("/proc/version", "r", encoding="utf-8", errors="replace") as f:
                ver = f.read().lower()
            return ("microsoft" in ver) or ("wsl" in ver)
    except OSError:
        pass
    return bool(os.environ.get("WSL_DISTRO_NAME") or os.environ.get("WSL_INTEROP"))


def get_wsl_gateway_ip(
    route_file: str = "/proc/net/route",
    resolv_file: str = "/etc/resolv.conf",
) -> Optional[str]:
    """
    Tìm IP Gateway mặc định của Windows Host từ bên trong WSL 2:
      1. Đọc bảng định tuyến `/proc/net/route` (gateway của route mặc định `00000000`).
      2. Dự phòng đọc `nameserver` từ `/etc/resolv.conf` nếu bảng route không khả dụng.
    Chỉ tự động áp dụng khi đang chạy trong WSL (hoặc khi truyền path giả lập trong test).
    """
    using_default_paths = (route_file == "/proc/net/route" and resolv_file == "/etc/resolv.conf")
    if using_default_paths and not _is_wsl_environment():
        return None

    if route_file and os.path.exists(route_file):
        try:
            with open(route_file, "r", encoding="utf-8") as f:
                lines = f.readlines()[1:]
            for line in lines:
                fields = line.strip().split()
                if len(fields) >= 3 and fields[1] == "00000000" and fields[2] != "00000000":
                    gw_hex = fields[2]
                    # Linux /proc/net/route lưu IPv4 dưới dạng hex little-endian 32-bit
                    gw_int = int(gw_hex, 16)
                    return socket.inet_ntoa(struct.pack("<L", gw_int))
        except (OSError, ValueError):
            pass

    if resolv_file and os.path.exists(resolv_file):
        try:
            with open(resolv_file, "r", encoding="utf-8") as f:
                for line in f:
                    parts = line.strip().split()
                    if len(parts) >= 2 and parts[0].lower() == "nameserver":
                        candidate_ip = parts[1].strip()
                        try:
                            socket.inet_aton(candidate_ip)
                        except OSError:
                            continue
                        if not candidate_ip.startswith("127."):
                            return candidate_ip
        except OSError:
            pass
    return None


def build_candidate_bridge_urls(
    explicit_host: Optional[str] = None,
    port: int = 8765,
    path: str = "/ws",
) -> List[str]:
    """Tạo danh sách các WebSocket URL ứng viên theo thứ tự ưu tiên (ưu tiên wsl_gw trước 127.0.0.1 khi không ghi đè host)."""
    hosts: List[str] = []
    env_host = os.environ.get("ROS_BRIDGE_HOST", "").strip()
    wsl_gw = get_wsl_gateway_ip()
    for candidate in (explicit_host, env_host, wsl_gw, "127.0.0.1"):
        if candidate and candidate not in hosts:
            hosts.append(candidate)

    norm_path = path if path.startswith("/") else f"/{path}"
    return [f"ws://{h}:{port}{norm_path}" for h in hosts]


def _apply_mask(data: bytes, mask_key: bytes) -> bytes:
    """XOR payload với khóa 4-byte theo đặc tả RFC 6455."""
    if not data:
        return b""
    key_len = len(mask_key)
    return bytes(b ^ mask_key[i % key_len] for i, b in enumerate(data))


def _encode_frame(opcode: int, payload: bytes) -> bytes:
    """Đóng gói một WebSocket frame chuẩn Client -> Server (có gắn MASK bit)."""
    first_byte = 0x80 | (opcode & 0x0F)  # FIN=1
    length = len(payload)
    mask_bit = 0x80
    mask_key = os.urandom(4)

    if length < 126:
        header = struct.pack("!BB", first_byte, mask_bit | length)
    elif length < 65536:
        header = struct.pack("!BBH", first_byte, mask_bit | 126, length)
    else:
        header = struct.pack("!BBQ", first_byte, mask_bit | 127, length)

    masked_payload = _apply_mask(payload, mask_key)
    return header + mask_key + masked_payload


class StdlibWebSocketClient:
    """Async WebSocket Client gọn nhẹ theo chuẩn RFC 6455."""

    DEFAULT_MAX_PAYLOAD_BYTES = 4 * 1024 * 1024  # 4 MB

    def __init__(
        self,
        url: str,
        connect_timeout: float = 3.0,
        max_payload_bytes: int = DEFAULT_MAX_PAYLOAD_BYTES,
        auth_token: Optional[str] = None,
    ):
        self.url = url
        self.connect_timeout = connect_timeout
        self.max_payload_bytes = max(1, int(max_payload_bytes))
        self.auth_token = (
            os.environ.get("ROS_BRIDGE_TOKEN", "").strip()
            if auth_token is None
            else auth_token.strip()
        )
        self.reader: Optional[asyncio.StreamReader] = None
        self.writer: Optional[asyncio.StreamWriter] = None
        self.closed = True
        self._write_lock = asyncio.Lock()
        self._pending_read_task: Optional[asyncio.Task] = None
        self._fragments: List[bytes] = []
        self._current_opcode: Optional[int] = None

    async def connect(self) -> None:
        self._fragments.clear()
        self._current_opcode = None
        parsed = urlparse(self.url)
        host = parsed.hostname or "127.0.0.1"
        port = parsed.port or (443 if parsed.scheme == "wss" else 80)
        path = parsed.path or "/"
        if parsed.query:
            path = f"{path}?{parsed.query}"

        try:
            ssl_ctx = True if parsed.scheme == "wss" else None
            self.reader, self.writer = await asyncio.wait_for(
                asyncio.open_connection(host, port, ssl=ssl_ctx),
                timeout=self.connect_timeout,
            )

            ws_key = base64.b64encode(os.urandom(16)).decode("ascii")
            expected_accept = base64.b64encode(
                hashlib.sha1((ws_key + _WS_MAGIC_GUID).encode("ascii")).digest()
            ).decode("ascii")

            auth_headers = ""
            if self.auth_token:
                auth_headers = (
                    f"Authorization: Bearer {self.auth_token}\r\n"
                    f"X-Bridge-Token: {self.auth_token}\r\n"
                )

            handshake = (
                f"GET {path} HTTP/1.1\r\n"
                f"Host: {host}:{port}\r\n"
                f"Upgrade: websocket\r\n"
                f"Connection: Upgrade\r\n"
                f"{auth_headers}"
                f"Sec-WebSocket-Key: {ws_key}\r\n"
                f"Sec-WebSocket-Version: 13\r\n"
                f"\r\n"
            )
            self.writer.write(handshake.encode("utf-8"))
            await asyncio.wait_for(self.writer.drain(), timeout=self.connect_timeout)

            raw_headers = await asyncio.wait_for(
                self.reader.readuntil(b"\r\n\r\n"),
                timeout=self.connect_timeout,
            )
            header_text = raw_headers.decode("latin-1")
            status_line = header_text.split("\r\n", 1)[0].strip()
            status_parts = status_line.split(" ", 2)
            status_code = int(status_parts[1]) if len(status_parts) >= 2 and status_parts[1].isdigit() else 0
            if status_code != 101:
                raise ConnectionError(f"WebSocket handshake failed: {status_line}")

            seen_accept = False
            for line in header_text.split("\r\n")[1:]:
                if line.lower().startswith("sec-websocket-accept:"):
                    seen_accept = True
                    server_accept = line.split(":", 1)[1].strip()
                    if server_accept != expected_accept:
                        raise ConnectionError("Invalid Sec-WebSocket-Accept header")
                    break
            if not seen_accept:
                raise ConnectionError("Missing Sec-WebSocket-Accept header")

            self.closed = False
        except BaseException:
            await self.close()
            raise

    async def send_text(self, text: str) -> None:
        if self.closed or self.writer is None:
            raise ConnectionError("WebSocket is not connected")
        frame = _encode_frame(0x1, text.encode("utf-8"))
        async with self._write_lock:
            if self.closed or self.writer is None:
                raise ConnectionError("WebSocket is not connected")
            self.writer.write(frame)
            await asyncio.wait_for(self.writer.drain(), timeout=self.connect_timeout)

    async def send_json(self, data: Dict[str, Any]) -> None:
        await self.send_text(json.dumps(data, ensure_ascii=False))

    async def send_pong(self, payload: bytes = b"") -> None:
        if self.closed or self.writer is None:
            return
        async with self._write_lock:
            if self.closed or self.writer is None:
                return
            self.writer.write(_encode_frame(0xA, payload))
            await asyncio.wait_for(self.writer.drain(), timeout=self.connect_timeout)

    async def recv_text(self, timeout: Optional[float] = None) -> Optional[str]:
        """Đọc thông điệp text kế tiếp; tự động phản hồi Ping và giữ state phân mảnh qua timeout."""
        while True:
            if self.reader is None or self.closed:
                return None

            if self._pending_read_task is not None and self._pending_read_task.done():
                if self._pending_read_task.cancelled():
                    self._pending_read_task = None
                    continue
                frame = self._pending_read_task.result()
                self._pending_read_task = None
            else:
                if self._pending_read_task is None:
                    self._pending_read_task = asyncio.create_task(self._read_frame())
                read_task = self._pending_read_task

                if timeout is not None:
                    frame = await asyncio.wait_for(asyncio.shield(read_task), timeout=timeout)
                else:
                    frame = await read_task
                self._pending_read_task = None

            if frame is None:
                self.closed = True
                return None

            fin, opcode, payload = frame

            if opcode == 0x8:  # Connection Close
                self.closed = True
                return None
            if opcode == 0x9:  # Ping -> trả Pong ngay
                await self.send_pong(payload)
                continue
            if opcode == 0xA:  # Pong
                continue

            if opcode in (0x1, 0x2):
                self._current_opcode = opcode
                self._fragments = [payload]
            elif opcode == 0x0 and self._current_opcode is not None:
                self._fragments.append(payload)
            else:
                continue

            if sum(len(part) for part in self._fragments) > self.max_payload_bytes:
                self._fragments.clear()
                self._current_opcode = None
                self.closed = True
                return None

            if fin:
                full_payload = b"".join(self._fragments)
                self._fragments.clear()
                self._current_opcode = None
                return full_payload.decode("utf-8", errors="replace")

    async def _read_frame(self):
        assert self.reader is not None
        try:
            b1, b2 = await self.reader.readexactly(2)
            fin = bool(b1 & 0x80)
            opcode = b1 & 0x0F
            masked = bool(b2 & 0x80)
            length = b2 & 0x7F

            if length == 126:
                ext = await self.reader.readexactly(2)
                length = struct.unpack("!H", ext)[0]
            elif length == 127:
                ext = await self.reader.readexactly(8)
                length = struct.unpack("!Q", ext)[0]

            if length > self.max_payload_bytes:
                raise ValueError(f"WebSocket frame payload vượt giới hạn ({length} > {self.max_payload_bytes})")

            mask_key = await self.reader.readexactly(4) if masked else b""
            payload = await self.reader.readexactly(length) if length > 0 else b""
        except (asyncio.IncompleteReadError, ConnectionError, OSError, ValueError):
            return None

        if masked:
            payload = _apply_mask(payload, mask_key)

        return fin, opcode, payload

    async def close(self) -> None:
        if self._pending_read_task is not None and not self._pending_read_task.done():
            self._pending_read_task.cancel()
            try:
                await self._pending_read_task
            except (asyncio.CancelledError, Exception):
                pass
        self._pending_read_task = None
        self._fragments.clear()
        self._current_opcode = None

        async with self._write_lock:
            if self.writer is not None and not self.closed:
                try:
                    self.writer.write(_encode_frame(0x8, b""))
                    await asyncio.wait_for(self.writer.drain(), timeout=1.0)
                except (OSError, asyncio.TimeoutError, Exception):
                    pass
            self.closed = True
            if self.writer is not None:
                try:
                    self.writer.close()
                    await asyncio.wait_for(self.writer.wait_closed(), timeout=1.0)
                except (OSError, asyncio.TimeoutError, Exception):
                    pass
                self.writer = None
                self.reader = None
