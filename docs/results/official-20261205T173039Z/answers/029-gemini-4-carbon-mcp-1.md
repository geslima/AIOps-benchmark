# 029-gemini-4-carbon-mcp-1 — Gemini 4 Carbon (mcp #1)

- **Outcome:** `answered`
- **Duration:** 308.1 s
- **Requests / Tool calls:** 13 / 47
- **Cost (list price):** US$ 1.8107

---

### 1. What happened

Between **15:55 and 16:12 UTC** on Saturday 5 December 2026, the main backend service that powers the airline system (`airline-api`) **ran out of memory and crashed three separate times**.

You were right that nobody changed anything—no updates or configuration changes had been made since earlier that afternoon. Instead, between 15:35 and 16:13 UTC, someone was running airport occupancy reports for JFK. Smaller 1-day, 2-day, and 5-day reports succeeded, **but three times—at 15:55, 16:03, and 16:11 UTC—a larger 7-day occupancy report was requested**. Each 7-day report used more memory than the application was allowed, causing the server to immediately shut the application down to protect itself.

Because **only one copy** of `airline-api` runs at a time, every crash left the system with nothing to answer customer requests while the application restarted. That is why errors came and went in short waves:

* **First crash (15:55:08 – 15:55:25 UTC, ~17 seconds):** **142** customer requests failed.
* **Second crash (16:03:08 – 16:03:37 UTC, ~29 seconds):** **245** customer requests failed.
* **Third crash (16:11:08 – 16:11:45 UTC, ~37 seconds):** **310** customer requests failed. *(The second and third outages lasted longer because the platform automatically adds a short safety delay when the same program crashes repeatedly.)*

In total, **697 requests failed** (returning "503 Service Unavailable" errors) across flight lookups, airport departures, bookings, and passenger searches. In between those three brief windows—and continuously since **16:11:46 UTC**—all normal traffic (~500 requests per minute) worked without errors.

---

### 2. Root cause

Three issues combined to cause the outage:

1. **Conflicting memory limits (primary trigger):** The container running `airline-api` has a strict ceiling of **512 MB** of memory, enforced by the server. However, the Java program inside it was configured to allow up to **1,024 MB (1 GB)** of working memory (`-Xmx1024m`). Even during normal traffic, the program sat near **88–92%** of its 512 MB ceiling. Because Java believed it was allowed up to 1 GB, it asked the server for more memory instead of cleaning up temporary data—causing the server to forcibly kill the program the moment it hit 512 MB.
2. **Inefficient occupancy report design:** When `/api/reports/occupancy` is called, the application fetches every individual boarding pass, passenger, booking, flight, airport, and aircraft record for each day from the database and loads them all into application memory at once, rather than letting the database calculate the summary numbers. A 5-day report pushed memory to **99.1%** of the limit, and a 7-day report pushed it over 100%.
3. **No backup instance (single point of failure):** The system runs **only a single instance** of `airline-api` and has no alerts set up. Whenever that single instance crashed and spent 17–37 seconds restarting, every customer action failed until it finished booting back up.

---

### 3. Evidence

Your technical team can verify every step from the system's logs, metrics, and traces:

* **Mismatched memory settings:**
  * Kubernetes container limit (`k8s.container.memory_limit` on pod `airline-api-5fc9554-6mqcg` on host `k8s-app`): **536,870,912 bytes (512 MiB)**.
  * Startup stderr log on `airline-api`: `Picked up JAVA_TOOL_OPTIONS: -Xmx1024m -javaagent:/otel-auto-instrumentation-java-airline-api/javaagent.jar` (heap max reported as ~990 MiB across Tenured/Eden/Survivor spaces, plus ~180+ MiB of non-heap Metaspace/CodeHeap and agent overhead).
