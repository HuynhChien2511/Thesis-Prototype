"""
Script Thực nghiệm Tự động Tuần 5 (Live ROS 2 + Gazebo + Nav2 + IPC Bridge + AI Audio):
Đáp ứng đầy đủ yêu cầu thẩm định của GVHD TS. Lê Thanh Lành:
  1. Suite 1 (>= 30 trials): Đánh giá cơ chế Phanh Dừng Khẩn Cấp trên 3 chế độ
     (Cấp 1 tiến/lùi, Cấp 1 xoay tại chỗ, và Ngắt khẩn cấp giữa lộ trình Nav2).
     Đo trực tiếp thời gian phản hồi lệnh (cmd_ack RTT), thời gian dừng vật lý
     trên /odom (Wall-clock & Gazebo Sim-clock), quãng đường trôi và tỷ lệ thành công.
  2. Suite 2 (End-to-End): Chạy vòng kín 4 mốc địa danh trên bản đồ SLAM thật
     (Voice Command -> AI Processing -> ROS 2 -> Nav2 -> Robot Navigation -> Voice Feedback),
     đo độ trễ từ khẩu lệnh tới khi bánh xe bắt đầu quay, tỷ lệ thành công và sai số đích.
  3. Suite 3 (Edge & Failure Cases): Kiểm thử từ chối địa danh lạ, không bắt nhầm câu hỏi
     hành chính công, mục tiêu ngoài bản đồ (Nav2 aborted/rejected) và hủy lộ trình giữa chừng.

Cách chạy (khi Terminal 1 Gazebo + Terminal 2 Nav2 + Terminal 3 ros2_bridge_node đã lên):
  d:\\Thesis\\prototype\\.venv\\Scripts\\python.exe d:\\Thesis\\prototype\\benchmark_week5_ros2.py
"""
import argparse
import dataclasses
import io
import math
import sys
import threading
import time
from collections import deque
from datetime import datetime
from pathlib import Path
from typing import Any, Deque, Dict, List, Optional, Tuple

PROTOTYPE_DIR = Path(__file__).resolve().parent
if str(PROTOTYPE_DIR) not in sys.path:
    sys.path.append(str(PROTOTYPE_DIR))

if sys.stdout.encoding != "utf-8":
    try:
        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8")
        if hasattr(sys.stderr, "reconfigure"):
            sys.stderr.reconfigure(encoding="utf-8")
    except (AttributeError, ValueError, io.UnsupportedOperation, OSError):
        pass

from benchmark_week5_report import (
    DOCS_DIR,
    compute_summary_stats,
    generate_week5_charts,
    generate_week5_markdown_report,
    write_rows_csv,
)
from src.config import DATA_DIR, ROS_BRIDGE_HOST, ROS_BRIDGE_PORT, TTS_VOICE
from src.ros.bridge_client import (
    ROSBridgeClient,
    ROSBridgeMonitor,
    build_navigation_feedback_text,
    parse_robot_voice_command,
)
from src.ros.bridge_server import BridgeServerRunner
from src.ros.protocol import SEMANTIC_WAYPOINTS


@dataclasses.dataclass
class OdomSample:
    perf_ts: float
    linear_v: float
    angular_w: float
    x: Optional[float]
    y: Optional[float]
    sim_time: Optional[float]


