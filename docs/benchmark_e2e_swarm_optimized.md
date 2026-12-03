# Swarm E2E + Accuracy Benchmark Report (`full`)

- **Timestamp:** `2026-12-03 11:41:50`
- **Whisper:** `small` (`cuda` / `float16`)
- **LLM / Embedding:** `gemini-flash-lite-latest` / `models/gemini-embedding-001`
- **TTS Engine:** `local`
- **Accuracy Gate:** `PASS`

## Metrics Summary

| Category | Metric | n | Mean | P50 | P95 | Unit |
| :--- | :--- | ---: | ---: | ---: | ---: | :--- |
| Startup | VoiceAgentPipeline Init (vision=False) | 1 | 2481.253 | 2481.253 | 2481.253 | ms |
| Startup | VoiceAgentPipeline Init + Warmup Settled (vision=False) | 1 | 3609.643 | 3609.643 | 3609.643 | ms |
| Local_NLU | Guardrail Classification Accuracy | 1 | 100.0 | 100.0 | 100.0 | % |
| Local_NLU | Ambiguity L1 Accuracy | 1 | 100.0 | 100.0 | 100.0 | % |
| Local_NLU | Guardrail evaluate | 30 | 0.023 | 0.024 | 0.038 | ms |
| Local_NLU | Ambiguity + DST Layer 1 | 30 | 0.012 | 0.01 | 0.019 | ms |
| Local_NLU | TextNormalizer + split_sentences | 30 | 0.237 | 0.241 | 0.275 | ms |
| Local_NLU | BM25Lite Search (CPU) | 30 | 0.192 | 0.171 | 0.331 | ms |
| Vision_IPC | PersonTracker Kalman Update | 30 | 0.009 | 0.007 | 0.019 | ms |
| Vision_IPC | PersonTracker ID Stability | 1 | 100.0 | 100.0 | 100.0 | % |
| STT | STT All Fixtures Transcribe | 14 | 241.944 | 239.863 | 338.282 | ms |
| STT | STT Real-Time Factor (RTF) | 14 | 0.144 | 0.118 | 0.235 | ratio |
| STT | STT Admin Query (5.2s MP3) | 2 | 338.521 | 338.521 | 339.237 | ms |
| STT | STT Short Command (bench_audio) | 12 | 225.848 | 234.695 | 258.197 | ms |
| STT_Accuracy | STT Core-6 Non-Empty Rate | 1 | 100.0 | 100.0 | 100.0 | % |
| STT_Accuracy | STT Core-6 Keyword Hit Rate | 1 | 100.0 | 100.0 | 100.0 | % |
| STT_Accuracy | STT Core-6 Micro CER | 1 | 0.0 | 0.0 | 0.0 | % |
| STT_Accuracy | STT Core-6 Mean CER | 1 | 0.0 | 0.0 | 0.0 | % |
| STT_Accuracy | STT All-7 Non-Empty Rate | 1 | 100.0 | 100.0 | 100.0 | % |
| STT_Accuracy | STT All-7 Keyword Hit Rate | 1 | 93.75 | 93.75 | 93.75 | % |
| STT_Accuracy | STT All-7 Micro CER | 1 | 1.04 | 1.04 | 1.04 | % |
| STT_Accuracy | STT All-7 Mean CER | 1 | 1.68 | 1.68 | 1.68 | % |
| TTS | Local Piper Cold-Miss (Sentence 1 TTFA) | 5 | 155.762 | 145.18 | 206.077 | ms |
| TTS | Local Piper Cold-Miss (Full Answer) | 5 | 403.956 | 396.958 | 462.736 | ms |
| TTS | Local Piper Warm-Cache (Sentence 1 TTFA) | 5 | 1.262 | 1.352 | 1.649 | ms |
| TTS_Accuracy | TTS Piper Valid WAV Rate | 1 | 100.0 | 100.0 | 100.0 | % |
| RAG | Dense Retrieval Cold-Miss (Embed + Chroma) | 8 | 530.151 | 451.067 | 873.971 | ms |
| RAG | Hybrid BM25 Fusion Overhead | 8 | 0.267 | 0.243 | 0.354 | ms |
| RAG | RAG Cold-Miss Retrieval (inside query_stream) | 8 | 49.089 | 0.603 | 253.07 | ms |
| RAG | RAG Stream Cold-Miss TTFT | 8 | 500.916 | 459.531 | 743.223 | ms |
| RAG | LLM Only Cold-Miss TTFT | 8 | 451.827 | 416.289 | 619.716 | ms |
| RAG | RAG Stream Cold-Miss First Sentence Ready | 8 | 634.613 | 593.409 | 874.183 | ms |
| RAG | RAG Stream Cold-Miss Total | 8 | 731.096 | 689.919 | 961.035 | ms |
| RAG_Quality | RAG Answer Length (chars) | 8 | 204.375 | 221.0 | 249.85 | chars |
| RAG_Quality | RAG Answer Sentence Count | 8 | 2.5 | 2.5 | 3.0 | sentences |
| RAG | RAG Stream Warm-Cache First Sentence Ready | 8 | 0.442 | 0.428 | 0.539 | ms |
| RAG | RAG Stream Warm-Cache Total | 8 | 0.472 | 0.455 | 0.568 | ms |
| RAG_Accuracy | RAG Source File Hit Rate | 1 | 100.0 | 100.0 | 100.0 | % |
| RAG_Accuracy | RAG Legal Citation Hit Rate | 1 | 100.0 | 100.0 | 100.0 | % |
| RAG_Accuracy | RAG Legal Grounding Hit Rate | 1 | 100.0 | 100.0 | 100.0 | % |
| E2E_Cold | E2E Cold-Miss STT | 6 | 375.307 | 307.437 | 631.188 | ms |
| E2E_Cold | E2E Cold-Miss Text-to-First-Audio (NLU+RAG+TTS_S1) | 6 | 959.147 | 844.506 | 1414.949 | ms |
| E2E_Cold | E2E Cold-Miss Voice-to-First-Audio (TTFA) | 6 | 1334.454 | 1348.358 | 1792.26 | ms |
| E2E_Cold | E2E Cold-Miss Total Turn | 6 | 1815.333 | 1845.214 | 2330.488 | ms |
| E2E_Warm | E2E Warm-Cache STT | 6 | 253.403 | 237.852 | 328.641 | ms |
| E2E_Warm | E2E Warm-Cache Text-to-First-Audio (NLU+RAG+TTS_S1) | 6 | 117.193 | 133.206 | 156.223 | ms |
| E2E_Warm | E2E Warm-Cache Voice-to-First-Audio (TTFA) | 6 | 370.596 | 388.617 | 463.518 | ms |
| E2E_Warm | E2E Warm-Cache Total Turn | 6 | 614.473 | 590.134 | 928.705 | ms |
| E2E_Accuracy | E2E Cold-Miss Success Rate | 1 | 100.0 | 100.0 | 100.0 | % |
| E2E_Accuracy | E2E Warm-Cache Success Rate | 1 | 100.0 | 100.0 | 100.0 | % |

## Accuracy Gate

- **PASS** `Guardrail Accuracy`: `100.0%` (rule: `== 100.0`)
- **PASS** `Ambiguity L1 Accuracy`: `100.0%` (rule: `== 100.0`)
- **PASS** `Tracker ID Stability`: `100.0%` (rule: `== 100.0`)
- **PASS** `STT Core-6 Non-Empty Rate`: `100.0%` (rule: `== 100.0`)
- **PASS** `STT Core-6 Keyword Hit Rate`: `100.0%` (rule: `>= 90.0`)
- **PASS** `STT Core-6 Mean CER`: `0.0%` (rule: `<= 10.0`)
- **PASS** `TTS Piper Valid WAV Rate`: `100.0%` (rule: `== 100.0`)
- **PASS** `RAG Source Hit Rate`: `100.0%` (rule: `>= 87.5`)
- **PASS** `RAG Legal Grounding Hit Rate`: `100.0%` (rule: `>= 87.5`)
- **PASS** `E2E Cold-Miss Success Rate`: `100.0%` (rule: `== 100.0`)
- **PASS** `E2E Warm-Cache Success Rate`: `100.0%` (rule: `== 100.0`)
