# 059-deepseek-flash-mcp-3 — DeepSeek Flash (mcp #3)

- **Outcome:** `answered`
- **Duration:** 99.8 s
- **Requests / Tool calls:** 17 / 29
- **Cost (list price):** US$ 0.0503

---

I've found the cause and traced it end to end. Here's what happened.

## 1. What happened

Between **15:55 and 16:12 UTC on Saturday 5 December**, your main application (the `airline-api` service that sits behind everything customers use) **crashed and restarted three times**:

| Crash | App down / failing | Failed customer requests |
|---|---|---|
| 15:55:08 | 15:55:14 → 15:55:26 (~12 sec) | 142 |
| 16:03:08 | 16:03:14 → 16:03:45 (~31 sec) | 245 |
| 16:11:08 | 16:11:14 → 16:11:46 (~32 sec) | 310 |

Each time the application process was killed instantly, then took roughly 20–40 seconds to start back up. During those gaps the front door to your system had nothing to talk to, so it returned **HTTP 503 ("service unavailable")** to customers — **697 failed requests in total**, and **zero failures in every other minute** between 15:40 and 16:25.

That is exactly the "some things worked and some just failed, and it came and went" pattern you described: the vast majority of requests were fine, but anything in flight during one of those 12–32 second windows failed. Requests to the passenger search and occupancy-report screens are visible among the failures.

## 2. Root cause

**The application is running in a box that is smaller than the memory the application has been told it may use.**

- The container is capped at **512 MiB** of memory.
- The Java process inside is configured to grow its heap to **~683 MiB** (715,849,728 bytes).

So the JVM believes it has far more room than it actually does. It doesn't bother reclaiming memory until the heap is much larger than the 512 MiB ceiling — and by then the operating system has already stepped in and killed the whole process. This is a configuration mismatch, not a bug that someone introduced on Saturday.

Why it tipped over then: memory had been sitting at **88–90% of the limit all day** (411 MB at 13:20, rising slowly to 435 MB by 15:00). As Saturday-afternoon traffic continued, it crept to 444 MB (15:40) → 456 MB (15:50) → **99% of the limit** → killed. After each restart it began climbing again at the same rate, which is why it repeated at roughly 8-minute intervals.

A contributing factor: the passenger search (`/api/passengers`) does a **full scan of the passenger table** and takes **2.8–3.4 seconds per call** (other endpoints take ~2 milliseconds), about 19 times a minute. That is by far the heaviest thing the application does, and it appears both in the failing requests and in the memory growth.

Nothing was deployed or changed: the container image is byte-identical across all three restarts and the pod name never changed. Your instinct that "nobody changed anything" is correct.

## 3. Evidence

- **Kernel out-of-memory kills** on the host at 15:55:08, 16:03:08 and 16:11:08:
 `Memory cgroup out of memory: Killed process 6974 (java) anon-rss:520564kB` (and equivalent lines for the other two).
- **Kubernetes container state**: `last_terminated_reason: OOMKilled`, restart count 0 → 1 → 2 → 3 across the window; "Back-off restarting failed container airline-api".
- **Memory curve**: working set 444 MB (15:40) → 456 MB (15:50) → 511 MB / 99% of limit (16:01) → killed; identical sawtooth after each restart. Container memory limit constant at **512 MiB** throughout.
- **JVM configuration**: reported max heap 715,849,728 bytes (~683 MiB) — larger than the 512 MiB container limit.
- **Customer impact**: Envoy gateway logs show exactly **142 / 245 / 310** responses with `"response_code":503`, `"response_flags":"UC"`, `response_code_details: upstream_reset_before_response_started` — i.e. the backend vanished mid-request — in the three minutes 15:55, 16:03 and 16:11, and none at any other minute.
- **Application logs** show a fresh Spring Boot startup at 15:55:21, 16:03:33 and 16:11:41, confirming each restart.
- **Passenger search**: PostgreSQL log `duration: 2781.502 ms ... from postgres_air.passenger ... where upper(p1_0.last_name) like upper($1)` — a scan that cannot use an index because the column is wrapped in a function.

## 4. What to do about it

**Fix now (stops the crashes — configuration only, no code change):**
1. **Make the memory limit and the JVM agree.** Either raise the container limit to at least **1 GiB** (recommended: limit 1Gi, request 768Mi), or cap the JVM heap below the current limit (`-XX:MaxRAMPercentage=75`, i.e. roughly 384 MiB). Whichever you choose, the heap maximum must stay well under the container limit. This alone prevents the kernel from killing the process.

**Fix soon (removes the underlying pressure):**
2. **Make the passenger search use an index** — add an index on `upper(last_name)` (or switch to `ILIKE` with a trigram index), and keep a sensible page size. That turns a 2.8-second full table scan into milliseconds and removes the biggest load on the application.

**So it can't happen again unnoticed:**
3. **Add alerting** on container memory above ~85% of limit, on `OOMKilled` terminations, and on restart-count increases. **Nothing alerted during this incident** — you found out from customers. That's a real gap.
4. **Run more than one copy.** Right now a single pod serves all traffic, so every restart is a total outage. Two or more replicas behind the gateway would mean a restart causes no customer-visible errors at all.

**One thing to act on today:** the application is **currently at 461 MB — 93% of its 512 MiB limit** — and the limit is unchanged. It has been stable since 16:11, but it is close to the edge again and will very likely repeat under the next busy period.

**How confident I am:** high on the mechanism and the numbers — the chain from OOM kill to restart to 503s is directly evidenced at each of the three times.

**What I could not confirm:**
- *Why* the heap maximum is set to ~683 MiB — whether it's an explicit `-Xmx` or the JVM not reading the container limit. I cannot see the deployment manifest or JVM flags, only the effect.
- Metrics only go back to 13:00 today, so I **cannot** say whether this happened on earlier days.
- I can't prove the passenger search *causes* the memory growth versus simply being the heaviest workload — I'd treat it as the prime suspect, not a certainty.
- The 697 figure counts **requests**, not people: one customer action can be several requests, so the number of affected sessions is smaller.

One reassuring detail: no HTTP 5xx errors were ever recorded *by the application itself*, which confirms it wasn't returning errors — it was simply gone while it restarted.