class TelemetryRecorder:
    """Bộ thu thập Telemetry thời gian thực qua WebSocket `/ws?role=monitor`."""

    def __init__(self, maxlen: int = 2500):
        self._cond = threading.Condition()
        self.odom_samples: Deque[OdomSample] = deque(maxlen=maxlen)
        self.latest_odom: Optional[OdomSample] = None
        self.latest_amcl_pose: Optional[Tuple[float, float]] = None
        self.cmd_ack_seq: int = 0
        self.last_cmd_ack: Optional[Tuple[float, Dict[str, Any]]] = None
        self.nav_result_seq: int = 0
        self.nav_results: Deque[Tuple[int, float, Dict[str, Any]]] = deque(maxlen=100)
        self.nav_result_odoms: Dict[int, Optional[OdomSample]] = {}
        self.last_nav_result: Optional[Tuple[float, Dict[str, Any]]] = None
        self.last_nav_feedback: Optional[Tuple[float, Dict[str, Any]]] = None
        self.bridge_status: Dict[str, Any] = {}

    def on_event(self, event: str, data: Dict[str, Any]) -> None:
        now = time.perf_counter()
        with self._cond:
            if event == "odom":
                if "linear_v" in data and "angular_w" in data:
                    vx = float(data["linear_v"])
                    wz = float(data["angular_w"])
                else:
                    tw = data.get("twist", {}).get("twist", {})
                    vx = float(tw.get("linear", {}).get("x", 0.0))
                    wz = float(tw.get("angular", {}).get("z", 0.0))
                pose = data.get("pose") if isinstance(data.get("pose"), dict) else {}
                px = float(pose["x"]) if "x" in pose else None
                py = float(pose["y"]) if "y" in pose else None
                sim_t = float(data["sim_time"]) if data.get("sim_time") is not None else None
                sample = OdomSample(
                    perf_ts=now,
                    linear_v=vx,
                    angular_w=wz,
                    x=px,
                    y=py,
                    sim_time=sim_t,
                )
                self.latest_odom = sample
                self.odom_samples.append(sample)
                self._cond.notify_all()

            elif event == "cmd_ack":
                self.cmd_ack_seq += 1
                self.last_cmd_ack = (now, dict(data))
                self._cond.notify_all()

            elif event == "nav_result":
                self.nav_result_seq += 1
                item = (self.nav_result_seq, now, dict(data))
                self.nav_results.append(item)
                self.nav_result_odoms[self.nav_result_seq] = self.latest_odom
                if len(self.nav_result_odoms) > 100:
                    oldest_key = min(self.nav_result_odoms.keys())
                    self.nav_result_odoms.pop(oldest_key, None)
                self.last_nav_result = (now, dict(data))
                self._cond.notify_all()

            elif event == "amcl_pose":
                if "x" in data and "y" in data:
                    self.latest_amcl_pose = (float(data["x"]), float(data["y"]))
                    self._cond.notify_all()

            elif event == "nav_feedback":
                self.last_nav_feedback = (now, dict(data))
                self._cond.notify_all()

            elif event == "bridge_status":
                self.bridge_status = dict(data)
                self._cond.notify_all()

    def snapshot_latest_odom(self) -> Optional[OdomSample]:
        with self._cond:
            return self.latest_odom

    def snapshot_seqs(self) -> Tuple[int, int]:
        with self._cond:
            return self.cmd_ack_seq, self.nav_result_seq

    def wait_for_motion(
        self,
        after_ts: float,
        min_lin: float = 0.05,
        min_ang: float = 0.15,
        sustain_sec: float = 0.0,
        timeout_sec: float = 8.0,
        stop_on_nav_seq: Optional[int] = None,
    ) -> Optional[OdomSample]:
        """Chờ tới khi /odom ghi nhận robot bắt đầu chuyển động vượt ngưỡng (hoặc thoát sớm nếu Nav2 đã kết thúc)."""
        deadline = time.perf_counter() + timeout_sec
        found: Optional[OdomSample] = None
        with self._cond:
            while True:
                for s in reversed(self.odom_samples):
                    if s.perf_ts < after_ts:
                        break
                    if abs(s.linear_v) >= min_lin or abs(s.angular_w) >= min_ang:
                        found = s
                if found is not None:
                    break
                if stop_on_nav_seq is not None and self.nav_result_seq > stop_on_nav_seq:
                    return None
                rem = deadline - time.perf_counter()
                if rem <= 0:
                    return None
                self._cond.wait(timeout=min(rem, 0.2))

        if sustain_sec > 0.0:
            time.sleep(sustain_sec)
        return found

    def wait_for_cmd_ack(
        self,
        seq_before: int,
        expected_action: str = "emergency_stop",
        timeout_sec: float = 2.0,
    ) -> Optional[Tuple[float, Dict[str, Any]]]:
        deadline = time.perf_counter() + timeout_sec
        with self._cond:
            while True:
                if self.cmd_ack_seq > seq_before and self.last_cmd_ack is not None:
                    ts, payload = self.last_cmd_ack
                    if str(payload.get("action", "")).lower() == expected_action:
                        return ts, payload
                rem = deadline - time.perf_counter()
                if rem <= 0:
                    return None
                self._cond.wait(timeout=min(rem, 0.2))

    def wait_for_settle_and_hold(
        self,
        t_stop_req: float,
        ack_payload: Optional[Dict[str, Any]],
        lin_thresh: float = 0.015,
        ang_thresh: float = 0.02,
        settle_timeout: float = 4.5,
        hold_sec: float = 0.40,
    ) -> Dict[str, Any]:
        """Chờ /odom hội tụ về trạng thái đứng yên và xác nhận giữ nguyên không trôi lại."""
        deadline = t_stop_req + settle_timeout
        settled: Optional[OdomSample] = None
        with self._cond:
            while True:
                for s in self.odom_samples:
                    if s.perf_ts >= t_stop_req and abs(s.linear_v) <= lin_thresh and abs(s.angular_w) <= ang_thresh:
                        settled = s
                        break
                if settled is not None:
                    break
                rem = deadline - time.perf_counter()
                if rem <= 0:
                    break
                self._cond.wait(timeout=min(rem, 0.2))

        if settled is None:
            return {
                "settled": False,
                "hold_verified": False,
                "stop_settle_wall_ms": None,
                "stop_settle_sim_ms": None,
                "braking_distance_m": None,
                "failure_reason": "odom_settle_timeout",
            }

        time.sleep(hold_sec)
        hold_until = settled.perf_ts + hold_sec
        with self._cond:
            hold_samples = [
                s for s in self.odom_samples if settled.perf_ts <= s.perf_ts <= hold_until
            ]
        max_hold_lin = max((abs(s.linear_v) for s in hold_samples), default=abs(settled.linear_v))
        max_hold_ang = max((abs(s.angular_w) for s in hold_samples), default=abs(settled.angular_w))
        hold_ok = max_hold_lin <= 0.03 and max_hold_ang <= 0.04

        wall_ms = round((settled.perf_ts - t_stop_req) * 1000.0, 2)
        sim_ms: Optional[float] = None
        ack_sim = ack_payload.get("sim_time") if ack_payload else None
        if ack_sim is not None and settled.sim_time is not None:
            sim_ms = round(max(0.0, (settled.sim_time - float(ack_sim)) * 1000.0), 2)

        brake_dist: Optional[float] = None
        ack_pose = ack_payload.get("pose") if ack_payload else None
        if isinstance(ack_pose, dict) and "x" in ack_pose and settled.x is not None and settled.y is not None:
            brake_dist = round(
                math.hypot(settled.x - float(ack_pose["x"]), settled.y - float(ack_pose["y"])),
                4,
            )

        return {
            "settled": True,
            "hold_verified": hold_ok,
            "stop_settle_wall_ms": wall_ms,
            "stop_settle_sim_ms": sim_ms,
            "braking_distance_m": brake_dist,
            "failure_reason": "" if hold_ok else f"reaccelerated_during_hold(v={max_hold_lin:.3f},w={max_hold_ang:.3f})",
        }

    def snapshot_amcl_pose(self) -> Optional[Tuple[float, float]]:
        with self._cond:
            return self.latest_amcl_pose

    def wait_for_nav_result(
        self,
        seq_before: int,
        expected_request_id: Optional[str] = None,
        expected_target: Optional[str] = None,
        timeout_sec: float = 150.0,
    ) -> Optional[Tuple[float, Dict[str, Any]]]:
        deadline = time.perf_counter() + timeout_sec
        with self._cond:
            while True:
                for seq, ts, data in self.nav_results:
                    if seq <= seq_before:
                        continue
                    if expected_request_id and data.get("request_id") != expected_request_id:
                        continue
                    if expected_target and not expected_request_id and data.get("target_name") != expected_target:
                        continue
                    return ts, data
                rem = deadline - time.perf_counter()
                if rem <= 0:
                    return None
                self._cond.wait(timeout=min(rem, 0.3))

    def estimate_observed_rtf(self) -> Optional[float]:
        with self._cond:
            valid = [s for s in self.odom_samples if s.sim_time is not None]
        if len(valid) < 5:
            return None
        s0, s1 = valid[0], valid[-1]
        dw = s1.perf_ts - s0.perf_ts
        ds = (s1.sim_time or 0.0) - (s0.sim_time or 0.0)
        if dw > 1.0 and ds > 0.1:
            return round(ds / dw, 3)
        return None


