# 057-gemini-4-carbon-mcp-3 — Gemini 4 Carbon (mcp #3)

- **Outcome:** `answered`
- **Duration:** 330.0 s
- **Requests / Tool calls:** 12 / 44
- **Cost (list price):** US$ 2.2550

---

### 1. What happened

Between **15:55 and 16:12 UTC** on Saturday 5 December 2026, the main backend service that powers the airline system (`airline-api`) ran out of memory and crashed **three times**, approximately eight minutes apart:

* **First crash (15:55:08 UTC):** Service was down for **~19 seconds** (15:55:06–15:55:25 UTC), causing **142** customer requests to fail.
* **Second crash (16:03:08 UTC):** Service was down for **~31 seconds** (16:03:06–16:03:37 UTC), causing **245** customer requests to fail.
* **Third crash (16:11:08 UTC):** Service was down for **~39 seconds** (16:11:06–16:11:45 UTC), causing **310** customer requests to fail.

In total, **697 out of 15,013 requests** failed with **HTTP 503 ("Service Unavailable")** errors across all features (flight lookups, airport departures, bookings, and passenger searches).

This matches what your customers described:
* **Why it came and went:** Only **one copy** of `airline-api` was running. Each time it crashed, everything failed for 20–40 seconds while the hosting platform (Kubernetes) restarted it, and then everything worked normally again until the next crash. Each outage lasted longer than the one before because Kubernetes automatically adds an increasing "cool-down" delay (`CrashLoopBackOff`) when a program crashes repeatedly within a few minutes.
* **Why it happened even though nobody changed anything:** No code or setting was changed during the incident. Instead, someone (or an automated tool) ran a series of **JFK Airport Occupancy Reports** every two minutes between 15:35 and 16:13 UTC. Reports for 1, 2, or 5 days succeeded, but the three times a **7-day report** (`2024-07-29` to `2024-08-04`) was requested—at **15:55:07**, **16:03:07**, and **16:11:07 UTC**—it immediately pushed the service past its memory ceiling and crashed it. After 16:13 UTC, those report requests stopped, and the system stayed stable.

---

### 2. Root cause

Three issues combined to turn a single report request into a full customer outage:

1. **A memory-heavy Occupancy Report (`/api/reports/occupancy`):**
   Rather than asking the database to count passengers and seats per flight, the report (`OccupancyReportService.build`) loops day-by-day inside a single database transaction and loads **every individual boarding pass, passenger, booking leg, flight, aircraft, and airport record** into application memory at once. Even a 5-day JFK report produced a **4.5 MB** response and pushed memory right to the brink (~507 MiB out of 512 MiB); a 7-day report exceeded the limit in less than a second.
2. **Mismatched memory settings (Java thinks it has 1,024 MiB, but its container is capped at 512 MiB):**
   The container running `airline-api` has a strict memory limit of **512 MiB**, after which the operating system forcefully kills it. However, the Java runtime inside that container was configured with `-Xmx1024m` (`JAVA_TOOL_OPTIONS`), telling Java it is allowed to use up to **1,024 MiB** of memory for application data alone—double the container's entire allowance, before even counting ~175 MB of Java internal memory and monitoring agent overhead. Because Java thought it still had plenty of room left, it kept requesting more memory from the operating system instead of cleaning up unused memory early, causing the operating system's Out-Of-Memory (OOM) killer to terminate the whole service.
3. **No backup copy (single point of failure):**
   `airline-api` is configured to run only **1 instance** (`desired: 1`). When that single instance was killed and took ~16 seconds to boot up (plus the restart penalty delay), there was no second copy available to handle customer traffic, so the gateway (`envoy`) rejected all incoming requests.

---

### 3. Evidence

* **Exact crash trigger (Gateway logs):** Every two minutes from 15:35:07 to 16:13:07 UTC, requests arrived from `10.77.0.1` for `/api/reports/occupancy?airport=JFK`.
  * 1-day (`2024-08-04`) and 2-day (`2024-08-03` to `2024-08-04`) reports returned 200 OK (~0.66 MB and ~1.49 MB).
  * 5-day (`2024-07-31` to `2024-08-04`) reports at `16:01:07` and `16:09:07 UTC` returned 200 OK (~4.52 MB), spiking container memory usage from ~450 MiB to **503–507 MiB** (just below the 512 MiB cap).
  * All three 7-day (`2024-07-29` to `2024-08-04`) requests—started at **`15:55:07.910Z`**, **`16:03:07.914Z`**, and **`16:11:07.916Z`**—were severed mid-flight (`HTTP 503`, Envoy flag `UC` / `connection_termination`) at the exact millisecond of each crash.
