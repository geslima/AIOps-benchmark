# 066-gpt-6-1-terra-mcp-3 — GPT-6.1 Terra (mcp #3)

- **Outcome:** `answered`
- **Duration:** 101.7 s
- **Requests / Tool calls:** 8 / 46
- **Cost (list price):** US$ 0.2417

---

## 1. What happened

The airline service stopped and restarted three times, at approximately **15:55, 16:03 and 16:11 UTC**. It worked between those interruptions, which explains why the errors seemed to come and go.

During the reported 15:54–16:15 window, the gateway recorded **697 failed requests out of 10,511**—about 6.6%. These are requests, not necessarily individual customers. The service was reported ready again at 20:31 UTC, with no further restarts recorded since the third one.

## 2. Root cause

**High confidence:** the airline application exceeded its 512 MiB memory limit. The operating system stopped it, and it restarted. Only one copy of the service was configured, so there was no other copy to handle requests while it was restarting.

**Likely trigger:** each crash occurred while the same seven-day JFK occupancy report was being requested. Smaller reports succeeded, but the longer report failed at each crash. The timing is compelling, although I cannot confirm exactly which part of the report code consumed the memory.

I could not confirm whether a person or automated process changed anything. The observed memory limit and application version were unchanged during the period examined.

## 3. Evidence

- At each crash, system records show the application hitting its memory limit and being stopped for running out of memory.
- The same seven-day occupancy report started just before each stop, and its connection was cut off. Shorter reports completed between crashes.
- While the application was restarting, the gateway returned “service unavailable” errors because it could not connect to it.
- The application’s own monitoring showed no failed transactions for this period, even though the gateway recorded failures. Many failures occurred before requests could reach the application.

## 4. What to do about it

1. **Ask the technical team to pause or restrict the recurring long occupancy report** until it has been tested safely. Identify what was making the repeated requests.
2. **Fix and test the report’s memory use**, including large date ranges, and review the application’s memory settings against its container limit. Increasing the limit may provide temporary headroom, but should not substitute for finding the excessive allocation.
3. **Run multiple service copies and test failover**, so one restart does not make the whole service unavailable.
4. **Alert on gateway errors, memory approaching its limit, and restarts**, rather than relying only on application-reported errors.
5. **Review interrupted transactions and customer reports**, particularly before retrying any operation that could change a booking. I found evidence of interrupted database connections, but could not establish whether any customer data was affected.

I have not changed anything in the system.