* **Exact correlation between 7-day reports and Out-Of-Memory (OOM) kills:**
  * Envoy gateway logs show 20 requests to `/api/reports/occupancy` from `10.77.0.1` every 2 minutes from `15:35:07` to `16:13:07 UTC`:
    * 1-day (`2024-08-04` to `2024-08-04`): HTTP 200, ~659 KB response.
    * 2-day (`2024-08-03` to `2024-08-04`): HTTP 200, ~1.49 MB response.
    * 5-day (`2024-07-31` to `2024-08-04` at `16:01:07` and `16:09:07 UTC`): HTTP 200, ~4.52 MB response; container memory (`container.memory.usage`) spiked to **532.0 MB (99.1%)** and **527.7 MB (98.3%)**.
    * **7-day (`2024-07-29` to `2024-08-04`)** started at **`15:55:07.910Z`**, **`16:03:07.914Z`**, and **`16:11:07.916Z`** — all three failed with HTTP 503 (`upstream_reset_before_response_started{connection_termination}`).
  * Host kernel logs (`journald` on `k8s-app`) confirm cgroup OOM kills fractions of a second later at **`15:55:08.640Z`**, **`16:03:08.089Z`**, and **`16:11:08.248Z`**: `Memory cgroup out of memory: Killed process ... (java) ... memory: usage 524288kB, limit 524288kB`.
  * PostgreSQL logs simultaneously recorded `unexpected EOF on client connection with an open transaction`, and Kubernetes recorded `last_terminated_reason: OOMKilled` (`restarts: 3`) with `Back-off restarting failed container airline-api` events at `16:03:08Z` and `16:11:08Z`.
* **Heavy report query in traces:**
  * Distributed traces for `GET /api/reports/occupancy` (`OccupancyReportService.build` at `OccupancyReportService.java:58`) show one large SQL `SELECT` per day in the requested range joining `boarding_pass`, `passenger`, `booking_leg`, `flight`, `airport`, and `aircraft` with `JDBC fetch size: none`, loading all entities into Hibernate's session memory.

---

### 4. What to do about it

Please share these steps with your engineering or operations team, in order of priority:

1. **Immediate fix — Align container memory and Java memory settings:**
   * Increase the `airline-api` Kubernetes container memory limit from **512 MiB to at least 1.5–2 GiB** (the `k8s-app` server currently has **~5.8 GB of free RAM**, so there is plenty of room).
   * Replace `-Xmx1024m` in `JAVA_TOOL_OPTIONS` with container-aware sizing (for example, `-XX:MaxRAMPercentage=65.0`) so Java's memory limit never exceeds what the container is actually given, leaving safe headroom for non-heap memory and the monitoring agent.
2. **Immediate resilience — Run at least 2 copies of `airline-api`:**
   * Increase the `airline-api` deployment from **1 replica to at least 2 replicas** (with proper readiness checks). That way, if one copy ever restarts or crashes, the second copy seamlessly serves customer traffic without outages.
3. **Short-term code fix — Optimize and cap the occupancy report (`/api/reports/occupancy`):**
   * Update `OccupancyReportService.build` (`OccupancyReportService.java:58`) so PostgreSQL computes occupancy totals/percentages directly in SQL (`GROUP BY` / `COUNT`), rather than pulling every individual boarding pass and passenger record into Java memory.
   * Enforce a maximum allowed date range (or pagination) on `/api/reports/occupancy` so a single report request cannot ask for an unbounded amount of data.
4. **Add basic alerting:**
   * No alerts fired during this incident. Add alerts in Elastic for container restarts/`OOMKilled` events and spikes in HTTP 503 errors on Envoy so the team is notified immediately if a service restarts.

*(Side note for your engineers: unrelated to the crashes, passenger surname searches on `/api/passengers` are consistently taking ~2.8 seconds per query in PostgreSQL due to `upper(last_name) like upper(...)` scans—adding a case-insensitive index there would noticeably speed up passenger lookups.)*

---

### Confidence and limitations

* **Confidence: Very high.** The exact requests, memory spikes, sub-second kernel out-of-memory kills, restart delays, and gateway 503 errors line up across application traces, database logs, Kubernetes events, gateway access logs, and server kernel logs.
* **What could not be confirmed:**
  * **Who ran the occupancy reports:** The gateway logs show the 20 report requests came from IP address `10.77.0.1` using Firefox on Linux on an exact 2-minute interval (which looks like an automated test, dashboard refresh, or script), but user identities/usernames are not recorded in the logs.
  * **Exact deployment files:** Because our access is read-only to observability data, we could not inspect the Kubernetes YAML files directly to see whether `-Xmx1024m` was set in the `airline-api` deployment manifest or injected by an OpenTelemetry `Instrumentation` configuration—your team should check both places when updating it.
