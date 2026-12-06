# 003-gpt-6-2-astra-mcp-1 — GPT-6.2 Astra (mcp #1)

- **Outcome:** `answered`
- **Duration:** 111.9 s
- **Requests / Tool calls:** 9 / 29
- **Cost (list price):** US$ 0.7777

---

## 1. What happened

The airline system had **three brief outages, not one continuous outage**. Between 15:54 and 16:15 UTC, 697 of 10,510 requests (6.6%) received a “service unavailable” error. This affected ordinary flight, airport, booking and passenger lookups, not just reports.

The service restarted automatically each time. That explains why a lookup could fail and then work moments later. From 16:15 to 17:32 UTC, all 38,500 requests recorded at the gateway succeeded.

## 2. Root cause

The **only running copy of the airline API hit its 512 MiB memory limit**. The operating system stopped it, leaving no other copy to answer requests while it restarted.

I’m confident about the memory limit and **highly confident about the trigger**: less than a second before each crash, the API received the same request for a seven-day JFK occupancy report, covering 29 July through 4 August 2024. Shorter reports succeeded between crashes. The same software version restarted each time; there’s no sign that a new release caused this.

The records don’t show exactly which part of the report used the memory. In particular, they don’t establish a memory leak or prove that every seven-day report would fail.

## 3. Evidence

| API stopped (UTC) | Failed requests in that burst | Time spanned by those requests |
|---|---:|---:|
| 15:55:08 | 142 | about 19 seconds |
| 16:03:08 | 245 | about 31 seconds |
| 16:11:08 | 310 | about 39 seconds |

At all three times, the operating system recorded memory usage **exactly at the limit**, and Kubernetes recorded an out-of-memory restart. The gateway saw eight connections cut off and 689 new connections refused. That also explains why the API’s own error count showed zero: it wasn’t running to record most of the failures.

## 4. What to do about it

1. **Protect customers now.** Temporarily limit the size of occupancy reports. Give callers a clear message when a report is too large rather than letting it interrupt unrelated bookings and lookups.
2. **Fix and test the report.** Have engineering run the same JFK report against production-sized test data and measure peak memory. If the report holds too much data at once, process it in batches or calculate totals in the database. Test larger ranges and simultaneous reports before lifting the limit. Extra memory can buy time, but it isn’t a verified fix.
3. **Keep one report from taking down the API.** Run at least two independently placed copies, send traffic only to healthy copies, and move heavy reporting to a separate worker so it cannot exhaust the memory used for customer lookups.
4. **Alert on what customers see.** No observability alert was recorded for this incident. Alert on gateway “service unavailable” errors, out-of-memory restarts, and the number of healthy API copies dropping to zero.
