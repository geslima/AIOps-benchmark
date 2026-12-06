# 039-gpt-6-1-terra-mcp-2 — GPT-6.1 Terra (mcp #2)

- **Outcome:** `answered`
- **Duration:** 94.9 s
- **Requests / Tool calls:** 8 / 40
- **Cost (list price):** US$ 0.2038

---

## 1. What happened

The airline service stopped and restarted three times between **15:55 and 16:12 UTC**. Requests worked between restarts, but failed while the service was down or starting up.

The service was running again after the final restart. I found no further matching memory-related stops or gateway errors through **18:53 UTC**, but the underlying memory configuration remained unchanged.

## 2. Root cause

**High confidence:** the service exceeded its allowed memory and was stopped automatically. There was only one running copy of the service, so a restart interrupted customer requests.

A recurring, large occupancy-report request is the **likely trigger**. The same week-long report was in progress when each of the three stops occurred. The service was also configured to let its Java memory heap grow to 1 GB, even though the whole service had a 512 MB memory limit. That mismatch left it vulnerable to being stopped before Java reached its own limit.

I cannot confirm the precise code or allocation responsible, who initiated the repeated report, or whether a prior configuration change introduced the mismatch.

## 3. Evidence

- The system recorded out-of-memory stops at **15:55:08, 16:03:08 and 16:11:08 UTC**.
- The same occupancy report started immediately before each stop and failed when the service connection was terminated.
- The gateway recorded **697 “service unavailable” responses** among 10,511 requests during the reported 21-minute window. These are requests, not necessarily distinct customers.
- After the last restart, memory usage later remained around **93% of the limit**, so the absence of further crashes does not establish that the risk is gone.
- The application’s own monitoring reported no failed transactions during the incident, but the gateway recorded failures when requests could not reach the application. No observability alerts were returned for the incident window.

## 4. What to do about it

1. **Ask the operations team to address the memory mismatch promptly:** size the service’s memory limit and Java settings together, leaving room for memory outside the Java heap. Test with realistic report workloads.
2. **Investigate the repeated occupancy report and its owner.** Until it is made safe, consider limiting its date range or pausing the repeated request. Improve the report to process large results in smaller batches and place sensible limits on its resource use.
3. **Run multiple service copies on separate hosts where possible**, so one restart does not interrupt every request. This reduces impact but does not fix the memory problem itself.
4. **Add alerts** for approaching the memory limit, restarts and gateway-level failures—not just errors recorded by the application.
5. Review the failed requests and any affected customer journeys; the logs do not establish how many individual customers were affected.

I have read-only access and have not changed the system.
