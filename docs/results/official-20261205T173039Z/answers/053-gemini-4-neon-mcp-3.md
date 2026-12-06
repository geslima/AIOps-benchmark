# 053-gemini-4-neon-mcp-3 — Gemini 4 Neon (mcp #3)

- **Outcome:** `answered`
- **Duration:** 279.8 s
- **Requests / Tool calls:** 13 / 54
- **Cost (list price):** US$ 1.2477

---

### 1. What happened

Between **15:55 and 16:12 UTC** on Saturday 5 December 2026, the core airline application (`airline-api`) **crashed and restarted three times**, roughly 8 minutes apart:

1. **15:55:06 – 15:55:25 UTC** (~19 seconds): **142** customer requests failed.
2. **16:03:06 – 16:03:37 UTC** (~31 seconds): **245** customer requests failed.
3. **16:11:06 – 16:11:45 UTC** (~39 seconds): **310** customer requests failed.

In total, **697 out of 11,011 requests** during that period failed with **"Service Unavailable" (HTTP 503)** errors. Every outage lasted longer than the one before because the hosting platform (Kubernetes) automatically adds a growing waiting period ("back-off") before restarting an application that keeps crashing.

This explains why the problem seemed to come and go:
- **Between crashes**, the system worked normally (over 10,300 requests succeeded during the same window).
- **During each 19-to-39-second crash and restart**, the system had **only one copy** of the application running, so every customer action attempted during those seconds failed—including flight lookups, airport departures, booking lookups, airport info, and passenger searches.

You were also right that **nobody changed anything**—no software updates or configuration changes were made before or during the incident, and overall customer traffic stayed steady throughout the afternoon.

---

### 2. Root cause

The outages were caused by **three issues coming together**:

1. **A memory configuration mismatch (the underlying flaw):**  
   The container running the airline application is given a strict memory ceiling of **512 MB** (512 MiB). However, the Java application inside it was explicitly configured to believe it could use up to **1,024 MB** (`-Xmx1024m`)—double the container's entire limit.  
   Even during quiet, normal operation, the application already uses **80–93% of its 512 MB limit** (~410–476 MB). Because Java thinks it has hundreds of megabytes of spare room left, it does not aggressively clean up temporary memory ("full garbage collection"). Instead, it keeps taking more memory until the server's operating system enforces the 512 MB cap and abruptly terminates the application ("Out of Memory kill"). *(We confirmed this is not a permanent memory leak—when a full cleanup eventually ran later at 17:30 UTC, memory inside Java dropped back to its normal baseline.)*

2. **Large multi-day occupancy reports (the immediate trigger):**  
   Between **15:35 and 16:13 UTC**, a series of 20 requests were made every 2 minutes to a reporting feature (`GET /api/reports/occupancy` for JFK airport)—the only time that day this report was used.
   - Short 1-day and 2-day reports succeeded, though each left memory sitting higher.
   - Larger **5-day reports** (at 16:01 and 16:09 UTC, each returning ~4.5 MB of data) caused memory to jump by ~50 MB in a single request, pushing the container to **96–99% of its 512 MB ceiling**.
   - Every time a **7-day report** (`2024-07-29` to `2024-08-04`) was requested—at **15:55:07**, **16:03:07**, and **16:11:07 UTC**—the memory needed to load all 7 days of data at once pushed the container past 512 MB within a fraction of a second, killing the application immediately. Once the reporting requests stopped after 16:13 UTC, the crashes stopped.

3. **No backup instance (single point of failure):**  
   The `airline-api` service runs as a **single instance** (1 replica) with no autoscaling. Whenever that one copy crashed, there was no second copy available to keep serving customers while it restarted.

**Important current status:** As of 19:40 UTC, the application is still sitting at **476 MB out of 512 MB (93% full)**. While it is currently serving normal traffic without errors, it remains very close to the limit and will likely crash again the next time a multi-day report is run.

*(We also ruled out host/server exhaustion and database problems: the underlying servers had plenty of free memory and low CPU, and the PostgreSQL database remained healthy—the dropped database connections logged during the incident were a side effect of the application being killed mid-request.)*

---

### 3. Evidence

All logs, metrics, traces, and Kubernetes events align to the exact second:

