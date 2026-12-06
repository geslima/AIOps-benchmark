# 041-deepseek-flash-mcp-2 — DeepSeek Flash (mcp #2)

- **Outcome:** `answered`
- **Duration:** 102.7 s
- **Requests / Tool calls:** 14 / 24
- **Cost (list price):** US$ 0.0568

---

I have enough evidence to explain this. Here's what I found.

---

## 1. What happened

Your customer-facing airline application (`airline-api`) **crashed and restarted three times in about 20 minutes**:

| Crash (killed) | Back up and serving again | Failed customer requests |
|---|---|---|
| 15:55:08 | ~15:55:30 | 142 errors |
| 16:03:08 | ~16:03:30 | 245 errors |
| 16:11:08 | ~16:11:48 | 310 errors |

That is **697 failed requests** in total. During each crash the process was killed outright and took roughly 30–50 seconds to restart. Because there is only **one** copy of the application running, during each of those windows *everything* failed — the gateway had nothing to forward traffic to and returned "503 Service Unavailable / connection refused" to the browser. Between crashes everything worked normally again. That is exactly the "some things worked, some just failed, it came and went" pattern you described.

The last crash was 16:11; the application came back at 16:11:48 and stayed up. Your team's window of 15:54–16:15 matches this closely (the small tail to 16:15 is most likely users retrying).

Nobody changed anything — and the evidence agrees with you. The application had been running unchanged since it started at **13:20:50**, over two and a half hours earlier, and it was never redeployed.

## 2. Root cause

Two separate problems combined:

**(a) The Java application is allowed to use more memory than its container has — so the operating system kills it instead of letting it clean up.**

- The container's hard memory limit is **512 MiB** (the kernel reported `memory: usage 524288kB, limit 524288kB`).
- The Java runtime inside is configured with a maximum heap of **682 MiB** — larger than the entire container allowance.
- Because Java thinks it has more room than it really does, it keeps growing until the container is full. At that point Linux' out-of-memory killer terminates the process instantly. There is no graceful error, no chance for the app to shed load, and no application error log — which is why the app logs show nothing about the failure.

**(b) The application runs as a single copy with no backup.**

So each kill is a total outage rather than a brief slowdown while another instance absorbs the traffic.

They compounded each other: once the memory ceiling was reached, the app was killed, restarted with an empty memory, climbed back to the ceiling, and was killed again — which is why you saw it repeat at almost exactly 8-minute intervals.

**What pushed memory to the ceiling**, I can only partly prove. The strongest candidate is the **passenger search endpoint** (`GET /api/passengers?lastName=…&page=…`), which is by far the heaviest thing running: every single call takes **2.8–3.0 seconds** and it is called **exactly 20 times a minute, continuously**. Each call runs a slow search over the passenger table (`WHERE upper(last_name) LIKE upper(?)` — a case-insensitive wildcard search that cannot use an index). That is continuous, heavy allocation inside a memory-constrained process.

I could **not** prove beyond doubt that this endpoint caused the specific kill (see caveat in section 4).

## 3. Evidence

- **The kills themselves** — kernel log at 15:55:08, 16:03:08 and 16:11:08:
  - `VM Thread invoked oom-killer … oom_score_adj=936`
  - `Memory cgroup out of memory: Killed process 6974 (java) … anon-rss:520564kB …`
  - `memory: usage 524288kB, limit 524288kB, failcnt 5739` — i.e. the container was pinned at its 512 MiB limit, and had **5,739 failed memory allocations** before the kill.
- **The heap is oversized for the container** — runtime metrics report `heapMemoryMaxBytes = 715,849,728` (~682 MiB) against a 512 MiB container limit. Only ~42 MB of that heap was *live* at rest, confirming the process reserves/touches far more than it needs.
- **Nothing was deployed** — the same pod, `airline-api-5fc9554-6mqcg`, had been running since 13:20:50 with no restarts before 15:55. No OOM kills at all in the preceding three hours.
- **Kubernetes confirms the restarts** — recurring `Back-off restarting failed container airline-api in pod airline-api-5fc9554-6mqcg` events at 16:03 and 16:11.
- **Startup probe failures** — `Startup probe failed: … dial tcp 10.244.166.203:8081: connect: connection refused` — nothing was listening while the container was dead.
- **The customer-facing errors** — the Envoy gateway logged 697 responses with `response_code: 503, response_flags: UF, upstream_reset_before_response_started{remote_connection_failure|delayed_connect_error: Connection_refused}`, clustered at 15:55, 16:03 and 16:11.
- **Abrupt deaths, not clean shutdowns** — PostgreSQL logged `unexpected EOF on client connection with an open transaction` at each kill, i.e. the app was cut off mid-database-transaction.
- **No alerting** — zero Observability alerts fired during a 21-minute, fully customer-visible outage.
- **Load was flat** — throughput per endpoint was steady (~150–190 rpm overall, passenger search a constant 20/min) right through the incident. There was no traffic spike and no unusual new error type.

## 4. What to do about it

**Urgent (this week):**

1. **Fix the Java memory sizing** so it can never exceed its container. Either set `-XX:MaxRAMPercentage=50` (≈256 MB heap in a 512 MiB container) or an explicit `-Xmx320m`, leaving ~30% headroom for the non-heap parts of the JVM. Alternatively raise the container limit to 1 GiB *and* keep the heap at ~50% of it. The one rule that must hold: **heap max + ~30% ≤ container limit.**
2. **Run at least two replicas** with pod anti-affinity (and a PodDisruptionBudget). With two instances, a single restart becomes invisible instead of a total outage. This is the single biggest improvement to customer experience.
3. **Enable retries at the gateway** (and outlier detection) so a 30-second restart doesn't surface as a 503 to a customer who retries.
4. **Create alerts** — on container restart count / `OOMKilled`, on container memory utilisation above ~80%, and on 5xx rate. Nothing paged anyone for a 21-minute outage; that should not be possible.

**Short term (next sprint):**

5. **Fix the passenger search.** Add a functional index on `upper(last_name)` (or a case-insensitive/trigram index) so the query doesn't scan the whole table, cap the page size, and check who or what is calling it 20 times a minute — a 2.8-second query per request is both a performance and a memory-pressure problem.
6. **Add diagnostics for next time:** run with `-XX:+HeapDumpOnOutOfMemoryError` and Native Memory Tracking enabled, and set a memory *request* equal to the limit (Guaranteed QoS) so the process is less likely to be chosen for killing.

**Caveats on my confidence:**

- **High confidence** on the mechanism (memory limit exceeded → kernel OOM kill → single replica → intermittent total outage), the three crash times, and the 697 failed requests. All directly evidenced.
- **Medium confidence** on *what* filled the memory. The JVM's own heap gauge never rose above ~6%, so the memory was in committed heap/native memory that the standard metrics don't break down. The slow passenger-search endpoint is the obvious suspect given its volume and cost, but I cannot prove it was the allocator, and I could not see the container's request/limit spec directly — only the kernel's reported 512 MiB limit.
- I **could not confirm** why the ceiling was reached at 15:55 specifically rather than earlier or later. Since nothing was deployed and traffic was flat, the most likely explanation is gradual accumulation over the 2h35m the process had been up, crossing the limit at that moment. Adding heap dumps and memory alerting would settle this definitively if it recurs.
