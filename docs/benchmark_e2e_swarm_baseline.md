# Swarm E2E + Accuracy Benchmark Report (`full`)

- **Timestamp:** `2026-12-03 10:38:59`
- **Whisper:** `medium` (`cuda` / `float16`)
- **LLM / Embedding:** `gemini-flash-lite-latest` / `models/gemini-embedding-001`
- **TTS Engine:** `local`
- **Accuracy Gate:** `PASS`

## Metrics Summary

| Category | Metric | n | Mean | P50 | P95 | Unit |
| :--- | :--- | ---: | ---: | ---: | ---: | :--- |
| Startup | VoiceAgentPipeline Init (vision=False) | 1 | 4224.065 | 4224.065 | 4224.065 | ms |
| Startup | VoiceAgentPipeline Init + Warmup Settled (vision=False) | 1 | 5922.764 | 5922.764 | 5922.764 | ms |
| Local_NLU | Guardrail Classification Accuracy | 1 | 100.0 | 100.0 | 100.0 | % |
| Local_NLU | Ambiguity L1 Accuracy | 1 | 100.0 | 100.0 | 100.0 | % |
| Local_NLU | Guardrail evaluate | 30 | 0.026 | 0.026 | 0.044 | ms |
| Local_NLU | Ambiguity + DST Layer 1 | 30 | 0.013 | 0.011 | 0.022 | ms |
| Local_NLU | TextNormalizer + split_sentences | 30 | 0.27 | 0.271 | 0.32 | ms |
| Local_NLU | BM25Lite Search (CPU) | 30 | 0.154 | 0.145 | 0.254 | ms |
| Vision_IPC | PersonTracker Kalman Update | 30 | 0.008 | 0.006 | 0.02 | ms |
| Vision_IPC | PersonTracker ID Stability | 1 | 100.0 | 100.0 | 100.0 | % |
| STT | STT All Fixtures Transcribe | 14 | 636.819 | 616.0 | 818.19 | ms |
| STT | STT Real-Time Factor (RTF) | 14 | 0.414 | 0.279 | 0.939 | ratio |
| STT | STT Admin Query (5.2s MP3) | 2 | 818.394 | 818.394 | 819.008 | ms |
| STT | STT Short Command (bench_audio) | 12 | 606.557 | 597.02 | 719.986 | ms |
| STT_Accuracy | STT Core-6 Non-Empty Rate | 1 | 100.0 | 100.0 | 100.0 | % |
| STT_Accuracy | STT Core-6 Keyword Hit Rate | 1 | 92.86 | 92.86 | 92.86 | % |
| STT_Accuracy | STT Core-6 Micro CER | 1 | 1.14 | 1.14 | 1.14 | % |
| STT_Accuracy | STT Core-6 Mean CER | 1 | 2.22 | 2.22 | 2.22 | % |
| STT_Accuracy | STT All-7 Non-Empty Rate | 1 | 85.71 | 85.71 | 85.71 | % |
| STT_Accuracy | STT All-7 Keyword Hit Rate | 1 | 81.25 | 81.25 | 81.25 | % |
| STT_Accuracy | STT All-7 Micro CER | 1 | 9.9 | 9.9 | 9.9 | % |
| STT_Accuracy | STT All-7 Mean CER | 1 | 16.19 | 16.19 | 16.19 | % |
| TTS | Local Piper Cold-Miss (Sentence 1 TTFA) | 5 | 166.182 | 164.147 | 177.169 | ms |
| TTS | Local Piper Cold-Miss (Full Answer) | 5 | 409.549 | 411.282 | 463.659 | ms |
| TTS | Local Piper Warm-Cache (Sentence 1 TTFA) | 5 | 8.788 | 8.776 | 9.309 | ms |
| TTS_Accuracy | TTS Piper Valid WAV Rate | 1 | 100.0 | 100.0 | 100.0 | % |
| RAG | Dense Retrieval Cold-Miss (Embed + Chroma) | 8 | 407.446 | 408.692 | 424.531 | ms |
| RAG | Hybrid BM25 Fusion Overhead | 8 | 0.248 | 0.275 | 0.311 | ms |
| RAG | RAG Cold-Miss Retrieval (inside query_stream) | 8 | 409.499 | 408.614 | 426.23 | ms |
| RAG | RAG Stream Cold-Miss TTFT | 8 | 967.328 | 938.221 | 1206.313 | ms |
| RAG | LLM Only Cold-Miss TTFT | 8 | 557.83 | 519.231 | 798.344 | ms |
| RAG | RAG Stream Cold-Miss First Sentence Ready | 8 | 1083.926 | 1074.526 | 1311.313 | ms |
| RAG | RAG Stream Cold-Miss Total | 8 | 1215.768 | 1188.27 | 1452.755 | ms |
| RAG_Quality | RAG Answer Length (chars) | 8 | 248.625 | 258.0 | 349.4 | chars |
| RAG_Quality | RAG Answer Sentence Count | 8 | 2.375 | 2.0 | 3.0 | sentences |
| RAG | RAG Stream Warm-Cache First Sentence Ready | 8 | 76.091 | 0.249 | 394.63 | ms |
| RAG | RAG Stream Warm-Cache Total | 8 | 76.295 | 0.291 | 395.503 | ms |
| RAG_Accuracy | RAG Source File Hit Rate | 1 | 100.0 | 100.0 | 100.0 | % |
| RAG_Accuracy | RAG Legal Citation Hit Rate | 1 | 100.0 | 100.0 | 100.0 | % |
| RAG_Accuracy | RAG Legal Grounding Hit Rate | 1 | 100.0 | 100.0 | 100.0 | % |
| E2E_Cold | E2E Cold-Miss STT | 6 | 1100.778 | 933.454 | 1776.238 | ms |
| E2E_Cold | E2E Cold-Miss Text-to-First-Audio (NLU+RAG+TTS_S1) | 6 | 1695.468 | 1647.913 | 2005.465 | ms |
| E2E_Cold | E2E Cold-Miss Voice-to-First-Audio (TTFA) | 6 | 2796.246 | 2562.599 | 3651.557 | ms |
| E2E_Cold | E2E Cold-Miss Total Turn | 6 | 3420.363 | 3059.941 | 4689.472 | ms |
| E2E_Warm | E2E Warm-Cache STT | 6 | 788.077 | 758.43 | 1089.958 | ms |
| E2E_Warm | E2E Warm-Cache Text-to-First-Audio (NLU+RAG+TTS_S1) | 6 | 346.766 | 355.394 | 553.644 | ms |
| E2E_Warm | E2E Warm-Cache Voice-to-First-Audio (TTFA) | 6 | 1134.843 | 1141.796 | 1402.736 | ms |
| E2E_Warm | E2E Warm-Cache Total Turn | 6 | 1648.458 | 1538.482 | 2362.864 | ms |
| E2E_Accuracy | E2E Cold-Miss Success Rate | 1 | 100.0 | 100.0 | 100.0 | % |
| E2E_Accuracy | E2E Warm-Cache Success Rate | 1 | 100.0 | 100.0 | 100.0 | % |

## Accuracy Gate

- **PASS** `Guardrail Accuracy`: `100.0%` (rule: `== 100.0`)
- **PASS** `Ambiguity L1 Accuracy`: `100.0%` (rule: `== 100.0`)
- **PASS** `Tracker ID Stability`: `100.0%` (rule: `== 100.0`)
- **PASS** `STT Core-6 Non-Empty Rate`: `100.0%` (rule: `== 100.0`)
- **PASS** `STT Core-6 Keyword Hit Rate`: `92.86%` (rule: `>= 90.0`)
- **PASS** `STT Core-6 Mean CER`: `2.22%` (rule: `<= 10.0`)
- **PASS** `TTS Piper Valid WAV Rate`: `100.0%` (rule: `== 100.0`)
- **PASS** `RAG Source Hit Rate`: `100.0%` (rule: `>= 87.5`)
- **PASS** `RAG Legal Grounding Hit Rate`: `100.0%` (rule: `>= 87.5`)
- **PASS** `E2E Cold-Miss Success Rate`: `100.0%` (rule: `== 100.0`)
- **PASS** `E2E Warm-Cache Success Rate`: `100.0%` (rule: `== 100.0`)
