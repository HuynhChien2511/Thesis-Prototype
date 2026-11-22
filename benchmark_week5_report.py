"""
Tiện ích thống kê, xuất CSV, vẽ biểu đồ Matplotlib và sinh báo cáo Markdown thực nghiệm Tuần 5
theo yêu cầu thẩm định của GVHD TS. Lê Thanh Lành:
  1. Dừng khẩn cấp (Emergency Stop): >= 30 lượt thử nghiệm thực tế trên ROS 2 / Gazebo.
  2. Điều hướng toàn trình (E2E): Voice Command -> AI -> ROS 2 -> Nav2 -> Robot -> Voice Feedback,
     kèm phân tích edge cases & failure cases thực tế.
"""
import csv
import math
import os
import statistics
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

PROTOTYPE_DIR = Path(__file__).resolve().parent
DOCS_DIR = PROTOTYPE_DIR / "docs"
os.environ.setdefault("MPLCONFIGDIR", str(PROTOTYPE_DIR / "data" / "mpl_cache"))


def compute_summary_stats(values: Iterable[Optional[float]]) -> Dict[str, Any]:
    """Tính thống kê mô tả chuẩn (Count, Mean, Median, Std, Min, Max, P95) cho chuỗi số thực."""
    clean = sorted(float(v) for v in values if v is not None and math.isfinite(float(v)))
    n = len(clean)
    if n == 0:
        return {
            "count": 0,
            "mean": None,
            "median": None,
            "std": None,
            "min": None,
            "max": None,
            "p95": None,
        }
    p95_idx = min(n - 1, int(math.ceil(0.95 * n)) - 1)
    return {
        "count": n,
        "mean": round(statistics.mean(clean), 2),
        "median": round(statistics.median(clean), 2),
        "std": round(statistics.stdev(clean), 2) if n > 1 else 0.0,
        "min": round(clean[0], 2),
        "max": round(clean[-1], 2),
        "p95": round(clean[p95_idx], 2),
    }