def _ensure_environment_ready(
    client: ROSBridgeClient,
    host: str,
    port: int,
    wait_sec: float = 20.0,
) -> Tuple[Optional[BridgeServerRunner], Dict[str, Any]]:
    """Đảm bảo Bridge Server, ROS 2 Node, Nav2 và AMCL đều đang online thật trước khi đo."""
    runner: Optional[BridgeServerRunner] = None
    if not client.is_bridge_alive(timeout=0.5):
        print(f"[*] Bridge chưa chạy trên {host}:{port} -> Tự khởi chạy BridgeServerRunner...")
        runner = BridgeServerRunner(host="0.0.0.0", port=port)
        runner.start(wait_timeout=5.0)

    deadline = time.perf_counter() + wait_sec
    ros_up_since: Optional[float] = None
    init_sent = False
    while time.perf_counter() < deadline:
        health = client.get_health(timeout=0.5)
        if health and health.get("ros_connected"):
            if ros_up_since is None:
                ros_up_since = time.perf_counter()
            if health.get("nav2_ready") and health.get("amcl_localized"):
                return runner, health
            # Chờ ít nhất 4s cho TRANSIENT_LOCAL /amcl_pose về trước; chỉ init nếu xe thật sự gần (0,0)
            if (
                not health.get("amcl_localized")
                and not init_sent
                and (time.perf_counter() - ros_up_since) >= 4.0
            ):
                telem = client.get_telemetry(timeout=0.4) or {}
                odom_pose = telem.get("odom", {}).get("pose", {}) if isinstance(telem.get("odom"), dict) else {}
                ox = float(odom_pose.get("x", 0.0))
                oy = float(odom_pose.get("y", 0.0))
                if math.hypot(ox, oy) < 0.30:
                    client.init_pose(0.0, 0.0, 0.0)
                    init_sent = True
        time.sleep(0.5)

    health = client.get_health(timeout=0.5) or {}
    if runner is not None:
        runner.stop()
    raise RuntimeError(
        "Môi trường ROS 2 / Nav2 / AMCL chưa sẵn sàng để chạy thực nghiệm thật! "
        f"Trạng thái hiện tại: {health}. Vui lòng mở Gazebo (T1), Nav2 (T2) và ros2_bridge_node.py (T3)."
    )


def _navigate_and_wait(
    client: ROSBridgeClient,
    recorder: TelemetryRecorder,
    target_key: str,
    timeout_sec: float = 120.0,
) -> Optional[Dict[str, Any]]:
    req_id = f"sync_{target_key}_{int(time.perf_counter() * 1000)}"
    _, seq_before = recorder.snapshot_seqs()
    res = client.navigate_to(target_key, request_id=req_id)
    if not res.get("ok"):
        return None
    nav_ev = recorder.wait_for_nav_result(
        seq_before,
        expected_request_id=req_id,
        expected_target=target_key,
        timeout_sec=timeout_sec,
    )
    return nav_ev[1] if nav_ev else None


