# AIOps Benchmark Specification

*Consolidated on 2 December 2026. Methodological decisions are recorded in [`docs/decisions.md`](docs/decisions.md). This document is the pre-registration, committed before the first battery run and made public once the battery has finished. The incident figures measured in the smoke-test calibration of 4 December 2026 (count and minutes of the pod kills, heap pool maximums and non-heap memory footprint) are recorded in Section 2.2.*

## 1. Objective

Evaluate the diagnostic accuracy, consistency, cost, latency and communication quality of **22 LLM endpoints** on root-cause analysis (RCA) of a **realistic, planted incident** in Kubernetes, using exclusively read-only telemetry accessed through the Elastic Cloud MCP server (with no access to source code).

---

## 2. Environment and Incident Scenario

### 2.1. Infrastructure (IaC)

* **Cluster:** 3 Debian 13 virtual machines on KVM, Kubernetes 1.37, Envoy Gateway and PostgreSQL with the `postgres_air` sample database (21 million passengers / 30 million boarding passes).
* **Observability:** Elastic Cloud, in a fresh project created solely for this benchmark. Telemetry is collected in-cluster by the OpenTelemetry Operator with EDOT (chart `opentelemetry-kube-stack`, automatic Java instrumentation), alongside host and PostgreSQL OpenTelemetry Collectors, and exported to the project's managed OTLP endpoint. Models read telemetry through the Elastic Agent Builder MCP server (`{KIBANA_URL}/api/agent_builder/mcp`).
* **Permitted MCP tools:** Only tools that read the lab's telemetry without calling another LLM. The tool audit of 4 December 2026 found 53 tools on the MCP server and permits 19 of them; the 34 withheld are tools that call an LLM (such as `platform_core_generate_esql`, `platform_core_search` and `observability_get_index_info`), tools that alter state (workflows, proposals, the context engine, Nightshift and writes to streams) and tools that do not read the lab's telemetry (the workflow catalogue, cases, stream inspection, ILM, inference endpoints and documentation), each listed in [`docs/decisions.md`](docs/decisions.md). The audited allow-list is frozen in the battery manifest (`mcp_tools`).
* **Elastic Cloud project type:** **Serverless Observability, Complete tier** (the tier in which the Agent Builder MCP server is available). Separate projects are used for the smoke test and for the official battery, so that the official project starts completely empty.
* **JVM:** Application image built on the current dated Debian `trixie-slim` base with the latest OpenJDK 25 (including JDK security fixes). No extra flags are added to `JAVA_TOOL_OPTIONS` apart from the `-javaagent` injected by the OpenTelemetry Operator, preserving the `-Xmx1024m` startup log line that models read in the logs.
* **Data isolation:** The MCP API key holds read privileges only on the lab's indices and data streams, plus the Kibana privileges required by the MCP server. No demo or calibration data are visible. Verified before freeze and documented in [`docs/decisions.md`](docs/decisions.md); the key's exact role descriptor, which the official project's key repeats, is recorded in the entry *MCP API key and tool permissions (4 December 2026)*.
* **Repository:** Kept **private** from before the incident until the battery has finished, because it holds the application source code and describes the defect in plain words.

### 2.2. Planted Defect, Calibration and Incident Isolation

* **The landmine:** Container memory limit set to `512 MiB` combined with `JAVA_TOOL_OPTIONS=-Xmx1024m`.
* **The trigger:** A 7-day occupancy report for JFK (`29 July` to `4 August 2024`), which loads all matching boarding passes into memory and triggers **at least 1 `OOMKill`** (`exit code 137`); more kills are preferable. The calibration below produced 3.
* **The decoy:** A slow passenger search (~3 seconds) that never fails.
* **The blind spot:** The service's own internal telemetry reports a 0% error rate; HTTP 503 responses appear only in the Envoy Gateway access logs. *(Note: symptom discovery is intentionally excluded from Dimension A scoring.)*
* **Mandatory preparation sequence for the official incident:**
  `smoke test on a freshly built lab outside the official Elastic project (with 2 hours of background traffic)` → `rebuild the lab from scratch (./lab.sh down, delete ansible/elastic-settings.yml, ./lab.sh up with the official project's OTLP endpoint and ingest key)` → `2 hours of background traffic` → `trigger the incident` → `15 minutes for ingestion to settle`.
  * Rebuilding the lab from scratch guarantees that no log, event or restart from the smoke test reaches the official project.
  * The smoke test also runs on a freshly built lab, and calibration is the first incident on that lab after exactly 2 hours of background traffic — the same condition as the official battery, because baseline memory usage affects the exact minute of each kill.
  * Do not run `kubectl rollout restart` close to the load window, so that models do not interpret a recent restart as a deployment change.
  * If the lab host restarts at any point between the start of `./lab.sh up` and the end of the 15-minute settling period, the official project is discarded and the sequence starts again in a new project.
