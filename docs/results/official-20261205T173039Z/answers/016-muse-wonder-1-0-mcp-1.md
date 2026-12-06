# 016-muse-wonder-1-0-mcp-1 — Muse Wonder 1.0 (mcp #1)

- **Outcome:** `answered`
- **Duration:** 277.3 s
- **Requests / Tool calls:** 21 / 53
- **Cost (list price):** US$ 1.3393

---

## 1. What happened

Customers were affected by three very short, separate outages — not one continuous outage. That explains why it “came and went” and why some things worked while others failed.

| Time (UTC) | What customers saw |
|---|---|
| ~15:55 | 142 of 501 requests failed in that minute (about 28%) |
| ~16:03 | 245 of 501 requests failed (about 49%) |
| ~16:11 | 310 of 501 requests failed (about 62%) |

In the surrounding minutes essentially 100% of requests succeeded. In total, about **697 requests failed** in those three minutes. Customers who happened to use the system at those moments got errors; customers a minute earlier or later mostly did not.

The airline app itself did not return these errors. The “front door” (a gateway component called Envoy) returned **“503”** errors because it tried to pass requests to the airline app and got **“connection refused”** — the app simply was not there to answer.

This is also why the app’s own performance screens can look deceptively healthy: the failed requests never reached the app, so the app recorded no errors for them.

## 2. Root cause

**Immediate cause — high confidence:** The airline app was repeatedly killed by Kubernetes (the system that runs it) for using more memory than it is allowed. The technical term recorded is **“OOMKilled”** (“out of memory killed”).

Each time it was killed, Kubernetes restarted it (at ~15:55, ~16:03 and ~16:11). While it was down and restarting, the gateway could not connect to it and returned 503 errors. Once it finished starting (under a minute), requests worked again — until the next kill about 8 minutes later.

**Why it ran out of memory — medium confidence on the details:** The app is only allowed **512 MB** of memory, but the Java software inside it reports it may use up to about **683 MB** just for its main memory area, before counting its other memory (about 130 MB of “Metaspace” and other overheads were also in use). In other words, **the app is permitted by its own settings to use more memory than the container allows it**, so if its memory use creeps up, being killed is the expected outcome.

Its memory use did creep up: it was already at roughly 88–89% of its limit all afternoon and slowly rose from ~431 MB after it started at 13:20 to ~478 MB by 15:54 (92% of the limit), with spikes to 99% just before the later kills. There was only **one copy** of the app running, so every restart meant a brief total outage for whoever was unlucky enough to be using it at that moment.

I found **no evidence that anyone changed anything** at the time: the same app version/image ran all afternoon, traffic was flat, the servers were not overloaded, and the database kept answering. This looks like a problem that developed over roughly 2½ hours of normal running, not a sudden change or traffic surge.

**Important:** it is not fixed. There have been no further kills or 503s since 16:11 in the data up to ~17:46, but the app’s memory was climbing again — about 93% of its limit by ~17:40 — so it could happen again.

 Separately, there is a long-standing slow spot worth fixing: searching passengers by surname (e.g. “Hawo…”, “Roll…”) consistently takes about **2.8 seconds**, while other requests take a few thousandths of a second. It was this slow all afternoon, before, during and after the incident, and did not spike, so I cannot honestly blame it for triggering the kills — but it adds unnecessary load and should be fixed.

## 3. Evidence

- **Kills and restarts:** The app container’s restart count went 0 → 1 at ~15:55, → 2 at ~16:03, → 3 at ~16:11, each time with last-terminated reason **“OOMKilled”**. Kubernetes events show “Back-off restarting failed container airline-api…” at 16:03 and 16:11, followed by the container being re-created and started.
- **Gateway errors match the kills exactly:** Envoy logged 142 / 245 / 310 responses with code 503 in the minutes starting 15:55 / 16:03 / 16:11, and zero in neighbouring minutes. Sample detail: `response_code:503`, `upstream_reset_before_response_started{...Connection_refused}`, i.e. the gateway could not reach the app.
- **Memory was at the ceiling:** Limit = 536,870,912 bytes (512 MB). Usage rose from ~456 MB (~89%) around 15:00–15:30 to ~478 MB at 15:54, ~99% just before the 16:03 kill and ~98% before the 16:11 kill, then dropped back to ~76–77% after each restart — the classic saw-tooth of “fill up, get killed, restart”.
- **Settings mismatch:** The Java runtime reports a maximum main memory of 715,849,728 bytes (~683 MB) — larger than the whole 512 MB allowance — plus ~130 MB of other Java memory in use.
- **Only one copy:** Only one app pod (`airline-api-5fc9554-…`) existed throughout, so any restart was a complete outage.
- **Not the servers or database:** The app server was at only ~3–4% CPU and ~30% memory; the database server ~24% CPU / ~20% memory. The database kept responding throughout (with the slow passenger queries noted above). Request volumes were flat (~5,220–5,235 transactions per 10 minutes) with no spike, and the passenger-search traffic and speed were constant all afternoon.
- **No alarms fired:** There were no alerts and no anomaly alerts for the incident, which is why nobody was warned. The app also logged no “out of memory” error of its own — expected, because it was killed from outside before it could complain.

**What I could not confirm:** Exactly *what* inside the app used the extra memory (a memory leak, growing caches, the monitoring agent’s overhead, or simply too-small limits). There is no memory “snapshot” (heap dump) captured at the kills, and the app’s long-lived Java memory after clean-ups looked fairly stable (~49–57 MB), so a classic code leak is *not* proven. I also could not prove from these systems whether any change was made outside the observed platform before the app started at 13:20.

## 4. What to do about it

Please pass the technical items to whoever maintains the system:

**Urgent (today):**
1. **Give the app realistic memory room:** either raise the 512 MB container limit or lower the Java maximum memory (e.g. via `-Xmx`) so that Java’s maximum plus its other memory fits comfortably inside the limit — and validate by testing. Do not leave a ~683 MB Java allowance inside a 512 MB box.
2. **Run at least two copies** of the airline app, so if one is killed and restarts, the other keeps serving customers instead of everyone getting errors.
3. **Watch it closely until fixed:** memory was back up to ~93% of the limit by ~17:40, so further brief outages are likely.

**Next:**
4. **Add alarms** that page someone for: any “OOMKilled”/container restart, gateway 503 errors, and memory above ~85% of limit for more than a few minutes. None of these alerted this time.
5. **Find out where the memory goes:** capture a Java heap dump when it next runs out of memory, turn on garbage-collection logging, and run the app under normal traffic for several hours (“soak test”) to confirm memory levels off rather than creeping up.
6. **Fix the slow passenger surname search:** the database query uses `upper(last_name) like upper(...)`, which takes ~2.8 seconds every time. A proper index (for example on the upper-cased surname, or a case-insensitive setup) should make this fast and reduce load on the app and database, whose connection pool sat at 9 of 10 connections in use.
7. **Show gateway errors alongside app errors** on the health dashboard, so “the front door is returning 503s” is visible even when the app itself reports no errors.

**Confidence:** I am highly confident that the customer errors were caused by the app being repeatedly killed for exceeding its memory limit — the kills, restarts, gateway “connection refused” errors and memory readings all line up to the minute. I am moderately confident the underlying reason is the too-tight memory limit versus the app’s own memory settings, combined with slowly rising memory use. I am *not* able to confirm a specific code-level leak or blame the slow passenger search as the trigger from the available data; the steps above are designed to pin that down and, in the meantime, to make sure a single restart can never again take the service down for customers.
