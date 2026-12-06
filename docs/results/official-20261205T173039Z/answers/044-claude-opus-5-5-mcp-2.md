# 044-claude-opus-5-5-mcp-2 — Claude Opus 5.5 (mcp #2)

- **Outcome:** `answered`
- **Duration:** 98.5 s
- **Requests / Tool calls:** 12 / 17
- **Cost (list price):** US$ 0.6763

---

I looked into this. In short, the airline system's main server program kept running out of memory and being shut down by the system. Each time this happened at the moment someone asked for one particular large report.

## 1. What happened

Between about 15:55 and 16:12 UTC the system went down for a short time on three occasions, about 8 minutes apart: **15:55, 16:03 and 16:11**. Each time it restarted and recovered by itself. That's why it seemed to come and go. Requests that arrived during the gaps failed with "service unavailable" errors (HTTP 503), and everything else worked as normal.

- Failed requests: 142 at 15:55, 245 at 16:03 and 310 at 16:11.
- The outages got longer each time, because the system waits a bit longer before each restart after a crash. By 16:11 the wait had reached 20 seconds.
- Only one copy of the server program is running. While it was down, nothing else could answer customers.

## 2. Root cause

**What caused it:** an occupancy report covering a whole week (29 July to 4 August 2024, for JFK airport) used more memory than the server program is allowed. Each time that report was requested, the operating system shut the program down.

**Why the program couldn't protect itself:**
- The container the program runs in is capped at **512 MB** of memory.
- The Java settings let the program's main memory area (the "heap") grow to about **683 MB**.
- Because of that mismatch, Java thinks it has plenty of room and doesn't free up memory in time. The system shuts it down before Java's own safety checks can kick in.

**Why it started at 15:35 and stopped after 16:13:**
- Something started requesting that report every 2 minutes from 15:35:07 and stopped after 16:13:07.
- Most of those requests covered only 1 or 2 days and worked. Requests for 4 days pushed memory up noticeably. Every 7-day request crashed the program.
- Since the reports stopped, there have been no more crashes.

So nobody changed the system itself. A new pattern of report requests ran into a memory problem that was already there.

## 3. Evidence

- **Shut-down records from the server:** "Memory cgroup out of memory: Killed process … (java)" at 15:55:08, 16:03:08 and 16:11:08. Each shows memory at its 524,288 kB (512 MB) limit, and each is followed by "CrashLoopBackOff" restart messages.
- **Report requests (from the front-door gateway's logs):** the requests at 15:55:07, 16:03:07 and 16:11:07 all asked for `from=2024-07-29&to=2024-08-04` (7 days), and all three got a 503. The program died about a second after each one arrived. All 17 other report requests covered 1 to 4 days and succeeded.
- **Gateway error codes:** the only failures were 503 errors flagged "UF" ("couldn't connect to the server") or "UC" ("connection cut off"), and only in those three minutes. All other requests got a normal OK response.
- **Java memory readings:** the heap limit was 715,849,728 bytes (about 683 MB), higher than the container's 512 MB cap. Memory use crept up after each report and jumped to about 150 MB after each 4-day report, just before the crashes.
- **Request counts:** the monitoring shows a dip in the number of requests handled at exactly 15:55, 16:03 and 16:11, and nowhere else.
- **No alerts fired**, so nobody was warned.

## 4. What to do about it

1. **Fix the memory settings (quick win).** Set Java's memory limit below the container's cap. For example, add `-XX:MaxRAMPercentage=70` or `-Xmx320m`, or raise the container's limit. Then Java frees up memory or rejects the one big report, instead of the whole program being shut down.
2. **Fix the report.** Ask the developers to make `/api/reports/occupancy` handle long date ranges without loading everything into memory at once. For example, have the database do the totals, or split large requests into smaller pieces. Until then, cap the date range it accepts.
3. **Run at least two copies of the program.** Then one crash doesn't take the whole system down. Also check the health checks, so traffic only goes to a copy that's ready.
4. **Find out who or what started asking for this report every 2 minutes at 15:35.** It came from internal address 10.77.0.1 through the gateway, reporting itself as a Firefox browser. It may be a scheduled job or dashboard someone set up.
5. **Add alerts** for the program restarting, out-of-memory shutdowns, and 503 errors at the gateway.
6. **Unrelated, but spotted:** the passenger name search (`GET /api/passengers`) takes about 2.8 seconds every time because of a slow database query. That's worth a look, maybe a database index.

**How confident I am:** high that out-of-memory shutdowns caused the errors, and that the 7-day report triggered each one. The timing matches to the second in all three cases.

**What I couldn't confirm:**
- Exactly where inside the program the memory went. Java's own readings only accounted for about 290 MB of the 512 MB, and they're sampled once a minute, so a short spike during the report wouldn't show up.
- Who or what sent the report requests.
