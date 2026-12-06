# 045-claude-sonnet-5-5-mcp-2 — Claude Sonnet 5.5 (mcp #2)

- **Outcome:** `answered`
- **Duration:** 58.2 s
- **Requests / Tool calls:** 8 / 14
- **Cost (list price):** US$ 0.4496

---

## 1. What happened

The airline API's application container ran out of memory and was killed by the system three times. The kills were at about 15:55, 16:03 and 16:11 UTC, roughly 8 minutes apart. Each time, the API was down for a short window while it restarted. In that window, requests through the gateway failed with 503 "connection refused" errors. After each restart, everything ran slowly for several minutes. That is why some things worked and others failed, and why it came and went.

After the third restart at about 16:11, the API stayed up. The slowness was still tailing off at 16:15.

## 2. Root cause

**Direct cause (confirmed).** The `airline-api` container hit its 512 MiB memory limit, and the operating system killed the Java process. Kubernetes then restarted it, and each restart took a few seconds to come back.

**Why it hit the limit (not confirmed).** I could not establish this. Here is what I found and what I am inferring:
- **Odd memory sizing.** The Java process reports a maximum heap of about 683 MiB. That is larger than the container's 512 MiB limit, so Java thinks it may use more memory than the container is allowed. This is probably a contributing misconfiguration, but I did not see the deployment settings.
- **Cyclic memory growth (inference).** The kills came at very regular intervals. That suggests memory built up over about 8 minutes under normal traffic until it hit the ceiling. I could not see the memory-over-time data to confirm it.
- **Possible suspects.** Two things look expensive, but neither is proven to be the cause:
  - `GET /api/passengers` (a wildcard last-name search) takes about 2.8 s per request, steadily, even outside the incident.
  - The occupancy report runs every 2 minutes.

I found no sign of a change: no alerts fired and no configuration events appeared. That fits your report that nobody changed anything.

## 3. Evidence

- **Out-of-memory kills.** The operating system logs show "Memory cgroup out of memory: Killed process (java)" at 15:55:08, 16:03:08 and 16:11:08 UTC. They report "memory usage 524288kB, limit 524288kB". These are the only three such kills between 12:00 and 19:16.
- **Failed requests.** The gateway (Envoy) logged about 700 failed requests during those windows. They were in bursts at 15:55, 16:03 and 16:11, and all were 503 errors with "Connection refused". Outside those bursts, I sampled gateway logs and saw 200 responses.
- **Restarts.** Kubernetes logged "CrashLoopBackOff" and "Startup probe failed … connection refused" around 16:11. The Spring application started up again at 16:11:45, and the container IDs changed between restarts.
- **Slowness after each restart.** Response times for flights, bookings and departures jumped from about 1.3–2.5 s to 6–14 s at each restart and then eased off slowly.
- **Traffic dips.** Throughput dropped sharply in the same minutes.
- **Why the error rate looked clean.** The application's own error rate shows 0%. The failures happened at the gateway while the app was down, so they never appear as application errors. No alerts fired, so nothing warned anyone.
- **JVM sizing.** The JVM reports a maximum heap of about 683 MiB and a non-heap maximum of 1 GiB, against a 512 MiB container limit.

## 4. What to do about it

1. **Raise the memory limit.** Raise the `airline-api` memory limit and request (for example to 1–1.5 GiB). Also set the Java heap explicitly to a fraction of the container limit, for example `-XX:MaxRAMPercentage=60` or `-Xmx` at about 60–70% of the limit. Together these stop Java from sizing itself beyond what the container is allowed.
2. **Find out why memory was growing.** Ask the developers to look at memory use over time, or take a heap dump. They should check the passenger search and the occupancy report first. Both look expensive, and the passenger search may need an index on the name column. If you skip this step, a bigger limit may only make the outages less frequent.
3. **Run more than one copy of the API.** Run at least two replicas, and add a readiness check, so one container restarting doesn't cause a visible outage.
4. **Add alerts.** Alert on container restarts or out-of-memory kills, and on a rise in gateway 503 errors. Currently the application error rate stays at 0%, so nothing would alert.

**Confidence.** I am highly confident about what happened and the direct cause. I am only moderately confident about why memory ran out. I could not confirm why the kills stopped after 16:11, or whether anything outside this system triggered them. I could not see the deployment configuration or the memory-over-time data. The steps above are the recommended fix, not something I have verified.