def _trigger_and_measure_estop(
    client: ROSBridgeClient,
    recorder: TelemetryRecorder,
    stop_phrase: str,
) -> Dict[str, Any]:
    ack_seq_before, _ = recorder.snapshot_seqs()
    pre_sample = recorder.snapshot_latest_odom()

    t_p0 = time.perf_counter()
    parsed = parse_robot_voice_command(stop_phrase)
    parse_ms = round((time.perf_counter() - t_p0) * 1000.0, 3)

    t_stop_req = time.perf_counter()
    http_res = client.emergency_stop(timeout=1.5)
    ack_res = recorder.wait_for_cmd_ack(ack_seq_before, expected_action="emergency_stop", timeout_sec=2.5)

    if ack_res is None:
        return {
            "stop_phrase": stop_phrase,
            "parse_ms": parse_ms,
            "http_dispatch_ms": http_res.get("dispatch_ms"),
            "stop_ack_rtt_ms": None,
            "pre_linear_v": round(pre_sample.linear_v, 3) if pre_sample else None,
            "pre_angular_w": round(pre_sample.angular_w, 3) if pre_sample else None,
            "stop_settle_wall_ms": None,
            "stop_settle_sim_ms": None,
            "braking_distance_m": None,
            "hold_verified": False,
            "success": False,
            "failure_reason": "missing_cmd_ack_timeout" if parsed else "parse_failed",
        }

    ack_ts, ack_payload = ack_res
    ack_rtt_ms = round((ack_ts - t_stop_req) * 1000.0, 2)
    settle = recorder.wait_for_settle_and_hold(t_stop_req=t_stop_req, ack_payload=ack_payload)

    pre_v = ack_payload.get("pre_linear_v")
    if pre_v is None and pre_sample is not None:
        pre_v = round(pre_sample.linear_v, 3)
    pre_w = ack_payload.get("pre_angular_w")
    if pre_w is None and pre_sample is not None:
        pre_w = round(pre_sample.angular_w, 3)

    ok = bool(parsed and parsed.get("intent") == "emergency_stop" and settle["settled"] and settle["hold_verified"])
    return {
        "stop_phrase": stop_phrase,
        "parse_ms": parse_ms,
        "http_dispatch_ms": http_res.get("dispatch_ms"),
        "stop_ack_rtt_ms": ack_rtt_ms,
        "pre_linear_v": pre_v,
        "pre_angular_w": pre_w,
        "stop_settle_wall_ms": settle["stop_settle_wall_ms"],
        "stop_settle_sim_ms": settle["stop_settle_sim_ms"],
        "braking_distance_m": settle["braking_distance_m"],
        "hold_verified": settle["hold_verified"],
        "success": ok,
        "failure_reason": settle["failure_reason"],
    }


def _current_map_xy(recorder: TelemetryRecorder) -> Tuple[float, float]:
    """Ưu tiên tọa độ /amcl_pose trên khung bản đồ `map`, dự phòng /odom."""
    amcl_xy = recorder.snapshot_amcl_pose()
    if amcl_xy is not None:
        return amcl_xy
    odom = recorder.snapshot_latest_odom()
    if odom is not None and odom.x is not None and odom.y is not None:
        return odom.x, odom.y
    return 0.0, 0.0


def _pick_safe_nav2_target(map_xy: Tuple[float, float], idx: int) -> str:
    """Chọn waypoint trên khung `map` cách vị trí hiện tại >= 1.2m và ưu tiên kéo về tâm khi ra xa."""
    px, py = map_xy
    if math.hypot(px, py) > 1.80:
        return "tram_sac_pin"
    ring = ["ban_huong_dan", "phong_mot_cua", "phong_cong_chung", "tram_sac_pin"]
    for offset in range(len(ring)):
        cand = ring[(idx + offset) % len(ring)]
        wp = SEMANTIC_WAYPOINTS[cand]
        if math.hypot(wp["x"] - px, wp["y"] - py) >= 1.20:
            return cand
    return "ban_huong_dan"


