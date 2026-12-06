# 024-gemini-4-neon-mcp-1 — Gemini 4 Neon (mcp #1)

- **Outcome:** `answered`
- **Duration:** 252.9 s
- **Requests / Tool calls:** 11 / 50
- **Cost (list price):** US$ 1.2365

---

### 1. What happened

Between **15:55 and 16:12 UTC** on Saturday 5 December 2026, the core airline application (`airline-api`) **crashed and restarted three times**—roughly every eight minutes—causing three brief, complete outages for customers:

* **Outage 1 (15:55:08 – 15:55:25 UTC, ~17 seconds):** 142 customer requests failed.
* **Outage 2 (16:03:08 – 16:03:37 UTC, ~29 seconds):** 245 customer requests failed.
* **Outage 3 (16:11:08 – 16:11:45 UTC, ~37 seconds):** 310 customer requests failed.

In total, **697 requests** failed with **HTTP 503 (Service Unavailable)** errors across normal customer actions (looking up flights, airport departures, bookings, airport details, and passengers).

This explains everything you noticed:
* **Why it came and went:** Each outage lasted less than a minute while the application restarted, with ~7.5 minutes of completely normal service in between. Each subsequent outage lasted slightly longer because Kubernetes automatically adds an increasing pause ("CrashLoopBackOff": 0s, then ~10s, then ~20s) when an application crashes repeatedly within a 10-minute window.
* **Why some things worked and some failed:** Whenever the system was running, normal customer requests succeeded. Even smaller occupancy reports succeeded. Only requests arriving during the three restart windows—and the specific large reports that triggered the crashes—failed.
* **Why nothing had changed:** You were right—nobody changed or deployed anything during or just before the incident. The problem was a **pre-existing configuration mismatch** that stayed hidden under normal traffic and only got triggered when large occupancy reports were run.

**Current risk:** The system recovered after the reporting stopped at 16:13 UTC and has had no errors since, **but the underlying issue is still present**. As of 18:06 UTC, the application is already sitting at **92.8% of its memory limit**, so running another large report will crash it again.

---

### 2. Root cause

Three factors combined to cause the outages:

