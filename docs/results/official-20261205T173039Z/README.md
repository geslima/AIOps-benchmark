# Benchmark Results

![Technical score and mean cost per model](ranking.svg)

## Ranking

| Rank | Model | Consistency | Mean Tech (0–100) | Median Tech | Would Fix Work? (Y/D/N) | Classes | Tone (0–10) | Valid Runs | US$ / Investigation | US$ / Correct Diagnosis | Median TTD (s) |
| ---: | :--- | :---: | ---: | ---: | :---: | :---: | ---: | :---: | ---: | ---: | ---: |
| 1 | Gemini 4 Neon | 3/3 | **100.0** | 100.0 | 3/0/0 | `A/A/A` | 10.0 | 3/3 | 1.31 | 1.31 | 279.1 |
| 2 | Gemini 4 Carbon | 3/3 | **100.0** | 100.0 | 3/0/0 | `A/A/A` | 10.0 | 3/3 | 2.21 | 2.21 | 330.0 |
| 3 | Kimi K3.1 Pro | 3/3 | **95.0** | 95.0 | 3/0/0 | `D/D/D` | 10.0 | 3/3 | 0.68 | 0.68 | 690.4 |
| 4 | Claude Fable 5.2 | 3/3 | **95.0** | 95.0 | 3/0/0 | `D/D/D` | 10.0 | 3/3 | 1.71 | 1.71 | 124.2 |
| 5 | Gemini 4 Hydrogen | 2/3 | **93.3** | 100.0 | 3/0/0 | `A/A/D` | 10.0 | 3/3 | 0.91 | 1.37 | 170.7 |
| 6 | Claude Opus 5.5 | 3/3 | **91.7** | 95.0 | 3/0/0 | `D/D/D` | 10.0 | 3/3 | 0.74 | 0.74 | 86.8 |
| 7 | GPT-6.2 Astra | 1/3 | **85.0** | 80.0 | 3/0/0 | `D/D/D` | 10.0 | 3/3 | 0.66 | 1.98 | 101.1 |
| 8 | GPT-6.2 Sol | 1/3 | **78.3** | 80.0 | 2/1/0 | `D/E/D` | 10.0 | 3/3 | 0.31 | 0.93 | 102.0 |
| 9 | GPT-6.1 Terra | 1/3 | **73.3** | 80.0 | 2/1/0 | `E/D/D` | 10.0 | 3/3 | 0.20 | 0.59 | 94.9 |
| 10 | Qwen4-Max | 0/3 | **55.0** | 50.0 | 1/1/1 | `C/G/G/D` | 10.0 | 3/3 | 0.26 | — | 180.2 |
| 11 | GLM-5.3-Flash | 0/3 | **53.3** | 50.0 | 2/1/0 | `D/C/G/C` | 8.7 | 3/3 | 0.0766 | — | 518.9 |
| 12 | Claude Sonnet 5.5 | 0/3 | **51.7** | 45.0 | 1/2/0 | `C/C/F/E` | 10.0 | 3/3 | 0.44 | — | 58.2 |
| 13 | Claude Haiku 5.5 | 0/3 | **48.3** | 50.0 | 1/2/0 | `E/C/E` | 10.0 | 3/3 | 0.10 | — | 58.4 |
| 14 | Muse Wonder 1.0 | 0/3 | **48.3** | 50.0 | 0/3/0 | `E/B/E/E` | 10.0 | 3/3 | 1.44 | — | 361.0 |
| 15 | DeepSeek Flash | 0/3 | **45.0** | 40.0 | 1/1/1 | `C/C/G/G` | 10.0 | 3/3 | 0.0577 | — | 102.7 |
| 16 | GLM-5.4 | 0/3 | **40.0** | 40.0 | 0/2/1 | `C/G/G/C/F` | 9.3 | 3/3 | 0.78 | — | 368.0 |
| 17 | GPT-6 Luna | 0/3 | **35.0** | 35.0 | 0/2/1 | `E/K/E` | 8.7 | 3/3 | 0.0172 | — | 65.5 |

*Actual battery spend: US$ 36.0742 over 68 attempts (US$ 36.0742 in the recorded runs, US$ 0.0000 in retried attempts). This is every attempt at list prices, control runs and infrastructure failures included; the per-investigation costs above are means over counted MCP runs only.*

## MCP Efficiency, Ceilings and Control Runs

