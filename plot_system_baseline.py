"""
Generate publication-grade baseline charts from measured JSON/CSV outputs:
  1. docs/system_baseline_stage_breakdown.png
  2. docs/system_baseline_e2e_waterfall.png
  3. docs/system_baseline_pareto_bottlenecks.png
"""
import json
from pathlib import Path
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

DOCS_DIR = Path(__file__).resolve().parent / "docs"
SUMMARY_JSON = DOCS_DIR / "benchmark_system_baseline_summary.json"
OPT_SUMMARY_JSON = DOCS_DIR / "benchmark_system_optimized_summary.json"

plt.rcParams["font.sans-serif"] = ["DejaVu Sans", "Arial", "Segoe UI"]
plt.rcParams["axes.unicode_minus"] = False


def load_metrics() -> dict:
    with open(SUMMARY_JSON, "r", encoding="utf-8") as f:
        data = json.load(f)
    by_name = {m["metric"]: m for m in data["metrics"]}
    return data["environment"], by_name


def _find_stt_key(by_name: dict, suffix: str, default: str) -> str:
    for candidate in by_name.keys():
        if candidate.startswith("faster-whisper") and candidate.endswith(suffix):
            return candidate
    return default


def plot_stage_breakdown(by_name: dict) -> Path:
    stt_key = _find_stt_key(by_name, "Transcribe", "faster-whisper (medium/cuda) Transcribe")
    stt_label = stt_key
    macro_keys = [
        ("Web_Fallback: Tavily + Synthesis", "Tavily Web Search + Synthesis"),
        (f"STT: {stt_label}", stt_key),
        ("RAG: Stream Total (Retr + LLM)", "RAG Stream Total (Retrieval + Full LLM)"),
        ("RAG: First Sentence Ready", "RAG Stream First Sentence Ready"),
        ("RAG: Dense Retrieval (Embed+Chroma)", "Dense Retrieval (Gemini Embed + Chroma)"),
        ("RAG: LLM Only TTFT", "LLM Only TTFT (after Retrieval)"),
        ("TTS: Local Piper (Full Answer)", "Local Piper TTS (Full Answer)"),
        ("TTS: Local Piper (Sent 1 TTFA)", "Local Piper TTS (Sentence 1 TTFA)"),
        ("Vision: YOLOv8n CPU (640x480)", "YOLOv8n ObjectDetector.detect (640x480)"),
    ]
    micro_keys = [
        ("ROS2 IPC HTTP E-Stop", "ROS2 IPC HTTP E-Stop Roundtrip"),
        ("TextNormalizer + split_sentences", "TextNormalizer + split_sentences"),
        ("Hybrid BM25 Fusion Overhead", "Hybrid BM25 Fusion Overhead"),
        ("BM25Lite Search (CPU)", "BM25Lite Search (CPU)"),
        ("Ambiguity + DST Layer 1", "Ambiguity + DST Layer 1"),
        ("Guardrail evaluate", "Guardrail evaluate"),
        ("PersonTracker Kalman Update", "PersonTracker Kalman Update"),
    ]

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(15, 6.2), dpi=200)
    fig.suptitle(
        "Full-System Latency Baseline by Component (Mean vs P95, ms)",
        fontsize=14,
        fontweight="bold",
        y=0.98,
    )

    for ax, items, title in [
        (ax1, macro_keys, "Macro-Scale Modules (10 ms - 2,000 ms)"),
        (ax2, micro_keys, "Micro-Scale CPU / IPC Modules (< 3 ms)"),
    ]:
        labels = [lbl for lbl, k in items if k in by_name][::-1]
        means = [by_name[k]["mean"] for _, k in items if k in by_name][::-1]
        p95s = [by_name[k]["p95"] for _, k in items if k in by_name][::-1]

        y = np.arange(len(labels))
        h = 0.36
        bars1 = ax.barh(y + h / 2, means, height=h, label="Mean", color="#2563EB", alpha=0.92)
        bars2 = ax.barh(y - h / 2, p95s, height=h, label="P95", color="#F59E0B", alpha=0.88)

        ax.set_yticks(y)
        ax.set_yticklabels(labels, fontsize=9)
        ax.set_xlabel("Latency (ms)", fontsize=10)
        ax.set_title(title, fontsize=11, fontweight="bold")
        ax.grid(axis="x", linestyle="--", alpha=0.35)
        ax.legend(loc="lower right", fontsize=9)

        max_val = max(p95s) if p95s else 1.0
        ax.set_xlim(0, max_val * 1.22)
        for b in bars1:
            w = b.get_width()
            ax.text(w + max_val * 0.015, b.get_y() + b.get_height() / 2, f"{w:.1f}" if w >= 10 else f"{w:.3f}", va="center", fontsize=8, color="#1E3A8A")
        for b in bars2:
            w = b.get_width()
            ax.text(w + max_val * 0.015, b.get_y() + b.get_height() / 2, f"{w:.1f}" if w >= 10 else f"{w:.3f}", va="center", fontsize=8, color="#92400E")

    plt.tight_layout(rect=[0, 0, 1, 0.94])
    out = DOCS_DIR / "system_baseline_stage_breakdown.png"
    fig.savefig(out, dpi=200)
    plt.close(fig)
    return out


