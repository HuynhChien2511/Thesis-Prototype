"""
Cầu nối Giao tiếp Liên tiến trình (IPC Bridge Server - Phía Windows 11).

Cung cấp kênh truyền thông hai chiều độ trễ thấp (<5ms trên localhost/WSL2):
  - WebSocket `/ws`: Kết nối Full-Duplex với `ros2_bridge_node.py` (ROS 2 Lyrical).
  - HTTP REST API (`/health`, `/api/stop`, `/api/cmd_vel`, `/api/navigate`, `/api/telemetry`):
    Giao diện đồng bộ gọn nhẹ cho `VoiceAgentPipeline` và các bài kiểm thử.

Khởi chạy độc lập:
  python -m src.ros.bridge_server --host 0.0.0.0 --port 8765
"""
import argparse
import asyncio
import hmac
import json
import math
import os
import sys
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, Optional, Set

PROTOTYPE_DIR = Path(__file__).resolve().parent.parent.parent
if str(PROTOTYPE_DIR) not in sys.path:
    sys.path.append(str(PROTOTYPE_DIR))

from aiohttp import WSMsgType, web

from src.ros.protocol import (
    DEFAULT_BRIDGE_PORT,
    SEMANTIC_WAYPOINTS,
    create_cancel_navigation_command,
    create_cmd_vel_command,
    create_emergency_stop_command,
    create_init_pose_command,
    evaluate_battery_status,
    lookup_waypoint,
    parse_odometry_telemetry,
    resolve_waypoint_key,
    serialize_nav2_goal,
)