* **Operating system & Kubernetes logs (`k8s-app`):**
  * Linux kernel logs recorded three cgroup Out-Of-Memory kills of the `java` process (`airline-api`) at **`15:55:08.640Z`**, **`16:03:08.089Z`**, and **`16:11:08.248Z`**, each showing `memory: usage 524288kB, limit 524288kB` (512 MiB).
  * Kubernetes cluster metrics confirm `airline-api-5fc9554-6mqcg` has `memory_limit = 536,870,912` bytes (512 MiB), `restarts = 3`, `last_terminated_reason = OOMKilled`, and `deployment.desired = 1`.
  * Kubernetes events show `Back-off restarting failed container airline-api` during the 16:03 and 16:11 restarts, explaining why each outage grew longer.
* **Application startup logs & traces:**
  * `airline-api` startup logs explicitly show: `Picked up JAVA_TOOL_OPTIONS: -Xmx1024m -javaagent:/otel-auto-instrumentation-java-airline-api/javaagent.jar`.
  * Distributed traces for `GET /api/reports/occupancy` (`OccupancyReportService.build`, line 58) confirm it runs one unpaginated SQL `SELECT` per day joining `boarding_pass`, `passenger`, `booking_leg`, `flight`, `airport`, and `aircraft` with `JDBC fetch size: none` inside a single transaction.
* **Server capacity:** The underlying application server (`k8s-app`) was healthy throughout, with **~5.8 GB of free RAM** (~70% free) and **~96% idle CPU**—so the server itself did not run out of resources.

---

### 4. What to do about it

Please share the following action items with your engineering / operations team, in priority order:

1. **Right-size the container memory and Java memory settings (Immediate quick fix):**
   * Increase the `airline-api` Kubernetes container memory request and limit from `512Mi` to at least **`1.5Gi`–`2Gi`** (the `k8s-app` server currently has ~5.8 GB of unused RAM available).
   * Ensure Java's maximum heap (`-Xmx` or `-XX:MaxRAMPercentage=50.0` in `JAVA_TOOL_OPTIONS`) is **always significantly smaller** than the container memory limit (for example, `-Xmx1024m` inside a `2Gi` container) so there is room for Java's internal memory and the monitoring agent without triggering an OS kill.
2. **Run at least two copies of `airline-api` (Immediate resilience fix):**
   * Increase the `airline-api` deployment replica count from **1 to at least 2** (with readiness probes configured) so that if one copy ever restarts or crashes, customer traffic automatically goes to the healthy copy with zero downtime.
3. **Fix the Occupancy Report query and cap the date range (Permanent code fix):**
   * Update `OccupancyReportService.build` (`OccupancyReportService.java:58`) so PostgreSQL calculates flight occupancy counts directly in SQL (`COUNT` / `GROUP BY`), rather than loading every individual passenger and boarding pass record into Java memory.
   * Add a sensible maximum date range (or pagination) on `/api/reports/occupancy` so a single large report request cannot consume unbounded memory.
4. **Add alerting (Visibility fix):**
   * Zero alerts fired in Elastic during this incident. Add alerts for **container `OOMKilled` / pod restarts** and **Envoy HTTP 5xx error rate** so your team is notified immediately if this happens again.
   * *(Optional side note for your engineers: unrelated to the crashes, passenger last-name searches on `/api/passengers` are taking ~2.8 seconds per query in PostgreSQL due to a case-insensitive `UPPER(last_name) LIKE ...` scan—adding a functional database index on `UPPER(last_name)` would speed that up considerably.)*

---

### Confidence and what could not be confirmed

* **Confidence:** **Very high.** The logs, memory metrics, database traces, and gateway records align to the exact millisecond across all three crashes and account for all 697 failed requests.
* **What could not be confirmed:**
  * **Who ran the report:** All traffic passes through the gateway from internal address `10.77.0.1` using a Firefox user-agent, so I cannot tell from Elastic alone whether the 2-minute `/api/reports/occupancy` requests came from a staff member, a customer/partner integration, or an automated test script.
  * **Exact report business logic:** While database traces and stack traces show the exact SQL queries and line numbers (`OccupancyReportService.java:58`), I do not have access to your source code repository to see what fields the report outputs and whether all passenger details were intentionally included or fetched by mistake.