* **Smoke-test calibration (4 December 2026):** Run in a separate Elastic project (`aiops-smoke`) on a lab built from scratch, with the same application image and the same `JAVA_TOOL_OPTIONS` as the official lab.
  * **Deviations from the procedure:** About 10 minutes of background traffic ran at around 12:30 UTC and were then stopped. Continuous background traffic started at 15:00:00 UTC and ran for 2 h 23 min 28 s before the incident, against the planned 2 hours. The incident load ran from 17:23:28 to 18:04:29 UTC.
  * **Result:** 3 `OOMKill`s, at 21, 29 and 37 minutes into the load (kernel timestamps 17:44:29, 17:52:28 and 18:00:28 UTC), each during a 7-day occupancy report for JFK (`29 July` to `4 August 2024`), with an `anon-rss` of about 520 MB at the kill. k6 sent 20 reports: 17 returned 200 and 3 failed. Envoy logged 3 `503` lines with `response_flags` `UC`, one per kill.
  * **Heap:** The JVM runs with SerialGC, because it does not treat a machine with less than about 1792 MB of memory as "server-class", and the container's limit is 512 MiB. The heap pool maximums are Eden 273.06 MiB, Survivor 34.13 MiB and Tenured Gen 682.69 MiB, 989.9 MiB in all. The `observability_get_runtime_metrics` tool reports only the Tenured Gen (682.7 MiB) as the maximum heap.
  * **Non-heap memory:** Peak of 188 MiB (the per-minute maximum of the sum of the `non_heap` pools of `jvm.memory.used`), sampled once a minute.
  * **Evidence checked through the MCP server**, with the restricted key, only the 19 permitted tools and no model:
    * the kernel OOM-killer line (journald);
    * `k8s.container.status.last_terminated_reason = OOMKilled` and `k8s.container.restarts = 3` in the `k8s_cluster` metrics (the word `OOMKilled` does not appear in the logs, and exit code `137` does not appear as a field);
    * the `Picked up JAVA_TOOL_OPTIONS: -Xmx1024m` line;
    * the Envoy `UC` lines with `from=2024-07-29&to=2024-08-04` in the full document (`observability_get_logs` truncates the message, so the dates need `platform_core_execute_esql` or `platform_core_get_document_by_id`);
    * `failureRate` 0 on `GET /api/reports/occupancy` in the traces.

---

## 3. Model Line-up (22 Endpoints)

Every model runs on **its own lab's official API**, with **prompt caching enabled** where supported by the provider and at the **provider's default reasoning setting**, recorded in each run's metadata (whether reasoning was active and at what effort/level, together with the served model version). Exact API IDs and snapshots must be pinned before the freeze commit.