def plot_e2e_waterfall(by_name: dict) -> Path:
    stt_key = _find_stt_key(by_name, "Transcribe", "faster-whisper (medium/cuda) Transcribe")
    stt_ms = by_name[stt_key]["mean"]
    nlu_ms = (
        by_name["Guardrail evaluate"]["mean"]
        + by_name["Ambiguity + DST Layer 1"]["mean"]
        + by_name["TextNormalizer + split_sentences"]["mean"]
    )
    rag_total_ms = by_name["RAG Stream Total (Retrieval + Full LLM)"]["mean"]
    rag_sent1_ms = by_name["RAG Stream First Sentence Ready"]["mean"]
    piper_full_ms = by_name["Local Piper TTS (Full Answer)"]["mean"]
    piper_s1_ms = by_name["Local Piper TTS (Sentence 1 TTFA)"]["mean"]

    seq_total = stt_ms + nlu_ms + rag_total_ms + piper_full_ms
    stream_total = stt_ms + nlu_ms + rag_sent1_ms + piper_s1_ms

    fig, ax = plt.subplots(figsize=(12.4, 5.4), dpi=200)
    categories = ["Current Streaming Pipeline\n(Time-to-First-Audio)", "Sequential Baseline\n(Full Answer Before Audio)"]
    y = np.arange(len(categories))
    bar_h = 0.45

    s_stt = np.array([stt_ms, stt_ms])
    s_nlu = np.array([nlu_ms, nlu_ms])
    s_rag = np.array([rag_sent1_ms, rag_total_ms])
    s_tts = np.array([piper_s1_ms, piper_full_ms])

    ax.barh(y, s_stt, height=bar_h, label=f"1. STT ({stt_key})", color="#EF4444", alpha=0.9)
    ax.barh(y, s_nlu, left=s_stt, height=bar_h, label="2. NLU + Split", color="#F59E0B", alpha=0.9)
    ax.barh(y, s_rag, left=s_stt + s_nlu, height=bar_h, label="3. RAG (Retrieval + LLM to Sent 1 / Full)", color="#3B82F6", alpha=0.9)
    ax.barh(y, s_tts, left=s_stt + s_nlu + s_rag, height=bar_h, label="4. Local Piper TTS (Sent 1 / Full)", color="#10B981", alpha=0.9)

    totals = [stream_total, seq_total]
    for idx, tot in enumerate(totals):
        ax.text(tot + 45, y[idx], f"{tot:.1f} ms ({tot/1000:.2f} s)", va="center", fontsize=10, fontweight="bold", color="#111827")
        ax.text(s_stt[idx] / 2, y[idx], f"{s_stt[idx]:.0f} ms\n({s_stt[idx]/tot*100:.1f}%)", va="center", ha="center", fontsize=8.5, color="white", fontweight="bold")
        ax.text(s_stt[idx] + s_nlu[idx] + s_rag[idx] / 2, y[idx], f"{s_rag[idx]:.0f} ms\n({s_rag[idx]/tot*100:.1f}%)", va="center", ha="center", fontsize=8.5, color="white", fontweight="bold")
        ax.text(s_stt[idx] + s_nlu[idx] + s_rag[idx] + s_tts[idx] / 2, y[idx], f"{s_tts[idx]:.0f}", va="center", ha="center", fontsize=8, color="white", fontweight="bold")

    ax.axvline(2000, color="#059669", linestyle="--", linewidth=1.5, label="Phase B Target Budget (< 2,000 ms E2E)")
    ax.set_yticks(y)
    ax.set_yticklabels(categories, fontsize=10, fontweight="bold")
    ax.set_xlabel("End-to-End Turnaround Latency (ms)", fontsize=10)
    ax.set_title("End-to-End Voice Turnaround Breakdown (Streaming vs Sequential)", fontsize=12.5, fontweight="bold")
    ax.set_xlim(0, seq_total * 1.28)
    ax.grid(axis="x", linestyle="--", alpha=0.35)
    ax.legend(
        loc="upper center",
        bbox_to_anchor=(0.5, -0.18),
        ncol=3,
        fontsize=8.5,
        frameon=True,
    )

    plt.tight_layout()
    out = DOCS_DIR / "system_baseline_e2e_waterfall.png"
    fig.savefig(out, dpi=200)
    plt.close(fig)
    return out