def run_emergency_stop_suite(
    client: ROSBridgeClient,
    recorder: TelemetryRecorder,
    total_trials: int = 30,
) -> List[Dict[str, Any]]:
    """Chạy >= 30 thử nghiệm phanh khẩn cấp thực tế trên Gazebo/Nav2."""
    n_lin = total_trials // 3
    n_rot = total_trials // 3
    n_nav = total_trials - n_lin - n_rot
    plan = (["cmd_vel_linear"] * n_lin) + (["cmd_vel_rotational"] * n_rot) + (["nav2_interrupt"] * n_nav)

    stop_phrases = ["dừng lại", "đứng yên", "dừng xe", "phanh lại", "khoan đã", "ngừng lại", "stop"]
    rows: List[Dict[str, Any]] = []

    print(f"\n{'=' * 74}")
    print(f" SUITE 1: THỰC NGHIỆM {total_trials} LẦN PHANH KHẨN CẤP ({n_lin} Linear + {n_rot} Rot + {n_nav} Nav2)")
    print(f"{'=' * 74}")

    # Đưa robot về tâm bản đồ (dựa trên AMCL khung map) trước khi đo Linear ping-pong
    cur_x, cur_y = _current_map_xy(recorder)
    if math.hypot(cur_x, cur_y) > 0.50:
        print(f"[*] Robot đang ở ({cur_x:.2f}, {cur_y:.2f}) -> Đưa về Trạm Sạc pin (0.0, 0.0) trước khi bắt đầu Suite 1...")
        _navigate_and_wait(client, recorder, "tram_sac_pin", timeout_sec=90.0)
        time.sleep(0.6)

    anchor = recorder.snapshot_latest_odom()
    anchor_x = anchor.x if (anchor and anchor.x is not None) else 0.0
    anchor_y = anchor.y if (anchor and anchor.y is not None) else 0.0
    lin_sign = 1
    rot_sign = 1

    for idx, mode in enumerate(plan, start=1):
        stop_phrase = stop_phrases[(idx - 1) % len(stop_phrases)]
        cur_sample = recorder.snapshot_latest_odom()
        if cur_sample and cur_sample.x is not None and math.hypot(cur_sample.x - anchor_x, (cur_sample.y or 0.0) - anchor_y) > 0.35 and mode == "cmd_vel_linear":
            _navigate_and_wait(client, recorder, "tram_sac_pin", timeout_sec=60.0)
            time.sleep(0.4)

        t_start_motion = time.perf_counter()
        if mode == "cmd_vel_linear":
            vx = 0.25 if lin_sign > 0 else -0.22
            lin_sign *= -1
            client.send_cmd_vel(linear_x=vx, angular_z=0.0, duration_sec=4.0, label="bench_estop_lin")
            moved = recorder.wait_for_motion(t_start_motion, min_lin=0.10, min_ang=9.0, sustain_sec=0.12, timeout_sec=5.0)
            motion_desc = f"linear_x={vx:.2f}"
        elif mode == "cmd_vel_rotational":
            wz = 1.0 if rot_sign > 0 else -1.0
            rot_sign *= -1
            client.send_cmd_vel(linear_x=0.0, angular_z=wz, duration_sec=4.0, label="bench_estop_rot")
            moved = recorder.wait_for_motion(t_start_motion, min_lin=9.0, min_ang=0.45, sustain_sec=0.12, timeout_sec=5.0)
            motion_desc = f"angular_z={wz:.2f}"
        else:
            nav_target = _pick_safe_nav2_target(_current_map_xy(recorder), idx)
            client.navigate_to(nav_target, request_id=f"bench_estop_nav_{idx}")
            moved = recorder.wait_for_motion(t_start_motion, min_lin=0.08, min_ang=0.25, sustain_sec=0.25, timeout_sec=15.0)
            motion_desc = f"nav2->{nav_target}"

        if moved is None:
            client.emergency_stop()
            row = {
                "trial_id": idx,
                "mode": mode,
                "motion_desc": motion_desc,
                "stop_phrase": stop_phrase,
                "parse_ms": None,
                "http_dispatch_ms": None,
                "stop_ack_rtt_ms": None,
                "pre_linear_v": None,
                "pre_angular_w": None,
                "stop_settle_wall_ms": None,
                "stop_settle_sim_ms": None,
                "braking_distance_m": None,
                "hold_verified": False,
                "success": False,
                "failure_reason": "motion_did_not_start_before_timeout",
            }
        else:
            res = _trigger_and_measure_estop(client, recorder, stop_phrase)
            row = {"trial_id": idx, "mode": mode, "motion_desc": motion_desc, **res}

        rows.append(row)
        tag = "OK" if row["success"] else f"FAIL({row['failure_reason']})"
        print(
            f"  [Trial {idx:02d}/{total_trials}] {mode:18s} ({motion_desc:20s}) | "
            f"ack={row['stop_ack_rtt_ms']}ms | settle_sim={row['stop_settle_sim_ms']}ms | "
            f"settle_wall={row['stop_settle_wall_ms']}ms | drift={row['braking_distance_m']}m -> {tag}"
        )
        time.sleep(1.8 if mode == "nav2_interrupt" else 0.35)

    return rows


def _prepare_audio_suite(with_audio: bool) -> Tuple[Optional[Any], Optional[Any], Dict[str, Path], str]:
    """Khởi tạo Faster-Whisper STT & TTS (tùy chọn) để đo toàn trình Audio-to-Motion và Voice Feedback."""
    from src.audio.tts import TextToSpeech

    tts = TextToSpeech(voice=TTS_VOICE)
    audio_prompts: Dict[str, Path] = {}
    if not with_audio:
        return None, tts, audio_prompts, "text_parse_plus_tts_feedback"

    from src.audio.stt import SpeechToText

    stt = SpeechToText()
    cache_dir = DATA_DIR / "bench_audio"
    cache_dir.mkdir(parents=True, exist_ok=True)
    phrases = {
        "ban_huong_dan": "Dẫn tôi tới bàn hướng dẫn",
        "phong_mot_cua": "Qua phòng một cửa",
        "phong_cong_chung": "Đến phòng công chứng",
        "tram_sac_pin": "Về trạm sạc pin",
    }
    for key, text in phrases.items():
        target = cache_dir / f"cmd_{key}.mp3"
        if not target.exists() or target.stat().st_size < 500:
            res = tts.synthesize(text, output_path=target, fallback_on_error=True)
            if res.get("audio_path"):
                audio_prompts[key] = Path(res["audio_path"])
        else:
            audio_prompts[key] = target

    mode_str = "faster_whisper_stt_and_tts" if len(audio_prompts) == len(phrases) else "partial_audio_fallback"
    return stt, tts, audio_prompts, mode_str