class IPCBridgeState:
    """Lưu trữ trạng thái Telemetry mới nhất và danh sách kết nối ROS 2."""

    def __init__(self, on_telemetry: Optional[Callable[[str, Dict[str, Any]], None]] = None):
        self._lock = threading.RLock()
        self.started_at: float = time.time()
        self.ros_clients: Set[web.WebSocketResponse] = set()
        self.monitor_clients: Set[web.WebSocketResponse] = set()
        self.on_telemetry = on_telemetry

        self.latest_odom: Dict[str, Any] = {
            "linear_v": 0.0,
            "angular_w": 0.0,
            "updated_at": 0.0,
        }
        self.latest_battery: Dict[str, Any] = {
            "percentage": 1.0,
            "voltage": 24.0,
            "is_low": False,
            "warning_text": "",
            "updated_at": 0.0,
        }
        self.latest_map_meta: Dict[str, Any] = {}
        self.nav_status: Dict[str, Any] = {
            "state": "idle",
            "target_name": None,
            "distance_remaining": None,
            "estimated_time_remaining": None,
            "message": "",
            "updated_at": 0.0,
        }
        self.last_command: Optional[Dict[str, Any]] = None
        self.last_ros_heartbeat: float = 0.0
        self.nav2_ready: bool = False
        self.amcl_localized: bool = False
        self.latest_amcl_pose: Optional[Dict[str, float]] = None
        self.cmd_vel_type: str = ""

    @property
    def ros_connected(self) -> bool:
        return len(self.ros_clients) > 0

    def snapshot(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "ros_connected": self.ros_connected,
                "ros_client_count": len(self.ros_clients),
                "nav2_ready": self.nav2_ready,
                "amcl_localized": self.amcl_localized,
                "amcl_pose": dict(self.latest_amcl_pose) if self.latest_amcl_pose else None,
                "cmd_vel_type": self.cmd_vel_type,
                "uptime_sec": round(time.time() - self.started_at, 2),
                "last_ros_heartbeat": self.last_ros_heartbeat,
                "odom": dict(self.latest_odom),
                "battery": dict(self.latest_battery),
                "map_meta": dict(self.latest_map_meta),
                "nav_status": dict(self.nav_status),
                "last_command": self.last_command,
            }

    def update_from_ros_event(self, payload: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """Cập nhật trạng thái từ gói tin telemetry do ROS 2 Node gửi lên và trả dữ liệu đã chuẩn hóa."""
        if not isinstance(payload, dict):
            return None
        event = str(payload.get("event", "")).lower()
        now = time.time()

        if event == "odom":
            raw = payload.get("data", payload)
            if not isinstance(raw, dict):
                return None
            if "linear_v" in raw and "angular_w" in raw:
                try:
                    lin_v = float(raw["linear_v"])
                    ang_w = float(raw["angular_w"])
                except (TypeError, ValueError):
                    return None
                if not (math.isfinite(lin_v) and math.isfinite(ang_w)):
                    return None
                parsed = {
                    "linear_v": round(lin_v, 3),
                    "angular_w": round(ang_w, 3),
                }
            else:
                parsed = parse_odometry_telemetry(raw)
            if "pose" in raw and isinstance(raw["pose"], dict):
                parsed["pose"] = dict(raw["pose"])
            if "sim_time" in raw and raw["sim_time"] is not None:
                try:
                    sim_t = float(raw["sim_time"])
                    if math.isfinite(sim_t):
                        parsed["sim_time"] = sim_t
                except (TypeError, ValueError):
                    pass
            parsed["updated_at"] = now
            with self._lock:
                self.last_ros_heartbeat = now
                self.latest_odom = parsed
            self._emit_callback("odom", parsed)
            return dict(parsed)

        elif event == "battery_state":
            raw = payload.get("data", payload)
            if not isinstance(raw, dict):
                return None
            evaluated = evaluate_battery_status(raw)
            evaluated["updated_at"] = now
            with self._lock:
                self.last_ros_heartbeat = now
                self.latest_battery = evaluated
            self._emit_callback("battery_state", evaluated)
            return dict(evaluated)

        elif event == "map_meta":
            meta = payload.get("data", payload)
            if not isinstance(meta, dict):
                return None
            with self._lock:
                self.last_ros_heartbeat = now
                self.latest_map_meta = dict(meta)
                self.latest_map_meta["updated_at"] = now
                snapshot_meta = dict(self.latest_map_meta)
            self._emit_callback("map_meta", snapshot_meta)
            return snapshot_meta

        elif event in ("nav_feedback", "nav_result", "nav_status"):
            data = payload.get("data", payload)
            if not isinstance(data, dict):
                return None
            dist_rem = data.get("distance_remaining")
            if isinstance(dist_rem, (int, float)) and not math.isfinite(float(dist_rem)):
                dist_rem = None
            eta_rem = data.get("estimated_time_remaining")
            if isinstance(eta_rem, (int, float)) and not math.isfinite(float(eta_rem)):
                eta_rem = None
            with self._lock:
                self.last_ros_heartbeat = now
                self.nav_status.update(
                    {
                        "state": data.get("state", self.nav_status.get("state", "idle")),
                        "target_name": data.get("target_name", self.nav_status.get("target_name")),
                        "distance_remaining": dist_rem,
                        "estimated_time_remaining": eta_rem,
                        "message": data.get("message", ""),
                        "updated_at": now,
                    }
                )
                merged = {**data, **self.nav_status}
            self._emit_callback(event, dict(merged))
            return merged

        elif event == "bridge_status":
            data = payload.get("data", payload)
            if not isinstance(data, dict):
                return None
            with self._lock:
                self.last_ros_heartbeat = now
                self.nav2_ready = bool(data.get("nav2_ready", self.nav2_ready))
                self.amcl_localized = bool(data.get("amcl_localized", self.amcl_localized))
                self.cmd_vel_type = str(data.get("cmd_vel_type", self.cmd_vel_type))
            self._emit_callback("bridge_status", data)
            return dict(data)

        elif event == "amcl_pose":
            data = payload.get("data", payload)
            if not isinstance(data, dict):
                return None
            if "x" in data and "y" in data:
                try:
                    ax = float(data["x"])
                    ay = float(data["y"])
                except (TypeError, ValueError):
                    return None
                if not (math.isfinite(ax) and math.isfinite(ay)):
                    return None
                with self._lock:
                    self.last_ros_heartbeat = now
                    self.amcl_localized = True
                    self.latest_amcl_pose = {"x": round(ax, 4), "y": round(ay, 4)}
                    pose_copy = dict(self.latest_amcl_pose)
                self._emit_callback("amcl_pose", pose_copy)
                return dict(pose_copy)

        elif event == "cmd_ack":
            data = payload.get("data", payload)
            if not isinstance(data, dict):
                return None
            with self._lock:
                self.last_ros_heartbeat = now
            self._emit_callback("cmd_ack", data)
            return dict(data)

        with self._lock:
            self.last_ros_heartbeat = now
        return None

    def _emit_callback(self, event: str, data: Dict[str, Any]) -> None:
        if self.on_telemetry:
            try:
                self.on_telemetry(event, data)
            except Exception as exc:
                print(f"[⚠️ IPC BRIDGE] Lỗi trong on_telemetry callback ({event}): {exc}")


async def _broadcast_ws(clients: Set[web.WebSocketResponse], payload: Dict[str, Any]) -> int:
    """Phát gói tin JSON tới tập kết nối WebSocket đang hoạt động; trả về số client nhận được."""
    if not clients:
        return 0
    text = json.dumps(payload, ensure_ascii=False)
    dead: Set[web.WebSocketResponse] = set()
    delivered = 0

    for ws in list(clients):
        if ws.closed:
            dead.add(ws)
            continue
        try:
            await ws.send_str(text)
            delivered += 1
        except Exception:
            dead.add(ws)

    for ws in dead:
        clients.discard(ws)
    return delivered


BRIDGE_STATE_KEY = web.AppKey("bridge_state", IPCBridgeState)
BRIDGE_TOKEN_KEY = web.AppKey("bridge_token", str)


def _extract_request_token(request: web.Request) -> str:
    """Trích xuất token xác thực từ Authorization Bearer, X-Bridge-Token hoặc query ?token=."""
    auth_header = (request.headers.get("Authorization") or "").strip()
    if auth_header.lower().startswith("bearer "):
        return auth_header[7:].strip()
    header_token = (request.headers.get("X-Bridge-Token") or "").strip()
    if header_token:
        return header_token
    return (request.query.get("token") or "").strip()


def _is_authorized(request: web.Request, expected_token: str) -> bool:
    if not expected_token:
        return True
    provided = _extract_request_token(request)
    if not provided:
        return False
    return hmac.compare_digest(provided.encode("utf-8"), expected_token.encode("utf-8"))


def create_bridge_app(
    on_telemetry: Optional[Callable[[str, Dict[str, Any]], None]] = None,
    auth_token: Optional[str] = None,
) -> web.Application:
    """Khởi tạo ứng dụng aiohttp cho IPC Bridge Server."""
    resolved_token = (os.getenv("ROS_BRIDGE_TOKEN", "") if auth_token is None else auth_token).strip()
    app = web.Application()
    state = IPCBridgeState(on_telemetry=on_telemetry)
    app[BRIDGE_STATE_KEY] = state
    app[BRIDGE_TOKEN_KEY] = resolved_token

    async def handle_health(_request: web.Request) -> web.Response:
        with state._lock:
            snap_health = {
                "status": "ok",
                "service": "ros2_ipc_bridge",
                "auth_required": bool(resolved_token),
                "ros_connected": state.ros_connected,
                "ros_client_count": len(state.ros_clients),
                "nav2_ready": state.nav2_ready,
                "amcl_localized": state.amcl_localized,
                "cmd_vel_type": state.cmd_vel_type,
                "uptime_sec": round(time.time() - state.started_at, 2),
                "nav_state": state.nav_status.get("state", "idle"),
            }
        return web.json_response(snap_health)

    def _unauthorized_response() -> web.Response:
        return web.json_response({"ok": False, "error": "Unauthorized"}, status=401)

    async def handle_telemetry(request: web.Request) -> web.Response:
        if not _is_authorized(request, resolved_token):
            return _unauthorized_response()
        return web.json_response(state.snapshot())

    async def handle_waypoints(request: web.Request) -> web.Response:
        if not _is_authorized(request, resolved_token):
            return _unauthorized_response()
        return web.json_response({"waypoints": SEMANTIC_WAYPOINTS})

    async def handle_stop(request: web.Request) -> web.Response:
        if not _is_authorized(request, resolved_token):
            return _unauthorized_response()
        t0 = time.perf_counter()
        cmd = create_emergency_stop_command()
        with state._lock:
            state.last_command = cmd
            state.nav_status.update({"state": "stopped", "message": "Emergency Stop", "updated_at": time.time()})
        delivered = await _broadcast_ws(state.ros_clients, cmd)
        await _broadcast_ws(state.monitor_clients, {"event": "command_dispatched", "payload": cmd})
        dispatch_ms = round((time.perf_counter() - t0) * 1000.0, 3)
        return web.json_response(
            {
                "ok": True,
                "delivered_to_ros": delivered,
                "ros_connected": delivered > 0,
                "dispatch_ms": dispatch_ms,
                "command": cmd,
            }
        )

    async def handle_cmd_vel(request: web.Request) -> web.Response:
        if not _is_authorized(request, resolved_token):
            return _unauthorized_response()
        try:
            body = await request.json()
        except Exception:
            return web.json_response({"ok": False, "error": "Invalid JSON body"}, status=400)
        if not isinstance(body, dict):
            return web.json_response({"ok": False, "error": "JSON body must be an object"}, status=400)

        try:
            linear_x = float(body.get("linear_x", 0.0))
            angular_z = float(body.get("angular_z", 0.0))
            duration_sec = float(body.get("duration_sec", 0.0))
        except (TypeError, ValueError):
            return web.json_response({"ok": False, "error": "Velocity fields must be numeric"}, status=400)

        if not (math.isfinite(linear_x) and math.isfinite(angular_z) and math.isfinite(duration_sec)):
            return web.json_response({"ok": False, "error": "Velocity fields must be finite numbers"}, status=400)
        if (abs(linear_x) > 1e-4 or abs(angular_z) > 1e-4) and (duration_sec <= 0.0 or duration_sec > 30.0):
            return web.json_response(
                {"ok": False, "error": "duration_sec must be in (0, 30] for non-zero velocity"},
                status=400,
            )

        # Giới hạn vận tốc an toàn cho robot dịch vụ trong nhà
        linear_x = max(-0.5, min(0.5, linear_x))
        angular_z = max(-1.5, min(1.5, angular_z))
        label = str(body.get("label", "manual_velocity"))

        t0 = time.perf_counter()
        cmd = create_cmd_vel_command(
            linear_x=linear_x,
            angular_z=angular_z,
            duration_sec=duration_sec,
            label=label,
        )
        with state._lock:
            state.last_command = cmd
        delivered = await _broadcast_ws(state.ros_clients, cmd)
        await _broadcast_ws(state.monitor_clients, {"event": "command_dispatched", "payload": cmd})
        dispatch_ms = round((time.perf_counter() - t0) * 1000.0, 3)

        return web.json_response(
            {
                "ok": True,
                "delivered_to_ros": delivered,
                "ros_connected": delivered > 0,
                "dispatch_ms": dispatch_ms,
                "command": cmd,
            }
        )

    async def handle_navigate(request: web.Request) -> web.Response:
        if not _is_authorized(request, resolved_token):
            return _unauthorized_response()
        try:
            body = await request.json()
        except Exception:
            return web.json_response({"ok": False, "error": "Invalid JSON body"}, status=400)
        if not isinstance(body, dict):
            return web.json_response({"ok": False, "error": "JSON body must be an object"}, status=400)

        target_name = str(body.get("target_name", "")).strip()
        if "x" in body and "y" in body:
            try:
                x = float(body["x"])
                y = float(body["y"])
                theta = float(body.get("theta", 0.0))
            except (TypeError, ValueError):
                return web.json_response({"ok": False, "error": "Coordinates must be numeric"}, status=400)
            if not (math.isfinite(x) and math.isfinite(y) and math.isfinite(theta)):
                return web.json_response({"ok": False, "error": "Coordinates must be finite numbers"}, status=400)
            canonical_name = target_name or "custom_pose"
        else:
            wp = lookup_waypoint(target_name)
            if wp is None:
                return web.json_response(
                    {
                        "ok": False,
                        "error": f"Unknown waypoint: '{target_name}'",
                        "available_waypoints": list(SEMANTIC_WAYPOINTS.keys()),
                    },
                    status=404,
                )
            canonical_name = resolve_waypoint_key(target_name) or target_name
            x, y, theta = wp["x"], wp["y"], wp.get("theta", 0.0)

        t0 = time.perf_counter()
        goal = serialize_nav2_goal(
            target_name=canonical_name,
            x=x,
            y=y,
            theta=theta,
            request_id=body.get("request_id"),
        )
        with state._lock:
            state.last_command = goal
            state.nav_status.update(
                {
                    "state": "dispatched" if state.ros_connected else "queued_ros_offline",
                    "target_name": canonical_name,
                    "message": f"Navigating to {canonical_name}",
                    "updated_at": time.time(),
                }
            )
            nav2_ready_snap = state.nav2_ready
            amcl_snap = state.amcl_localized
        delivered = await _broadcast_ws(state.ros_clients, goal)
        await _broadcast_ws(state.monitor_clients, {"event": "command_dispatched", "payload": goal})
        dispatch_ms = round((time.perf_counter() - t0) * 1000.0, 3)

        return web.json_response(
            {
                "ok": True,
                "delivered_to_ros": delivered,
                "ros_connected": delivered > 0,
                "nav2_ready": nav2_ready_snap,
                "amcl_localized": amcl_snap,
                "dispatch_ms": dispatch_ms,
                "goal": goal,
            }
        )

    async def handle_init_pose(request: web.Request) -> web.Response:
        if not _is_authorized(request, resolved_token):
            return _unauthorized_response()
        try:
            body = await request.json() if request.body_exists else {}
        except Exception:
            body = {}
        if not isinstance(body, dict):
            return web.json_response({"ok": False, "error": "JSON body must be an object"}, status=400)
        try:
            x = float(body.get("x", 0.0))
            y = float(body.get("y", 0.0))
            theta = float(body.get("theta", 0.0))
        except (TypeError, ValueError):
            return web.json_response({"ok": False, "error": "Pose coordinates must be numeric"}, status=400)
        if not (math.isfinite(x) and math.isfinite(y) and math.isfinite(theta)):
            return web.json_response({"ok": False, "error": "Pose coordinates must be finite numbers"}, status=400)

        t0 = time.perf_counter()
        cmd = create_init_pose_command(x=x, y=y, theta=theta)
        with state._lock:
            state.last_command = cmd
        delivered = await _broadcast_ws(state.ros_clients, cmd)
        dispatch_ms = round((time.perf_counter() - t0) * 1000.0, 3)
        return web.json_response(
            {
                "ok": True,
                "delivered_to_ros": delivered,
                "ros_connected": delivered > 0,
                "dispatch_ms": dispatch_ms,
                "command": cmd,
            }
        )

    async def handle_cancel(request: web.Request) -> web.Response:
        if not _is_authorized(request, resolved_token):
            return _unauthorized_response()
        t0 = time.perf_counter()
        cmd = create_cancel_navigation_command()
        with state._lock:
            state.last_command = cmd
            state.nav_status.update({"state": "canceling", "message": "Cancel requested", "updated_at": time.time()})
        delivered = await _broadcast_ws(state.ros_clients, cmd)
        dispatch_ms = round((time.perf_counter() - t0) * 1000.0, 3)
        return web.json_response(
            {
                "ok": True,
                "delivered_to_ros": delivered,
                "ros_connected": delivered > 0,
                "dispatch_ms": dispatch_ms,
                "command": cmd,
            }
        )

    async def handle_websocket(request: web.Request) -> web.WebSocketResponse:
        if not _is_authorized(request, resolved_token):
            return _unauthorized_response()

        ws = web.WebSocketResponse(heartbeat=15.0)
        await ws.prepare(request)

        role = request.query.get("role", "ros2").lower()
        target_set = state.monitor_clients if role == "monitor" else state.ros_clients
        peer = request.remote or "unknown"

        # Chính sách single-active-node cho role=ros2: thay thế kết nối cũ tránh phát trùng lệnh
        evicted_ros_clients = []
        if role != "monitor":
            evicted_ros_clients = [old_ws for old_ws in list(state.ros_clients) if old_ws is not ws]
            state.ros_clients.clear()
        target_set.add(ws)

        for old_ws in evicted_ros_clients:
            try:
                if not old_ws.closed:
                    await asyncio.wait_for(
                        old_ws.close(code=4000, message=b"Replaced by newer ros2 node"),
                        timeout=1.0,
                    )
            except Exception as exc:
                print(f"[⚠️ IPC BRIDGE] Lỗi đóng kết nối ros2 cũ khi thay thế ({peer}): {exc}")

        try:
            if role != "monitor":
                state.last_ros_heartbeat = time.time()
                print(f"[🌉 IPC BRIDGE] ROS 2 Node đã kết nối từ {peer} (Tổng kết nối: {len(state.ros_clients)})")

            await ws.send_json({"event": "connected", "role": role, "server": "ros2_ipc_bridge"})

            async for msg in ws:
                if msg.type == WSMsgType.TEXT:
                    try:
                        data = json.loads(msg.data)
                    except json.JSONDecodeError:
                        continue
                    if not isinstance(data, dict):
                        continue

                    if data.get("event") == "ping":
                        await ws.send_json({"event": "pong", "timestamp": time.time()})
                        continue

                    if role != "monitor":
                        norm_data = state.update_from_ros_event(data)
                        if norm_data is not None:
                            monitor_payload = {
                                "event": data.get("event"),
                                "timestamp": data.get("timestamp", time.time()),
                                "data": norm_data,
                            }
                            await _broadcast_ws(state.monitor_clients, monitor_payload)

                elif msg.type == WSMsgType.ERROR:
                    break
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            print(f"[⚠️ IPC BRIDGE] Lỗi luồng WebSocket ({peer}, role={role}): {exc}")
        finally:
            target_set.discard(ws)
            if role != "monitor":
                if not state.ros_clients:
                    with state._lock:
                        state.nav2_ready = False
                        state.amcl_localized = False
                        state.cmd_vel_type = ""
                        state.latest_odom = {"linear_v": 0.0, "angular_w": 0.0, "updated_at": 0.0}
                    state._emit_callback("bridge_disconnected", {"reason": "ros_disconnected"})
                    try:
                        await _broadcast_ws(
                            state.monitor_clients,
                            {"event": "bridge_disconnected", "data": {"reason": "ros_disconnected"}},
                        )
                    except Exception:
                        pass
                print(f"[🌉 IPC BRIDGE] ROS 2 Node ngắt kết nối ({peer}). Còn lại: {len(state.ros_clients)}")

        return ws

    app.router.add_get("/health", handle_health)
    app.router.add_get("/api/telemetry", handle_telemetry)
    app.router.add_get("/api/waypoints", handle_waypoints)
    app.router.add_post("/api/stop", handle_stop)
    app.router.add_post("/api/cmd_vel", handle_cmd_vel)
    app.router.add_post("/api/navigate", handle_navigate)
    app.router.add_post("/api/init_pose", handle_init_pose)
    app.router.add_post("/api/cancel", handle_cancel)
    app.router.add_get("/ws", handle_websocket)

    return app


class BridgeServerRunner:
    """Quản lý vòng đời IPC Bridge Server trong một luồng nền (Background Thread)."""

    def __init__(
        self,
        host: str = "0.0.0.0",
        port: int = DEFAULT_BRIDGE_PORT,
        on_telemetry: Optional[Callable[[str, Dict[str, Any]], None]] = None,
        auth_token: Optional[str] = None,
    ):
        self.host = host
        self.port = port
        self.on_telemetry = on_telemetry
        self.auth_token = auth_token
        self.bound_port: int = port

        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._thread: Optional[threading.Thread] = None
        self._runner: Optional[web.AppRunner] = None
        self._app: Optional[web.Application] = None
        self._ready_event = threading.Event()
        self._start_error: Optional[BaseException] = None

    @property
    def state(self) -> Optional[IPCBridgeState]:
        return self._app[BRIDGE_STATE_KEY] if self._app else None

    def start(self, wait_timeout: float = 5.0) -> int:
        if self._thread and self._thread.is_alive():
            return self.bound_port

        self._ready_event.clear()
        self._start_error = None
        self._thread = threading.Thread(target=self._run_loop, daemon=True, name="IPCBridgeServerThread")
        self._thread.start()

        if not self._ready_event.wait(timeout=wait_timeout):
            raise TimeoutError("IPC Bridge Server khởi động quá thời gian chờ.")
        if self._start_error is not None:
            raise self._start_error
        return self.bound_port

    def _run_loop(self) -> None:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        self._loop = loop

        async def _boot() -> None:
            self._app = create_bridge_app(on_telemetry=self.on_telemetry, auth_token=self.auth_token)
            self._runner = web.AppRunner(self._app, access_log=None)
            await self._runner.setup()
            site = web.TCPSite(self._runner, self.host, self.port)
            await site.start()
            sockets = site._server.sockets if site._server else []
            if sockets:
                self.bound_port = sockets[0].getsockname()[1]

        try:
            loop.run_until_complete(_boot())
            self._ready_event.set()
            loop.run_forever()
        except BaseException as exc:
            self._start_error = exc
            self._ready_event.set()
        finally:
            if self._runner is not None:
                try:
                    loop.run_until_complete(self._runner.cleanup())
                except Exception:
                    pass
            loop.close()

    def stop(self) -> None:
        if self._loop and self._loop.is_running():
            async def _close_clients() -> None:
                st = self.state
                if st is not None:
                    for ws in list(st.ros_clients) + list(st.monitor_clients):
                        try:
                            if not ws.closed:
                                await ws.close()
                        except Exception:
                            pass
            try:
                fut = asyncio.run_coroutine_threadsafe(_close_clients(), self._loop)
                fut.result(timeout=1.5)
            except Exception:
                pass
            if self._loop.is_running():
                self._loop.call_soon_threadsafe(self._loop.stop)
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=3.0)
        self._thread = None
        self._runner = None
        self._app = None
        self._loop = None
        self.bound_port = self.port


def main() -> None:
    parser = argparse.ArgumentParser(description="IPC Bridge Server (Windows AI <-> ROS 2)")
    parser.add_argument("--host", default=os.getenv("ROS_BRIDGE_HOST", "0.0.0.0"), help="Bind host (mặc định 0.0.0.0)")
    parser.add_argument("--port", type=int, default=int(os.getenv("ROS_BRIDGE_PORT", DEFAULT_BRIDGE_PORT)), help="Bind port (mặc định 8765)")
    args = parser.parse_args()

    print("=" * 70)
    print(f" 🌉 KHỞI ĐỘNG CẦU NỐI IPC BRIDGE SERVER (ws://{args.host}:{args.port}/ws) ")
    print("  • Nhấn Ctrl + C để dừng server an toàn.")
    print("=" * 70)

    app = create_bridge_app()
    try:
        web.run_app(app, host=args.host, port=args.port, print=None)
    except OSError as exc:
        print(f"[❌ BRIDGE SERVER] Không thể lắng nghe trên {args.host}:{args.port} ({exc}).")
        print("[*] Kiểm tra xem tiến trình bridge_server cũ (hoặc --ros-server) có đang chiếm cổng này không.")
        sys.exit(1)


if __name__ == "__main__":
    main()
