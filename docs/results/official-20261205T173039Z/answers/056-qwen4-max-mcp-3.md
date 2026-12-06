# 056-qwen4-max-mcp-3 — Qwen4-Max (mcp #3)

- **Outcome:** `answered`
- **Duration:** 180.2 s
- **Requests / Tool calls:** 12 / 23
- **Cost (list price):** US$ 0.2487

---

I have a complete picture now. Here is what I found.

## 1. What happened

Between 15:54 and 16:15 UTC, the airline application (the "airline-api" service) crashed and restarted **three times** — at 15:55, 16:03 and 16:11. Each crash knocked the service offline for roughly 40–50 seconds while it restarted. During those gaps, every customer request failed; the gateway returned **697 "503 Service Unavailable" errors** (142 at 15:55, 245 at 16:03, 310 at 16:11). In between the crashes the app worked normally — which is exactly why it seemed to "come and go". Nothing was deployed or reconfigured; the crashes were caused by the app running out of memory under a particular workload.

## 2. Root cause

Two things combined:

- **A memory-hungry report was being run repeatedly.** Starting at 15:35, an automated client (a browser-like script, calling every 2 minutes exactly) began requesting the occupancy report (`/api/reports/occupancy?airport=JFK&from=2024-08-03/04...`). Each run loads large amounts of data from the database into the app's memory (responses were 0.6–1.5 MB of JSON, built from several big database queries). This pushed the app's memory use up by ~10 MB per minute. It ran 17 times, from 15:35 to 16:13, then stopped — which is why the problem ended by ~16:15.
- **The app is configured to allow more memory than its container permits.** The Java app is started with a maximum heap of **1 GB** (`-Xmx1024m`), but its Kubernetes container has a hard memory limit of **512 MB**. So the app happily kept allocating memory, believing it had room, until the operating system stepped in and forcibly killed it ("OOM kill"). It then restarted, the report ran again, memory refilled in ~8 minutes, and it was killed again — three cycles.

The app was already sitting at ~435 MB (85% of its limit) before the reports began, so there was very little headroom to absorb the extra load.

## 3. Evidence

- **Kernel logs (host k8s-app):** "Memory cgroup out of memory: Killed process … (java)" at **15:55:08, 16:03:08 and 16:11:08**, with "memory: usage 524288kB, limit 524288kB" — i.e. it hit the 512 MB container ceiling exactly.
- **App startup log:** "Picked up JAVA_TOOL_OPTIONS: **-Xmx1024m**" — the JVM's allowed heap is double the container limit.
- **Kubernetes events:** "Back-off restarting failed container airline-api" and "Startup probe failed … connection refused" at 15:55, 16:03 and 16:11 — confirming the crash/restart cycle.
- **Gateway (envoy) access logs:** 503 errors only in the three minutes 15:55, 16:03, 16:11; 200s otherwise.
- **Container memory metrics:** flat at ~435 MB until ~15:34, then climbing to the limit and dropping sharply at each kill (a classic sawtooth), returning to a slow, normal creep after 16:13.
- **Traces:** the occupancy report ran every 2 minutes from 15:35:07 to 16:13:07 only — never before or after — and each run performs ~6 large database SELECTs. Its start and stop line up precisely with the memory growth starting and stopping.
- No alerts fired during the incident (no alerting rules caught this), and no application error logs exist for the crashes because the process was killed instantly by the OS.

## 4. What to do about it

1. **Fix the memory mismatch (the key fix).** Either raise the container memory limit to comfortably above the JVM's needs (e.g. 1.5 GB if keeping `-Xmx1024m`), or — better — lower the Java heap so the whole process fits inside the limit (e.g. `-Xmx384m` for a 512 MB container, or use `-XX:MaxRAMPercentage=70`). The heap setting must always leave room for the JVM's non-heap memory.
2. **Tame the occupancy report.** Find out what started calling it every 2 minutes at 15:35 (it looks like a scheduled script or dashboard refresh). Make the report stream/paginate its database results instead of loading everything into memory, cache results, and/or rate-limit that endpoint.
3. **Run more than one replica** of airline-api so a single crash doesn't take the whole service down, and add a startup/readiness gating so traffic isn't sent to a restarting instance.
4. **Add alerting** on container memory utilisation (>85%), OOM kills and container restarts — this incident produced no alerts at all.
5. Minor follow-up: the passenger search endpoint is consistently slow (~2.8 s per call, doing a full table scan with `upper(last_name) LIKE …`); a suitable database index would reduce constant load on the database.

## Confidence and caveats

I'm **highly confident** about the mechanism: the OOM kills, the 512 MB limit vs 1 GB heap setting, the restart timings and the customer-facing 503s are all directly recorded in the data, and they match your reported window exactly.

What I **could not confirm**:
- **Who or what ran the occupancy report** — the calls come through the network gateway, so I can see the pattern (every 2 minutes, JFK airport, August 2024 dates) but not the person or job behind it. Worth asking your team whether a report, dashboard or test script was switched on around 15:35.
- Whether the report alone accounts for all the memory growth, or whether there's also a slow memory leak — memory does creep up slowly even without the report (~0.3 MB/min), so I'd recommend watching it after the fixes above.