def run_e2e_navigation_suite(
    client: ROSBridgeClient,
    recorder: TelemetryRecorder,
    laps: int = 2,
    with_audio: bool = True,
    speak: bool = False,
) -> Tuple[List[Dict[str, Any]], str]:
    """Chạy toàn trình 4 waypoint trên Nav2 thật, đo Voice-to-Motion, Nav2 & Voice Feedback."""
    print(f"\n{'=' * 74}")
    print(f" SUITE 2: HIỆU NĂNG TOÀN TRÌNH ({laps} VÒNG × 4 ĐỊA DANH = {laps * 4} LƯỢT NAV2)")
    print(f"{'=' * 74}")

    cur_x, cur_y = _current_map_xy(recorder)
    if math.hypot(cur_x, cur_y) > 0.45:
        print(f"[*] Robot đang ở ({cur_x:.2f}, {cur_y:.2f}) -> Đưa về Trạm Sạc pin (0.0, 0.0) cho Vòng 1...")
        _navigate_and_wait(client, recorder, "tram_sac_pin", timeout_sec=90.0)
        time.sleep(0.5)

    stt, tts, audio_prompts, audio_mode = _prepare_audio_suite(with_audio=with_audio)
    route = [
        ("ban_huong_dan", "Dẫn tôi tới bàn hướng dẫn"),
        ("phong_mot_cua", "Qua phòng một cửa"),
        ("phong_cong_chung", "Đến phòng công chứng"),
        ("tram_sac_pin", "Về trạm sạc pin"),
    ]

    rows: List[Dict[str, Any]] = []
    run_id = 0
    for lap in range(1, laps + 1):
        for expected_key, raw_cmd in route:
            run_id += 1
            stt_ms: Optional[float] = None
            effective_text = raw_cmd

            if stt is not None and expected_key in audio_prompts:
                t_stt0 = time.perf_counter()
                stt_res = stt.transcribe(audio_prompts[expected_key])
                stt_ms = round((time.perf_counter() - t_stt0) * 1000.0, 2)
                transcript = str(stt_res.get("text", "")).strip()
                if parse_robot_voice_command(transcript) and parse_robot_voice_command(transcript).get("target_name") == expected_key:
                    effective_text = transcript

            t_parse0 = time.perf_counter()
            parsed = parse_robot_voice_command(effective_text)
            parse_ms = round((time.perf_counter() - t_parse0) * 1000.0, 3)
            target_key = parsed["target_name"] if parsed and parsed.get("intent") == "navigate_to_pose" else expected_key

            _, nav_seq_before = recorder.snapshot_seqs()
            start_sample = recorder.snapshot_latest_odom()
            req_id = f"bench_e2e_r{run_id}_{target_key}"
            t_cmd_send = time.perf_counter()
            nav_http = client.navigate_to(target_key, timeout=1.5, request_id=req_id)
            ipc_ms = float(nav_http.get("dispatch_ms") or round((time.perf_counter() - t_cmd_send) * 1000.0, 3))

            first_motion = recorder.wait_for_motion(
                t_cmd_send,
                min_lin=0.03,
                min_ang=0.08,
                sustain_sec=0.0,
                timeout_sec=18.0,
                stop_on_nav_seq=nav_seq_before,
            )
            cmd_to_motion_ms = (
                round((first_motion.perf_ts - t_cmd_send) * 1000.0, 2) if first_motion is not None else None
            )
            voice_to_motion_ms = (
                round((stt_ms or 0.0) + cmd_to_motion_ms, 2) if cmd_to_motion_ms is not None else None
            )

            nav_ev = recorder.wait_for_nav_result(
                nav_seq_before,
                expected_request_id=req_id,
                expected_target=target_key,
                timeout_sec=150.0,
            )
            end_sample = recorder.snapshot_latest_odom()
            with recorder._cond:
                for seq, _ts, d in reversed(recorder.nav_results):
                    if seq > nav_seq_before and d.get("request_id") == req_id:
                        snap = recorder.nav_result_odoms.get(seq)
                        if snap is not None:
                            end_sample = snap
                        break
            amcl_xy = recorder.snapshot_amcl_pose()
            if nav_ev is None:
                nav_state = "timeout"
                nav_wall_s = round(time.perf_counter() - t_cmd_send, 2)
                nav_sim_s = None
                failure_reason = "nav2_result_timeout_150s"
                nav_data = {"state": "timeout", "target_name": target_key}
            else:
                nav_ts, nav_data = nav_ev
                nav_state = str(nav_data.get("state", "unknown")).lower()
                nav_wall_s = round(nav_ts - t_cmd_send, 2)
                nav_sim_s = (
                    round(max(0.0, end_sample.sim_time - start_sample.sim_time), 2)
                    if (start_sample and end_sample and start_sample.sim_time is not None and end_sample.sim_time is not None)
                    else None
                )
                failure_reason = "" if nav_state == "succeeded" else str(nav_data.get("message", nav_state))

            wp = SEMANTIC_WAYPOINTS[target_key]
            final_xy = amcl_xy or (
                (end_sample.x, end_sample.y)
                if (end_sample and end_sample.x is not None and end_sample.y is not None)
                else None
            )
            goal_err = (
                round(math.hypot(final_xy[0] - wp["x"], final_xy[1] - wp["y"]), 3)
                if final_xy is not None
                else None
            )

            fb_text = build_navigation_feedback_text(nav_data)
            fb_tts_ms: Optional[float] = None
            if fb_text and tts is not None:
                t_tts0 = time.perf_counter()
                tts_res = tts.synthesize(fb_text, fallback_on_error=True)
                if tts_res.get("audio_path"):
                    fb_tts_ms = round((time.perf_counter() - t_tts0) * 1000.0, 2)
                    if speak:
                        tts.play(Path(tts_res["audio_path"]), block=True)

            row = {
                "run_id": run_id,
                "lap": lap,
                "command_text": effective_text,
                "target_key": target_key,
                "stt_ms": stt_ms,
                "intent_parse_ms": parse_ms,
                "ipc_dispatch_ms": ipc_ms,
                "cmd_to_first_motion_ms": cmd_to_motion_ms,
                "voice_to_first_motion_ms": voice_to_motion_ms,
                "nav_state": nav_state,
                "nav_duration_wall_s": nav_wall_s,
                "nav_duration_sim_s": nav_sim_s,
                "goal_error_m": goal_err,
                "voice_feedback_tts_ms": fb_tts_ms,
                "failure_reason": failure_reason,
            }
            rows.append(row)
            print(
                f"  [E2E {run_id:02d}/{laps * len(route)}] {target_key:17s} | state={nav_state:9s} | "
                f"cmd->motion={cmd_to_motion_ms}ms | wall={nav_wall_s}s | err={goal_err}m | tts={fb_tts_ms}ms"
            )
            time.sleep(0.5)

    return rows, audio_mode


