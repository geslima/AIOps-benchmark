# 049-gpt-6-2-astra-mcp-2 — GPT-6.2 Astra (mcp #2)

- **Outcome:** `answered`
- **Duration:** 101.1 s
- **Requests / Tool calls:** 10 / 30
- **Cost (list price):** US$ 0.5811

---

## 1. What happened

The airline system had **three short outages**, not one continuous outage. They started around **15:55, 16:03 and 16:11 UTC**. Between them, the application restarted and served requests normally. That is why a lookup could fail and then work moments later.

From 15:54 to 16:15 UTC, the gateway recorded **697 failed requests out of 10,511 (6.6%)**. Only three failures were the reports themselves; the other 694 were airport, flight, booking and passenger lookups. The last failed request began at **16:11:45 UTC**. I found no further gateway errors through 19:23 UTC.

## 2. Root cause

**The airline application hit its 512 MiB memory limit three times, and the operating system stopped it each time.** The trigger was very likely the same request on all three occasions: a seven-day JFK occupancy report covering 29 July through 4 August 2024. Each report began less than a second before the application was stopped. Shorter reports completed.

All customer traffic in the incident window went to that one application instance. While it restarted, the gateway had nowhere else to send requests and returned “service unavailable.” The same application version and image restarted each time; the pattern does not require a software release to explain it.

## 3. Evidence

| Time the application was stopped (UTC) | Failed requests in that burst |
|---|---:|
| 15:55:08 | 142 |
| 16:03:08 | 245 |
| 16:11:08 | 310 |

At all three times, the operating-system log explicitly recorded memory usage **at the limit** and identified the airline application as the process it stopped. The gateway recorded **689 refused connections and 8 connections cut off**. Those failures were visible at the gateway even though the application’s own monitoring reported no failed transactions.

I’m **confident about the memory-limit shutdowns and their customer impact**, and **highly confident about the report as the trigger**. The two-day reports returned about 1.5 MB each; the five-day reports returned about 4.5 MB each; all three seven-day attempts failed. That shows why report size deserves investigation, but it does not establish exactly where the application used the memory, who requested the reports, or whether any configuration changed.

## 4. What to do about it

1. **Contain the trigger first.** Temporarily limit occupancy reports to a tested date range or result size. If a request is too large, return a clear message asking for a smaller range rather than letting it interrupt everyone. Five days worked for these requests; that is not a universal safe limit.
2. **Fix and test the report.** Measure peak memory while generating this JFK report in a test environment under normal customer traffic. Process the data in bounded batches, or run large reports separately from customer lookups. Verify that an oversized report either completes within budget or fails without interrupting other requests. Raising the memory limit alone is not a durable fix.
3. **Remove the single point of failure.** Run at least two ready application instances and verify that the gateway sends traffic only to healthy ones. Test this by restarting one instance while ordinary lookups continue.
4. **Alert on what customers see.** Alert on gateway “service unavailable” responses as well as memory-limit shutdowns and repeated restarts. No observability alert was recorded during this incident; watching only the application’s error count missed it.