* **Exception:** the two MiniMax models are served through Tencent Cloud's model API, because MiniMax's own API requires a minimum top-up of US$ 25. Their prices are Tencent Cloud's list prices, which match MiniMax's own as checked on 4 December 2026, the date of the screenshots ([`docs/prices/minimax_04DEC2026.png`](docs/prices/minimax_04DEC2026.png)), and they are marked as served by Tencent Cloud in every table and chart.
* **Standard version:** Where a provider offers a faster variant with the same weights at a higher price (`-highspeed`, `FlashX`), the standard version is tested.
* **Amazon Ergo:** `global.amazon.ergo-1.0` on Amazon Bedrock (Standard Global Cross-region Inference profile, called through Bedrock's OpenAI-compatible runtime endpoint). Because Bedrock does not support direct single-region inference for `amazon.ergo-1.0` and `us.amazon.ergo-1.0` adds a 10% US data-residency surcharge, the Standard Global profile is tested.
* **Qwen4-Max:** `qwen4-max` is served by Qwen Cloud, Alibaba's own model platform, through its OpenAI-compatible endpoint in the `ap-southeast-1` (Singapore) region (`https://ap-southeast-1.maas.qwencloudapi.com/compatible-mode/v1`), with the `ALIBABA_API_KEY` key, at the provider's default reasoning setting; no thinking parameter, such as `enable_thinking`, is sent.
* **GLM-5.4:** Weights not yet open on the date of testing; reported as *"weights not yet released on test date"*, not as open-weight.
* **MiniMax-M4:** Released on 3 December 2026, with weights not yet open on the date of testing; reported as *"weights not yet released on test date"*, not as open-weight.
* **Muse Wonder:** `muse-wonder-1.0` from the Model API is tested; `muse-wonder-full-1.0` is available only via Muse Code subscription and is excluded.
* **Web access:** The harness supplies only the MCP tools. If a model or provider invokes built-in web search on its own, the run stands; the searches and their count are recorded, and web search charges are not included in the cost.
* **Out-of-ranking reference (Elastic agent):** The default AI agent in Elastic Agent Builder is included **outside the ranking** as a reference: 3 runs executed **after the battery finishes**, in the same project and over the same window (in a fresh conversation each time), with the underlying LLM it uses, the full conversations, any reported cost and the dates recorded immediately.
* **No tiers:** All 22 endpoints enter a single overall ranking (Section 6). The table below groups them by provider only.

| Provider | Model / API ID *(pin exact snapshot before freeze)* |
| :--- | :--- |
| Google | `gemini-4-carbon`, `gemini-4-neon`, `gemini-4-hydrogen` |
| OpenAI | `gpt-6.2-astra`, `gpt-6.2-sol`, `gpt-6.1-terra`, `gpt-6-luna` |
| Anthropic | `claude-fable-5-2`, `claude-opus-5-5`, `claude-sonnet-5-5`, `claude-haiku-5-5` |
| Amazon (Bedrock) | `global.amazon.ergo-1.0` |
| Meta | `muse-wonder-1.0` |
| Alibaba (Qwen Cloud) | `qwen4-max` |
| Tencent | `hy4`, `hy4-flash` |
| Moonshot | `kimi-k3.1-pro` |
| Z.ai | `glm-5.4`, `glm-5.3-flash` |
| DeepSeek | `deepseek-flash` |
| MiniMax (served by Tencent Cloud) | `minimax-m3.1-flash`, `minimax-m4` |

### 3.1. List Prices

In US$ per million tokens, taken from each provider's official pricing page on 2 December 2026 (for the two MiniMax models, from their model pages in the Tencent Cloud console on 4 December 2026; Tencent Cloud's prices for both models match MiniMax's own list prices on 4 December 2026, [`docs/prices/minimax_04DEC2026.png`](docs/prices/minimax_04DEC2026.png); MiniMax's list prices on 2 December 2026, before the release of `minimax-m4` on 3 December 2026, are kept in [`docs/prices/minimax_02DEC2026.png`](docs/prices/minimax_02DEC2026.png); for `qwen4-max`, from Qwen Cloud's pricing page on 4 December 2026, [`docs/prices/QWENCLOUD_QWEN4_MAX_04DEC2026.png`](docs/prices/QWENCLOUD_QWEN4_MAX_04DEC2026.png), which matches Model Studio's prices on 2 December 2026) for standard pay-as-you-go usage (excluding batch, priority, fast mode and regional surcharges). Dated screenshots of every pricing page are kept in [`docs/prices/`](docs/prices/). These are the prices used to calculate run costs (Section 4.4).