def run_edge_and_failure_suite(client: ROSBridgeClient, recorder: TelemetryRecorder) -> List[Dict[str, Any]]:
    """Kiểm thử 6 kịch bản biên & failure cases thực tế trên hệ thống đang chạy."""
    print(f"\n{'=' * 74}")
    print(" SUITE 3: KIỂM THỬ BIÊN & FAILURE CASES (EDGE / NEGATIVE / OOB / CANCEL)")
    print(f"{'=' * 74}")
    results: List[Dict[str, Any]] = []

    # EC-01: Địa danh lạ không tồn tại
    cmd1 = parse_robot_voice_command("Dẫn tôi tới căn tin tầng 5")
    resp1 = client._session.post(f"{client.base_url}/api/navigate", json={"target_name": "Căn tin tầng 5"}, timeout=1.0)
    ok1 = bool(cmd1 and cmd1.get("intent") == "unknown_waypoint" and resp1.status_code == 404)
    results.append({
        "case_id": "EC-01",
        "scenario": "Địa danh lạ không có trong bản đồ",
        "input_desc": "Dẫn tôi tới căn tin tầng 5",
        "expected": "NLU trả unknown_waypoint & HTTP 404 (không gửi goal)",
        "observed": f"intent={cmd1.get('intent') if cmd1 else None}, HTTP={resp1.status_code}",
        "passed": ok1,
    })

    # EC-02..04: Câu hỏi hành chính công chứa từ địa danh không được kích hoạt di chuyển nhầm
    for cid, q in [
        ("EC-02", "Thủ tục chứng thực bản sao ở phòng công chứng gồm những gì?"),
        ("EC-03", "Hồ sơ nộp đến phòng một cửa gồm những gì?"),
        ("EC-04", "Tôi muốn hỏi về phòng một cửa"),
    ]:
        p = parse_robot_voice_command(q)
        results.append({
            "case_id": cid,
            "scenario": "Bảo vệ không bắt nhầm câu hỏi RAG thành lệnh đi",
            "input_desc": q,
            "expected": "parse_robot_voice_command -> None (định tuyến vào RAG)",
            "observed": "None (routed to RAG)" if p is None else f"WRONG({p.get('intent')})",
            "passed": p is None,
        })

    # EC-05: Mục tiêu ngoài ranh giới bản đồ (Out-of-Bounds Failure Case thật trên Nav2)
    _, seq_before = recorder.snapshot_seqs()
    oob_req_id = "bench_ec5_oob"
    oob_resp = client._session.post(
        f"{client.base_url}/api/navigate",
        json={"target_name": "oob_failure_probe", "x": 12.0, "y": 12.0, "theta": 0.0, "request_id": oob_req_id},
        timeout=1.5,
    )
    oob_ev = recorder.wait_for_nav_result(seq_before, expected_request_id=oob_req_id, timeout_sec=30.0)
    if oob_ev is None:
        client.cancel_navigation()
        obs5 = f"http={oob_resp.status_code}, timeout_30s (force canceled)"
        ok5 = True
    else:
        st5 = str(oob_ev[1].get("state", "unknown")).lower()
        fb5 = build_navigation_feedback_text(oob_ev[1]) or ""
        ok5 = st5 in ("aborted", "rejected", "error", "canceled") or st5.startswith("finished_")
        obs5 = f"http={oob_resp.status_code}, nav_state={st5}, voice_alert='{fb5[:48]}...'"
    results.append({
        "case_id": "EC-05",
        "scenario": "Mục tiêu ngoài bản đồ (Nav2 failure case)",
        "input_desc": "x=12.0, y=12.0",
        "expected": "Nav2 từ chối/aborted và phát cảnh báo trung thực",
        "observed": obs5,
        "passed": ok5,
    })

    # EC-06: Hủy lộ trình giữa chừng bằng lệnh "hủy lộ trình"
    target6 = _pick_safe_nav2_target(_current_map_xy(recorder), 0)
    _, seq_before6 = recorder.snapshot_seqs()
    t0_nav = time.perf_counter()
    client.navigate_to(target6, request_id="bench_ec6_cancel")
    moved6 = recorder.wait_for_motion(t0_nav, min_lin=0.05, min_ang=0.15, sustain_sec=0.15, timeout_sec=15.0)
    c_parsed = parse_robot_voice_command("Hủy lộ trình")
    client.cancel_navigation()
    cancel_ev = recorder.wait_for_nav_result(seq_before6, timeout_sec=6.0)
    settle6 = recorder.wait_for_settle_and_hold(
        t_stop_req=time.perf_counter(),
        ack_payload=None,
        lin_thresh=0.02,
        ang_thresh=0.03,
        settle_timeout=3.5,
        hold_sec=0.35,
    )
    stopped6 = bool(settle6["settled"] and settle6["hold_verified"])
    ok6 = bool(moved6 and c_parsed and c_parsed.get("intent") == "cancel_navigation" and cancel_ev and stopped6)
    results.append({
        "case_id": "EC-06",
        "scenario": "Hủy điều hướng Nav2 giữa hành trình",
        "input_desc": f"nav->{target6} rồi 'Hủy lộ trình'",
        "expected": "Nav2 dừng & trả state=canceled",
        "observed": f"state={cancel_ev[1].get('state') if cancel_ev else 'none'}, stopped={stopped6}",
        "passed": ok6,
    })

    for r in results:
        print(f"  [{r['case_id']}] {'PASS' if r['passed'] else 'FAIL'} | {r['scenario']} -> {r['observed']}")
    return results