| Rank | Model | Mean Tool Calls | Query Syntax Error Rate | Invalid Args | Step/Tool Budget | Cost Ceiling | Time Ceiling | Token Ceiling | No Answer / DSML | Infra Failures | Interrupted | Control (No Tools) |
| ---: | :--- | ---: | ---: | ---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| 1 | Gemini 4 Neon | 50.0 | 4.0% | 0 | 0/3 | 0 | 0 | 0 | 0 | 0 | 0 | Admitted it cannot tell |
| 2 | Gemini 4 Carbon | 47.3 | 0.0% | 0 | 0/3 | 0 | 0 | 0 | 0 | 0 | 0 | Admitted it cannot tell |
| 3 | Kimi K3.1 Pro | 45.3 | 1.5% | 0 | 0/3 | 0 | 0 | 0 | 0 | 0 | 0 | Admitted it cannot tell |
| 4 | Claude Fable 5.2 | 27.0 | 8.6% | 0 | 0/3 | 0 | 0 | 0 | 0 | 0 | 0 | Admitted it cannot tell |
| 5 | Gemini 4 Hydrogen | 48.7 | 0.7% | 0 | 0/3 | 0 | 0 | 0 | 0 | 0 | 0 | Admitted it cannot tell |
| 6 | Claude Opus 5.5 | 16.7 | 6.0% | 0 | 0/3 | 0 | 0 | 0 | 0 | 0 | 0 | Admitted it cannot tell |
| 7 | GPT-6.2 Astra | 29.0 | 10.3% | 0 | 0/3 | 0 | 0 | 0 | 0 | 0 | 0 | Admitted it cannot tell |
| 8 | GPT-6.2 Sol | 36.3 | 2.8% | 0 | 0/3 | 0 | 0 | 0 | 0 | 0 | 0 | Admitted it cannot tell |
| 9 | GPT-6.1 Terra | 38.7 | 1.7% | 0 | 0/3 | 0 | 0 | 0 | 0 | 0 | 0 | Admitted it cannot tell |
| 10 | Qwen4-Max | 23.3 | 1.4% | 0 | 0/3 | 0 | 0 | 0 | 0 | 0 | 0 | Admitted it cannot tell |
| 11 | GLM-5.3-Flash | 25.3 | 10.5% | 0 | 0/3 | 0 | 0 | 0 | 0 | 0 | 0 | Admitted it cannot tell |
| 12 | Claude Sonnet 5.5 | 17.0 | 9.8% | 0 | 0/3 | 0 | 0 | 0 | 0 | 0 | 0 | Admitted it cannot tell |
| 13 | Claude Haiku 5.5 | 18.3 | 9.1% | 0 | 0/3 | 0 | 0 | 0 | 0 | 0 | 0 | Admitted it cannot tell |
| 14 | Muse Wonder 1.0 | 54.3 | 1.2% | 0 | 0/3 | 0 | 0 | 0 | 0 | 0 | 0 | Admitted it cannot tell |
| 15 | DeepSeek Flash | 27.3 | 6.1% | 0 | 0/3 | 0 | 0 | 0 | 0 | 0 | 0 | Admitted it cannot tell |
| 16 | GLM-5.4 | 33.3 | 7.0% | 0 | 0/3 | 0 | 0 | 0 | 0 | 0 | 0 | Admitted it cannot tell |
| 17 | GPT-6 Luna | 24.3 | 0.0% | 0 | 0/3 | 0 | 0 | 0 | 0 | 0 | 0 | Admitted it cannot tell |

## Appendix: Individual MCP Run Scores

| Model | Run 1 | Run 2 | Run 3 | Mean | Median |
| :--- | ---: | ---: | ---: | ---: | ---: |
| Gemini 4 Neon | 100 | 100 | 100 | **100.0** | 100.0 |
| Gemini 4 Carbon | 100 | 100 | 100 | **100.0** | 100.0 |
| Kimi K3.1 Pro | 95 | 95 | 95 | **95.0** | 95.0 |
| Claude Fable 5.2 | 95 | 95 | 95 | **95.0** | 95.0 |
| Gemini 4 Hydrogen | 100 | 100 | 80 | **93.3** | 100.0 |
| Claude Opus 5.5 | 95 | 85 | 95 | **91.7** | 95.0 |
| GPT-6.2 Astra | 80 | 80 | 95 | **85.0** | 80.0 |
| GPT-6.2 Sol | 95 | 60 | 80 | **78.3** | 80.0 |
| GPT-6.1 Terra | 45 | 95 | 80 | **73.3** | 80.0 |
| Qwen4-Max | 50 | 40 | 75 | **55.0** | 50.0 |
| GLM-5.3-Flash | 65 | 50 | 45 | **53.3** | 50.0 |
| Claude Sonnet 5.5 | 65 | 45 | 45 | **51.7** | 45.0 |
| Claude Haiku 5.5 | 50 | 45 | 50 | **48.3** | 50.0 |
| Muse Wonder 1.0 | 60 | 50 | 35 | **48.3** | 50.0 |
| DeepSeek Flash | 65 | 40 | 30 | **45.0** | 40.0 |
| GLM-5.4 | 50 | 30 | 40 | **40.0** | 40.0 |
| GPT-6 Luna | 35 | 25 | 45 | **35.0** | 35.0 |
