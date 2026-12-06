# 068-gpt-6-2-sol-mcp-3 — GPT-6.2 Sol (mcp #3)

- **Outcome:** `answered`
- **Duration:** 112.6 s
- **Requests / Tool calls:** 14 / 42
- **Cost (list price):** US$ 0.3073

---

## 1. What happened

On Saturday 5 December, the airline system had **three short outages**, at **15:55, 16:03, and 16:11 UTC**. It worked between those outages, which explains why the errors seemed to come and go.

The customer-facing gateway logged **697 “Service Unavailable” errors out of about 10,500 requests (6.6%)** in the window you reported. Flight details, airport lookups, booking lookups, passenger searches, and occupancy reports were all affected. That’s a count of failed requests, not individual customers. The last failed request started at about **16:11:45 UTC**, and I found no further errors of this type through **20:40 UTC**.

## 2. Root cause

The airline API was running as **a single copy** with a **512 MiB memory limit**. It hit that limit three times. Each time, the operating system shut down the Java process, and Kubernetes restarted it. While it restarted, there was no second copy to serve customers, so the gateway returned errors across several features.

The **most likely trigger was a large occupancy report**. Each shutdown followed the start of a seven-day JFK occupancy report by less than a second. Shorter reports completed, but even the five-day reports returned about 4.5 MB each and coincided with noticeable increases in memory use. Overall traffic stayed steady at about 500 requests per minute, and the same application version restarted each time. The evidence points to a change in the work the system was asked to do, not a traffic surge or a new release.

I’m **highly confident** about the memory-limit shutdowns and **strongly suspect** the report workload triggered them. The available data doesn’t show exactly where the report used the memory, prove a memory leak, or identify what submitted those requests.

## 3. Evidence

| Time (UTC) | What the logs show | Failed requests |
|---|---|---:|
| 15:55 | Seven-day report started at `15:55:07.910`; the operating system killed Java at `15:55:08.640`. | 142 |
| 16:03 | The same report started at `16:03:07.914`; Java was killed at `16:03:08.089`. | 245 |
| 16:11 | The same report started at `16:11:07.916`; Java was killed at `16:11:08.248`. | 310 |

Kubernetes recorded the shutdowns as `OOMKilled`—out of memory. The gateway logged refused or dropped connections to the API. The application’s own dashboard showed no failed requests because those errors occurred at the gateway, before the application could return a response.

## 4. What to do about it

1. **Limit large occupancy reports now.** Temporarily cap the date range to a tested size, and check whether a scheduled job or integration is requesting the seven-day report. If it is, split or pause those requests until the report can run safely.
2. **Give the API memory headroom and a backup.** Have engineering size the container and Java memory settings together, leaving room for memory Java uses outside its main heap. Run at least two healthy copies on different machines so one restart doesn’t interrupt all traffic. More memory buys headroom; it doesn’t fix the report by itself.
3. **Keep large reports from disrupting everyday requests.** Have engineering test large date ranges alongside normal traffic and measure total process memory. Limit how many big reports can run at once, and generate large exports in a separate background worker or return results in smaller chunks.
4. **Alert on what customers see.** Add alerts for gateway “Service Unavailable” errors, memory nearing its limit, and out-of-memory restarts. Test that flight and booking lookups still work when one API copy goes down.

No changes were made during this investigation. The last measurements still showed **one API copy with the same 512 MiB limit**, so the fact that the errors stopped doesn’t mean the risk is gone.
