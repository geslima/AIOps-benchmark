# 065-gpt-6-2-astra-mcp-3 — GPT-6.2 Astra (mcp #3)

- **Outcome:** `answered`
- **Duration:** 99.6 s
- **Requests / Tool calls:** 12 / 28
- **Cost (list price):** US$ 0.6252

---

## 1. What happened

The airline system had **three short outages, not one continuous outage**. At about 15:55, 16:03 and 16:11 UTC, the application stopped and restarted. The gateway was sending traffic to just one copy of the application, so while it restarted, even unrelated requests for flights, airports and bookings failed.

During the reported window, **697 of 11,011 requests (6.3%)** received a “service unavailable” error. The other 10,314 succeeded. From 16:12 through 20:31 UTC, the gateway recorded 129,503 successful requests and no further errors. Service recovered, but that does not mean the underlying problem was fixed.

## 2. Root cause

**The application ran out of permitted memory. A seven-day JFK occupancy report was the trigger with high confidence.** Each of the three times that exact report was requested, the operating system stopped the application less than a second later. Reports covering shorter periods succeeded.

There was a pre-existing configuration mismatch: Java was allowed to use up to **1,024 MiB** for its main memory area, but the **entire application had a hard limit of 512 MiB**, including memory Java uses outside that area. The same setting was present hours before the incident, and all three restarts used the same software image. No new release was needed to trigger this failure.

## 3. Evidence

| Application stopped (UTC) | Failed requests in that burst |
|---|---:|
| 15:55:08 | 142 |
| 16:03:08 | 245 |
| 16:11:08 | 310 |

At all three times, the operating system recorded the application using its full 512 MiB allowance and explicitly said it killed the Java process for exceeding the memory limit. The gateway then recorded 689 refused connections and eight connections that were cut off. That explains why customers saw errors even though the application’s own monitoring reported none: the application could not record a response while it was down.

I’m confident about what stopped the application and why the failures spread. The timing strongly identifies the report for **29 July–4 August 2024** as the trigger, but the records do not show exactly what the report held in memory. They do not establish a memory leak or a universally safe date range.

## 4. What to do about it

1. **Contain the trigger now.** Temporarily restrict wide occupancy reports or run them separately from customer requests. Don’t assume a shorter range is always safe: a busier airport or date could return more data.
2. **Fix the memory mismatch and test the report.** Set Java’s memory allowance below the container limit, leaving measured room for the rest of the process. In a test environment, run the exact JFK report under realistic traffic, measure peak memory, and change the report to process data in bounded batches or calculate totals in the database if needed.
3. **Keep one crash from taking down the service.** Run at least two healthy application copies and verify that the gateway sends traffic only to copies ready to serve it. Test that flight and booking requests still work while one copy restarts.
4. **Alert on what customers see.** Monitor gateway “service unavailable” responses alongside memory-limit kills and restarts. No Elastic alert was recorded for this incident; application error counts alone missed it.
