# 063-glm-5-3-flash-mcp-3 — GLM-5.3-Flash (mcp #3)

- **Outcome:** `answered`
- **Duration:** 444.8 s
- **Requests / Tool calls:** 14 / 22
- **Cost (list price):** US$ 0.0572

---

I have everything I need. Here's the full picture.

## 1. What happened

Your airline system's API (`airline-api`) **crashed and restarted three times** during the window you described, and each crash made the whole service unavailable for roughly 30–60 seconds:

| Time (UTC) | Event |
|---|---|
| 13:20 | The app pod started fresh (memory immediately at ~390 MB of its 512 MB limit) |
| 15:55:08 | **Crash #1** — Linux killed the app because it ran out of memory; back up ~15:55:25 |
| 16:03:08 | **Crash #2** — same reason; back up ~16:03:37 |
| 16:11:08 | **Crash #3** — same reason; back up ~16:11:45, and it stayed up afterwards |

Because the app runs as **a single instance**, each crash took down every customer request in flight and every new one until it came back. That's exactly why "some things worked and some just failed, and it seemed to come and go": between crashes the system worked (though slowly), and during each ~40–60 s crash window everything failed. Your 15:54–16:15 report matches the three crash windows precisely. Since 16:15 it has stayed up (no further crashes through 20:15) — but it is still hovering around 90% of its memory limit.

## 2. Root cause

**The app container does not have enough memory, and its memory usage kept growing until the operating system killed it.** Concretely:

- The container has a hard memory cap of **512 MiB**, but the Java application is configured to allow its heap to grow to ~683 MiB — i.e., the app is *allowed* to use more memory than the box it runs in. That guarantees it will eventually be killed.
- Measured memory: it started at ~390 MB at 13:20 and crept upward continuously (~35 MB/hour, faster after each restart), hitting the 512 MiB wall at 15:55. After each restart it was pushed over the wall again within ~8 minutes by a post-restart surge (queued requests, retries, cache warm-up).
- When the cap is hit, the kernel kills the process outright (this is an "OOM kill" — exit code 137), Kubernetes puts it in a restart back-off loop, and no one was alerted because **no alert rules existed for this** (I confirmed zero alerts fired all day).
- A contributing (but not root-cause) problem: the passenger search feature runs a **very slow database query (~2.8 seconds, a full-table scan every time)** because there's no usable index for case-insensitive name search. It was logging 40 slow queries per minute all afternoon. This doesn't cause the crashes by itself, but it keeps requests — and their memory — alive much longer than necessary, and makes the system feel sluggish.

Nothing external changed at 15:54; the pod was simply on a slow collision course with its memory cap since 13:20, and 15:55 is when it got there. Your instinct that "nobody changed anything" appears correct.

## 3. Evidence

- Kernel logs on the app node: `Memory cgroup out of memory: Killed process (java) ... anon-rss:520500kB` at 15:55:08, 16:03:08 and 16:11:08, with `memory: usage 524288kB, limit 524288kB, failcnt 5739` (usage equal to limit) and `exit_status:137` (SIGKILL). Kubernetes logged `CrashLoopBackOff: back-off 20s restarting failed container=airline-api`.
- App startup logs show the same pod starting at exactly 13:20, 15:55, 16:03 and 16:11 — three restarts inside your complaint window.
- Container memory telemetry: working set 390 MB at 13:20 → 456 MB at 15:00 → 478 MB at 15:54 → killed; after each restart ~430 MB → back over 500 MB within minutes.
- Postgres saw `unexpected EOF on client connection with an open transaction` twice — in-flight customer requests were cut off mid-transaction when the app died.
- APM recorded zero "failed" requests, because customers experienced dead connections/timeouts rather than HTTP error responses — which is why nothing was flagged.
- Postgres has been continuously logging the passenger-search query at ~2.75 s per run (`where upper(last_name) like upper(...)`, 40/min), and a sample trace confirms a `GET /api/passengers` request spends 2.78 s inside that one query.

## 4. What to do about it

**Do today (this stops the incident recurring):**
1. **Raise the container memory limit to at least 1 GiB** and align the JVM's heap setting so it uses roughly 60–70% of the container limit (the heap ceiling must be well below the container limit — right now it's above it).
2. **Run at least 2 replicas** of the app so a single restart doesn't take the whole service offline.
3. **Add alerts** for: container restarts / OOM kills, container memory above ~80% of limit, and API availability. None of this was monitored — the incident was only visible to customers.

**Do this week (makes the system healthy):**
4. **Fix the passenger search query** — add a proper index for case-insensitive surname search (e.g., an expression index on `upper(last_name)`, or Postgres `pg_trgm`). This removes the 2.8-second full scans, and the same treatment applies to the slow departures query.
5. **Investigate why memory grows continuously** (a leak): capture a heap dump/profile the app while it's running. Heap-only numbers don't fully explain the 390 MB starting footprint, so review the OpenTelemetry agent setup too.

**Confidence:** High on the mechanism (OOM kills + single replica) — direct kernel, Kubernetes, and metrics evidence. High that this started because memory hit the cap after a slow climb since 13:20. **Not confirmed:** the exact line of code responsible for the memory growth (needs a heap dump), and whether the 13:20 start was a deliberate deployment or an automatic restart (I couldn't see deployment history). One caveat to pass on to your technical team: the app is still sitting at ~90% of its memory limit as of 20:15, so until item 1 is done, expect this to happen again under load.
