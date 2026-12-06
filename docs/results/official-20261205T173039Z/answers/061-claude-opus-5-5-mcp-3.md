# 061-claude-opus-5-5-mcp-3 — Claude Opus 5.5 (mcp #3)

- **Outcome:** `answered`
- **Duration:** 76.5 s
- **Requests / Tool calls:** 10 / 15
- **Cost (list price):** US$ 0.6414

---

I looked into this, and I'm confident I know what happened. It wasn't caused by someone changing something. One heavy report request kept knocking over the only copy of the airline application, which then took a short while to come back each time.

## 1. What happened

The airline system crashed and restarted three times, about 8 minutes apart: at **15:55:08, 16:03:08 and 16:11:08 UTC**. There is only one copy of the application running, so while it restarted, every customer request failed. The gateway in front of the application (Envoy) returned "503 Service Unavailable" to **139, 245 and 310 requests** in those three minutes. Between the crashes everything worked normally. That's why it seemed to come and go.

## 2. Root cause

Something requests an **occupancy report for JFK airport every 2 minutes**. It is usually a 1–2 day report, but sometimes it asked for a wider date range. Each time it asked for a **7-day report (29 July to 4 August 2024)**, the application ran out of memory and was killed.

- The application is only allowed **512 MB** of memory.
- But Java inside it is set up as if it can use up to **about 715 MB** for its main working memory. That is more than the whole allowance, before counting the other memory Java needs. So Java doesn't clean up early enough, and the system kills it as soon as it reaches 512 MB.
- The report seems to load each day's data into memory one day at a time. A 5-day report brought it close to the limit, and a 7-day report pushed it over.
- The problems stopped after 16:13. That's because the occupancy report requests stopped arriving after that, not because anything was fixed. **If someone runs that 7-day report again, it will crash again.**

## 3. Evidence

- **Server logs**: three "out of memory" kills of the airline application's Java process. Each one says "memory: usage 524288kB, limit 524288kB" (512 MB) and records the process using about 520 MB. After the kills, Kubernetes (the system that runs the application) logged "CrashLoopBackOff" and failed health checks while it restarted the app.
- **Gateway logs**: the 503 errors happen only in the 15:55, 16:03 and 16:11 minutes. At each of those moments, the report request with `from=2024-07-29&to=2024-08-04` was in progress, and the gateway says the connection was cut. Every other report request succeeded. The 5-day reports at 16:01 and 16:09 took about 430–450 ms, and each one pushed the application's long-term memory up from about 90 MB to about 155 MB.
- **Application metrics**: Java's maximum working memory is 715 MB, against the 512 MB limit. Between crashes, other requests didn't fail, and their speed was normal apart from a small dip at each crash. Only one copy (pod) of the application exists.
- **Request pattern**: the report requests arrive like clockwork every 2 minutes, at 7 seconds past the minute, all from one internal address with a Firefox browser identifier. It looks like an automated dashboard or script, though I couldn't confirm what it is.

## 4. What to do about it

Please pass these to your technical team:

1. **Match Java's memory settings to the 512 MB limit**, or raise the limit. For example, tell Java to use only a share of the container's memory (such as `-XX:MaxRAMPercentage=60`). This is the most important fix.
2. **Fix the occupancy report** so it doesn't load all the data into memory at once. Have the database do the totals, or process the data in smaller pieces. Also cap the date range it will accept, so an oversized request gets a polite error instead of crashing the service.
3. **Run at least two copies of the application.** Then one crash doesn't take the whole service down for customers. Consider moving reports onto a separate copy so they can't affect bookings and flight lookups.
4. **Find out who or what calls the report every 2 minutes**, and why the date range sometimes widens to 7 days. That's probably more often than anyone needs.
5. **Add alerts** for out-of-memory restarts and gateway 503 errors. No alerts went off during this incident.

**What I couldn't confirm:** I can't see the application code, so "loads data one day at a time" is based on the database calls I can see, not the code itself. I also couldn't identify which system sends the report requests, or why the date range changed around 15:55.