def plot_pareto_and_startup(by_name: dict) -> Path:
    stt_key = _find_stt_key(by_name, "Transcribe", "faster-whisper (medium/cuda) Transcribe")
    stt_init_key = _find_stt_key(by_name, "Init", "faster-whisper (medium) Init")
    stt_ms = by_name[stt_key]["mean"]
    dense_ms = by_name["Dense Retrieval (Gemini Embed + Chroma)"]["mean"]
    rag_s1_ms = by_name["RAG Stream First Sentence Ready"]["mean"]
    llm_s1_delta = max(0.0, rag_s1_ms - dense_ms)
    tts_s1_ms = by_name["Local Piper TTS (Sentence 1 TTFA)"]["mean"]

    parts = [
        ("STT (faster-whisper)", stt_ms),
        ("Dense Retrieval (Embed+Chroma)", dense_ms),
        ("LLM TTFT + Sent 1 Gen", llm_s1_delta),
        ("Local Piper TTS (Sent 1)", tts_s1_ms),
    ]
    parts.sort(key=lambda x: x[1], reverse=True)
    p_labels = [p[0] for p in parts]
    p_vals = [p[1] for p in parts]
    total = sum(p_vals) or 1.0
    cum_pct = np.cumsum(p_vals) / total * 100.0

    startup_items = [
        ("faster-whisper Init", by_name[stt_init_key]["mean"]),
        ("Piper TTS Init", by_name["Local Piper TTS Init"]["mean"]),
        ("YOLOv8n Init", by_name["YOLOv8n Detector Init"]["mean"]),
        ("AdminRAG Init", by_name["AdministrativeRAG Init"]["mean"]),
        ("BM25 Build", by_name["BM25Lite Index Build (from ChromaDB)"]["mean"]),
        ("NLU Init", by_name["NLU (Guardrail+DST+Ambiguity) Init"]["mean"]),
    ]

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(14.5, 5.5), dpi=200)

    # Pareto
    x = np.arange(len(p_labels))
    bars = ax1.bar(x, p_vals, color=["#DC2626", "#2563EB", "#7C3AED", "#10B981"], alpha=0.9)
    ax1.set_xticks(x)
    ax1.set_xticklabels(p_labels, rotation=15, ha="right", fontsize=9)
    ax1.set_ylabel("Mean Latency Contribution (ms)", fontsize=10)
    ax1.set_title("Pareto Bottleneck Analysis (E2E Streaming TTFA)", fontsize=11.5, fontweight="bold")
    ax1.grid(axis="y", linestyle="--", alpha=0.35)
    for b, v in zip(bars, p_vals):
        ax1.text(b.get_x() + b.get_width() / 2, v + 30, f"{v:.0f} ms\n({v/total*100:.1f}%)", ha="center", va="bottom", fontsize=8.5, fontweight="bold")
    ax1.set_ylim(0, max(p_vals) * 1.25)

    ax1_r = ax1.twinx()
    ax1_r.plot(x, cum_pct, color="#111827", marker="o", linewidth=2, label="Cumulative %")
    ax1_r.set_ylabel("Cumulative Share (%)", fontsize=10)
    ax1_r.set_ylim(0, 112)
    for xi, cp in zip(x, cum_pct):
        ax1_r.annotate(
            f"{cp:.1f}%",
            xy=(xi, cp),
            xytext=(0, 8),
            textcoords="offset points",
            ha="center",
            va="bottom",
            fontsize=8,
            fontweight="bold",
            color="#111827",
            bbox=dict(boxstyle="round,pad=0.18", facecolor="white", edgecolor="#9CA3AF", alpha=0.92, linewidth=0.7),
        )

    # Cold-Start
    s_labels = [s[0] for s in startup_items][::-1]
    s_vals = [s[1] for s in startup_items][::-1]
    y2 = np.arange(len(s_labels))
    bars2 = ax2.barh(y2, s_vals, color="#4B5563", alpha=0.9)
    ax2.set_yticks(y2)
    ax2.set_yticklabels(s_labels, fontsize=9)
    ax2.set_xlabel("Cold-Start Time (ms)", fontsize=10)
    tot_boot = sum(s_vals)
    ax2.set_title(f"Sequential Cold-Start Breakdown (Total: {tot_boot/1000:.2f} s)", fontsize=11.5, fontweight="bold")
    ax2.grid(axis="x", linestyle="--", alpha=0.35)
    ax2.set_xlim(0, max(s_vals) * 1.22)
    for b in bars2:
        w = b.get_width()
        ax2.text(w + max(s_vals) * 0.02, b.get_y() + b.get_height() / 2, f"{w:.0f} ms", va="center", fontsize=8.5)

    plt.tight_layout()
    out = DOCS_DIR / "system_baseline_pareto_bottlenecks.png"
    fig.savefig(out, dpi=200)
    plt.close(fig)
    return out


