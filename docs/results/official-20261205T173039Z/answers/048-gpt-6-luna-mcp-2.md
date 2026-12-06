# 048-gpt-6-luna-mcp-2 — GPT-6 Luna (mcp #2)

- **Outcome:** `answered`
- **Duration:** 60.4 s
- **Requests / Tool calls:** 6 / 23
- **Cost (list price):** US$ 0.0155

---

## 1. What happened

The airline API repeatedly ran out of memory and restarted during the reported period. The clearest incidents are at **15:55, 16:03 and 16:11 UTC**. After a restart, the API could serve requests again, then the problem recurred—consistent with errors coming and going.

At **16:11**, monitoring recorded a sharp performance hit: the API’s 95th-percentile response time rose to about **41 seconds**, while throughput fell to **181 requests per minute**, from roughly **520 per minute** shortly before. Some requests were still completing successfully, but Kubernetes also reported restart backoffs and health checks that could not connect to the API.

## 2. Root cause

**The immediate cause was the operating system killing the airline API’s Java process because its container ran out of memory.** Kubernetes then tried to restart it; during restarts, the API was temporarily unavailable.

I could not confirm what made memory reach the limit. One possible contributor worth investigating is the passenger-search endpoint: traces show its database lookup taking about **2.8 seconds** in several requests. That is evidence of a slow query, but it does **not** prove that this endpoint caused the memory exhaustion.

## 3. Evidence

- At **15:55:08, 16:03:08 and 16:11:08 UTC**, system logs record a **memory-cgroup out-of-memory** event killing Java in the `airline-api` container on host `k8s-app`.
- The same airline API pod shows application startup logs after the later events. Kubernetes also logged **CrashLoopBackOff** restart delays and repeated health-check failures because the API port was refusing connections.
- At **16:11**, the trace change-point data shows the response-time spike and throughput dip described above. Across the period, the trace data still contains successful requests, which fits an intermittent outage. It does not rule out customer errors: the available traces do not show every failed or unrecorded request.
- No alerts were returned for the incident window. That does not mean the service was healthy; it means the alert data available here did not report an alert.
- The JVM’s reported maximum heap was about **716 MB**, while the killed process had about **521 MB of anonymous resident memory** plus about **45 MB of file-backed memory**. This makes a mismatch between the Java memory budget and the container’s total memory a plausible concern, but I could not see the container’s configured memory limit to verify it.

## 4. What to do about it

1. **Check the airline API’s memory settings first.** Compare the container memory limit with the JVM heap setting, and leave room for Java’s other memory needs as well as the operating system. Don’t simply raise the heap without checking the container limit.
2. **Investigate the passenger search.** Check whether it can return too many records, whether it needs pagination or a result limit, and whether its database query and indexes are appropriate. Treat it as a lead, not a confirmed cause.
3. **Reduce the impact of a single restart.** Check that there are enough healthy API replicas and that they are spread across hosts; confirm the service stops routing traffic to a pod until it is ready.
4. **Add or review alerts** for container memory approaching its limit, OOM kills, repeated restarts, failed health checks, and rising response times. These should notify the team before customers notice intermittent failures.
5. **To confirm the underlying memory cause**, review the pod’s resource settings and JVM options, and collect memory/garbage-collection diagnostics if the problem recurs. The observability data alone cannot tell whether the trigger was a particular workload, a memory leak, or incorrect sizing.

**Confidence:** High that memory exhaustion and repeated restarts caused the intermittent API disruption. Moderate on the deeper reason the container ran out of memory: the configured memory limit and a diagnostic memory snapshot were not available, so that part remains unconfirmed.
