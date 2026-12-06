# 062-claude-fable-5-2-mcp-3 — Claude Fable 5.2 (mcp #3)

- **Outcome:** `answered`
- **Duration:** 125.5 s
- **Requests / Tool calls:** 8 / 31
- **Cost (list price):** US$ 1.7392

---

## 1. What happened

The airline application (`airline-api`) crashed and restarted three times, at 15:55:08, 16:03:08 and 16:11:08 UTC. There is only one copy of it running, so each crash meant every customer request failed until it came back.

| Crash | Customers saw errors (UTC) | Duration | Failed requests |
|---|---|---|---|
| 1 | 15:55:06 – 15:55:25 | about 19 s | 142 |
| 2 | 16:03:06 – 16:03:37 | about 31 s | 245 |
| 3 | 16:11:06 – 16:11:45 | about 39 s | 310 |

Between crashes everything worked normally, which is why it seemed to come and go. Each outage was longer than the last because the platform waits longer before each restart of a repeatedly crashing program (0, 10, then 20 seconds).

There have been no errors since 16:11:45; all 120,002 requests from 16:15 to now succeeded.

## 2. Root cause

A single type of request, a 7-day "occupancy report" for JFK airport, made the application use more memory than it is allowed, and the system killed it on the spot.

Three things combined:

- **The report has no size limit.** The longer the date range, the bigger the response and the more memory it needs: 1 day returned 0.66 MB, 2 days 1.5 MB, 5 days 4.5 MB. The 7-day request crashed the application every time.
- **The application runs with almost no spare memory.** Its limit is 512 MiB, and it normally sits at 87–93% of that. A 5-day report alone pushed it to 99%.
- **There is no fallback.** With one copy running, a crash is a full outage.

You are right that nobody changed the system itself. What changed was the traffic: occupancy report requests first appeared at 15:35 (none since the application started at 13:20), arrived exactly every 2 minutes, and stopped after 16:13. That regular timing suggests an automated job or script rather than a person.

## 3. Evidence

- **Killed for memory:** the server's system log records "Memory cgroup out of memory: Killed process (java)" with "usage 524288kB, limit 524288kB" at each of the three crash times. The platform shows 3 restarts, last reason `OOMKilled`.
- **The trigger:** the gateway log shows `/api/reports/occupancy?airport=JFK&from=2024-07-29&to=2024-08-04` starting at 15:55:07.9, 16:03:07.9 and 16:11:07.9. Each crash followed within a second, and each of those requests was cut off mid-flight.
- **Only the 7-day range failed:** all 17 other report requests (1, 2 and 5 days) succeeded.
- **Memory headroom:** container memory went from 451 MB to 511 MB after the 5-day report at 16:01, two minutes before the second crash.
- **Why monitoring looked clean:** the application's own figures show 0% errors, because failed requests never reached it; the errors are only visible in the gateway log. No alerts fired.
- **Database ruled out:** it stayed up, and its slow passenger-search queries (about 2.8 s) were the same before, during and after.

## 4. What to do about it

Immediate:
- **Find and pause whatever is requesting occupancy reports** until the fixes below are in. The application is at 93% of its memory limit right now, so another 7-day request would very likely crash it again.

Short term (for your engineers):
- **Cap the report's date range**, or change it to return results in pages or as a stream instead of building everything in memory.
- **Raise the memory limit** above 512 MiB, and set the Java memory ceiling below the container limit. The Java heap ceiling is reported as about 683 MiB, which is above the container limit, so Java never gets the chance to fail one request gracefully.
- **Run at least two copies** of the application so one crash does not take everything down.
- **Add alerts** on gateway 503 errors, application restarts, and memory above about 90% of the limit.

Worth a look:
- Memory has crept from 87% to 93% in the four hours since the last restart. That may be normal settling or a slow leak; I could not tell which.

**Confidence:** high that the crashes were memory kills triggered by the 7-day report; the timing matched to the second, three times out of three.

**Not confirmed:**
- Who or what sent the report requests. They come from the same address and browser signature as all other traffic, so the logs cannot distinguish them.
- Why the requests started at 15:35 and stopped after 16:13.
- The exact code behaviour inside the report. I inferred it from response sizes and memory growth, not from the source code.
- How the Java memory settings are configured; I only saw the reported ceiling.