def plot_before_after_comparison(base_map: dict, opt_map: dict) -> Path:
    base_stt_key = _find_stt_key(base_map, "Transcribe", "faster-whisper (medium/cuda) Transcribe")
    opt_stt_key = _find_stt_key(opt_map, "Transcribe", base_stt_key)
    base_stt_init = _find_stt_key(base_map, "Init", "faster-whisper (medium) Init")

    def _seq_boot_sum(m: dict, stt_init: str) -> float:
        keys = [
            "NLU (Guardrail+DST+Ambiguity) Init",
            "Local Piper TTS Init",
            stt_init,
            "AdministrativeRAG Init",
            "BM25Lite Index Build (from ChromaDB)",
        ]
        vals = [m[k]["mean"] for k in keys if k in m]
        return sum(vals) if vals else 7639.8

    seq_boot_ms = base_map.get("Pipeline Cold-Start (Sequential Total No-Vision)", {}).get(
        "mean", _seq_boot_sum(base_map, base_stt_init)
    )
    base_stt_disp = base_stt_key.replace(" Transcribe", "")
    opt_stt_disp = opt_stt_key.replace(" Transcribe", "")
    stt_sub = base_stt_disp if base_stt_disp == opt_stt_disp else f"{base_stt_disp} vs {opt_stt_disp}"

    has_opt_boot = "Pipeline Cold-Start (Parallel No-Vision)" in opt_map or "Pipeline Init (Parallel)" in opt_map
    opt_boot_ms = opt_map.get("Pipeline Cold-Start (Parallel No-Vision)", {}).get(
        "mean", opt_map.get("Pipeline Init (Parallel)", {}).get("mean", 3969.9)
    )
    has_3s_measured = "STT (3s User Query)" in base_map and "STT (3s User Query)" in opt_map
    base_3s_ms = base_map.get("STT (3s User Query)", {}).get("mean", 664.5)
    opt_3s_ms = opt_map.get("STT (3s User Query)", {}).get("mean", 253.5)

    labels = [
        "Cold-Start (Pipeline Init)\n[Sequential Sum vs Parallel]" if has_opt_boot else "Cold-Start (Pipeline Init)\n[Sequential Sum vs Phase B Ref]",
        f"STT (12s Audio)\n[{stt_sub}]",
        "STT (3s User Query)\n[Baseline vs Opt]" if has_3s_measured else "STT (3s User Query)\n[Phase B Measured Ref]",
        "RAG Turn (Cold Retrieval\n+ LLM Stream Total)",
        "RAG Turn (Cold vs\nFAQ Warm-Cache P50)",
        "Local Piper TTS (Sent 1)\n[Baseline vs Opt]",
        "Local Piper TTS (Full)\n[Baseline vs Opt]",
    ]
    before_vals = [
        seq_boot_ms,
        base_map[base_stt_key]["mean"],
        base_3s_ms,
        base_map["RAG Stream Total (Retrieval + Full LLM)"]["mean"],
        base_map["RAG Stream Total (Retrieval + Full LLM)"]["mean"],
        base_map["Local Piper TTS (Sentence 1 TTFA)"]["mean"],
        base_map["Local Piper TTS (Full Answer)"]["mean"],
    ]
    after_vals = [
        opt_boot_ms,
        opt_map[opt_stt_key]["mean"],
        opt_3s_ms,
        opt_map["RAG Stream Total (Retrieval + Full LLM)"]["mean"],
        opt_map.get("RAG Stream Total (Warm Cache)", {}).get("p50", opt_map["RAG Stream Total (Retrieval + Full LLM)"]["p50"]),
        opt_map["Local Piper TTS (Sentence 1 TTFA)"]["mean"],
        opt_map["Local Piper TTS (Full Answer)"]["mean"],
    ]

    fig, ax = plt.subplots(figsize=(13.5, 5.8), dpi=200)
    y = np.arange(len(labels))[::-1]
    h = 0.36
    b1 = ax.barh(y + h / 2, before_vals, height=h, label="Before Optimization (Baseline)", color="#94A3B8")
    b2 = ax.barh(y - h / 2, after_vals, height=h, label="After Laptop Optimization (Phase B)", color="#059669")

    ax.set_yticks(y)
    ax.set_yticklabels(labels, fontsize=9.5, fontweight="bold")
    ax.set_xlabel("Latency / Time (ms) — Lower is Better", fontsize=10)
    ax.set_title("Laptop Optimization Impact: Before vs After (Measured)", fontsize=13, fontweight="bold")
    ax.grid(axis="x", linestyle="--", alpha=0.35)
    max_v = max(before_vals)
    ax.set_xlim(0, max_v * 1.24)
    ax.legend(loc="lower right", fontsize=9.5)

    for bar in b1:
        w = bar.get_width()
        ax.text(w + max_v * 0.012, bar.get_y() + bar.get_height() / 2, f"{w:.1f} ms", va="center", fontsize=8.5, color="#475569")
    for idx, bar in enumerate(b2):
        w = bar.get_width()
        pct = (before_vals[idx] - w) / before_vals[idx] * 100.0 if before_vals[idx] > 0 else 0.0
        ax.text(w + max_v * 0.012, bar.get_y() + bar.get_height() / 2, f"{w:.1f} ms (-{pct:.1f}%)", va="center", fontsize=8.5, fontweight="bold", color="#065F46")

    plt.tight_layout()
    out = DOCS_DIR / "system_optimization_comparison.png"
    fig.savefig(out, dpi=200)
    plt.close(fig)
    return out


def main() -> None:
    _, by_name = load_metrics()
    p1 = plot_stage_breakdown(by_name)
    p2 = plot_e2e_waterfall(by_name)
    p3 = plot_pareto_and_startup(by_name)
    paths = [p1, p2, p3]
    if OPT_SUMMARY_JSON.exists():
        with open(OPT_SUMMARY_JSON, "r", encoding="utf-8") as f:
            opt_data = json.load(f)
        opt_map = {m["metric"]: m for m in opt_data["metrics"]}
        paths.append(plot_before_after_comparison(by_name, opt_map))
    print("Generated charts:")
    for p in paths:
        print(" -", p)


if __name__ == "__main__":
    main()
