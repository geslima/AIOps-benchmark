# 010-gpt-6-2-sol-mcp-1 — GPT-6.2 Sol (mcp #1)

- **Outcome:** `answered`
- **Duration:** 102.0 s
- **Requests / Tool calls:** 12 / 35
- **Cost (list price):** US$ 0.3353

---

## 1. What happened

The airline system had **three short outages**, not one continuous outage. Its only running copy of the airline API stopped at **15:55, 16:03, and 16:11 UTC** on Saturday, 5 December. Requests worked again after each restart, which explains why the problem seemed to come and go.

Between 15:54 and 16:15 UTC, the customer-facing gateway recorded **697 “service unavailable” errors out of 10,510 requests (6.6%)**. Flight details, airport information and departures, booking lookups, passenger lookups, and occupancy reports were all affected. Those are failed requests, not a count of individual customers. The last failed request started at about **16:11:45 UTC**, and I found no further gateway errors from 16:12 through the latest logs I checked, at 17:38 UTC.

## 2. Root cause

**The airline API repeatedly ran out of the memory it was allowed to use.** Its container had a hard limit of **512 MiB**, but Java was configured to let its heap—the memory it uses for application objects—grow to **1,024 MiB**. Java also needs memory outside the heap. Each time the container reached its limit, the operating system shut down the Java process. There was no second copy to take over while it restarted.

I’m **highly confident** about the memory kills and why they caused the customer errors. The same week-long JFK occupancy report was in progress when each crash occurred, making it the strongest lead for what pushed memory over the limit. I could not confirm which part of the report consumed the memory or whether there was a memory leak. The same Java setting was already present at 13:20 UTC, and the same application image was reused on each restart. I found no evidence that a deployment during the incident triggered it, but I can’t rule out other changes from the records I reviewed.

## 3. Evidence

| Time (UTC) | What the records show |
|---|---|
| 15:55:08 | The operating system killed Java at the container’s memory limit. The gateway recorded **142** failed requests that minute. |
| 16:03:08 | The same thing happened again. The gateway recorded **245** failures that minute. |
| 16:11:08 | A third memory kill occurred. The gateway recorded **310** failures that minute. |

The host itself still had more than **5 GiB** of available memory: this was a limit on the application, not a shortage on the whole server. The gateway recorded connections dropping or being refused while the API was down, and PostgreSQL remained ready. The application’s own dashboard showed zero request errors because the failures were recorded at the gateway, before the application could return a response. I found no observability alert for the incident.

## 4. What to do about it

1. **Fix the memory settings first.** Have the engineering team set the Java heap and container memory budget together, leaving measured headroom for memory Java uses outside the heap. Verify the settings under realistic traffic, including repeated week-long occupancy reports. A restart alone does not fix the mismatch.
2. **Stop one crash from taking the service offline.** Run at least two API copies on separate nodes where possible, and send traffic only to copies that are ready. Test that customer requests still work when one copy stops. Fix the memory issue as well, so both copies aren’t vulnerable to the same workload.
3. **Investigate and bound the report’s memory use.** Profile the week-long report in a test environment alongside normal traffic. If it loads too much data at once, limit the date range or concurrency, process results in batches, or move large reports to a separate worker so they can’t interrupt lookups.
4. **Alert on what customers experience.** Page the on-call team for bursts of gateway “service unavailable” errors, memory approaching the container limit, or out-of-memory restarts. Add an external check of a common customer action so a healthy-looking application dashboard doesn’t hide the next outage.
