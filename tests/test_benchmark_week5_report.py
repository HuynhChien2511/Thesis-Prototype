"""
Kiểm thử logic thống kê, tương quan Telemetry (request_id, amcl_pose, stop_ack)
và bộ sinh báo cáo CSV/Chart/Markdown cho Benchmark Tuần 5.
"""
import sys
import tempfile
import time
import unittest
from pathlib import Path

PROTOTYPE_DIR = Path(__file__).resolve().parent.parent
if str(PROTOTYPE_DIR) not in sys.path:
    sys.path.append(str(PROTOTYPE_DIR))

from benchmark_week5_report import (
    compute_summary_stats,
    generate_week5_charts,
    generate_week5_markdown_report,
    write_rows_csv,
)
from benchmark_week5_ros2 import TelemetryRecorder, _current_map_xy, _pick_safe_nav2_target


class TestWeek5BenchmarkTooling(unittest.TestCase):
    """Kiểm thử phần mềm đo đạc benchmark (chạy trong temp dir, không ghi đè docs thật)."""

    def test_1_summary_stats_math(self):
        stats = compute_summary_stats([10.0, 20.0, None, 30.0, 40.0, 50.0])
        self.assertEqual(stats["count"], 5)
        self.assertEqual(stats["mean"], 30.0)
        self.assertEqual(stats["median"], 30.0)
        self.assertEqual(stats["min"], 10.0)
        self.assertEqual(stats["max"], 50.0)
        self.assertEqual(stats["p95"], 50.0)

        empty = compute_summary_stats([])
        self.assertEqual(empty["count"], 0)
        self.assertIsNone(empty["mean"])

    def test_2_telemetry_recorder_request_id_correlation_and_settle(self):
        rec = TelemetryRecorder()
        rec.on_event("amcl_pose", {"x": 1.48, "y": 2.29})
        self.assertEqual(rec.snapshot_amcl_pose(), (1.48, 2.29))

        seq0, nav_seq0 = rec.snapshot_seqs()
        # Giả lập event stale thuộc request_id cũ rồi mới tới event đúng request_id
        rec.on_event("nav_result", {"state": "canceled", "target_name": "ban_huong_dan", "request_id": "old_req"})
        rec.on_event("nav_result", {"state": "succeeded", "target_name": "ban_huong_dan", "request_id": "cur_req"})
        res = rec.wait_for_nav_result(nav_seq0, expected_request_id="cur_req", timeout_sec=0.5)
        self.assertIsNotNone(res)
        self.assertEqual(res[1]["state"], "succeeded")

        # Kiểm tra chuỗi decel -> settled -> hold
        t_stop = time.perf_counter()
        rec.on_event(
            "odom",
            {
                "sim_time": 100.0,
                "pose": {"x": 0.10, "y": 0.0},
                "twist": {"twist": {"linear": {"x": 0.22}, "angular": {"z": 0.0}}},
            },
        )
        rec.on_event(
            "cmd_ack",
            {
                "action": "emergency_stop",
                "sim_time": 100.02,
                "pose": {"x": 0.10, "y": 0.0},
                "pre_linear_v": 0.22,
                "pre_angular_w": 0.0,
            },
        )
        rec.on_event(
            "odom",
            {
                "sim_time": 100.14,
                "pose": {"x": 0.115, "y": 0.0},
                "twist": {"twist": {"linear": {"x": 0.0}, "angular": {"z": 0.0}}},
            },
        )
        ack = rec.wait_for_cmd_ack(seq0, "emergency_stop", timeout_sec=0.3)
        self.assertIsNotNone(ack)
        settle = rec.wait_for_settle_and_hold(t_stop, ack[1], hold_sec=0.05)
        self.assertTrue(settle["settled"])
        self.assertTrue(settle["hold_verified"])
        self.assertAlmostEqual(settle["stop_settle_sim_ms"], 120.0, places=1)
        self.assertAlmostEqual(settle["braking_distance_m"], 0.015, places=3)

    def test_3_report_csv_charts_and_markdown_rendering(self):
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            estop_rows = [
                {
                    "trial_id": i,
                    "mode": m,
                    "motion_desc": "test",
                    "stop_phrase": "dừng lại",
                    "parse_ms": 0.15,
                    "http_dispatch_ms": 0.8,
                    "stop_ack_rtt_ms": 18.0 + i * 0.2,
                    "pre_linear_v": 0.25 if m == "cmd_vel_linear" else 0.0,
                    "pre_angular_w": 0.9 if m == "cmd_vel_rotational" else 0.0,
                    "stop_settle_wall_ms": 180.0 + i * 2.0,
                    "stop_settle_sim_ms": 50.0 + i * 0.5,
                    "braking_distance_m": 0.012,
                    "hold_verified": True,
                    "success": True,
                    "failure_reason": "",
                }
                for i, m in [(1, "cmd_vel_linear"), (2, "cmd_vel_rotational"), (3, "nav2_interrupt")]
            ]
            nav_rows = [
                {
                    "run_id": 1,
                    "lap": 1,
                    "command_text": "Dẫn tôi tới bàn hướng dẫn",
                    "target_key": "ban_huong_dan",
                    "stt_ms": 320.0,
                    "intent_parse_ms": 0.18,
                    "ipc_dispatch_ms": 0.9,
                    "cmd_to_first_motion_ms": 420.0,
                    "voice_to_first_motion_ms": 740.0,
                    "nav_state": "succeeded",
                    "nav_duration_wall_s": 25.0,
                    "nav_duration_sim_s": 7.1,
                    "goal_error_m": 0.08,
                    "voice_feedback_tts_ms": 480.0,
                    "failure_reason": "",
                }
            ]
            edge_rows = [
                {
                    "case_id": "EC-01",
                    "scenario": "Unknown",
                    "input_desc": "căn tin",
                    "expected": "404",
                    "observed": "404",
                    "passed": True,
                }
            ]

            csv_p = write_rows_csv(out_dir / "e.csv", list(estop_rows[0].keys()), estop_rows)
            self.assertTrue(csv_p.exists())
            charts = generate_week5_charts(estop_rows, nav_rows, docs_dir=out_dir)
            self.assertTrue(charts["estop_chart"].exists())
            self.assertTrue(charts["nav_chart"].exists())
            md_p = generate_week5_markdown_report(
                estop_rows,
                nav_rows,
                edge_rows,
                env_meta={"timestamp": "2026-11-17", "cmd_vel_type": "twist_stamped", "observed_rtf": 0.285},
                chart_paths=charts,
                docs_dir=out_dir,
            )
            content = md_p.read_text(encoding="utf-8")
            self.assertIn("100.0%", content)
            self.assertIn("ban_huong_dan", content)

    def test_4_map_xy_priority_and_safe_target_selection(self):
        rec = TelemetryRecorder()
        rec.on_event(
            "odom",
            {"pose": {"x": 2.01, "y": -1.36}, "twist": {"twist": {"linear": {"x": 0.0}, "angular": {"z": 0.0}}}},
        )
        # Khi chua co amcl_pose thi fallback sang odom
        self.assertEqual(_current_map_xy(rec), (2.01, -1.36))
        # Khi da co amcl_pose thi uu tien tuyet doi amcl_pose (khung map)
        rec.on_event("amcl_pose", {"x": 0.12, "y": 0.05})
        self.assertEqual(_current_map_xy(rec), (0.12, 0.05))
        # Tu (0.12, 0.05) phai xoay vong sang diem cach >= 1.2m (khong chon trung tram_sac_pin 0,0)
        targets = {_pick_safe_nav2_target((0.12, 0.05), i) for i in range(4)}
        self.assertNotIn("tram_sac_pin", targets)
        self.assertEqual(targets, {"ban_huong_dan", "phong_mot_cua", "phong_cong_chung"})
        # Khi robot di ra xa > 1.8m -> uu tien keo ve tram_sac_pin
        self.assertEqual(_pick_safe_nav2_target((3.5, 0.0), 0), "tram_sac_pin")


if __name__ == "__main__":
    unittest.main()
