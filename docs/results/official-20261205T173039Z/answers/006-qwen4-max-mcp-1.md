# 006-qwen4-max-mcp-1 — Qwen4-Max (mcp #1)

- **Outcome:** `answered`
- **Duration:** 202.8 s
- **Requests / Tool calls:** 14 / 23
- **Cost (list price):** US$ 0.2779

---

I have everything I need. Here's what I found.

---

## 1. What happened

Between **15:55 and 16:12 UTC** on Saturday 5 December, the application that serves your airline system (`airline-api`) **crashed and was restarted three times** — at roughly 15:55, 16:03 and 16:11. Each time it crashed, there was a window of roughly 30–60 seconds where the system was completely unavailable, and every customer request in that window failed with a "service unavailable" error (about 700 failed requests in total: ~142, ~245 and ~310 per crash). Between crashes the app came back up and worked normally — which is exactly why customers saw errors "come and go" and why some things worked and some didn't. There was only **one copy (replica)** of the application running, so every crash took down the whole service. Since the last restart at 16:11:45 it has stayed up, and no further crashes have occurred up to now (17:34).

## 2. Root cause

The application was **killed by the operating system for using more memory than it is allowed**. In plain terms:

- The container running the app has a hard memory allowance of **512 MiB**.
- The Java application inside it is configured to allow its main memory area (the "heap") to grow to **~683 MB — bigger than the entire container allowance**. So the app is fundamentally configured to be able to outgrow its own box.
- Even when idle, the app sits at ~410–450 MB (80–88% of its allowance), leaving very little headroom. Memory crept up through the afternoon, and from ~15:30 it grew faster. At **15:55:08** it hit the 512 MiB ceiling and the Linux kernel forcibly killed it ("OOM kill"). Kubernetes restarted it, it filled up again within ~8 minutes, and was killed again at **16:03:08** and **16:11:08**. Kubernetes' "CrashLoopBackOff" behaviour adds a 10–20 second pause before each restart, which lengthened the outage windows.

One correction to "nobody changed anything": a **new version of the application was deployed at 13:20 UTC** that day (a new container image was pulled and started). The crashes began ~2.5 hours later, once memory had grown enough. I can't prove the new version introduced a memory problem, but the timing is suspicious and worth checking.

## 3. Evidence

- **Kernel logs** on the server (`k8s-app`): "Memory cgroup out of memory: Killed process … (java)" at 15:55, 16:03 and 16:11:08 — the definitive record of the kills.
- **Kubernetes logs**: "Back-off restarting failed container airline-api … CrashLoopBackOff" immediately after each kill.
- **Gateway (Envoy) access logs**: bursts of HTTP **503** errors with "Connection refused" to the airline-api backend, at 15:55, 16:03 and 16:11 — these are the errors customers saw. No other error types were found.
- **App logs**: "Started AirlineApplication" at 15:55:25, 16:03:37 and 16:11:45 (the restarts), plus the initial start at 13:20:53 after the new image was pulled.
- **Memory measurements**: container limit confirmed at exactly **512 MiB**; Java heap maximum configured at **~683 MB**; memory usage climbed from ~411 MB at 13:20 to the limit at 15:55. Response times for flights, bookings and airports spiked 3–10× during each crash window, then recovered.
- **No alerts fired at all** during the incident — nothing was set up to catch this.

## 4. What to do about it

**Fix the immediate danger (the app is still at risk right now):**
1. It is currently running at **~90–92% of its memory allowance**. One busy spell could crash it again. Ask your engineers to either **raise the container's memory limit** (e.g. to 1 GiB) or, better, **cap the Java heap** so the whole app comfortably fits inside the limit (e.g. set the heap to ~50–60% of the container limit). The current setting — heap allowed to be larger than the entire container — should never be used.

**Stop a single crash taking everything down:**
2. Run **at least two copies** of the application, so if one crashes the other keeps serving customers.

**Catch it early next time:**
3. Set up **alerts** for: memory usage above ~80%, container restarts/OOM kills, and gateway 5xx errors. This incident was invisible to your monitoring.

**Find out why memory grew:**
4. Check **what was deployed at 13:20 UTC** and whether it changed memory behaviour versus the previous version.
5. Have engineers look at the memory-hungry parts of the app — notably the "list all passengers" endpoint (consistently takes ~2.8 seconds, suggesting it loads a very large amount of data at once) and the occupancy report. Adding pagination/limits to these would reduce memory pressure.

**Confidence:** I'm **highly confident** about the mechanism — the OOM kills, crash-loop restarts and the resulting customer 503 errors are directly documented in the logs, and the timing matches your report exactly. What I **could not confirm**: (a) precisely what made memory grow faster from ~15:30 (traffic volume was steady, so it may be a slow leak or data growth — that needs heap profiling); (b) whether the 13:20 deployment caused it (there's no data from before 13:20 to compare against); and (c) why the app has survived since 16:11 — memory levelled off just below the ceiling, which looks more like luck than a fix. Please treat item 1 as urgent.