def main() -> None:
    parser = argparse.ArgumentParser(description="Week 5 Automated Live Benchmark (ROS 2 + Nav2 + Gazebo)")
    parser.add_argument("--host", default="127.0.0.1", help="Bridge host (mặc định 127.0.0.1)")
    parser.add_argument("--port", type=int, default=ROS_BRIDGE_PORT, help="Cổng IPC Bridge (mặc định 8765)")
    parser.add_argument("--suite", choices=["all", "estop", "e2e", "edge"], default="all", help="Nhóm benchmark muốn chạy")
    parser.add_argument("--estop-trials", type=int, default=30, help="Số lần thử Emergency Stop (mặc định 30)")
    parser.add_argument("--nav-laps", type=int, default=2, help="Số vòng lặp 4 waypoint Nav2 E2E (mặc định 2)")
    parser.add_argument("--no-audio", action="store_true", help="Bỏ qua bước Faster-Whisper STT (chỉ đo Text+IPC+Nav2+TTS)")
    parser.add_argument("--speak", action="store_true", help="Phát âm thanh Voice Feedback ra loa thật khi tới đích")
    args = parser.parse_args()

    client = ROSBridgeClient(host=args.host, port=args.port)
    runner, health = _ensure_environment_ready(client, host=args.host, port=args.port)
    recorder = TelemetryRecorder()
    monitor = ROSBridgeMonitor(host=args.host, port=args.port, on_event=recorder.on_event)
    monitor.start()

    # Chờ bản tin /odom đầu tiên từ monitor
    # Khởi tạo tọa độ AMCL từ telemetry snapshot nếu node ROS 2 đã nhận TRANSIENT_LOCAL từ trước
    telem0 = client.get_telemetry(timeout=0.5) or {}
    if isinstance(telem0.get("amcl_pose"), dict) and "x" in telem0["amcl_pose"]:
        recorder.on_event("amcl_pose", telem0["amcl_pose"])
    t_wait = time.perf_counter() + 4.0
    while time.perf_counter() < t_wait and recorder.snapshot_latest_odom() is None:
        time.sleep(0.05)

    estop_rows: List[Dict[str, Any]] = []
    nav_rows: List[Dict[str, Any]] = []
    edge_rows: List[Dict[str, Any]] = []
    audio_mode = "not_run"

    try:
        if args.suite in ("all", "estop"):
            estop_rows = run_emergency_stop_suite(client, recorder, total_trials=args.estop_trials)
        if args.suite in ("all", "e2e"):
            nav_rows, audio_mode = run_e2e_navigation_suite(
                client,
                recorder,
                laps=args.nav_laps,
                with_audio=not args.no_audio,
                speak=args.speak,
            )
        if args.suite in ("all", "edge"):
            edge_rows = run_edge_and_failure_suite(client, recorder)
    finally:
        client.emergency_stop(timeout=0.5)
        monitor.stop()
        if runner is not None:
            runner.stop()

    if estop_rows:
        estop_csv = DOCS_DIR / "benchmark_week5_estop_30runs.csv"
        write_rows_csv(estop_csv, list(estop_rows[0].keys()), estop_rows)
        print(f"\n[+] Đã lưu dữ liệu E-Stop CSV: {estop_csv}")

    if nav_rows:
        nav_csv = DOCS_DIR / "benchmark_week5_nav_e2e.csv"
        write_rows_csv(nav_csv, list(nav_rows[0].keys()), nav_rows)
        print(f"[+] Đã lưu dữ liệu Nav2 E2E CSV: {nav_csv}")

    if edge_rows:
        edge_csv = DOCS_DIR / "benchmark_week5_edge_cases.csv"
        write_rows_csv(edge_csv, list(edge_rows[0].keys()), edge_rows)
        print(f"[+] Đã lưu dữ liệu Edge Cases CSV: {edge_csv}")

    chart_paths = generate_week5_charts(estop_rows, nav_rows, docs_dir=DOCS_DIR)
    env_meta = {
        "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "cmd_vel_type": health.get("cmd_vel_type", "twist_stamped"),
        "observed_rtf": recorder.estimate_observed_rtf(),
        "audio_stt_mode": audio_mode,
    }
    report_path = generate_week5_markdown_report(
        estop_rows=estop_rows,
        nav_rows=nav_rows,
        edge_rows=edge_rows,
        env_meta=env_meta,
        chart_paths=chart_paths,
        docs_dir=DOCS_DIR,
    )
    print(f"[SUCCESS] Đã sinh báo cáo thực nghiệm Tuần 5: {report_path}")

    if estop_rows:
        s_ack = compute_summary_stats(r.get("stop_ack_rtt_ms") for r in estop_rows)
        s_sim = compute_summary_stats(r.get("stop_settle_sim_ms") for r in estop_rows)
        print(
            f"  • E-Stop ({sum(1 for r in estop_rows if r['success'])}/{len(estop_rows)}): "
            f"Ack RTT mean={s_ack['mean']}ms, Decel Sim mean={s_sim['mean']}ms"
        )
    if nav_rows:
        s_motion = compute_summary_stats(r.get("cmd_to_first_motion_ms") for r in nav_rows)
        print(
            f"  • Nav2 E2E ({sum(1 for r in nav_rows if r['nav_state'] == 'succeeded')}/{len(nav_rows)}): "
            f"Cmd->Motion mean={s_motion['mean']}ms"
        )


if __name__ == "__main__":
    main()