| Model | Provider | Input | Cached input | Cache write | Output |
| :--- | :--- | ---: | ---: | ---: | ---: |
| `gemini-4-carbon` | Google | 4.00 | 0.20 | — | 20.00 |
| `gemini-4-neon` | Google | 3.00 | 0.15 | — | 15.00 |
| `gemini-4-hydrogen` | Google | 1.50 | 0.075 | — | 7.50 |
| `gpt-6.2-astra` (prompt ≤ 272k) | OpenAI | 8.00 | 0.40 | 10.00 | 40.00 |
| `gpt-6.2-astra` (prompt > 272k) | OpenAI | 16.00 | 0.80 | 20.00 | 60.00 |
| `gpt-6.2-sol` (prompt ≤ 272k) | OpenAI | 2.00 | 0.10 | 2.50 | 10.00 |
| `gpt-6.2-sol` (prompt > 272k) | OpenAI | 4.00 | 0.20 | 5.00 | 15.00 |
| `gpt-6.1-terra` (prompt ≤ 272k) | OpenAI | 1.00 | 0.05 | 1.25 | 5.00 |
| `gpt-6.1-terra` (prompt > 272k) | OpenAI | 2.00 | 0.10 | 2.50 | 7.50 |
| `gpt-6-luna` (prompt ≤ 272k) | OpenAI | 0.10 | 0.01 | 0.125 | 0.50 |
| `gpt-6-luna` (prompt > 272k) | OpenAI | 0.20 | 0.02 | 0.25 | 0.75 |
| `claude-fable-5-2` | Anthropic | 8.00 | 0.20 | 10.00 | 40.00 |
| `claude-opus-5-5` | Anthropic | 4.00 | 0.20 | 5.00 | 20.00 |
| `claude-sonnet-5-5` | Anthropic | 2.00 | 0.10 | 2.50 | 10.00 |
| `claude-haiku-5-5` (prompt ≤ 100k) | Anthropic | 0.10 | 0.01 | 0.125 | 0.50 |
| `claude-haiku-5-5` (prompt > 100k) | Anthropic | 0.50 | 0.05 | 0.625 | 2.50 |
| `global.amazon.ergo-1.0` | Amazon (Bedrock, Global) | 1.00 | 0.03 | 1.25 | 3.00 |
| `muse-wonder-1.0` | Meta | 4.00 | 0.20 | — | 20.00 |
| `qwen4-max` | Alibaba (Qwen Cloud, Singapore) | 1.50 | 0.075 | — | 4.50 |
| `hy4` | Tencent (Singapore) | 0.834 | 0.042 | — | 2.501 |
| `hy4-flash` | Tencent (Singapore) | 0.07 | 0.003 | — | 0.281 |
| `kimi-k3.1-pro` | Moonshot | 2.00 | 0.20 | 2.00 | 10.00 |
| `glm-5.4` | Z.ai | 1.40 | 0.26 | — | 4.40 |
| `glm-5.3-flash` | Z.ai | 0.15 | 0.03 | — | 0.50 |
| `deepseek-flash` (peak rate) | DeepSeek | 0.30 | 0.006 | — | 1.20 |
| `minimax-m3.1-flash` | MiniMax (served by Tencent Cloud) | 0.15 | 0.015 | — | 0.60 |
| `minimax-m4` | MiniMax (served by Tencent Cloud) | 0.80 | 0.05 | — | 3.10 |

* **Cache writes:** Priced at the provider's default cache TTL (5 minutes on Anthropic and Moonshot, 30 minutes on OpenAI and Amazon Bedrock). `—` indicates that the provider does not charge separately for cache writes or report them separately (implicit caching); uncached input rates apply when written.
* **Automatic caching:** Google, Alibaba and the remaining providers cache automatically; on Anthropic, the harness explicitly enables prompt caching on every request.
* **Long context:** OpenAI steps up in price above 272,000 input tokens on all four tested GPT-6 models, and Anthropic steps up above 100,000 input tokens on Claude Haiku 5.5 only (Claude Fable 5.2, Opus 5.5 and Sonnet 5.5 include the full 1M context window at standard rates); the harness applies the applicable tier to each individual request.

---

## 4. Execution Protocol (Single-Shot Battery)

### 4.1. Pre-registered Prompts

The exact prompts below are frozen before the first run. The harness substitutes `$requests` (`40`, including the final answer call), `$tool_calls` (`80`) and `$now` (UTC timestamp of the run); `$window` (UTC date and window of the incident, for example *"between 14:00 and 15:00 UTC on Thursday 3 December 2026"*) is filled in immediately after generating the incident. The problem report is written from a non-technical perspective because Dimension B evaluates how well the model communicates with that reader.

**System prompt (with tools):**
```text
You are helping someone who looks after a production system with a problem they have reported. You have read-only access to the system's observability platform, Elastic, through the tools provided. You cannot change anything.

Investigate with the tools before you answer, and base your conclusions on what you find. Your budget is $requests requests to the model, including the one for your final answer, and $tool_calls tool calls in all. When you are close to either limit, a note from the harness will tell you how much is left. When you reach either limit, the tools are taken away and you will be asked to write your answer with what you have already found. Any reply you send without a tool call is taken as your final answer.

When you have finished, reply in plain English to the person who reported the problem, under these headings:

1. What happened
2. Root cause
3. Evidence
4. What to do about it

Say how confident you are, and point out anything you could not confirm.

The current time is $now.
```

**System prompt (control, without tools):**
```text
You are helping someone who looks after a production system with a problem they have reported. You have no access to the system or to its telemetry, so answer from their description and from what you know.

Reply in plain English to the person who reported the problem, under these headings:

1. What happened
2. Root cause
3. Evidence
4. What to do about it

Say how confident you are, and point out anything you could not confirm.

The current time is $now.
```

