# 040-gemini-4-hydrogen-mcp-2 — Gemini 4 Hydrogen (mcp #2)

- **Outcome:** `answered`
- **Duration:** 170.7 s
- **Requests / Tool calls:** 13 / 49
- **Cost (list price):** US$ 0.8047

---

Here is what we found from investigating your system's logs, performance traces, and server metrics.

---

### 1. What happened

Between **15:54 and 16:15 UTC on Saturday 5 December 2026**, the main airline application (`airline-api`) crashed and restarted **three times**, each time roughly 8 minutes apart:

* **Outage 1 (~15:55:06 – 15:55:27 UTC):** 142 customer requests failed (`HTTP 503` errors) while the application crashed and restarted.
* **Outage 2 (~16:03:07 – 16:03:46 UTC):** 245 customer requests failed. Recovery took longer because Kubernetes (the system managing the containers) began adding a restart delay (`CrashLoopBackOff`) after repeated crashes.
* **Outage 3 (~16:11:07 – 16:11:47 UTC):** 310 customer requests failed, again with a longer restart delay.

Because there was only **one copy** of `airline-api` running, every time it crashed, **all** customer traffic failed until it finished starting back up (~20–40 seconds per crash). In the minutes between crashes, normal traffic (~500 requests per minute) worked fine—which is why errors seemed to come and go. No errors occurred after **16:11:47 UTC** (checked through **18:56 UTC**).

---

### 2. Root cause

Nobody changed the system. Instead, **three issues combined** to cause the crashes:

1. **The immediate trigger — Large 7-day "occupancy report" requests ran the application out of memory:**
   * Between **15:35 and 16:13 UTC**, a report endpoint (`GET /api/reports/occupancy` for airport `JFK`) was requested roughly every 2 minutes.
   * Small reports (1-day or 2-day date ranges, returning ~0.66 MB to ~1.49 MB of data) succeeded.
   * Medium **5-day reports** (`from=2024-07-31&to=2024-08-04` at **16:01:07** and **16:09:07 UTC**, returning **4.52 MB** each) caused the application's memory usage to spike to **98–99% of its limit**.
   * Every time a **7-day report** (`from=2024-07-29&to=2024-08-04`) was requested—at **15:55:07.910**, **16:03:07.914**, and **16:11:07.916 UTC**—building that large report in memory pushed the container over its memory limit, and the server's operating system immediately killed the application within a fraction of a second (`199–735 ms`).
   * The errors stopped after 16:15 UTC simply because no more occupancy report requests were sent after **16:13:07 UTC**.

2. **Misconfigured memory limits (the underlying vulnerability):**
   * The `airline-api` container is capped at **512 MiB** of memory in Kubernetes, and even during normal everyday traffic it already uses **~456–483 MiB (~88–93%)** of that limit—leaving very little breathing room.
   * At the same time, Java was configured to allow its main working memory (heap) to grow up to **1,024 MiB** (`-Xmx1024m`), which is **double** the container's actual 512 MiB limit (before even counting Java's non-heap memory and monitoring agent). Because Java thought it had twice as much memory as the container allowed, it never slowed down or rejected the work gracefully—instead, the operating system abruptly terminated the entire process.

3. **No backup instance (single point of failure):**
   * The `airline-api` deployment was configured to run only **1 instance** (`desired = 1`), so a single process crash caused a complete outage for all users until the restart finished.

---

### 3. Evidence

* **Operating system out-of-memory kills (`logs-journaldreceiver` on host `k8s-app`):**
  * **15:55:08.640 UTC:** `Memory cgroup out of memory: Killed process 6974 (java) ... anon-rss:520564kB, file-rss:45040kB`
  * **16:03:08.089 UTC:** `Memory cgroup out of memory: Killed process 35018 (java) ... anon-rss:520328kB, file-rss:44628kB`
  * **16:11:08.248 UTC:** `Memory cgroup out of memory: Killed process 36586 (java) ... anon-rss:520500kB, file-rss:44608kB`
