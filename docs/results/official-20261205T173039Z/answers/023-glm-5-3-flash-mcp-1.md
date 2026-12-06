# 023-glm-5-3-flash-mcp-1 — GLM-5.3-Flash (mcp #1)

- **Outcome:** `answered`
- **Duration:** 629.7 s
- **Requests / Tool calls:** 19 / 31
- **Cost (list price):** US$ 0.0954

---

I now have a complete picture. Here's what I found.

---

## 1. What happened

Your airline API (`airline-api`) was killed and restarted **three times** by the platform:

| Event | Time (UTC) |
|---|---|
| Application killed by the server (out of memory) #1 | 15:55:08 |
| Application killed #2 | 16:03:08 |
| Application killed #3 | 16:11:08 |
| Last heavy report request received (then they stopped) | 16:13:07 |
| Application stable again from its 16:11:41 restart onwards | 16:11 → now |

Each kill left the service **unreachable for roughly 35–45 seconds** while it restarted, and in the 1–2 minutes before each kill, normal pages slowed from ~1.3 seconds to **6–14 seconds** (users see this as timeouts/hangs). Between the bad spells the system worked normally — which is exactly the "came and went, some things worked, some failed" behaviour you described. There were **no monitoring alerts** during any of this.

## 2. Root cause

**The application container ran out of its allocated memory and the server forcibly killed it — three times.** Two things combined:

1. **The container was already running at ~85–88% of its memory limit (~512 MB) just doing its normal work** — before anything unusual happened.
2. **A very heavy "occupancy report" workload started at 15:35** — requests every 2 minutes, each taking anywhere from 50 seconds to 7.5 minutes, with several running at once. This pushed memory to ~99–100% of the limit, and the Linux kernel killed the Java process each time it hit the ceiling (`Memory cgroup out of memory: Killed process (java)`).

There is also a configuration mismatch making this worse: **the Java program is allowed to use a maximum heap of ~683 MB — bigger than the container's ~512 MB limit** — so Java never feels pressure to free memory before the platform kills it. The trigger traffic stopped after 16:13 and the service has been stable since (no further kills through 18:00).

On "nobody changed anything": I can't verify that. The pod was **created this morning at 13:20**, and the report traffic appears to have started (15:35) and stopped (16:13) on its own. Whatever scheduled those report requests is not visible in the monitoring data — that's worth asking the team about.

## 3. Evidence

- **Kernel logs on node `k8s-app`**: three "Memory cgroup out of memory: Killed process (java)" events at 15:55:08, 16:03:08, 16:11:08, each identifying the airline-api container (constraint `CONSTRAINT_MEMCG` = container memory limit, not the server — the node was only ~30% used).
- **Kubernetes memory metrics**: working set sat at ~430 MB (87–88% of limit) all afternoon, then climbed to ~488–500 MB (99–100%) immediately before each kill; the pattern repeated identically after each restart.
- **Application logs**: three clean startup bursts ("Starting AirlineApplication… Started in 3.7 seconds") at 15:55, 16:03:33 and 16:11:41; Kubernetes also logged "startup probe failed: connection refused" during the gaps.
- **Request traces**: the heavy `GET /api/reports/occupancy` requests ran only between 15:35:07 and 16:13:07 — exactly bracketing your incident window — with durations of 50s–453s; no report ran at 16:03:07 or 16:11:07 because the app was dead at those moments.
- **Latency change-point analysis**: normal endpoints (`/api/flights/...`, `/api/bookings/...`, etc.) spiked 5–15× right before each kill, then recovered after each restart.
- **APM error rate stayed 0%** — misleading: the failures customers saw happened when the app was down or too slow (connections dropped/timed out), which the application can't record about itself. The gateway in front (Envoy) shows only successful 200s in its sampled logs, so I could not capture the exact error codes customers received.

## 4. What to do about it

1. **Give the container more memory and align Java with it.** Raise the airline-api memory limit (e.g., to 1 GB — baseline alone is ~430 MB), and cap the JVM heap so it fits *inside* the container limit (e.g., `-XX:MaxRAMPercentage=50–60`). As configured today, Java's ceiling (683 MB) is larger than the container it lives in, so it can always be killed before it self-protects.
2. **Fix the occupancy report.** A single call taking up to 7.5 minutes, running every 2 minutes, is the trigger. Push the calculation into the database (aggregate SQL), cache results, paginate, add a request timeout, and limit it to one concurrent run.
3. **Find the sender.** Identify what issued those occupancy requests every 2 minutes from 15:35–16:13 (scheduled job? load test?) and confirm whether it should be running against production, and why it stopped at 16:13.
4. **Add alerting so this never goes silent again.** Today three full outages produced zero alerts. Alert on: container restarts / OOM kills, container memory above ~80% of limit, and response-time degradation.
5. **Check what was deployed at 13:20 today** — the pod was created then, which is at odds with "nobody changed anything."

**Confidence:** high on the mechanism (OOM kills, memory climb, exact timing correlation — all directly evidenced). Medium on the exact container limit value (~490–512 MB, derived from two metric readings). Unconfirmed: who sent the occupancy requests and why they stopped, whether the 13:20 pod creation involved a change, and the exact HTTP errors customers saw during the outage seconds.
