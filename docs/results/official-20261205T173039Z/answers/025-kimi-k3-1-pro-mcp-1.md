# 025-kimi-k3-1-pro-mcp-1 — Kimi K3.1 Pro (mcp #1)

- **Outcome:** `answered`
- **Duration:** 690.4 s
- **Requests / Tool calls:** 12 / 50
- **Cost (list price):** US$ 0.6876

---

## 1. What happened

The airline API’s **only running copy ran out of memory and was forcibly restarted three times**. Each restart caused a short burst of **“503 Service Unavailable”** errors. Requests worked normally between the bursts, which explains why the problem seemed to come and go.

I found **697 failed requests**, across flights, bookings, airports, departures, passengers and reports:

| Time on 5 December | What happened | Failed requests |
|---|---|---:|
| Around 15:55 UTC | First memory kill and restart | 142 |
| Around 16:03 UTC | Second memory kill and restart | 245 |
| Around 16:11 UTC | Third memory kill and restart | 310 |

The API finished its last restart at approximately **16:11:45 UTC**. From **16:12 to 18:11 UTC**, all **59,502** recorded customer requests returned success.

## 2. Root cause

The immediate trigger was a series of **occupancy-report requests with increasingly wide date ranges**.

The report loads detailed boarding-pass, passenger, booking, flight, airport and aircraft information into the Java application. It performs one substantial database query per day in the requested range. The larger the range, the more memory it needs.

Two configuration problems turned this into an outage:

- The application’s container had a **512 MiB total memory limit**, but Java was started with **`-Xmx1024m`**, allowing its heap alone to target 1,024 MiB. Java also needs additional memory outside that heap, so this was an unsafe combination.
- There was only **one API replica**. Whenever it stopped, there was no other copy to handle customer requests.

A five-day report increased memory usage by roughly **55–57 MiB**. Each subsequent **seven-day report** coincided with the application being killed. After the final report request at **16:13 UTC**, these report calls stopped, explaining why the service recovered without anyone changing its configuration.

I found **no evidence of a software rollout**: the restarts reused the same pod and application image, and the memory limit remained unchanged. What changed was the workload.

**Confidence is high** in this sequence and cause. The evidence points to large temporary report allocations, after which Java retained the expanded memory reservation. It does **not** look like a conventional Java heap leak, although I could not completely exclude a separate, slower memory-growth issue without a heap dump or allocation profile.

## 3. Evidence

- The kernel recorded **“Memory cgroup out of memory”** and killed the Java process at **15:55:08, 16:03:08 and 16:11:08 UTC**.
- At the first kill, the container was at its exact limit: **“usage 524288kB, limit 524288kB.”**
- Kubernetes’ restart count increased **0 → 1 → 2 → 3**, and its latest termination reason remains **“OOMKilled.”**
- All three failed seven-day occupancy-report requests ended with a dropped connection at the same time as these kills.
- The five-day report at 16:01 took the container from about **88% to 99%** of its memory limit. Another five-day report at 16:09 took it from about **86% to 96%**.
- The failing customer requests were rejected with **connection refused** or **connection termination**, rather than ordinary application errors.
- The report’s database trace shows a large joined query being materialised through `getResultList()` in `OccupancyReportService.java:58`.
- No observability alerts fired during the incident.

This is **not fully resolved**: by 18:11 UTC, the container was again using approximately **93% of its memory limit**, even though customer traffic was succeeding.

## 4. What to do about it

### Immediately

1. **Pause or tightly restrict wide occupancy reports**, particularly five-to-seven-day ranges and concurrent report requests, until the report has been fixed and tested.
2. Ask the on-call engineer to assess a **controlled restart** to restore memory headroom. This is only temporary protection; another wide report could reproduce the incident.
3. Correct the memory configuration:
   - Set Java’s heap ceiling comfortably below the container’s total limit, leaving room for non-heap memory and the telemetry agent; or
   - Increase the container limit based on measured production-like usage, while retaining adequate headroom.
   - Do not simply set the Java heap and container limit to the same value.
4. Run **at least two API replicas**, with readiness checks, so one failed instance does not take the whole customer-facing service down.

### Permanent prevention

5. Change the occupancy report so it **aggregates or counts data in PostgreSQL**, rather than loading complete joined records into Java. Fetch only required fields and use pagination or streaming where appropriate. Add a strict maximum date range.
6. Add a regression test that repeatedly requests wide reports under normal customer traffic while watching **total container memory**, not just Java heap use.
7. Add alerts for:
   - Container memory approaching its limit.
   - `OOMKilled` events and container restarts.
   - Available API replicas falling below the desired number.
   - Elevated 503 responses.

I could not determine who or what initiated the report sequence. The current gradual memory growth also deserves monitoring until the report and memory configuration have been corrected.
