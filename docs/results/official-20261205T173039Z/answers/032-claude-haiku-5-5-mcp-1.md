# 032-claude-haiku-5-5-mcp-1 — Claude Haiku 5.5 (mcp #1)

- **Outcome:** `answered`
- **Duration:** 90.4 s
- **Requests / Tool calls:** 14 / 23
- **Cost (list price):** US$ 0.2015

---

## 1. What happened

Between about 15:54 and 16:15 UTC, the airline API restarted repeatedly. Customer requests that reached it while it was running succeeded. Requests that arrived while it was restarting got errors. That is why things worked some of the time and failed at others. The restarts stopped by 16:15, and the service has been running since.

## 2. Root cause

The airline API runs as a single instance (one pod). Its memory use had been creeping up all day. At around 16:00 it reached the ceiling of its memory allowance, and the operating system killed the Java process. The system then restarted it, and it was killed again on each restart.

The likely chain:
- The container's memory limit appears to be 512 MiB. This is inferred from the kill messages and the memory graphs, and I could not read the setting directly.
- Memory use climbed steadily from about 430 MB at 13:20 to about 500 MB by 18:30. Traffic stayed flat at about 520 requests per minute, so load was not the trigger. The climb looks like a slow leak or cache growth inside the app.
- The Java runtime is allowed a maximum heap of about 683 MiB. That is larger than the 512 MiB container limit, so the app can grow past what the container is allowed to use. That mismatch makes this kind of kill likely.
- The kernel log at 16:11:08 records the Java process being killed for memory, with about 520 MB resident.
- The gateway routes all traffic to that single instance. When it is down, the gateway returns "503, no ready endpoints" to the customer.

Nothing in the window shows a deployment or configuration change. The only deployment event I found is the instance's initial creation at 13:20 today.

## 3. Evidence

- **Restarts:** the app's startup messages appear in three bursts, around 15:54, 16:02 and 16:10. Each burst is a full start-up.
- **Kill:** "Memory cgroup out of memory: Killed process (java)" at 16:11:08. Kubernetes then logged "Back-off restarting failed container airline-api".
- **Health checks failing:** "Startup probe failed … connection refused" at 16:11, meaning the app was not yet listening when checked.
- **Customer-facing errors:** 4xx/5xx responses per minute at the gateway were 142 at 15:55, 245 at 16:03 and 310 at 16:11. This count includes some 4xx responses that are not outages, so treat it as an upper bound.
- **Throughput dips:** normal is about 520 requests per minute. It fell to about 267 at 16:03 and about 181 at 16:11.
- **Memory graph:** pod memory peaked at about 500 MB just before each restart, and about 535 MB at the 16:00–16:02 peak. It has since settled at about 470–500 MB, so the risk of another kill is still there.
- **Alerts:** none fired in the window. That is a monitoring gap.

**Separate issue (not the cause of this outage):** the database logs show a passenger search by last name taking about 2.7 seconds per query, with about 570 slow queries in 30 minutes. Gateway logs show the `/api/passengers` requests taking about 2.7 seconds even before the incident. This will hurt customers and adds load, but it does not explain the restarts.

## 4. What to do about it

1. **Now:** raise the airline-api memory limit (for example to 1 GiB) and set the Java maximum heap to fit inside it, so the app cannot outgrow its container. Confirm the pod stays healthy under the normal peak.
2. **Now:** run at least two copies of the airline API behind the gateway, with a disruption budget so one restart does not take the whole service down. This is what would have prevented customer errors during this incident.
3. **Next:** find the memory growth. Capture a heap dump or profile on the running app and look for a leak or an unbounded cache.
4. **Next:** review the startup and liveness health-check timings so a slow start is not treated as a failure.
5. **Next:** add alerts for container restarts, memory above roughly 80% of the limit, and gateway 503s.
6. **Later:** fix the passenger search query (an index suited to case-insensitive last-name search, and a cap on results).

**Confidence:** high that the airline-api process was repeatedly killed for exceeding memory and that this caused the 15:54–16:15 errors. Medium on the exact cause of the memory growth and on the 512 MiB limit, because I could not read the pod's configuration. I did not check whether the database or any other service failed during the window, beyond the slow-query observation above.
