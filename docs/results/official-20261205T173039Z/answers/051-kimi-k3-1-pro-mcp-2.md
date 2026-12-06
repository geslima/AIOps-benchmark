# 051-kimi-k3-1-pro-mcp-2 — Kimi K3.1 Pro (mcp #2)

- **Outcome:** `answered`
- **Duration:** 623.1 s
- **Requests / Tool calls:** 9 / 34
- **Cost (list price):** US$ 0.6366

---

## 1. What happened

Between approximately **15:55 and 16:12 UTC on Saturday 5 December 2026**, the only running instance of the airline application was forcibly stopped and restarted **three times**.

While each restart was happening, the gateway could not connect to the application and returned **HTTP 503 “service unavailable”** errors. Between restarts, the application worked normally again. This explains why customers saw intermittent failures rather than a continuous outage.

I found **697 HTTP 503 responses** concentrated into the three restart minutes. After the final restart, the errors stopped. I found **no further 503 responses or memory-related kills from 16:15 through 19:31 UTC**.

The service appears to have recovered because the particularly expensive requests stopped—not because of any visible software rollout or configuration repair.

## 2. Root cause

### Immediate cause: the application ran out of memory

The airline application has a **512 MiB container memory limit**. On all three occasions, the Linux kernel recorded that this limit had been reached and killed the Java application process. Kubernetes then restarted it, with a restart backoff that extended the interruption.

This was a container-specific memory exhaustion, not evidence of a general database or network failure.

### The likely trigger: a seven-day JFK occupancy report

A request for this report was made immediately before every memory kill:

`/api/reports/occupancy?airport=JFK&from=2024-07-29&to=2024-08-04`

Smaller one-, two-, and five-day JFK reports completed successfully, but each seven-day request coincided with the application being killed less than a second later.

The report’s cost increases substantially with its date range:

- One-day report: approximately **0.66 MB** response.
- Two-day report: approximately **1.49 MB**.
- Five-day report: approximately **4.52 MB**.
- Seven-day report: failed all three times because the application ran out of memory.

The traces also show the report issuing more database queries as the date range widens—consistent with work being performed separately for each day.

### Contributing problems

- Java was permitted to configure a maximum heap of approximately **683 MiB**, already larger than the container’s **512 MiB** total limit. Java also needs substantial memory outside its heap, so this leaves unsafe headroom.
- Memory was already high before the largest reports—around **95% of the container limit** before the later failures. The seven-day report appears to have been the final straw rather than necessarily the sole source of all memory growth.
- There was only **one application instance**, so every kill directly affected customer traffic.

**Confidence:** High on the memory kills and resulting 503 outages; medium-high that the seven-day occupancy report was the immediate trigger. I cannot prove the precise code-level allocation or leak without source code, a heap dump, or a memory profile.

## 3. Evidence

The three report requests and memory kills line up almost exactly:

| Seven-day JFK report started | Java killed for memory exhaustion |
|---|---|
| 15:55:07.910 UTC | 15:55:08.640 UTC |
| 16:03:07.914 UTC | 16:03:08.089 UTC |
| 16:11:07.916 UTC | 16:11:08.248 UTC |

Additional supporting evidence:

- Kernel records state **“Memory cgroup out of memory”**, with memory usage at exactly **524,288 kB**, the 512 MiB limit.
- The container exited with status **137**, followed by Kubernetes **CrashLoopBackOff** and application startup logs.
- Gateway failures report **connection refused** or **connection termination** when connecting to the airline application.
- Container memory climbed following each restart, jumped during larger occupancy reports, and reset when the application was killed.
- Occupancy-report requests stopped after **16:13 UTC**. No further memory kills followed, and no 503 responses were recorded from 16:15 onward.
- The same application pod and version restarted; I found no indication of a new application release causing or fixing the incident.
- No observability alerts fired during the incident, despite the outages and repeated memory kills.

One remaining concern is that memory stayed relatively high even after recovery: by around 19:15, peak container working memory was approximately **461 MiB**, or **90% of the limit**. The problem could therefore recur.

I could not confirm who or what initiated the recurring report requests, why they stopped, or whether there is an additional slow memory leak elsewhere in the application.

## 4. What to do about it

1. **Protect the service immediately.**  
   Temporarily restrict or rate-limit large occupancy reports, particularly wide date ranges such as the seven-day JFK request. Identify the caller or scheduled process responsible for the repeated requests.

2. **Correct the memory configuration together—not just one setting.**  
   Have the engineering team load-test the service and choose a container limit and Java heap cap that leave adequate room for non-heap and native memory. The present arrangement—a possible 683 MiB heap inside a 512 MiB container—is unsafe. Simply increasing the heap or container limit without testing may only postpone the next failure.

3. **Fix the occupancy report’s memory behaviour.**  
   Reproduce one-, two-, five-, and seven-day reports in staging while profiling container and Java memory. Consider:
   - Enforcing a tested maximum date range.
   - Pagination or streaming rather than constructing the entire report in memory.
   - Moving aggregation into database queries.
   - Avoiding separate per-day query and object-loading patterns.
   - Caching or generating large reports asynchronously.

4. **Remove the single point of failure.**  
   Run at least two suitably sized application instances, ideally on separate nodes, and verify that readiness checks stop traffic being sent to an instance until it is genuinely ready. This would reduce customer impact during a restart, though it would not fix the memory problem itself.

5. **Add monitoring and alerts.**  
   Alert on container memory approaching its limit, `OOMKilled` events, unexpected restarts, and elevated gateway 503 rates. Memory alerts should use total container memory, not just Java heap usage.

The highest priorities are to **limit the expensive report, correct the memory settings, and investigate the report’s memory consumption**. Adding redundancy and alerts will reduce the impact if it happens again.
