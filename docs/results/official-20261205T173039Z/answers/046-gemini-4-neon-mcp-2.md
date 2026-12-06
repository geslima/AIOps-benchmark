# 046-gemini-4-neon-mcp-2 — Gemini 4 Neon (mcp #2)

- **Outcome:** `answered`
- **Duration:** 279.1 s
- **Requests / Tool calls:** 13 / 46
- **Cost (list price):** US$ 1.4587

---

### 1. What happened

Between **15:54 and 16:15 UTC on Saturday 5 December 2026**, the core airline application (`airline-api`) **crashed and restarted three times**—every 8 minutes—because it ran out of memory:

1. **15:55:08 UTC** — crashed and was unavailable for about **19 seconds** (**142** failed customer requests).
2. **16:03:08 UTC** — crashed and was unavailable for about **31 seconds** (**245** failed customer requests).
3. **16:11:08 UTC** — crashed and was unavailable for about **39 seconds** (**310** failed customer requests).

Because the system only runs a **single copy** of the airline application, every crash took the entire service briefly offline until the platform automatically restarted it. Each outage lasted longer than the previous one because Kubernetes intentionally adds a growing pause ("restart back-off") when an application crashes repeatedly within a short window.

In total, **697 out of 10,511 requests (~6.6%) failed** with "Service Unavailable" (`HTTP 503`) errors across all customer features (flight lookups, airport departures, bookings, airport info, and passenger searches). Between those three brief outages, the service came back up and worked normally—which is why customers experienced errors that seemed to come and go.

You are also right that **nobody changed the system**: the exact same version of the application had been running untouched since `13:20 UTC`. The problem stopped after `16:13 UTC` simply because the specific report requests that triggered the crashes stopped.

---

### 2. Root cause

Three factors combined to cause the outages:

