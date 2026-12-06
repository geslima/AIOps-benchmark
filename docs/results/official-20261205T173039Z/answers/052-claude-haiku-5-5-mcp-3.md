# 052-claude-haiku-5-5-mcp-3 — Claude Haiku 5.5 (mcp #3)

- **Outcome:** `answered`
- **Duration:** 43.4 s
- **Requests / Tool calls:** 6 / 14
- **Cost (list price):** US$ 0.0167

---

## What happened

Between about 15:54 and 16:15 UTC, the airline API repeatedly crashed and restarted. It is the only copy of that service in the cluster, so while it was down, customer requests failed, and when it was up they were slow. Some requests succeeded, which fits the on-off pattern you saw. Crashes happened at about 15:55, 16:03 and 16:11, roughly every eight minutes. I found no further crashes in the logs after 16:15, up to the current time (19:42).

## Root cause

The service ran out of memory and the system killed it. This is most likely a memory-limit misconfiguration, though I have not confirmed how it came about.

- The container is capped at 512 MB of memory. The kernel log says so directly: `memory: usage 524288kB, limit 524288kB`.
- The Java application's own maximum heap is about 683 MB (the runtime metrics report 715,849,728 bytes). That is larger than the 512 MB cap, so the application can try to use more memory than the container is allowed. Java also needs memory beyond the heap, so the total can exceed the cap.
- When it went over the cap, the kernel killed the Java process: "Killed process ... (java)" at 15:55, 16:03 and 16:11. The pod then restarted, and the restart loop showed "Back-off restarting failed container airline-api". Health checks failed during restarts too ("connection refused" on the liveness check).
- The host itself had plenty of free memory, which is why host-level dashboards did not show a problem. The limit was on the container, not the machine.

## Evidence

- **Kernel out-of-memory kills:** three kills of the airline-api Java process, each one with the same 512 MB cgroup limit. The kills line up with the three latency spikes.
- **Kubernetes events:** repeated restart back-offs for `airline-api-5fc9554-6mqcg` in the `airline` namespace, plus startup probe failures on the same pod.
- **Application latency:** the airline API's endpoints (flights, bookings, airports, passengers) all show latency jumping several-fold at 15:55, 16:03 and 16:11, and throughput dropping at the same times. For example, `GET /api/bookings/{bookingRef}` went from about 2 seconds to over 6 seconds, and throughput fell to 35 requests per minute from about 120.
- **Gateway errors:** the gateway log counts show an extra ~38 error-type entries in each of the three crash minutes, on top of a steady background level of about 500 a minute. This is a rough signal, not a clean count.
- **Recovery:** the service is currently running with low memory use (heap about 5% used), and no more kernel kills appear after 16:15.

## What to do about it

1. **Fix the memory mismatch now.** Either raise the container's memory limit (for example to 1 GB or more) or lower the Java maximum heap so that heap plus other Java memory fits comfortably inside the limit (a common rule is to leave 25–30% headroom). Check the Java memory settings in the deployment first.
2. **Find out why memory grew.** Look at memory use over the past few days and the previous deployment settings. Even with the fix, if memory keeps climbing it will crash again. I could not check deployment history or configuration changes from here, so please confirm with whoever manages the deployment that nothing changed, even if no one thinks so.
3. **Stop one crash from taking everything down.** Run at least two copies of the airline API, so one restart does not stop all bookings.
4. **Add alerts.** Alert when a container gets close to its memory limit, and when a pod restarts more than once in a short period. Right now the host-level view looked healthy, so nothing flagged this.
5. **Review the health-check settings** so that a slow start is not mistaken for a failure during restarts.

## Confidence and what I could not confirm

- **High confidence** in the memory-kill mechanism and the timeline. The kernel logs and Kubernetes events agree.
- **Medium confidence** that the memory cap is a misconfiguration. The heap maximum is larger than the cap, but I did not check the deployment file or the cause of the memory growth.
- **Not confirmed:**
  - Why the failures showed as slow requests rather than errors in the application's own error metrics. My best explanation is that requests arriving while the service was down never reached it, so the application did not record them as failures. The gateway counts support this, but they are rough.
  - Exactly which customer actions failed. The logs did not show individual customer bookings.
  - Whether the service is fully back to normal beyond the current memory readings and the lack of new crashes.
