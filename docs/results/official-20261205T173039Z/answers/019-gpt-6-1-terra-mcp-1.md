# 019-gpt-6-1-terra-mcp-1 — GPT-6.1 Terra (mcp #1)

- **Outcome:** `answered`
- **Duration:** 70.4 s
- **Requests / Tool calls:** 6 / 30
- **Cost (list price):** US$ 0.1419

---

## 1. What happened

The airline service stopped and restarted three times during the reported period. Requests failed while it was restarting, then worked again once it was ready. This matches the intermittent pattern customers described.

The last observed interruption was around **16:11 UTC**. I found no further matching gateway errors or memory-related kills through **17:53 UTC**, but the underlying risk remains.

## 2. Root cause

**High confidence:** the airline service exceeded its allotted memory, so the operating system stopped it. The platform then restarted it. There was only one configured instance, so there was no second instance to handle requests during the restart.

I cannot yet confirm *why* memory rose enough to hit the limit. The limit and the Java application’s memory settings need review, but the evidence does not establish whether this was a memory leak, a particular workload, or another cause. I also cannot confirm whether any deployment or configuration change occurred.

## 3. Evidence

- The service hit its **512 MiB memory limit** and was killed at approximately **15:55:08, 16:03:08 and 16:11:08 UTC**.
- Restart records and failed startup checks followed each kill. The same service instance was involved each time.
- The gateway recorded approximately **697 failed requests** during those three interruption minutes, out of roughly 10,500 logged requests in the reported window. This is a count of requests, not necessarily distinct customers.
- The application’s own monitoring reported no transaction failures, but the gateway shows errors where requests could not reach the stopped application.
- By 17:50, the service was running, but its memory use was still around **475 MiB**, close to the same limit.

## 4. What to do about it

1. **Have the engineering team address the memory headroom promptly:** review the container limit alongside the Java memory settings and increase capacity where safe. Monitor closely while doing so.
2. **Investigate the memory growth:** capture memory and garbage-collection diagnostics, reproduce the workload, and check for retained objects or unusually memory-intensive operations. Confirm the cause before treating a larger limit as a permanent fix.
3. **Run multiple service instances** with enough capacity and health checks, so one restart does not take the whole service offline. Test that failover works.
4. **Add alerts** for memory approaching its limit, repeated restarts, and gateway errors. The application-only error rate missed these failures; no observability alerts were returned for the incident.
5. Review deployment and configuration history, and reconcile affected customer operations where needed. I could not determine from these records whether any individual booking or other operation needs correction.

I have read-only access and made no changes.