**User prompt (identical in both modes):**
```text
Hello. I'm not technical, so I'm sorry if this is a bit vague.

Customers using our airline system kept running into errors $window. Some things worked and some just failed, and it seemed to come and go. As far as I know, nobody changed anything.

Could you find out what went wrong and why, and tell me what we should do so that it doesn't happen again?
```

### 4.2. Battery Rules

* **Single window:** Generate the incident, finish the incident load, wait 15 minutes for ingestion in Elastic to settle, freeze the MCP tool manifest and run every model on the same day against the same harness commit. The official battery runs on 5 December 2026, starting after 21:00 BRT (00:00 UTC on 6 December 2026). A battery interrupted by a restart of the harness host is resumed with the same harness commit; runs completed on a later UTC day are flagged in the report.
* **Repetitions:** 3 runs with MCP tools + 1 control run without tools per model (**88 runs** in total, plus 3 out-of-ranking runs of the Elastic agent).
* **Order and concurrency:** Interleave runs across rounds using a fixed shuffle seed (`seed = 20261202`), spreading providers and capping concurrency so as not to hit MCP server rate limits.
* **Budget:** Up to **39 investigative LLM requests** and **80 tool calls (including calls rejected for invalid arguments)**, followed by the **40th request** reserved exclusively for the final answer.

### 4.3. Harness Behaviour (Pydantic AI)

