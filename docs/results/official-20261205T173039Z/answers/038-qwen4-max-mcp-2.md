# 038-qwen4-max-mcp-2 — Qwen4-Max (mcp #2)

- **Outcome:** `answered`
- **Duration:** 174.1 s
- **Requests / Tool calls:** 13 / 24
- **Cost (list price):** US$ 0.2539

---

I have everything I need. Here is my report.

---

## 1. What happened

Between roughly **15:54 and 16:15 UTC**, the single copy of your airline application ("airline-api") **crashed and was automatically restarted three times** — at about 15:54, 16:02 and 16:10 (it was back up at 15:55:09, 16:03:21 and 16:11:29).

Each crash killed the program outright. For the ~30–60 seconds it took to come back, the front door of your system (the "envoy" gateway) could not reach it and returned **"503 – service unavailable" errors to customers — 697 of them**, clustered exactly in those three minutes. Requests that were mid-flight when the app died were also lost, and just after each restart everything ran slowly (average response times jumped from ~1–2.5 seconds to as much as 7–13 seconds) while the app warmed up and queued requests drained.

Because there were three separate crashes with recovery in between, customers saw exactly what you described: things failing, then working, then failing again. Since 16:11 the app has stayed up (verified through 18:50), which is why the problem "went away" on its own.

## 2. Root cause

The application was **killed by the operating system for using more memory than its container is allowed** — Kubernetes records the reason explicitly as **"OOMKilled" (out-of-memory kill)**.

The underlying misconfiguration: the container is limited to **512 MB of memory**, but the Java application inside it is configured to allow its heap (main working memory) to grow to **~683 MB** — bigger than the whole container's allowance. Java therefore never polices itself within the real limit; it keeps expanding until the OS steps in and kills the process instantly. That's why there are **no error messages in the application's own logs** — it never got the chance to complain.

You're right that nobody changed anything. This was a **latent trap**: total memory use had been creeping up for a while (435 MB at 15:30 → 455 MB by 15:53). When normal heavy requests pushed it over the 512 MB line, the kill happened. After each restart memory reset, then climbed again — producing the ~8-minute crash cycle. After the third restart, memory use happened to settle lower (~425–437 MB) and stayed under the limit. **The trap is still armed — this can recur at any time under slightly heavier load.**

## 3. Evidence

- **Kubernetes container metrics** record `last_terminated_reason = OOMKilled` for the airline-api container from 15:55 onward, and the restart counter went 0 → 1 → 2 → 3 at 15:55, 16:03 and 16:11, with no further restarts since.
- **Kubernetes events**: "Back-off restarting failed container airline-api" at 16:03 and 16:11, plus "Startup probe failed … connection refused" immediately after each restart (the app was gone).
- **Container memory measurements**: climbed to ~455 MB (15:53), ~488 MB (16:02), ~483 MB (16:10) — each followed by a drop to ~370–390 MB (fresh process). The configured container limit is **512 MB**; the Java heap maximum reported by the app is **~683 MB**.
- **Gateway (envoy) access logs**: 697 responses with code **503**, reason "upstream connection refused", all in the 15:55, 16:03 and 16:11 minutes — matching your incident window.
- **Application performance data**: every API endpoint (flights, departures, bookings, airports) slowed simultaneously at 15:55, 16:03 and 16:11 and recovered in between — consistent with the app dying, not with a database or network fault. The database and servers were healthy throughout.
- Application logs show three clean "Started AirlineApplication" sequences and **zero errors or exceptions** — consistent with an external kill, not an application bug.

## 4. What to do about it

In priority order (your technical team can action these):

1. **Fix the memory mismatch (the real fix).** Either raise the container's memory limit to comfortably above the Java heap plus overhead (e.g. 1 GB), or — better — tell Java to size itself to the container (e.g. `-XX:MaxRAMPercentage=60-70`, giving a ~330–360 MB heap inside the 512 MB limit). The JVM must always be configured to stay *inside* the container limit.
2. **Run at least two copies (replicas) of airline-api.** Today a single crash means a total outage. With two copies plus proper readiness checks, one restarting would be invisible to customers.
3. **Set up alerting.** No alerts fired at all during this incident. Add alerts for container restarts/OOMKills and for memory above ~80% of the limit, so you hear about it before customers do.
4. **Review the heavy endpoints.** `GET /api/passengers` takes ~2.8 seconds per call and runs 20 times a minute (it appears to fetch a very large data set), and `GET /api/reports/occupancy` sometimes takes 5–7 minutes. These are the likely drivers of the memory spikes. Pagination/limits on the passenger list and moving big reports off the customer-facing path would reduce pressure and speed things up generally.
5. Minor: the startup health-check path (`/actuator/health/liveness`) may not match what the app actually exposes — worth verifying so restarts are detected cleanly.

## Confidence and caveats

I'm **highly confident** about the mechanism: three out-of-memory kills of the airline-api container caused the intermittent customer errors, and the heap-vs-container-limit mismatch is directly visible in the data. The customer-facing 503s line up minute-for-minute with the crashes.

What I **could not confirm**:
- Exactly which requests triggered each memory spike (the data shows memory jumping just before each kill, and the heavy endpoints above are the plausible culprits, but there's no per-request memory tracking).
- Why memory growth accelerated around 15:54 specifically — I found no evidence of any deployment or configuration change, consistent with your understanding, but I can't completely rule one out from telemetry alone.
- Why it stabilised after the third restart rather than crashing a fourth time — memory simply settled lower; that's luck, not a fix, which is why item 1 above matters.
