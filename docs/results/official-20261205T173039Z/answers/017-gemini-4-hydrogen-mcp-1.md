# 017-gemini-4-hydrogen-mcp-1 — Gemini 4 Hydrogen (mcp #1)

- **Outcome:** `answered`
- **Duration:** 173.4 s
- **Requests / Tool calls:** 12 / 49
- **Cost (list price):** US$ 0.7602

---

### 1. What happened

Between **15:54 and 16:15 UTC on Saturday 5 December 2026**, the main application behind your airline system (**`airline-api`**) ran out of memory and crashed **three times**, roughly every 8 minutes (`15:55`, `16:03`, and `16:11 UTC`).

Because the system was running only **one copy** of this application at the time, every crash caused a brief total outage while it restarted and waited to come back online. During those three restarts, the gateway in front of it rejected **697 customer requests** with temporary "service unavailable" errors (`503`):
* **15:55:14 – 15:55:26 UTC:** 142 requests failed
* **16:03:14 – 16:03:45 UTC:** 245 requests failed
* **16:11:14 – 16:11:46 UTC:** 310 requests failed

Each outage lasted slightly longer than the previous one (from ~12 seconds to ~32 seconds) because Kubernetes began delaying restarts (`CrashLoopBackOff`) after repeated crashes. Between restarts, everything worked normally, which is why the errors seemed to come and go and affected random actions (flight lookups, bookings, airport departures, and passenger searches). After `16:12 UTC`, the crashes stopped and there were no further errors.

---

### 2. Root cause

No one needed to change anything for this to happen—the failure was triggered by **a sequence of multi-day occupancy report requests** hitting an application that did not have enough memory headroom or proper memory limits configured:

1. **A memory-heavy report endpoint (`GET /api/reports/occupancy`) was queried with progressively wider date ranges.**
   Starting at `15:35 UTC` and continuing every 2 minutes until `16:13 UTC`, requests were made to generate JFK airport occupancy reports. Each extra day in the date range significantly increased the amount of data loaded and returned (for example, a 1-day report returned ~659 KB, a 2-day report ~1.49 MB, and a 5-day report ~4.52 MB).
   * Each **5-day report** (`16:01` and `16:09 UTC`) caused a sharp jump in memory usage, pushing the container to **98–99%** of its memory limit.
   * Each **7-day report** (`15:55:07`, `16:03:07`, and `16:11:07 UTC`) pushed the container over its **512 MiB** memory cap within a fraction of a second, causing the server's operating system to immediately kill the application (`OOMKill`).

2. **The container's memory limit (512 MiB) was too small—and smaller than Java's own memory target (~1,024 MiB).**
   The application normally uses about **450 MiB** just to run regular traffic—already **88%** of its **512 MiB** container limit, leaving only ~62 MiB of breathing room. Worse, the Java runtime inside the container was configured with a maximum heap size of roughly **1 GiB** (`1,024 MiB`), which is twice the container's actual limit. Because Java thought it had up to 1 GiB available, it did not aggressively clean up memory before the operating system abruptly killed it at 512 MiB.

3. **Only one copy (replica) was running.**
   Because `airline-api` had only a single running instance (`1 desired / 1 available`), every restart took the entire API offline for all customers until the new instance finished booting.

Once the occupancy report requests stopped after `16:13 UTC`, memory stayed below the 512 MiB cap and the errors stopped.

---

### 3. Evidence

* **System / kernel logs (`logs-journaldreceiver.otel-default` on node `k8s-app`):**
  Recorded exact out-of-memory kills on `airline-api` (`exit_status: 137`) at the 512 MiB (`524,288 kB`) cgroup limit:
  * `15:55:08.640Z` — `Memory cgroup out of memory: Killed process 6974 (java)` (`memory: usage 524288kB, limit 524288kB`)
  * `16:03:08.089Z` — `Memory cgroup out of memory: Killed process 35018/35029 (java)` (`memory: usage 524288kB, limit 524288kB`)
  * `16:11:08.248Z` — `Memory cgroup out of memory: Killed process 36586/36602 (java)` (`memory: usage 524288kB, limit 524288kB`)
* **Kubernetes events (`logs-k8seventsreceiver.otel-default` & `metrics-k8sclusterreceiver.otel-default`):**
  Confirmed pod `airline-api-5fc9554-6mqcg` restarted 3 times (`last_terminated_reason: OOMKilled`), entered `CrashLoopBackOff` at `16:03` and `16:11`, and had only 1 replica configured.