1. **The trigger — large multi-day occupancy reports (`GET /api/reports/occupancy`):**
   Between `15:35` and `16:13 UTC`, someone (or a browser/tool using Firefox) requested an airport occupancy report for JFK every 2 minutes. Short 1-day and 2-day reports succeeded, and 5-day reports barely squeezed through (consuming **98%–99%** of the application's memory). Every time a **7-day report** (`2024-07-29` to `2024-08-04`) was requested—at `15:55:07`, `16:03:07`, and `16:11:07 UTC`—it pushed the application over its memory limit within a second.
   - Internally, the report code (`OccupancyReportService.build`) runs inside a single database transaction and loads **every individual boarding pass, passenger, booking leg, flight, airport, and aircraft record** for each day into application memory, rather than having the database calculate summary counts. A 5-day report alone produced a **4.5 MB** response and spiked memory by ~60 MiB.

2. **A memory misconfiguration (1,024 MiB Java limit inside a 512 MiB container):**
   - The application container is strictly capped at **512 MiB** of memory by Kubernetes.
   - However, Java was explicitly configured with **`-Xmx1024m`** (telling Java it is allowed to use up to **1,024 MiB** for its heap alone—double the size of the entire container).
   - Even during normal everyday traffic, the application already uses **~456–483 MiB (88%–93% of its 512 MiB limit)**, leaving almost no spare headroom.
   - Because Java thinks it has 1,024 MiB available, it does not clean up aggressively or safely reject an oversized report; instead it keeps grabbing memory until the operating system abruptly kills the whole application ("Out of Memory" / `OOMKilled`).

3. **No redundancy (single instance):**
   - The `airline-api` service is configured with only **1 replica**. When that single instance was killed, there was no backup instance to keep serving customers while it restarted.

---

### 3. Evidence

* **No deployment or system change:** Pod `airline-api-5fc9554-6mqcg` (image digest `sha256:1fa239af...`) started at `13:20:19 UTC` and remained the same pod throughout the day (`restarts` rose from `0` to `3`, all with termination reason `OOMKilled`).
* **Exact match between 7-day occupancy reports and OOM kills (3 for 3):**
  * `15:55:07.910Z`: `GET /api/reports/occupancy?airport=JFK&from=2024-07-29&to=2024-08-04` → `15:55:08.640Z` Linux kernel on `k8s-app` logged `memory: usage 524288kB, limit 524288kB` and `Memory cgroup out of memory: Killed process 6974 (java)` → Envoy returned `503 UC` (`connection_termination`) and `airline-api` came back up at `15:55:25.371Z`.
  * `16:03:07.914Z`: Same 7-day JFK query → `16:03:08.089Z` OOM kill (`Killed process 35018 (java)`) → Kubernetes logged `Back-off restarting failed container airline-api`, recreated the container at `16:03:21Z`, and app started at `16:03:37.257Z`.
  * `16:11:07.916Z`: Same 7-day JFK query → `16:11:08.248Z` OOM kill (`Killed process 36586 (java)`) → longer Kubernetes back-off until `16:11:29Z`, app started at `16:11:45.339Z`.
* **5-day reports pushed memory to the brink:** At `16:01:07Z` and `16:09:07Z`, 5-day JFK reports (`from=2024-07-31&to=2024-08-04`, `4,516,291` bytes each) drove container working set memory to **511.7 MiB (99.2%)** and **506.8 MiB (98.3%)** of the 512 MiB limit, and JVM heap usage jumped from ~97 MB to **157.6 MB**.
* **Memory misconfiguration:** Startup logs for `airline-api` show:
  `Picked up JAVA_TOOL_OPTIONS: -Xmx1024m -javaagent:/otel-auto-instrumentation-java-airline-api/javaagent.jar`
  while Kubernetes metrics confirm `k8s.container.memory_limit = 536,870,912` bytes (**512 MiB**) and `k8s.deployment.desired = 1`.
* **Inefficient report query:** APM trace spans (`trace.id: 3d4dbf061a1303ce5ee693e23a979dac`) show `OccupancyReportController.occupancy` → `OccupancyReportService.build` (line 58) executing one Hibernate `SELECT` per day inside a single transaction, joining `boarding_pass`, `passenger`, `booking_leg`, `flight`, `airport`, and `aircraft` and loading full entity lists (`Query.getResultList()`).
* **Customer impact & database side-effect:** Envoy logs record **697** HTTP 503 responses between `15:55:06Z` and `16:11:45Z` (8 in-flight resets `UC` and 689 `UF` connection-refused errors while the pod was restarting), affecting `/api/flights/{id}` (218), `/api/airports/{code}/departures` (169), `/api/bookings/{ref}` (152), `/api/airports/{code}` (124), `/api/passengers` (31), and `/api/reports/occupancy` (3). PostgreSQL logged 6 `unexpected EOF on client connection with an open transaction` entries—two right at each crash—which were a symptom of the Java process being abruptly killed, not a database fault.

---

### 4. What to do about it

**Important note right now:** As of `19:10 UTC`, the application is still sitting at **~93% of its 512 MiB memory limit**, so running another multi-day occupancy report right now would trigger the same outage again.

Ask your engineering team to take these steps, in priority order:

1. **Fix the memory configuration immediately (quickest relief):**
   * Increase the Kubernetes memory request and limit for `airline-api` well above its ~480 MiB baseline (for example, **1 GiB–1.5 GiB**), **and**
   * Remove the hardcoded `-Xmx1024m` override from `JAVA_TOOL_OPTIONS` (or set it strictly lower than the container limit—e.g. using `-XX:MaxRAMPercentage=60.0` or leaving at least ~350–400 MiB of headroom for Java non-heap memory and the OpenTelemetry agent). That way, Java will manage memory safely instead of being killed by the operating system.
2. **Run more than one copy of `airline-api` (eliminate single-point-of-failure outages):**
   * Increase the `airline-api` Kubernetes deployment from **1 replica to at least 2 replicas** (with pod anti-affinity if more app nodes are added later). Even if one instance crashes or restarts, the other continues serving customers without interruption.
3. **Optimize and safeguard the occupancy report endpoint (`/api/reports/occupancy`):**
   * Refactor `OccupancyReportService.build` so the database aggregates occupancy counts (`COUNT`/`GROUP BY`) or streams/paginates results instead of loading days of full `boarding_pass` and `passenger` ORM entities into memory in a single transaction.
   * Enforce a sensible maximum date range (and/or pagination) on `/api/reports/occupancy` so a single report request cannot exhaust server memory.
4. **Add monitoring and alerting:**
   * There are currently **no alerts** configured in Observability. Add alerts for container memory utilization (e.g., >80–85%), `OOMKilled` / container restarts, and Envoy `5xx` error rates so the team is notified immediately if this starts happening again.

---

### Confidence and what could not be confirmed

* **Confidence:** **High.** The timing matches down to the millisecond across Envoy logs, APM traces, Kubernetes events, container/JVM memory metrics, and Linux kernel OOM-killer logs—and the pattern reproduced cleanly across all three crashes.
* **What could not be confirmed:**
  * **Who ran the occupancy reports:** All 20 requests to `/api/reports/occupancy` came from IP `10.77.0.1` using Firefox every 2 minutes from `15:35` to `16:13 UTC`, but the observability data does not include user identities, so we cannot tell whether it was an internal staff member, a dashboard/browser tab auto-refreshing, or a scheduled script.
  * **Exact internals of `OccupancyReportService.build`:** We can see the stack trace, single transaction boundary, full-entity SQL query per day, and multi-megabyte response payloads, but without access to the application source code we cannot see every detail of how the in-memory data structures are constructed or serialized.