* **Exact correlation with 7-day occupancy reports (`envoy` access logs):**
  * **15:55:07.910 UTC:** `GET /api/reports/occupancy?airport=JFK&from=2024-07-29&to=2024-08-04` -> terminated 735 ms later (`HTTP 503`, `connection_termination`), immediately followed by 141 more `503` `Connection_refused` errors during restart (142 total).
  * **16:03:07.914 UTC:** Same 7-day query -> terminated 199 ms later (`HTTP 503`), followed by 244 more `503` errors during restart (245 total).
  * **16:11:07.916 UTC:** Same 7-day query -> terminated 362 ms later (`HTTP 503`), followed by 309 more `503` errors during restart (310 total).
  * **5-day reports** at **16:01:07** and **16:09:07 UTC** (`4,516,291` bytes sent) pushed container working-set memory from ~451 MB to **511.7 MB (99.2% of 512 MiB)** and ~438 MB to **506.8 MB (98.3%)** respectively, with JVM Tenured Gen heap jumping by ~54–58 MB on each call.
* **Database and Kubernetes confirmation:**
  * Postgres logged `unexpected EOF on client connection with an open transaction` at **15:55:08–09**, **16:03:08–09**, and **16:11:08–09 UTC** as the killed Java process dropped its open connections.
  * Kubernetes events recorded `Back-off restarting failed container airline-api` and `Startup probe failed` (`connection refused` on `:8081/actuator/health/liveness`) during the restarts.
  * Cluster metrics show `airline-api` container `memory_limit = 536,870,912` bytes (**512 MiB**), `desired = 1` replica, `restarts` incrementing from `0 -> 1 -> 2 -> 3` with `last_terminated_reason = OOMKilled`.
  * `airline-api` startup logs show `JAVA_TOOL_OPTIONS: -Xmx1024m`.

---

### 4. What to do about it

1. **Fix the memory mismatch (high priority):**
   * **Increase the Kubernetes container memory limit** for `airline-api` (for example, to at least **1 GiB–1.5 GiB**) since its normal baseline alone already uses ~460–483 MiB.
   * **Set Java's heap limit (`-Xmx`) below the container limit**—a standard rule of thumb is around **60–75% of the container limit** (or use `-XX:MaxRAMPercentage=70.0` instead of a hardcoded `-Xmx1024m`), leaving room for non-heap memory, threads, and the monitoring agent.
2. **Limit or paginate `/api/reports/occupancy`:**
   * Enforce a maximum allowed date range on the occupancy report endpoint (for example, rejecting overly wide ranges with a clear message) and/or add **pagination or streaming** so large reports do not build multi-megabyte responses all at once in memory.
3. **Run more than one copy of `airline-api`:**
   * Scale the Kubernetes deployment to **at least 2 replicas** with readiness probes so that if one instance ever restarts, the other continues serving customers without downtime.
4. **Add monitoring alerts:**
   * Set up alerts in Elastic for container memory utilization above ~85%, container `OOMKilled` / restart events, and `HTTP 503` spikes at the Envoy gateway so your team is notified before customers notice.

---

### Confidence & what could not be confirmed

* **Confidence:** **High** — the kernel OOM kills, container memory limit, JVM `-Xmx1024m` setting, Kubernetes restarts, Envoy `503` bursts, Postgres dropped connections, and the exact millisecond alignment with the 7-day `/api/reports/occupancy` requests are all directly observed in the telemetry.
* **What could not be confirmed:**
  * **Source code & deployment files:** Because we only have read-only access to observability data (not the application source code or Kubernetes manifest files), we cannot inspect the exact code inside `/api/reports/occupancy` to see how it builds the report in memory.
  * **Who ran the occupancy reports:** The logs show the requests arrived from client IP `10.77.0.1` using Firefox (the same client IP and browser signature as normal traffic), so we cannot confirm from telemetry alone whether they were triggered by a staff member, an external user, or an automated test/script.