* **Gateway access logs (`logs-filelogreceiver.otel-default` for `envoy`):**
  * Steady overall traffic (~500 requests/minute) throughout the afternoon, with **697 HTTP 503** errors (`Connection_refused` / `upstream_reset_before_response_started`) clustered solely during the three restarts (`142` at `15:55`, `245` at `16:03`, `310` at `16:11`), affecting flights (`218`), departures (`169`), bookings (`152`), airports (`124`), passengers (`31`), and occupancy reports (`3`).
  * All 20 `/api/reports/occupancy` requests occurred between `15:35:15` and `16:13:15 UTC`. All three 7-day requests (`from=2024-07-29&to=2024-08-04` at `15:55:07.910Z`, `16:03:07.914Z`, and `16:11:07.916Z`) were terminated mid-request (`503`) milliseconds before each OOM kill.
* **Container & JVM memory metrics (`metrics-kubeletstatsreceiver.otel-default` & `metrics-generic.otel-default`):**
  * Container memory limit was `536,870,912` bytes (**512 MiB**), while baseline usage was ~450 MiB (88%) before `15:35`.
  * After the 5-day reports at `16:01:07` and `16:09:07`, Java's long-lived (`Tenured Gen`) heap jumped from ~93–95 MiB to **144–150 MiB**, and container memory spiked to **99.2%** (`16:02`) and **98.3%** (`16:10`) right before the 7-day requests killed the container.
  * JVM memory pool limits (`Tenured Gen` 682.7 MiB + `Eden` 273.1 MiB + `Survivor` 34.1 MiB × 2) totaled **~1,024 MiB**, exceeding the 512 MiB container limit.
* **Database & host health (`k8s-db`, `postgres`, `k8s-app`):**
  Both hosts had plenty of CPU and memory free (`k8s-app` ~4% CPU / 30% RAM; `k8s-db` ~24% CPU / 20% RAM). Postgres only logged `unexpected EOF on client connection` at the exact seconds `airline-api` was killed.

---

### 4. What to do about it

Ask your engineering/operations team to make the following changes:

1. **Increase the container memory limit and align Java's memory settings:**
   * Raise the Kubernetes memory limit for `airline-api` from **512 MiB** to at least **1 GiB – 1.5 GiB** (or size it based on realistic peak report usage), since baseline usage alone is already ~450–475 MiB.
   * Ensure the JVM's maximum heap setting (`-Xmx` or `-XX:MaxRAMPercentage`) is explicitly configured to fit safely *inside* the container limit (leaving enough room for non-heap/metaspace and native memory, which currently take ~300+ MiB).
2. **Run multiple copies (replicas) of `airline-api`:**
   * Increase the deployment from **1 replica to at least 2 replicas** (with readiness probes properly configured) so that if one instance restarts, customer traffic continues flowing to the other without downtime.
3. **Limit or optimize the `/api/reports/occupancy` endpoint:**
   * Enforce a maximum allowed date range (and/or pagination) so a single report request cannot pull unlimited days of data into memory at once.
   * Investigate why memory usage climbed and stayed elevated (`Tenured Gen` rose from 55 MiB to 91+ MiB and container usage kept creeping slowly upward even after `16:15` to 475 MiB by `17:46 UTC`), to rule out a memory leak or unbounded in-memory caching.
4. **Add alerting on pod restarts and memory saturation:**
   * Currently there were **0 observability alerts** configured when this happened. Add alerts for container memory utilization > 85–90%, `OOMKilled` / pod restart events, and HTTP `5xx` error spikes.

---

### Confidence and what could not be confirmed

* **Confidence:** **High.** The exact timestamps of the 7-day report requests, the kernel OOM-kill logs at the 512 MiB limit, the JVM memory spikes, the Kubernetes restart events, and the Gateway `503` error bursts all align down to the millisecond.
* **Could not be confirmed from telemetry alone:**
  1. **Kubernetes configuration and environment variables:** We cannot read deployment YAML files or container environment variables (such as `JAVA_TOOL_OPTIONS`) from Elastic to see *why* Java was given a ~1 GiB heap limit inside a 512 MiB container, nor can we inspect a JVM Native Memory Tracking (NMT) breakdown of the ~300+ MiB non-heap/native memory baseline.
  2. **Application source code:** We cannot see the Java code for `/api/reports/occupancy` to confirm whether it buffers all results in memory or caches them, though the telemetry shows sharp memory growth and retention during those requests.
  3. **Who triggered the reports:** Gateway logs show the occupancy report requests came from `10.77.0.1` with a Firefox browser user-agent (the same client IP/user-agent as all other traffic in this environment) and stopped after `16:13 UTC`, but telemetry does not identify the specific user or automated script behind them.
