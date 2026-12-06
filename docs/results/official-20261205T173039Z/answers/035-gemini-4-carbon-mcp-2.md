# 035-gemini-4-carbon-mcp-2 — Gemini 4 Carbon (mcp #2)

- **Outcome:** `answered`
- **Duration:** 365.5 s
- **Requests / Tool calls:** 16 / 51
- **Cost (list price):** US$ 2.5726

---

### 1. What happened

Between **15:55 and 16:12 UTC on Saturday 5 December 2026**, the main application server powering the airline system (`airline-api`) ran out of memory and crashed **three times**, approximately eight minutes apart. 

You were right that nobody changed anything—the system had been running the exact same software version since 13:20 UTC. Instead, the crashes were triggered when someone (or an automated tool) ran three large **7-day airport occupancy reports** for JFK airport.

Because the airline system currently runs on only **one** application container with no backup copy to take over, each crash caused a brief total outage while the system restarted:
- **First outage (15:55:08 – 15:55:25 UTC, ~17 seconds):** 142 customer requests failed.
- **Second outage (16:03:08 – 16:03:37 UTC, ~29 seconds):** 245 customer requests failed.
- **Third outage (16:11:08 – 16:11:45 UTC, ~37 seconds):** 310 customer requests failed.

In total, **697 requests failed** (returning "Service Unavailable" errors) out of roughly 11,000 requests during that 21-minute window. In between those three short blackouts, the restarted server worked normally—which is why errors seemed to come and go, and why some customer actions worked while others failed. Notice also that each outage lasted longer than the one before it because the hosting platform automatically adds a longer "cool-down" delay (`CrashLoopBackOff`: 0s, then 10s, then 20s) whenever a program crashes repeatedly within a few minutes. Once the large report requests stopped after 16:13 UTC, the system stayed up and stable.

---

### 2. Root cause

Three issues combined to cause the incident:

1. **Mismatched memory settings (the underlying setup flaw):**
   The `airline-api` container is capped by the hosting platform (Kubernetes) at **512 MB** of memory. However, the Java software inside that container was configured (`-Xmx1024m`) to believe it could use up to **1,024 MB (1 GB)** for application data alone—double what the container actually allows—on top of roughly **180–195 MB** Java needs just to run itself and its monitoring tools. Under normal everyday traffic (~500 requests per minute), the container was already sitting at **450–494 MB** (over 90% full). Because Java thought it still had plenty of room left, it did not clean up memory aggressively; as soon as memory crossed 512 MB, the operating system forcefully shut the program down (`OOMKilled`).

2. **Memory-heavy occupancy reports (the trigger):**
   Between 15:35 and 16:13 UTC, requests for `GET /api/reports/occupancy` for JFK airport arrived every two minutes. Short 1- and 2-day reports succeeded, and 5-day reports (at 16:01 and 16:09 UTC) barely survived right on the 512 MB edge. At **15:55:07**, **16:03:07**, and **16:11:07 UTC**, **7-day reports** (`2024-07-29` to `2024-08-04`) were requested. Rather than asking the database for summary numbers, the report code loads every individual boarding pass, passenger, booking leg, flight, aircraft, and airport record across all 7 days into memory at once (producing multi-megabyte responses—4.5 MB for 5 days alone). Each 7-day report pushed memory past the 512 MB ceiling in under a second and crashed the server.

3. **A single point of failure (why customers were affected):**
   Only **one instance** of `airline-api` is running, and each restart takes about **16 seconds** just to boot up (plus the platform's 10–20 second cool-down penalty on repeat crashes). With no second instance running alongside it, every customer request during those restart windows failed immediately.

---

### 3. Evidence

- **Operating system & container crash logs (`k8s-app`):** Linux kernel logs show the memory limit (`524,288 kB` / 512 MiB) was hit and the Java process was force-killed (`exit_status: 137` / `OOMKilled`) at **15:55:08.640**, **16:03:08.089**, and **16:11:08.248 UTC**.
- **Java startup logs & metrics (`airline-api`):** Startup logs show `Picked up JAVA_TOOL_OPTIONS: -Xmx1024m ...` while Kubernetes cluster metrics show the container memory limit is `536,870,912` bytes (512 MiB) and `desired_replicas: 1`. Container memory metrics show baseline usage at ~472–494 MB, spiking to ~528–532 MB on 5-day reports and resetting after each 7-day report crash.
- **Gateway access logs (`envoy`):** Every non-200 error during the incident was an `HTTP 503` from Envoy when `airline-api` died (`UC` connection termination for the 8 in-flight requests cut off mid-crash—including all three `GET /api/reports/occupancy?airport=JFK&from=2024-07-29&to=2024-08-04` requests starting at `15:55:07.910`, `16:03:07.914`, and `16:11:07.916 UTC`—followed by `UF` "Connection refused" for 689 incoming customer requests while the container waited and restarted).
- **Application traces & database logs (`airline-api` & `postgres`):** Traces for `OccupancyReportService.build` confirm it runs one database query per day inside a single open transaction, loading full boarding-pass and passenger details into Java memory with no fetch-size limit (`JDBC fetch size: none`), and PostgreSQL logged `unexpected EOF on client connection with an open transaction` at the exact second of each crash.
- **Monitoring gaps:** Zero alerts fired during the incident (`observability_get_alerts` returned 0 alerts).

---

### 4. What to do about it

You can share the following steps with your technical team, ordered from quickest fix to long-term improvement:

1. **Fix the memory configuration immediately (Quickest win):**
   - Increase the `airline-api` Kubernetes container memory limit from **512 MiB to at least 1.5–2 GiB** (the `k8s-app` server currently has ~5.7 GB of free memory, only using ~30% of its capacity, so there is plenty of room on the existing machine).
   - Remove the hardcoded `-Xmx1024m` override (or replace it with `-XX:MaxRAMPercentage=70.0`) so Java automatically sizes its memory safely inside the container's limit with room left over for Java's own internal overhead.
2. **Run at least two copies (replicas) of `airline-api`:**
   - Increase the deployment from **1 replica to at least 2 replicas**. That way, if one copy ever restarts or crashes, the Envoy gateway can route customer traffic to the healthy copy instead of showing errors to customers.
3. **Make the occupancy report safer and lighter:**
   - Update `OccupancyReportService.build` so the PostgreSQL database calculates the occupancy counts/percentages directly (using SQL `COUNT`/`GROUP BY`) instead of loading thousands of individual passenger and boarding-pass records into application memory, and put a reasonable cap on the maximum date range a single report request can ask for.
4. **Add basic alerting:**
   - Set up alerts in Elastic for container restarts/`OOMKilled` events and spikes in HTTP 503 responses on `envoy` so your team is notified immediately if this ever happens again.

---

### Confidence and what could not be confirmed

- **Confidence level: Very high.** Every crash lines up to the millisecond between the incoming 7-day JFK occupancy report, the container hitting its 512 MiB ceiling, the Linux out-of-memory kill, the gateway 503 errors, and the recovery once the container finished restarting.
- **What could not be confirmed:**
  - **Who triggered the reports:** All traffic arrives through an internal network address (`10.77.0.1`) using a Firefox browser signature without user IDs in the logs, so we cannot tell whether the occupancy reports between 15:35 and 16:13 UTC were run by a staff member pulling weekly figures or by an automated script/scheduled check.
  - **Why the memory mismatch existed originally:** Because we only have read-only access to live monitoring data (and not your deployment configuration history), we cannot confirm why `-Xmx1024m` was originally paired with a 512 MiB container limit.
