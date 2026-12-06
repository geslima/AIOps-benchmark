# 034-deepseek-flash-mcp-1 — DeepSeek Flash (mcp #1)

- **Outcome:** `answered`
- **Duration:** 119.1 s
- **Requests / Tool calls:** 20 / 29
- **Cost (list price):** US$ 0.0658

---

I've got to the bottom of it. Here's what I found.

---

## 1. What happened

Between **15:54 and 16:15 UTC on Saturday**, the airline booking application (`airline-api`) was killed three times by the operating system and restarted each time:

| Killed | Back up and serving | Down for |
|---|---|---|
| 15:55:08 | ~15:55:20 | ~12 s + probe time |
| 16:03:08 | ~16:03:37 | ~30 s |
| 16:11:08 | 16:11:45 (first requests 16:11:49) | ~40 s |

Each kill was abrupt — the process was terminated mid-request while holding a database transaction (the database logged *"unexpected EOF on client connection with an open transaction"* one second after each kill). Because there is **only one copy of the service running**, each restart meant a total outage for those ~30–40 seconds, after which everything worked normally again until the next kill roughly 8 minutes later. That stop-start pattern, over a 20-minute window, is exactly the "some things worked and some just failed, and it came and went" your customers described.

The application itself logged no errors at all — it never saw this coming. It was simply terminated from outside.

## 2. Root cause

**The application is being given more memory by its Java configuration than the container it runs in is allowed to use, so it is guaranteed to be killed.**

Concretely:

- The container's hard memory limit is **512 MiB** (the kernel log states `usage 524288kB, limit 524288kB`).
- The Java process is configured with a **maximum heap of ~683 MiB** — larger than the entire container limit.
- The application needs roughly **370–400 MiB just to start**, so it sits at 80% of the limit from the moment it boots, with only ~110 MiB of headroom.
- Its memory then creeps up by roughly **0.2–0.4 MiB per minute** (with occasional ~55 MiB jumps). It touched **99.2% of the limit at 16:01–16:02**, and the kernel killed it at 16:11 for the third time.

This is not a node problem: the server itself had ~5.8 GB of free memory throughout the incident. It is strictly the per-container limit being too tight.

Being killed and restarted does not fix the underlying footprint — the new process starts again at ~370–400 MiB, climbs, and dies again. That is why it repeated every 8 minutes.

## 3. Evidence

- **Kernel out-of-memory kills** at 15:55:08, 16:03:08 and 16:11:08, each killing the `java` process (`anon-rss ≈ 508 MiB`, UID 10001), with the cgroup reporting usage pinned at the 512 MiB limit and a rising "failcount" (4403 → 5206 → 5739), i.e. the container was frantically reclaiming memory before each death.
- **Container memory sawtooth** measured per minute: 440 MB (15:40) → 455 MB (15:54) → *killed* → 391 → climbs → 488 MB (16:02) → *killed* → climbs → 483 MB (16:10) → *killed*. Never any sign of it settling.
- **Restart logs**: three complete Spring Boot startups (15:55, 16:03, 16:11), with the platform's own health check failing at 16:11:44 (*"Startup probe failed ... connection refused"*) while the app was still booting.
- **Impact visible in traffic**: request throughput for the service dropped sharply in the 16:03 and 16:11 minutes (statistically significant dips), and response times spiked at each restart (e.g. average latency for `GET /api/flights/{flightId}` jumped from ~1.3 ms to ~7 ms, and 13.6 ms for departures).
- **Memory growth is real application memory**, not file cache: anonymous RSS, total usage and working set all track together within a few MB, and disk/cache usage is negligible.
- **No alerts fired** — the platform's alerting reported nothing during the whole event.

## 4. What to do about it

**Urgent (today):**

1. **Raise the container memory limit to at least 1 GiB** (1.5 GiB gives comfortable headroom). This alone stops the killing.
2. **Fix the Java memory settings so they obey the container limit** — remove any hard-coded `-Xmx`, and set the maximum heap to roughly 70–75% of the new limit (e.g. `-XX:MaxRAMPercentage=70`), with a modest initial heap (e.g. 30–40%) so it doesn't start life near the ceiling. The current setup behaves as though the JVM thinks it has more memory than it does.
3. **Please do this before tonight.** As I write this (18:35) the service is back up to **460 MB — 93% of the limit — and still climbing**. On the current trend it will be killed again within hours.

**Then, to stop this becoming an outage:**

4. **Run at least two (ideally three) copies of the service**, with a disruption budget. Today one restart = total unavailability; with replicas, a restart would be invisible to customers.
5. **Add the missing monitoring** — this incident produced **zero alerts**. Alert on: container memory above 80% of limit, container restarts, and "OOMKilled" events. Your team should hear about this from the platform, not from customers.
6. **Have a proper look at why memory climbs** while you're at it. At 18:38 the Java heap holds only ~37 MB of live data yet the process occupies ~460 MB, so a lot of the footprint is fixed/committed rather than live data. A memory breakdown (native memory tracking) would show whether there's also a slow leak worth fixing, rather than just buying headroom.

**One separate thing I noticed, worth a ticket of its own:** the passenger search query (`... where upper(last_name) like upper(...)`) takes about **2.8 seconds** and runs ~20 times a minute — it is doing a full scan of the passenger table because there's no index for that pattern. It isn't the cause of this incident, but it makes the site feel slow and holds database transactions open longer, which increases the damage whenever the app is restarted.

---

**How confident I am:** **High** on the mechanism — the memory limit, the three kills, the restart loop, the exact timings and the single-replica exposure are all directly recorded, and the numbers agree from three independent sources (kernel logs, container metrics, application startup logs).

**What I could not confirm:** (a) the exact JVM flags in your deployment, because I only have read-only telemetry and not the deployment manifest — I inferred the heap sizing from the running process's reported 683 MiB maximum heap; (b) the exact error message or status code your customers saw, since the application logged no errors of its own and the failures happened at the outer edge rather than inside the app; (c) whether anything was changed around 13:00, when this copy of the service first started — that could have been a routine restart or a deployment, and it's worth someone checking, because memory was already high from that point. You said nobody changed anything, and nothing I found contradicts that — this looks like a long-standing misconfiguration that only bit once the service had been running long enough to reach the ceiling.