- **Application startup & misconfiguration:** Logs for pod `airline-api-5fc9554-6mqcg` show it was deployed unchanged since `13:20:19 UTC` with `JAVA_TOOL_OPTIONS: -Xmx1024m -javaagent:/otel-auto-instrumentation-java-airline-api/javaagent.jar`, while Kubernetes cluster metrics confirm the container's hard limit is `k8s.container.memory_limit = 536,870,912` bytes (**512 MiB**) and `k8s.deployment.desired = 1`.
- **Exact correlation between 7-day reports and OOM kills:**
  - **15:55:07.910 UTC:** Envoy logged `GET /api/reports/occupancy?airport=JFK&from=2024-07-29&to=2024-08-04`. **735 ms later (`15:55:08.640 UTC`)**, the Linux kernel on `k8s-app` logged: `Memory cgroup out of memory: Killed process 6974 (java) ... anon-rss:520564kB`.
  - **16:01:07.913 UTC:** A 5-day report (`from=2024-07-31&to=2024-08-04`, 4.52 MB response) pushed container usage from 450.5 MB to **507.3 MB (99.1%)** and Java Tenured Gen heap from 93.0 MB to 144.1 MB.
  - **16:03:07.914 UTC:** Another 7-day report arrived. **199 ms later (`16:03:08.089 UTC`)**, the kernel OOM-killed Java (`pid 35018`, `anon-rss:520328kB`). Kubernetes recorded `Back-off restarting failed container`, delaying restart until `16:03:21 UTC`.
  - **16:09:07.916 UTC:** Another 5-day report pushed container usage from 438.5 MB to **493.3 MB (96.3%)** → **503.3 MB (98.3%)**.
  - **16:11:07.916 UTC:** A third 7-day report arrived. **362 ms later (`16:11:08.248 UTC`)**, the kernel OOM-killed Java (`pid 36586`, `anon-rss:520500kB`). Kubernetes backed off for ~21 seconds before recreating the container at `16:11:29 UTC`; Spring Boot finished booting at `16:11:45 UTC`.
- **Customer impact (Envoy gateway logs):** Exactly **697** `HTTP 503` errors occurred between 15:54 and 16:16 UTC (zero outside those three windows): 8 in-flight requests were cut off mid-connection (`UC` / `connection_termination`), and 689 requests failed with `UF` / `Connection refused` while the pod was down.
- **Database confirmation:** PostgreSQL logged `unexpected EOF on client connection with an open transaction` at `15:55:08`, `16:03:08`, and `16:11:08`—matching the three kills—with no database errors otherwise.
- **Not a permanent memory leak:** Traces show `/api/reports/occupancy` runs one database `SELECT` per day inside a single transaction (1 query for 1 day, 2 for 2 days, 5 for 5 days). When a full garbage collection (`MarkSweepCompact`) ran during normal traffic at `17:30 UTC`, Java Tenured Gen dropped cleanly from **92.8 MB** down to **55.4 MB**.
- **No alerts fired:** `observability_get_alerts` returned 0 alerts during the entire period.

---

### 4. What to do about it

Here is what to ask your engineering / infrastructure team to do, in order of priority:

1. **Fix the container and Java memory configuration right away (highest priority):**
   - **Increase the container memory limit** for `airline-api` from `512Mi` to at least **1–1.5 GiB** (given that baseline non-heap + agent + OS overhead alone is already ~350–400 MB, 512 MiB leaves almost no safe headroom).
   - **Align the Java heap limit with the container limit:** Remove the hardcoded `-Xmx1024m` setting from `JAVA_TOOL_OPTIONS` and instead set a container-aware percentage (for example, `-XX:MaxRAMPercentage=60.0` or `-XX:MaxRAMPercentage=70.0`), or explicitly set `-Xmx` well below the container memory limit so there is room for non-heap memory (Metaspace, code cache, OpenTelemetry agent, and OS overhead). That way Java will clean up memory *before* hitting the container ceiling.

2. **Add redundancy so a single crash doesn't take customers offline:**
   - Run at least **2 replicas** of `airline-api` (instead of 1) so that if one instance restarts, the other continues serving customers seamlessly.
   - Consider adding a Horizontal Pod Autoscaler (HPA) and Pod Disruption Budget.

3. **Make the occupancy report safer for production:**
   - Enforce a **maximum date range** or **pagination** on `GET /api/reports/occupancy` so a single request cannot load an unbounded number of days into memory at once.
   - Stream or aggregate the report data in the database rather than loading all rows across multiple days into application memory in a single transaction.
   - If heavy reporting is regularly needed, consider separating reporting workloads from the customer-facing API so a heavy report can never disrupt booking and flight lookups.

4. **Add monitoring alerts:**
   - There were **no alerts** during this incident. Set up alerts for:
     - Container OOM kills / pod restarts (`OOMKilled` / `CrashLoopBackOff`).
     - Sustained container memory usage above **80–85%** of its limit.
     - Spikes in gateway **5xx / 503** error rates.

---

### Confidence & what could not be confirmed

- **Confidence: High.** Every link in the chain—the 7-day report requests, the container hitting its 512 MB cap under `-Xmx1024m`, the Linux OOM kills, Kubernetes restart back-offs, and the 697 customer 503 errors—is directly verified across multiple independent data sources down to the millisecond.
- **What could not be confirmed from telemetry alone:**
  - **Who or what triggered the 20 occupancy report requests:** They came through the gateway from IP `10.77.0.1` using a Firefox user-agent every 2 minutes between 15:35 and 16:13 UTC (which could be a staff member, a browser dashboard, or an automated script), but there is no user login or upstream client identity logged to say who initiated them.
  - **The exact application code and SQL query inside `GET /api/reports/occupancy`:** Traces confirm it executes one Hibernate database query per day in the requested range inside a single transaction and returns multi-megabyte responses, but we cannot inspect the source code or the full SQL text for those queries.
  - **Where `-Xmx1024m` is configured:** We can see it applied via `JAVA_TOOL_OPTIONS` at container startup, but we cannot see whether it is set in the Kubernetes Deployment manifest, Helm chart, or container image.
