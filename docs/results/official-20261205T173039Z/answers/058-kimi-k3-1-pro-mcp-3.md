# 058-kimi-k3-1-pro-mcp-3 — Kimi K3.1 Pro (mcp #3)

- **Outcome:** `answered`
- **Duration:** 691.2 s
- **Requests / Tool calls:** 11 / 52
- **Cost (list price):** US$ 0.7155

---

## 1. What happened

The airline API crashed **three times because it ran out of its allowed memory**. Each crash caused a short burst of customer-facing **503 “service unavailable” errors**. Between those bursts, the service restarted and requests succeeded again—which explains why the problem seemed to come and go.

The first recorded failure was at **15:55 UTC**, very close to your reported 15:54 start time:

| Memory-heavy report started | API killed for exceeding memory | Failed requests | Customer-facing failure burst |
|---|---:|---:|---|
| 15:55:07 | 15:55:08 | 142 | 15:55:14–15:55:26 |
| 16:03:07 | 16:03:08 | 245 | 16:03:14–16:03:45 |
| 16:11:07 | 16:11:08 | 310 | 16:11:14–16:11:46 |

That is **697 failed requests in total**, not necessarily 697 different customers.

There were **no further 503 failures or application restarts through 19:58 UTC**. However, this does not appear to be because anything was fixed: the occupancy-report requests that triggered the crashes stopped after **16:13 UTC**.

## 2. Root cause

### Immediate cause

The API’s only running instance was repeatedly killed by Linux for exceeding its **512 MiB container memory limit**. Kubernetes recorded the termination reason as **“OOMKilled”**—out of memory killed.

### Trigger

All three kills happened **less than one second after the same seven-day occupancy report was requested**:

```text
GET /api/reports/occupancy?airport=JFK&from=2024-07-29&to=2024-08-04
```

The report’s memory requirement grows substantially with its date range. Shorter reports succeeded, but even a successful five-day report caused a sharp memory increase immediately before two of the seven-day requests.

### Underlying weaknesses

Several things made this request capable of causing an outage:

- **The report appears to process each day separately.** A two-day report produced two rounds of database queries; a five-day report produced five. This creates more work and more temporary application data as the range widens.
- **There was very little spare memory.** The API was already using approximately **88–92%** of its container allowance before the crashes and reached about **99%** before the second and third.
- **Java and Kubernetes memory settings were inconsistent.** Java’s old-generation heap pool alone reported a maximum of approximately **683 MiB**, larger than the container’s entire **512 MiB** allowance, before considering Java’s other memory requirements.
- **There was only one API replica.** Kubernetes was configured for one instance, so every crash took the whole API offline briefly. Restart back-off delays made the later interruptions longer.

I found **no evidence of a software deployment during the incident**. The same pod, created at 13:20, restarted three times with the same application version. What did change was the workload: occupancy-report calls began appearing at **15:35**, and the first seven-day version in the examined logs was at **15:55**.

This looks more like a **temporary memory spike caused by an expensive report**, rather than a confirmed memory leak.

## 3. Evidence

- The kernel logged **“Memory cgroup out of memory: Killed process … (java)”** at 15:55:08, 16:03:08 and 16:11:08.
- The seven-day report began at 15:55:07.910, 16:03:07.914 and 16:11:07.916 respectively—an exact match with all three kills.
- The gateway’s 503 responses reported **connection refused** while the API was unavailable.
- Memory telemetry showed:
  - approximately **92%** of the container limit in use before the first crash;
  - approximately **99.2%** before the second;
  - approximately **98.3%** before the third.
- Around one successful five-day report, Java’s old-generation memory area rose from roughly **93 MiB to 144 MiB within a minute**. A later five-day report produced a similar increase.
- Overall traffic remained roughly constant at about **500 gateway requests per minute**, so this was not a general traffic surge.
- The application host had approximately **70% of its memory free**, and the database showed no corresponding error problem. This was a container-specific memory failure, not the whole machine or database running out of resources.
- No observability alerts were recorded during the incident.
- The last occupancy-report request was a successful two-day report at 16:13. No more appeared through 19:58.
- Memory usage was nevertheless still around **93% of the limit by 19:45**, so the service remains vulnerable if the wide report is requested again.

**Confidence:** I am highly confident about the out-of-memory crashes, the resulting 503 errors, and the seven-day report as the trigger. I am moderately confident that the report’s per-day processing explains the range-dependent memory growth. I could not inspect the application source code or a memory dump, so I cannot name the exact Java objects involved or prove whether any additional leak exists. I also could not identify who or what initiated the report calls or why they began at 15:35.

## 4. What to do about it

### Immediately

1. **Temporarily restrict wide occupancy reports.** Do not repeatedly run the seven-day JFK request in production. Queue or reject unusually wide ranges until a safe limit has been established through testing.
2. **Review the memory configuration urgently.** Give the container sufficient tested headroom and configure Java’s maximum heap consistently with that container limit. Do not simply increase Java’s heap: memory for other Java and process requirements must also fit inside the container.
3. **Run at least two ready API replicas.** That should allow one instance to crash without taking down the entire customer-facing API. It improves resilience but does not fix the underlying memory problem.

### Permanent fix

4. **Change how the occupancy report is produced.**
   - Avoid building the result through a separate round of application-side processing for every day.
   - Aggregate in the database where practical, or stream/page results rather than holding the whole report in memory.
   - Add a validated maximum date range and limit how many expensive reports can run concurrently.
   - Consider moving heavy reports to a separate background worker so they cannot endanger interactive customer requests.

5. **Add a regression test using the exact seven-day request.** Run it repeatedly under production-like traffic and the intended memory limits. Memory should remain bounded and return toward baseline after each report.

6. **Add operational alerts** for:
   - elevated 503 rates;
   - container memory approaching its limit;
   - `OOMKilled` terminations and rising restart counts;
   - no healthy API replicas.

The most important point is that **the current quiet period is not proof of recovery**. Until the report and memory configuration are addressed, another similarly wide report could reproduce the outage.
