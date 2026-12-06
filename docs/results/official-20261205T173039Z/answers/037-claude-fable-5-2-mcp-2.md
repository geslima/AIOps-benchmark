# 037-claude-fable-5-2-mcp-2 — Claude Fable 5.2 (mcp #2)

- **Outcome:** `answered`
- **Duration:** 124.0 s
- **Requests / Tool calls:** 9 / 24
- **Cost (list price):** US$ 1.6433

---

## 1. What happened

The airline application (`airline-api`) crashed and restarted three times, and each time everything customers tried failed for 20–40 seconds until it came back. That is why it seemed to come and go.

| Crash (UTC) | Failures seen at the gateway | Failed requests |
|---|---|---|
| 15:55:08 | 15:55:06 – 15:55:25 | 142 |
| 16:03:08 | 16:03:06 – 16:03:37 | 245 |
| 16:11:08 | 16:11:06 – 16:11:45 | 310 |

In total, 697 of 10,511 requests (about 6.6%) between 15:54 and 16:15 failed with a "503 service unavailable" error. Outside those three bursts, requests succeeded. There have been no further crashes since 16:11.

## 2. Root cause

A particular report request made the application run out of memory, and the system killed it each time.

- **The trigger:** something began requesting the "occupancy report" (`/api/reports/occupancy`) for JFK at 15:35, once every two minutes, with varying date ranges. The requests asking for a full week (29 July – 4 August 2024) killed the application every time. This report had not been requested at all earlier in the day, and the requests stopped after 16:13.
- **Why it was fatal:** the application is allowed 512 MB of memory and normally sits at about 88% of that, so there is very little spare. The report's memory use grows with the date range requested, and a week needed more than was left.
- **Why it crashed instead of failing one request:** the Java runtime reports a heap ceiling of roughly 1 GB, about double what its container allows. So it kept taking memory until the operating system killed the whole process.
- **Why everyone was affected:** there is only one copy of the application running, so when it died nothing else could serve customers.

You are right that nobody changed anything: it was the same software version and the same memory limit all day. What changed was the usage — a new kind of request arrived.

## 3. Evidence

- **Kills:** the server's system log records "Memory cgroup out of memory: Killed process (java)" at 15:55:08, 16:03:08 and 16:11:08, with memory at exactly the limit each time. The restart counter went from 0 to 3.
- **Timing:** the gateway log shows a week-long occupancy report request at 15:55:07.9, 16:03:07.9 and 16:11:07.9. Each was cut off with a 503, and the kill followed within a second.
- **Size grows with range:** a 1-day report returned 0.66 MB, a 2-day report 1.5 MB and a 5-day report 4.5 MB. The 5-day reports at 16:01 and 16:09 pushed memory from about 88% to 98–99% of the limit. The week-long ones never completed.
- **Failures are the app being down:** almost all the 503s say "connection refused", meaning the gateway had nothing to send requests to while the application restarted.
- **No change:** the pod and software image have been the same since 13:20, and the memory limit was 512 MB throughout.
- **No warning:** no alerts fired. The application's own monitoring showed a 0% error rate, because the failures happened at the gateway while the application was dead.

## 4. What to do about it

**Now**
- Find out who or what was running the occupancy report from 15:35 to 16:13. The exact two-minute rhythm suggests a script or scheduled tool. Ask them not to run multi-day ranges until the fix is in, because a single week-long request will take the system down again.

**Fixes for the engineering team**
1. **Make the report safe:** cap the date range, and change it to summarise in the database or return results in pages instead of loading everything into memory.
2. **Fix the memory sizing:** raise the container's memory limit and set the Java maximum heap to fit inside it. Then an oversized request fails on its own instead of killing the application.
3. **Run at least two copies** of the application, so one crash does not cause a full outage.
4. **Add alerts** for application restarts and out-of-memory kills, for 5xx errors at the gateway, and for memory above about 90% of the limit.

## Confidence and what I could not confirm

I am highly confident about the mechanism and the trigger: the three kills line up to the second with the three week-long report requests.

- **Who sent the reports:** they came from the same address (10.77.0.1) and the same browser signature as all the other traffic, so I cannot tell the sender apart.
- **Code and Java settings:** I could not see the report's code or how the Java memory settings are configured. That the report loads everything into memory is inferred from how its size and memory use grew with the date range.

Separately, the passenger search takes about 2.8 seconds per request all day, before and after the incident. It did not cause this problem, but it is worth a look.