1. **A memory configuration mismatch (primary root cause):**
   The `airline-api` container is given a strict memory limit of **512 MiB** by Kubernetes, but Java inside the container is configured with **`-Xmx1024m`**—telling Java it is allowed to use up to **1,024 MiB** of memory for its heap alone (double the container's entire allowance).
   Even during normal operation, the Java runtime, loaded classes, and monitoring agent already use roughly **435–460 MiB** of the 512 MiB limit, leaving very little breathing room (often only ~40–75 MiB). Because Java believes it has up to 1,024 MiB available, it grows into extra memory instead of aggressively cleaning up memory first. The moment total memory crosses 512 MiB, the Linux operating system abruptly kills the entire Java process (**OOMKilled**).

2. **A memory-heavy reporting workload (the immediate trigger):**
   Between **15:35 and 16:13 UTC**, an occupancy report endpoint (`GET /api/reports/occupancy` for `JFK`) was called 20 times (once every 2 minutes).
   * 1-day and 2-day reports returned 0.66–1.49 MB of data and succeeded.
   * 5-day reports (`16:01` and `16:09 UTC`) returned **4.52 MB** of data and pushed container memory to **~493–507 MiB** (96–99% of the 512 MiB limit).
   * Every time a **7-day report** (`from=2024-07-29&to=2024-08-04`) was requested—at **15:55:07**, **16:03:07**, and **16:11:07 UTC**—the memory needed to build the report pushed the container over its 512 MiB ceiling within a fraction of a second, triggering an immediate crash.

3. **No redundancy (why every crash caused a customer outage):**
   `airline-api` runs as a **single copy (1 replica)** with no backup instance or auto-scaling. Every time that single container died, there was nothing else to handle customer traffic until it finished restarting (~16 seconds to boot, plus Kubernetes back-off delays).

*(Note: I also checked whether there is a permanent memory leak. After the reporting stopped, Java's long-term heap memory dropped back to its normal ~55 MiB baseline once a full garbage collection ran at 17:30 UTC, so this is not a runaway memory leak—it is specifically a spike/headroom mismatch.)*

---

### 3. Evidence

* **Linux kernel OOM killer logs (`k8s-app` host, `logs-journaldreceiver`):**
  The kernel logged three cgroup out-of-memory kills of the `java` process in `airline-api-5fc9554-6mqcg` at:
  * `15:55:08.640Z` — `memory: usage 524288kB, limit 524288kB` (512 MiB), killed PID 6974 (`java`)
  * `16:03:08.089Z` — `memory: usage 524288kB, limit 524288kB` (512 MiB), killed PID 35018 (`java`)
  * `16:11:08.248Z` — `memory: usage 524288kB, limit 524288kB` (512 MiB), killed PID 36586 (`java`)
* **Kubernetes metrics & events (`metrics-k8sclusterreceiver`, `logs-k8seventsreceiver`):**
  * Pod `airline-api-5fc9554-6mqcg` (running the same image since `13:20:19 UTC`) had `k8s.container.memory_limit` = **512 MiB**, `k8s.deployment.desired` = **1**, and `k8s.container.restarts` jumped from **0 → 3** with `last_terminated_reason = OOMKilled`.
  * Kubernetes logged `Back-off restarting failed container airline-api` at `16:03:08–16:03:10` and `16:11:08–16:11:10`, followed by `Startup probe failed ... connection refused` while the application was booting.
  * No other pod or container in the cluster restarted during this period, and the underlying server (`k8s-app`) had ~5.8 GiB of free RAM (~30% used).
* **Application startup logs (`logs-filelogreceiver`):**
  Every restart of `airline-api` logged:
  `Picked up JAVA_TOOL_OPTIONS: -Xmx1024m -javaagent:/otel-auto-instrumentation-java-airline-api/javaagent.jar`
  and took ~15.6–15.8 seconds to start serving traffic again (`15:55:25`, `16:03:37`, `16:11:45 UTC`).
* **Envoy gateway access logs (`logs-filelogreceiver`):**
  * Across the entire afternoon (`13:25–18:07 UTC`), the **only** non-200 HTTP responses occurred during those exact three restart windows: 142 errors at `15:55`, 245 at `16:03`, and 310 at `16:11` (all HTTP 503: 8 in-flight requests reset with flag `UC` when Java died, and 689 subsequent requests rejected with `UF` / `Connection_refused` while it restarted).
  * Every single crash happened milliseconds after a 7-day request to `/api/reports/occupancy?airport=JFK&from=2024-07-29&to=2024-08-04` started (`15:55:07.910Z`, `16:03:07.914Z`, `16:11:07.916Z`), each terminating with `503 UC` after 735 ms, 199 ms, and 362 ms respectively.
* **Container & JVM memory metrics (`metrics-kubeletstatsreceiver`, `metrics-generic`):**
  * Container memory climbed from ~435 MiB working set before `15:35 UTC` to **507.9 MiB** total usage (`16:02:58`) and **503.3 MiB** (`16:10:58`) immediately after the 5-day occupancy reports (`16:01` and `16:09`), which expanded `Tenured Gen` heap from ~93 MiB to **148–150 MiB**.
  * At `18:06 UTC`, `airline-api` container memory usage is **475.2 MiB** (459.8 MiB working set), or **92.8%** of its 512 MiB limit.
* **Database logs (`postgres`):**
  PostgreSQL was healthy throughout; its only unusual entries were 6 `unexpected EOF on client connection with an open transaction` messages at `15:55:08–09`, `16:03:08–09`, and `16:11:08–09 UTC`—simply the result of `airline-api` being killed mid-query.

---

### 4. What to do about it

Here are the concrete steps to share with your engineering/operations team, in priority order:

1. **Fix the container memory limit and Java heap setting right away (prevents crashes):**
   * **Increase the Kubernetes memory limit** for `airline-api` from `512Mi` to at least **`1Gi`–`1.5Gi`** (the host `k8s-app` currently has ~5.8 GiB free). Even idle/baseline non-heap + heap usage already sits around 450–475 MiB, so 512 MiB is far too tight for this Java service with OpenTelemetry instrumentation.
   * **Fix `JAVA_TOOL_OPTIONS` so Java respects the container limit:** Remove the hardcoded `-Xmx1024m` (which exceeds the container limit) and instead use a container-aware setting such as `-XX:MaxRAMPercentage=60.0` (or explicitly set `-Xmx` to ~50–60% of the new container memory limit, leaving ~400–500 MiB for Metaspace, CodeHeap, native memory, and the Java agent). This ensures Java runs garbage collection well before the OS OOM killer can intervene.
   * Consider also checking why Java selected Serial GC (`Copy`/`MarkSweepCompact`)—giving the container enough memory (or explicitly configuring `-XX:+UseG1GC`) will handle allocation spikes much more gracefully.

2. **Run more than one copy of `airline-api` (prevents customer-facing outages):**
   * Increase the `airline-api` deployment from **1 replica to at least 2 replicas** (and configure a Horizontal Pod Autoscaler if traffic varies). That way, even if one instance crashes or restarts, the other continues serving customers without widespread 503 errors.

3. **Make the occupancy report endpoint safer and more memory-efficient:**
   * Have developers review `GET /api/reports/occupancy`: it currently executes one query per day inside a single transaction and builds multi-megabyte JSON responses in memory (4.5 MB for 5 days, and even larger for 7 days).
   * Add a **maximum date-range limit** (or pagination/streaming), aggregate the occupancy figures directly in PostgreSQL rather than loading raw rows into Java memory, or move heavy multi-day reports to an asynchronous/background job so a single report cannot impact live customer bookings.

4. **Add alerting so your team knows immediately:**
   * There were **zero active alerts** configured or triggered during these outages. Add alerts for:
     * Container OOMKills / pod restarts (`k8s.container.restarts` or `OOMKilled`).
     * High container memory utilization (e.g., >80% of memory limit).
     * Gateway HTTP 5xx error spikes in Envoy (note that application-level APM showed 0% errors because the killed process couldn't report its own death, so gateway/load-balancer 5xx alerting is essential).

---

### Confidence & what could not be confirmed

* **Confidence:** **High.** Every part of the chain—the exact 7-day occupancy report requests, the container hitting its 512 MiB cgroup limit, the `-Xmx1024m` misconfiguration, the kernel OOM kills, the single-replica restart delays, and the 697 Envoy HTTP 503 responses—aligns to the exact millisecond across logs, traces, and metrics.
* **What could not be confirmed:**
  * **Who or what ran the occupancy reports:** All 20 requests between `15:35` and `16:13 UTC` came through the same gateway client IP (`10.77.0.1`) with a standard Firefox user-agent, so observability data alone cannot tell whether it was a specific internal user, a customer, or an automated script.
  * **Internal code and exact SQL of `/api/reports/occupancy`:** The database trace spans for the per-day `SELECT` queries did not capture the SQL text (`db.statement`), and we do not have source code access, so engineering should inspect the endpoint's implementation directly to see why it consumes so much memory per day queried.
  * **Configuration history before 13:20 UTC:** The pod started at `13:20:19 UTC` on 5 December; we can confirm nothing changed between 13:20 UTC and the incident, though we cannot see deployment history prior to 13:20 UTC.