def write_rows_csv(path: Path, fieldnames: List[str], rows: List[Dict[str, Any]]) -> Path:
    """Xuất danh sách kết quả thực nghiệm ra CSV chuẩn UTF-8 with BOM (tương thích Excel)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        for r in rows:
            writer.writerow(r)
    return path


def _fmt(val: Optional[float], suffix: str = "") -> str:
    if val is None:
        return "N/A"
    return f"{val}{suffix}"


def generate_week5_charts(
    estop_rows: List[Dict[str, Any]],
    nav_rows: List[Dict[str, Any]],
    docs_dir: Path = DOCS_DIR,
) -> Dict[str, Optional[Path]]:
    """Sinh 2 biểu đồ định lượng thực nghiệm Tuần 5 bằng Matplotlib (chế độ Agg)."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    docs_dir.mkdir(parents=True, exist_ok=True)
    chart_paths: Dict[str, Optional[Path]] = {"estop_chart": None, "nav_chart": None}

    if estop_rows:
        fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13.5, 5.2), dpi=150)

        run_ids = [r["trial_id"] for r in estop_rows]
        ack_ms = [r.get("stop_ack_rtt_ms") or 0.0 for r in estop_rows]
        settle_sim = [r.get("stop_settle_sim_ms") for r in estop_rows]

        ax1.plot(run_ids, ack_ms, marker="o", linewidth=1.8, color="#1f77b4", label="IPC + ROS2 /cmd_vel Ack (ms)")
        if any(v is not None for v in settle_sim):
            sim_vals = [v if v is not None else 0.0 for v in settle_sim]
            ax1.plot(
                run_ids,
                sim_vals,
                marker="s",
                linewidth=1.8,
                color="#2ca02c",
                label="Physical Decel Time Sim-Clock (ms)",
            )
        ax1.axhline(50.0, color="#d62728", linestyle="--", linewidth=1.2, label="IPC SLA Target (50 ms)")
        ax1.set_title(f"Emergency Stop Latency Across {len(estop_rows)} Live Trials")
        ax1.set_xlabel("Trial ID")
        ax1.set_ylabel("Latency (ms)")
        ax1.grid(True, linestyle=":", alpha=0.6)
        ax1.legend(fontsize=8)

        modes = ["cmd_vel_linear", "cmd_vel_rotational", "nav2_interrupt"]
        mode_labels = ["Linear\nCấp 1", "Rotational\nCấp 1", "Nav2 Path\nInterrupt"]
        grouped_wall = [
            [r["stop_settle_wall_ms"] for r in estop_rows if r.get("mode") == m and r.get("stop_settle_wall_ms") is not None]
            for m in modes
        ]
        non_empty = [(lbl, vals) for lbl, vals in zip(mode_labels, grouped_wall) if vals]
        if non_empty:
            ax2.boxplot([v for _, v in non_empty], tick_labels=[lbl for lbl, _ in non_empty], patch_artist=True)
            ax2.set_title("Physical Settling Wall Time by Mode (Gazebo)")
            ax2.set_ylabel("Settling Time Wall (ms)")
            ax2.grid(True, axis="y", linestyle=":", alpha=0.6)

        plt.tight_layout()
        estop_png = docs_dir / "week5_estop_30runs.png"
        fig.savefig(estop_png, bbox_inches="tight")
        plt.close(fig)
        chart_paths["estop_chart"] = estop_png

    valid_nav = [r for r in nav_rows if r.get("cmd_to_first_motion_ms") is not None]
    if valid_nav:
        fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13.5, 5.2), dpi=150)
        labels = [f"#{r['run_id']} {r['target_key']}" for r in valid_nav]
        x = list(range(len(valid_nav)))

        stt_vals = [r.get("stt_ms") or 0.0 for r in valid_nav]
        nlu_ipc = [(r.get("intent_parse_ms") or 0.0) + (r.get("ipc_dispatch_ms") or 0.0) for r in valid_nav]
        nav2_react = [
            max(0.0, (r.get("cmd_to_first_motion_ms") or 0.0) - (r.get("intent_parse_ms") or 0.0) - (r.get("ipc_dispatch_ms") or 0.0))
            for r in valid_nav
        ]

        ax1.bar(x, stt_vals, color="#ff7f0e", label="STT Faster-Whisper (ms)")
        ax1.bar(x, nlu_ipc, bottom=stt_vals, color="#1f77b4", label="NLU + IPC Dispatch (ms)")
        b2 = [a + b for a, b in zip(stt_vals, nlu_ipc)]
        ax1.bar(x, nav2_react, bottom=b2, color="#2ca02c", label="ROS2 -> Nav2 First Motion (ms)")
        ax1.set_xticks(x)
        ax1.set_xticklabels(labels, rotation=28, ha="right", fontsize=8)
        ax1.set_title("Voice-Command-to-Motion Latency Breakdown")
        ax1.set_ylabel("Latency (ms)")
        ax1.grid(True, axis="y", linestyle=":", alpha=0.6)
        ax1.legend(fontsize=8)

        succ_nav = [r for r in valid_nav if r.get("nav_state") == "succeeded"]
        if succ_nav:
            s_labels = [f"#{r['run_id']} {r['target_key']}" for r in succ_nav]
            sx = list(range(len(succ_nav)))
            goals_err = [r.get("goal_error_m") or 0.0 for r in succ_nav]
            ax2.bar(sx, goals_err, color="#9467bd", alpha=0.85, label="Final Goal Error (m)")
            ax2.axhline(0.25, color="#d62728", linestyle="--", linewidth=1.2, label="Nav2 xy_goal_tolerance (0.25m)")
            ax2.set_xticks(sx)
            ax2.set_xticklabels(s_labels, rotation=28, ha="right", fontsize=8)
            ax2.set_title("Final Navigation Pose Error vs Tolerance")
            ax2.set_ylabel("Distance Error (m)")
            ax2.grid(True, axis="y", linestyle=":", alpha=0.6)
            ax2.legend(fontsize=8)

        plt.tight_layout()
        nav_png = docs_dir / "week5_nav_e2e_performance.png"
        fig.savefig(nav_png, bbox_inches="tight")
        plt.close(fig)
        chart_paths["nav_chart"] = nav_png

    return chart_paths


