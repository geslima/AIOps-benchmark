# 060-gemini-4-hydrogen-mcp-3 — Gemini 4 Hydrogen (mcp #3)

- **Outcome:** `answered`
- **Duration:** 159.9 s
- **Requests / Tool calls:** 11 / 48
- **Cost (list price):** US$ 1.1728

---

### 1. What happened

Between **15:54 and 16:15 UTC on Saturday 5 December 2026**, the main airline web service (`airline-api`) crashed and restarted **three times**, roughly every 8 minutes:

1. **15:55:06 – 15:55:25 UTC** (~19 seconds down): **142** customer requests failed.
2. **16:03:06 – 16:03:37 UTC** (~31 seconds down): **245** customer requests failed.
3. **16:11:06 – 16:11:45 UTC** (~39 seconds down): **310** customer requests failed.

In total, **697 customer requests** failed with service-unavailable errors (`HTTP 503`) across flight lookups, airport departure boards, booking lookups, airport details, passenger searches, and occupancy reports.

Because the system automatically restarted the service after each crash, everything worked normally during the ~7-minute gaps between crashes, and stopped failing once the crashes ended after 16:13 UTC. That is why the problem appeared to "come and go" even though nobody had changed anything.

---

### 2. Root cause

The outages were caused by a combination of **three things**:

1. **Large occupancy report requests pushed the service out of memory (the immediate trigger):**
   Between **15:35 and 16:13 UTC**, a user or automated client requested an airport occupancy report (`/api/reports/occupancy` for JFK) every 2 minutes with varying date ranges.
   - Short 1- and 2-day reports returned ~0.7 MB to ~1.5 MB of data and succeeded.
   - 5-day reports (at **16:01** and **16:09 UTC**) returned ~4.5 MB of data in a single response and pushed the service's memory usage to **98–99%** of its allowed limit.
   - Each time a **7-day report** was requested (**15:55:07**, **16:03:07**, and **16:11:07 UTC**), the memory needed to build the response pushed the service over its memory limit within one second, causing the server's operating system to immediately kill it to protect the host machine (**Out-Of-Memory / OOM kill**).
   - Once those report requests stopped after **16:13 UTC**, no further crashes or errors occurred.

2. **The service was already running with almost no memory headroom and no Java memory cap:**
   The `airline-api` container is given a hard memory limit of **512 MiB**, but even during normal, everyday traffic it was already using **450–483 MiB (88–93% of its limit)**. On top of that, Java was launched without an explicit memory cap suited to a 512 MiB container, leaving almost no room to absorb a spike from a heavy report.

3. **There was only a single copy of the service running (no backup):**
   The `airline-api` service is configured to run only **1 copy (replica)**. Whenever that single copy was killed for running out of memory, the entire airline API went completely offline until Kubernetes restarted it and it finished booting (~19 seconds the first time, growing to 31 and 39 seconds as Kubernetes added automatic restart delays after repeated crashes).

---

### 3. Evidence

- **Out-of-Memory (OOM) kills in system logs (`k8s-app`):**
  Kernel logs recorded `Memory cgroup out of memory: Killed process ... (java)` at **15:55:08** (implied by container restart/probe events and identical OOM pattern; confirmed explicitly in kernel logs at **16:03:08 UTC** and **16:11:08 UTC** with ~520 MB anonymous memory + ~45 MB file memory against the 512 MiB cgroup limit).
- **Kubernetes pod restarts and health-check failures:**
  Kubernetes events for pod `airline-api-5fc9554-6mqcg` show **3 container restarts** total for the day—at **15:55**, **16:03**, and **16:11 UTC**—with `Back-off restarting failed container` delays before the second and third restarts, and `Startup probe failed ... connection refused` while the application was booting back up.
- **Gateway error logs (`envoy`):**
  Outside of initial cluster startup at 13:20 UTC, the **only** errors all day were the **697 HTTP 503 responses** during those three exact windows (`142` at 15:55, `245` at 16:03, and `310` at 16:11), caused by the connection dropping mid-request when the service was killed and `Connection refused` while it restarted.
- **Correlation with `/api/reports/occupancy` requests and memory metrics:**
  - Every `/api/reports/occupancy` request came from client `10.77.0.1` every 2 minutes from **15:35:07 to 16:13:07 UTC**.
  - Container memory utilization jumped to **99.2%** (`511.7 MB`) right after the 5-day report at **16:01:07** and **98.3%** (`506.8 MB`) right after the 5-day report at **16:09:07**.
  - All three OOM kills occurred less than 1 second after a 7-day report (`from=2024-07-29&to=2024-08-04`) started at **15:55:07.910**, **16:03:07.914**, and **16:11:07.916 UTC** (with Envoy logging the aborted connection after 735 ms, 199 ms, and 362 ms respectively).
- **Database and host health:**
  The underlying hosts (`k8s-app`, `k8s-db`, `k8s-cp`) had plenty of free memory and no memory pressure. The PostgreSQL database was healthy and only logged `unexpected EOF on client connection with an open transaction` when `airline-api` was abruptly killed mid-request.

---

### 4. What to do about it

Share these recommendations with your engineering or operations team:

1. **Give `airline-api` more memory and set Java's memory limit properly:**
   - Increase the container memory limit from **512 MiB** to at least **1 GiB – 1.5 GiB** so normal traffic isn't sitting at ~90% capacity.
   - Configure Java's memory settings explicitly (for example, setting `-XX:MaxRAMPercentage` or `-Xmx` comfortably below the container limit, leaving room for Java's non-heap memory and monitoring agent) so Java cleans up memory rather than exceeding the container limit and getting killed by the OS.
2. **Run at least 2 (preferably 2–3) copies of `airline-api`:**
   - Increasing the deployment from **1 replica to 2+ replicas** ensures that even if one copy crashes or restarts, the other(s) keep serving customers so requests don't fail across the whole site.
3. **Limit or paginate `/api/reports/occupancy`:**
   - Enforce a maximum date range (or require pagination/streaming) on the occupancy report endpoint so a single request cannot pull megabytes of data into memory at once.
4. **Set up alerts for container restarts and high memory usage:**
   - There were **no active observability alerts** configured during this incident. Adding alerts when a pod restarts (OOMKill) or stays above ~80–85% memory will warn the team before customers are affected.
   - *(Optional minor note: passenger searches on `/api/passengers` consistently take ~2.8 seconds per request due to a slow database lookup; while that did not cause this outage, the team may want to add a database index for case-insensitive last-name searches.)*

---

### Confidence and what could not be confirmed

- **Confidence:** **High** that the three outages were caused by OOM kills of the single `airline-api` pod triggered by 7-day `/api/reports/occupancy` requests on an under-provisioned 512 MiB container.
- **Could not confirm:**
  - Because I only have read-only access to logs, metrics, and traces (not the application source code or Kubernetes configuration files), I cannot confirm the exact internal code path in `/api/reports/occupancy` that allocated the memory or whether the service also retains part of that data in a cache.
  - I cannot confirm who or what triggered the occupancy report requests from `10.77.0.1` between 15:35 and 16:13 UTC, or why they stopped at 16:13 UTC.
  - For the first crash at 15:55:08, the kernel OOM log lines themselves were not captured in the sample window (unlike 16:03:08 and 16:11:08, where full kernel OOM logs were recorded), though Kubernetes recorded the exact same container restart, `OOMKilled` termination reason, and aborted connection pattern.