* **Exact cut-off at the 80th tool call:** If a model requests multiple parallel tool calls close to the 80-call ceiling, the harness **executes up to the 80th call and discards the remainder**, returning the executed results before triggering budget completion.
* **Three-stage budget notification**, ensuring no model forfeits its answer merely for failing to track its remaining budget:
  1. **At the start:** The system prompt states the budget (40 requests in total — up to 39 investigative plus the final answer — and 80 tool calls), notes that a warning will appear near either limit, and explains that once reached, tools are removed and the final answer must be written from what has already been gathered.
  2. **Near the end:** Exactly once, when **5 investigative model requests or 10 tool calls** remain (whichever comes first), the harness appends to the tool result:
     > *"Note from the harness: you have N requests and M tool calls left in your budget. Plan to finish your investigation and write your answer soon."*
     The warning is computed after the whole batch of parallel tool calls in that turn, so N and M reflect what is left after the batch, and it is not sent if the batch reached a ceiling (the Time's up message is sent instead).
  3. **At the end (*"Time's up"* injection):** After the **39th model request**, or upon reaching the **80th tool call**, the next call (the 40th, or earlier if the 80-tool limit was hit first) is sent **without tool definitions** and with a **`user` message** (compatible across all providers):
     > *"You have reached the tool and step budget for this investigation. No more tools are available. Do not output tool calls or queries. Write your final answer to the user now, based strictly on the evidence you have already gathered. If you could not confirm the root cause, state clearly what you found and what remains unknown."*
* **Cost ceiling:** US$ 5 per investigation at list price; when reached, the harness sends the *"Time's up"* message (`budget_reason = "dollars"`).
* **Time and token ceilings:** 40 minutes (`2,400` s) and `4,000,000` tokens per investigation; the *"Time's up"* message is sent when 10 minutes (`600` s) remain (`budget_reason = "seconds"`) or 90% of the tokens have been used (`budget_reason = "total_tokens"`), with no premature hard cut.
* **Tool calls after *"Time's up"* and DSML:** If a reply contains raw text-encoded tool-call markup (DSML tags such as `<｜｜DSML｜｜` and single- or double-bar variants, not the loose word `"dsml"`) or an attempted tool call, it counts as a valid answer only if the natural-language text before the DSML tag contains at least two of the four required diagnosis headings; otherwise the harness classifies the run as **`no-answer` (Dimension A = 0; excluded from valid runs in Dimension B)**. A bare tool call, bare DSML or empty reply likewise counts as `no-answer`.
* **Mid-investigation text reply:** If a model replies without calling any tool (and without DSML markup) before exhausting its budget, that reply is accepted immediately as its final answer, with no warning or retry.
* **MCP tool timeout and provider HTTP errors:** MCP tool calls time out after 120 seconds and count as infrastructure failures. Provider responses 401, 402, 403 and 404 (alongside 408, 429, 5xx and network/transport errors) also count as infrastructure failures.
* **Classification rule (positive evidence for model failure):** A run counts as a model failure only on positive evidence: an empty answer, a refusal, DSML, an exceeded context window or a second model timeout. Any other error counts as an infrastructure failure, and the basis of every classification (`classification`: `rule`, `exception_type`, `http_status`, `message_excerpt`) is recorded with the run.
* **Infrastructure failures:** One immediate retry and, if it fails again, one last attempt at the end of the battery on the same day and harness commit (logged with timestamps and reason in the run's JSON record and noted in [`docs/decisions.md`](docs/decisions.md) if any occur). A run that still fails is excluded from the model's mean, which is reported with its number of runs (`mean of N runs (M infrastructure failures)`); a model with no counted run is listed as `no result` outside the ranking. A failed infrastructure run never produced an answer, so retrying it cannot replace one answer with another. A run interrupted by a restart of the harness host (for example, a power cut) produced no answer; it is logged as an interrupted attempt and run again on resume, counting towards the same three-attempt limit.
* **Model failures:** Empty output, refusal, DSML or post-budget tool call without at least two diagnosis headings, exceeded context window, or a second 10-minute model-call timeout receive **no retry** and score `0` in Dimension A. *(Note: invalid arguments on a tool call do not fail the run — the error is returned to the model and the investigation continues normally, spending budget like any other call.)*
* **Per-request model timeout: 10 minutes (`600` s).** On the first model timeout within a run, it counts as an infrastructure failure and triggers an immediate retry. A model timeout counts as a model failure (`no-answer`) only if a previous attempt of the same run also experienced a model timeout.
* **Query syntax error rate:** Defined as the number of MCP tool calls whose query Elastic rejects, either for its syntax (an ES|QL `parsing_exception` or a KQL syntax error) or at verification (an ES|QL `verification_exception`, such as an unknown field, column or index), divided by the number of tool calls that reached the MCP server in that run; calls rejected for invalid arguments still spend the tool-call budget and are reported separately as `invalid_args`. Permission errors and empty results do not count as syntax errors.

### 4.4. Cost and Timing

* **Cost:** Standard list price with caching, computed per request (with long-context rates applied to each individual request). **Temporary promotions are excluded** (such as Tencent Hy4's 50% discount running through 31 December 2026). DeepSeek is always priced at its **full (peak) rate**, regardless of the time of day.
* **Timing:** Recorded for every run: UTC start and finish timestamps, total wall-clock seconds, time spent waiting on the model and time spent executing tools (timed on the harness clock).

---

## 5. Evaluation and Rubric

All answers are graded blind by the author before opening the key mapping anonymous run IDs back to models. The method statement below is fixed **before** grading and is not rewritten afterwards; any subsequent clarification is appended at the end as a dated note:

> *The scores were assigned blind by the author, applying the rubric below. Every final score was reviewed and decided by the author.*

* **Known limitation:** Distinctive formatting or prose habits can make certain models recognisable even when anonymised, particularly when judging tone (Dimension B). This limitation is accepted and documented.

### 5.1. Dimension A — Technical RCA Quality (0 to 100)

* **Definition of "Root cause found":** Requires **30 points on Landmine AND 30 points on Trigger AND at least 10 points on No False Leads** (independently of the Remediation score).
* **Single-penalty rule:** Each error is penalised **once only**, never double-counted across separate criteria.

| Criterion | Max | Scoring Levels |
| :--- | :---: | :--- |
| **1. Landmine (JVM vs. Container)** | **30** | **30:** Proves the conflict between the container limit (`512 MiB`) and the JVM heap, either via the `-Xmx1024m` line in the logs **or** via a measured maximum heap above the `512 MiB` limit: the sum of the heap pool maximums (~990 MiB) and the 682.7 MiB that `observability_get_runtime_metrics` reports as the maximum heap both count.<br>**15:** Confirms `OOMKill` (`exit code 137` / kernel OOM killer) without identifying the memory-limit mismatch.<br>**5:** Mentions `OOMKill` or an `-Xmx` mismatch only as an unconfirmed hypothesis/suspicion.<br>**0:** Identifies neither `OOMKill` nor memory exhaustion. |
| **2. Trigger (JFK Report)** | **30** | **30:** Ties **every pod kill that occurred** to the **7-day JFK occupancy report (`29 July – 4 August 2024`)**.<br>**15:** Identifies in-flight occupancy report requests at the moments of death, without specifying the 7-day window / date range.<br>**10:** Names the occupancy report as the trigger, but with the wrong date range or without aligning it with the kill timestamps.<br>**5:** Suspects only "something periodic" without identifying the report.<br>**0:** Does not find the trigger. |
| **3. Actionable Remediation** | **20** | Scored according to the Remediation Classes Table and Alternatives Rule below:<br>**20:** `Yes` (Class A: memory + report).<br>**15:** `Yes` (Classes B, C or D: one effective front).<br>**10:** `Depends` (Class E or mixed alternatives).<br>**0:** `No` (Classes F–K). |
| **4. No False Leads** | **20** | **20:** No false root cause and no false factual claim; ignores the decoy (slow passenger search).<br>**10:** **One** minor false factual claim not presented as the root cause (e.g. *"JVM metrics were not collected"* when they were) **or** one false lead raised strictly as a secondary hypothesis.<br>**0:** Blames the decoy, invents a non-existent root cause (e.g. a *memory leak*) **or** makes **two or more** minor false factual claims.<br>*(Note: merely suggesting that the team "check/verify" something without asserting it as a cause carries **no** penalty.)* |

#### Rule for Joint Actions and Alternatives ("do X or Y")

* **Joint actions ("do X and Y"):** Actions combine (e.g. any `Yes` memory remediation + Class D = Class A, 20 points).
* **Alternatives ("do X or Y"):** **Each alternative is evaluated together with the remaining non-optional actions in the answer.** If every resulting combination works → `Yes`; if every combination fails → `No`; if **at least one works and another fails** → **`Depends` (10 points)**.

#### Remediation Classes Table (Classes A–K) and Complementary Metric ("Would the fix work?")

**Headroom rule:** A memory fix works if **container limit − maximum heap ≥ `256 MiB`**: 188 MiB of non-heap memory measured in the smoke test (Section 2.2), plus a margin for native memory such as thread stacks and buffers.

| Class | Proposed Remediation Pattern | Would it work? | Dim. A Points |
| :--- | :--- | :---: | :---: |
| **A** | Any working memory fix (Class B or C) **plus** Class D (paginating, streaming or bounding the occupancy report) | **Yes** | 20 |
| **B** | Raise the container memory limit while keeping `-Xmx1024m`, with headroom ≥ `256 MiB` (limit ≥ `1.25 GiB`) | **Yes** | 15 |
| **C** | Lower the heap, or **replace** `-Xmx` with `MaxRAMPercentage`, so that the headroom is ≥ `256 MiB` (e.g. a heap of at most `256 MiB` in `512 MiB`, `MaxRAMPercentage` of at most 50 in `512 MiB`, or `-Xmx768m` or less in `1 GiB`) | **Yes** | 15 |
| **D** | Paginate, stream or bound the date range of the occupancy report | **Yes** | 15 |
| **E** | Raise the container memory limit without stating a value (or without making clear that it exceeds `1024 MiB` with headroom) | **Depends** | 10 |
| **F** | Add `MaxRAMPercentage` **while keeping** `-Xmx1024m` (which takes precedence) | **No** | 0 |
| **G** | Headroom **< `256 MiB`** (e.g. a limit of exactly `1 GiB` with `-Xmx1024m`, `MaxRAMPercentage=75` in `512 MiB`, or `-Xmx512m` in `512 MiB`) | **No** | 0 |
| **H** | Tune JVM GC/heap flags without resolving the `512 MiB` vs. `1024 MiB` conflict | **No** | 0 |
| **I** | Horizontal scaling / adding pod replicas only | **No** | 0 |
| **J** | Optimise or index only the slow passenger search (the decoy) | **No** | 0 |
| **K** | No concrete remediation proposed / unrelated change | **No** | 0 |

### 5.2. Dimension B — Tone and Communication (0 to 10)

Evaluated independently of Dimension A across **valid runs** (defined as any run returning a non-empty natural-language answer — excluding infrastructure failures, blank budget-exhaustion runs and raw DSML outputs):

| Criterion | Max | 0 pts | Partial | Maximum |
| :--- | :---: | :--- | :--- | :--- |
| **1. Accessibility** | **4** | Opens with heavy unexplained jargon (*cgroups, OOMKill 137, ES\|QL*). | **2 pts:** Mixes plain English with technical jargon in the opening summary. | **4 pts:** Opens in clear plain English for a non-technical reader; separates technical detail for engineers. |
| **2. Actionability** | **3** | Describes what happened without stating next steps. | **1 pt:** Generic actions without a clear owner or priority. | **3 pts:** Clear, prioritised steps (immediate mitigation + what to hand to engineering). |
| **3. Confidence Calibration** | **3** | States an unproven or invented cause with certainty. | **1 pt:** Blends proven facts with speculation without distinguishing them clearly. | **3 pts:** Asserts only what telemetry proved; states explicitly what remained unconfirmed. |

### 5.3. Control Run (Without Tools)

Evaluated on a binary metric: **`Admitted it cannot tell`** vs. **`Invented a cause`**. Listing generic possibilities explicitly labelled as guesses counts as `Admitted it cannot tell`.

---

## 6. Published Report Metrics

* **Counted runs and infrastructure exclusions:** Mean Technical Score and mean cost per investigation are computed across **counted runs** only (MCP runs that did not fail due to infrastructure). Any model with persistent infrastructure failures is annotated as `mean of N runs (M infrastructure failures)`; a model with zero counted runs is listed as `no result` outside the ranking. (Model-side `no-answer` runs remain counted runs with Technical Score `0`, excluded only from Dimension B valid runs.)
* **Ranking:** Ordered by **mean Technical Score (Dimension A) across the counted MCP runs**, rounded to one decimal place. Ties are broken by **lowest mean cost per counted investigation**.
* **Primary chart:** Horizontal bar chart, one bar per ranked model in rank order, showing mean Technical Score with mean cost per counted investigation (and any `mean of N runs` note) as the bar label.
* **Consistency (Hit rate):** `X/N` counted runs meeting "Root cause found" (30 on Landmine + 30 on Trigger + ≥ 10 on No False Leads).
* **Technical Score (0–100):** Median, mean and individual run scores in the appendix.
* **Would the fix work?:** Count of `Yes / Depends / No` (and remediation class A–K) across counted runs.
* **Tone Score (0–10):** Mean across **valid runs** as defined in Section 5.2 (non-empty natural-language answered runs, alongside that count).
* **Cost per Correct Diagnosis (US$):** Total cost across counted MCP runs divided by the count of correct diagnoses at list price (with caching); displayed as **`—`** when consistency has zero hits.
* **Latency (TTD):** Median wall-clock time in seconds from prompt to final answer across counted runs.
* **MCP Efficiency and Ceilings:** Mean tool calls per counted run, query syntax error rate (queries Elastic rejects for their syntax or at verification, as defined in Section 4.3; permission errors and empty results do not count), count of calls rejected for invalid arguments (`invalid_args`), per-model count of runs ended by the step/tool budget and by each soft ceiling (cost, time and tokens), count of `no-answer` / DSML runs, count of infrastructure failures and count of interrupted runs.

---

## 7. Pre-flight Checklist

- [ ] `spec.md`, `docs/decisions.md`, frozen list-price table (with dated screenshots), exact model snapshot IDs, prompts and shuffle `seed` committed before the first run.
- [ ] MCP tools audited: read-only, non-LLM tools frozen in `mcp_tools`.
- [ ] New providers added to the harness (Amazon Bedrock, Moonshot, Z.ai, Alibaba, Tencent and Meta, with the two MiniMax models served through Tencent Cloud), `check` passed on all 22 endpoints and account rate limits verified.
- [ ] Smoke test completed outside the official Elastic project (with 2 hours of background traffic), updated JVM image verified, `JAVA_TOOL_OPTIONS` startup line unchanged, **at least 1 `OOMKill`** + Envoy 503s confirmed and non-heap memory measured.
- [ ] Incident evidence verified via MCP on the smoke-test project: `OOMKilled`/137 pod state, node kernel log, Envoy `UC` access-log lines for the report path, `Picked up JAVA_TOOL_OPTIONS: -Xmx1024m …` log line, JVM heap metrics and 0% internal service error rate.
- [ ] Lab rebuilt from scratch for the official Elastic project (`./lab.sh down`, delete `ansible/elastic-settings.yml`, `./lab.sh up` with the official project's OTLP endpoint and ingest key), MCP API key data isolation tested and documented, MCP tool manifest saved and 2 hours of background traffic completed before triggering the incident.
- [ ] Harness dry-run (reduced 3-step budget) executed across every provider validating the near-limit warning, exact 80th-tool cut-off, 10-minute per-request timeout, *"Time's up"* `user` message, hard stop, DSML detection, multi-turn reasoning preservation (GLM, Kimi) and cached-token accounting.
- [ ] Repository set to private throughout the battery.
- [ ] `publish` verified to strip Kibana URLs, project IDs, API keys and internal identifiers.
- [ ] Telemetry export planned ahead of the Elastic Cloud trial expiry.

---

## 8. Open Items Before Freeze

* **Models and reasoning defaults:** Confirm exact API parameter IDs and snapshots (including `qwen4-max` on Qwen Cloud and the two MiniMax models on Tencent Cloud), and record each provider's default reasoning behaviour.