def generate_week5_markdown_report(
    estop_rows: List[Dict[str, Any]],
    nav_rows: List[Dict[str, Any]],
    edge_rows: List[Dict[str, Any]],
    env_meta: Dict[str, Any],
    chart_paths: Dict[str, Optional[Path]],
    docs_dir: Path = DOCS_DIR,
) -> Path:
    """Sinh báo cáo thẩm định định lượng Tuần 5 dựa hoàn toàn trên dữ liệu đo thực tế."""
    docs_dir.mkdir(parents=True, exist_ok=True)
    report_path = docs_dir / "week5_ros2_evaluation_report.md"

    estop_total = len(estop_rows)
    estop_ok = sum(1 for r in estop_rows if r.get("success"))
    estop_rate = round(100.0 * estop_ok / estop_total, 2) if estop_total else 0.0

    ack_stats = compute_summary_stats(r.get("stop_ack_rtt_ms") for r in estop_rows)
    wall_settle_stats = compute_summary_stats(r.get("stop_settle_wall_ms") for r in estop_rows)
    sim_settle_stats = compute_summary_stats(r.get("stop_settle_sim_ms") for r in estop_rows)
    brake_dist_stats = compute_summary_stats(r.get("braking_distance_m") for r in estop_rows)

    nav_total = len(nav_rows)
    nav_ok = sum(1 for r in nav_rows if r.get("nav_state") == "succeeded")
    nav_rate = round(100.0 * nav_ok / nav_total, 2) if nav_total else 0.0

    cmd_to_motion_stats = compute_summary_stats(r.get("cmd_to_first_motion_ms") for r in nav_rows)
    e2e_voice_motion_stats = compute_summary_stats(r.get("voice_to_first_motion_ms") for r in nav_rows)
    goal_err_stats = compute_summary_stats(r.get("goal_error_m") for r in nav_rows if r.get("nav_state") == "succeeded")
    tts_fb_stats = compute_summary_stats(r.get("voice_feedback_tts_ms") for r in nav_rows if r.get("voice_feedback_tts_ms") is not None)

    lines = [
        "# 📊 BÁO CÁO THỰC NGHIỆM ĐÁNH GIÁ HỆ THỐNG ROBOT TỰ HÀNH TUẦN 5 (ROS 2 + NAV2 + GAZEBO)",
        "",
        f"> **Thời điểm chạy thực nghiệm:** {env_meta.get('timestamp', datetime.now().strftime('%Y-%m-%d %H:%M:%S'))}",
        f"> **Môi trường:** Windows 11 AI Subsystem ↔ WSL 2 Ubuntu ROS 2 Lyrical (`{env_meta.get('cmd_vel_type', 'twist_stamped')}`), "
        f"Gazebo Real-Time Factor quan sát trung bình: `RTF ≈ {env_meta.get('observed_rtf', 'N/A')}`",
        f"> **Bản đồ SLAM sử dụng:** `office_slam_map.yaml` (`4` semantic waypoints)",
        "",
        "---",
        "",
        "## 1. ĐÁNH GIÁ CƠ CHẾ PHANH DỪNG KHẨN CẤP (>= 30 LẦN THỬ THỰC TẾ)",
        "",
        f"- **Tổng số lượt thử nghiệm (Trials):** **{estop_total}** (`cmd_vel_linear`, `cmd_vel_rotational`, `nav2_interrupt`)",
        f"- **Số lượt dừng thành công (Verified Settled & Hold):** **{estop_ok}/{estop_total}** (**{estop_rate}%**)",
        "",
        "| Chỉ số đo lường (Emergency Stop) | Mean | Median | Std Dev | Min | Max | P95 |",
        "|---|:---:|:---:|:---:|:---:|:---:|:---:|",
        f"| **IPC + ROS 2 Stop Ack RTT (ms)** | {_fmt(ack_stats['mean'])} | {_fmt(ack_stats['median'])} | ±{_fmt(ack_stats['std'])} | {_fmt(ack_stats['min'])} | {_fmt(ack_stats['max'])} | **{_fmt(ack_stats['p95'])}** |",
        f"| **Physical Stop Time - Wall Clock (ms)** | {_fmt(wall_settle_stats['mean'])} | {_fmt(wall_settle_stats['median'])} | ±{_fmt(wall_settle_stats['std'])} | {_fmt(wall_settle_stats['min'])} | {_fmt(wall_settle_stats['max'])} | **{_fmt(wall_settle_stats['p95'])}** |",
        f"| **Physical Decel Time - Gazebo Sim Clock (ms)** | {_fmt(sim_settle_stats['mean'])} | {_fmt(sim_settle_stats['median'])} | ±{_fmt(sim_settle_stats['std'])} | {_fmt(sim_settle_stats['min'])} | {_fmt(sim_settle_stats['max'])} | **{_fmt(sim_settle_stats['p95'])}** |",
        f"| **Quãng đường trôi sau phanh (m)** | {_fmt(brake_dist_stats['mean'])} | {_fmt(brake_dist_stats['median'])} | ±{_fmt(brake_dist_stats['std'])} | {_fmt(brake_dist_stats['min'])} | {_fmt(brake_dist_stats['max'])} | **{_fmt(brake_dist_stats['p95'])}** |",
        "",
        "### Chi tiết kết quả theo từng chế độ chuyển động",
        "",
        "| Chế độ chuyển động | Số lượt | Thành công | Mean Stop Ack (ms) | Mean Physical Settle Sim (ms) | Mean Physical Settle Wall (ms) | Mean Braking Dist (m) |",
        "|---|:---:|:---:|:---:|:---:|:---:|:---:|",
    ]

    for mode_key, mode_label in [
        ("cmd_vel_linear", "Cấp 1 - Tiến/Lùi (`cmd_vel`)"),
        ("cmd_vel_rotational", "Cấp 1 - Xoay tại chỗ (`cmd_vel`)"),
        ("nav2_interrupt", "Cấp 2 - Ngắt giữa lộ trình Nav2"),
    ]:
        sub = [r for r in estop_rows if r.get("mode") == mode_key]
        if not sub:
            continue
        ok_n = sum(1 for r in sub if r.get("success"))
        m_ack = compute_summary_stats(r.get("stop_ack_rtt_ms") for r in sub)["mean"]
        m_sim = compute_summary_stats(r.get("stop_settle_sim_ms") for r in sub)["mean"]
        m_wall = compute_summary_stats(r.get("stop_settle_wall_ms") for r in sub)["mean"]
        m_dist = compute_summary_stats(r.get("braking_distance_m") for r in sub)["mean"]
        lines.append(
            f"| {mode_label} | {len(sub)} | {ok_n}/{len(sub)} | {_fmt(m_ack)} | {_fmt(m_sim)} | {_fmt(m_wall)} | {_fmt(m_dist)} |"
        )

    lines.extend([
        "",
        "---",
        "",
        "## 2. HIỆU NĂNG HỆ THỐNG TÍCH HỢP (VOICE → AI → ROS 2 → NAV2 → VOICE FEEDBACK)",
        "",
        f"- **Tổng số lượt điều hướng tự hành Nav2:** **{nav_total}**",
        f"- **Tỷ lệ điều hướng thành công (`succeeded`):** **{nav_ok}/{nav_total}** (**{nav_rate}%**)",
        f"- **Chế độ Audio STT:** `{env_meta.get('audio_stt_mode', 'text_only')}`",
        "",
        "| Chỉ số hiệu năng tích hợp | Mean | Median | Std Dev | Min | Max | P95 |",
        "|---|:---:|:---:|:---:|:---:|:---:|:---:|",
        f"| **Command → First Motion (NLU + IPC + Nav2 Start, ms)** | {_fmt(cmd_to_motion_stats['mean'])} | {_fmt(cmd_to_motion_stats['median'])} | ±{_fmt(cmd_to_motion_stats['std'])} | {_fmt(cmd_to_motion_stats['min'])} | {_fmt(cmd_to_motion_stats['max'])} | **{_fmt(cmd_to_motion_stats['p95'])}** |",
        f"| **End-to-End Voice (STT + NLU + IPC) → First Motion (ms)** | {_fmt(e2e_voice_motion_stats['mean'])} | {_fmt(e2e_voice_motion_stats['median'])} | ±{_fmt(e2e_voice_motion_stats['std'])} | {_fmt(e2e_voice_motion_stats['min'])} | {_fmt(e2e_voice_motion_stats['max'])} | **{_fmt(e2e_voice_motion_stats['p95'])}** |",
        f"| **Sai số vị trí đích Nav2 cuối hành trình (m)** | {_fmt(goal_err_stats['mean'])} | {_fmt(goal_err_stats['median'])} | ±{_fmt(goal_err_stats['std'])} | {_fmt(goal_err_stats['min'])} | {_fmt(goal_err_stats['max'])} | **{_fmt(goal_err_stats['p95'])}** |",
        f"| **Thời gian tổng hợp Voice Feedback khi tới đích (ms)** | {_fmt(tts_fb_stats['mean'])} | {_fmt(tts_fb_stats['median'])} | ±{_fmt(tts_fb_stats['std'])} | {_fmt(tts_fb_stats['min'])} | {_fmt(tts_fb_stats['max'])} | **{_fmt(tts_fb_stats['p95'])}** |",
        "",
        "### Bảng chi tiết các lượt điều hướng toàn trình",
        "",
        "| Run | Câu lệnh | Đích (`target_key`) | STT (ms) | NLU+IPC (ms) | Cmd→Motion (ms) | Trạng thái Nav2 | Thời gian đi Wall/Sim (s) | Sai số đích (m) | TTS Feedback (ms) |",
        "|:---:|---|---|---:|---:|---:|:---:|:---:|---:|---:|",
    ])

    for r in nav_rows:
        nlu_ipc = round((r.get("intent_parse_ms") or 0.0) + (r.get("ipc_dispatch_ms") or 0.0), 2)
        t_str = f"{_fmt(r.get('nav_duration_wall_s'))} / {_fmt(r.get('nav_duration_sim_s'))}"
        lines.append(
            f"| {r['run_id']} | `{r['command_text']}` | `{r['target_key']}` | {_fmt(r.get('stt_ms'))} | {nlu_ipc} | "
            f"{_fmt(r.get('cmd_to_first_motion_ms'))} | `{r.get('nav_state')}` | {t_str} | "
            f"{_fmt(r.get('goal_error_m'))} | {_fmt(r.get('voice_feedback_tts_ms'))} |"
        )

    lines.extend([
        "",
        "---",
        "",
        "## 3. KIỂM THỬ BIÊN & TRƯỜNG HỢP LỖI (EDGE CASES & FAILURE CASES)",
        "",
        "| Case ID | Tình huống kiểm thử | Khẩu lệnh / Tọa độ | Kết quả kỳ vọng | Kết quả thực tế quan sát | Đạt |",
        "|:---:|---|---|---|---|:---:|",
    ])

    for ec in edge_rows:
        ok_sym = "✅" if ec.get("passed") else "❌"
        lines.append(
            f"| {ec['case_id']} | {ec['scenario']} | `{ec['input_desc']}` | {ec['expected']} | {ec['observed']} | {ok_sym} |"
        )

    failed_estop = [r for r in estop_rows if not r.get("success")]
    failed_nav = [r for r in nav_rows if r.get("nav_state") != "succeeded"]
    lines.extend([
        "",
        "### Ghi nhận Failure Cases thực tế trong đợt chạy",
        "",
    ])
    if not failed_estop and not failed_nav:
        lines.append("- Không ghi nhận sự cố rơi gói hoặc lỗi ngoài dự kiến trong toàn bộ 30 lượt Emergency Stop và các lượt điều hướng Nav2 (nhóm trường hợp cố tình tạo lỗi out-of-bounds và địa danh lạ đều được xử lý an toàn ở mục 3).")
    else:
        for fr in failed_estop:
            lines.append(f"- **E-Stop Trial #{fr['trial_id']} ({fr.get('mode')}):** `{fr.get('failure_reason', 'unknown')}`")
        for fn in failed_nav:
            lines.append(f"- **Nav2 Run #{fn['run_id']} ({fn.get('target_key')}):** state=`{fn.get('nav_state')}` — {fn.get('failure_reason', '')}")

    lines.extend(["", "---", "", "## 4. BIỂU ĐỒ TRỰC QUAN HÓA", ""])
    if chart_paths.get("estop_chart"):
        p_uri = Path(chart_paths["estop_chart"]).resolve().as_uri()
        lines.extend(["### 4.1. Phân phối độ trễ Phanh Khẩn Cấp (>= 30 lượt)", f"![Emergency Stop 30 Runs]({p_uri})", ""])
    if chart_paths.get("nav_chart"):
        p_uri = Path(chart_paths["nav_chart"]).resolve().as_uri()
        lines.extend(["### 4.2. Phân tích độ trễ Voice-to-Motion & Sai số Điều hướng Nav2", f"![Nav2 E2E Performance]({p_uri})", ""])

    report_path.write_text("\n".join(lines), encoding="utf-8")
    return report_path
