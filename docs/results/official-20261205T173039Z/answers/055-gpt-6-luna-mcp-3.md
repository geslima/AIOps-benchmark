# 055-gpt-6-luna-mcp-3 — GPT-6 Luna (mcp #3)

- **Outcome:** `answered`
- **Duration:** 83.3 s
- **Requests / Tool calls:** 9 / 29
- **Cost (list price):** US$ 0.0228

---

## 1. What happened

The airline API repeatedly ran out of memory and was killed, then restarted. I found kills at **15:55, 16:03 and 16:11 UTC**. That repeating cycle fits the intermittent disruption you described: requests could work between restarts, then fail or stall while the service was restarting.

At 16:11, API latency briefly spiked to about **41 seconds**, and recorded request volume dropped sharply. By 16:15–16:30, the API’s recorded latency and traffic were back near normal. I found no alerts for the period.

## 2. Root cause

**The immediate cause was the operating system killing the Java process because it exceeded its memory allowance.** The Kubernetes logs then show the API entering a restart/back-off cycle.

The API’s startup logs show a Java heap setting of `-Xmx1024m`. That is a warning sign: the JVM’s permitted heap may be too large for the memory available to its container, especially once other Java memory use is included. However, I could not see the container’s configured memory limit, so I can’t confirm the exact size mismatch or why memory rose to the limit each time.

I also found a separate source of slowness: passenger searches were taking about **2.9 seconds at the 95th percentile**, and PostgreSQL logs show the related passenger-name search taking roughly **2.7 seconds**. That could make passenger searches feel slow, but I could not establish that it caused the memory kills.

## 3. Evidence

- At **15:55:08, 16:03:08 and 16:11:08**, system logs explicitly report **“Memory cgroup out of memory”** and that a Java process was killed. Reported Java memory use at those kills was about **520 MB**.
- Around each kill, Kubernetes logs report that it is backing off while restarting the `airline-api` container. Startup logs show the API coming back shortly afterward.
- At 16:11, PostgreSQL logged an unexpected client disconnect during an open transaction, consistent with the API process being killed mid-request.
- At 16:11, recorded API throughput fell to 181 requests per minute from roughly 520 nearby, while the latency spike reached about 41 seconds. Later, recorded service metrics returned close to normal.
- APM reported a 0% failure rate, but that does **not** prove customers saw no errors: requests interrupted by a process kill may not be recorded as completed transactions.

## 4. What to do about it

1. **Check the API container’s memory limit and JVM settings together.** Set the JVM’s maximum heap low enough to leave room for its other memory use, or increase the container limit after sizing it safely. Don’t simply raise the limit without checking capacity.
2. **Find out why memory grows to the limit.** Monitor container memory and JVM heap/native memory over a full run, and investigate for a memory leak or workload-related growth. Reproduce this under realistic passenger-search traffic if possible.
3. **Improve availability during a restart.** Check whether the API has more than one running replica. If it has only one, run multiple healthy instances with readiness checks so one restart does not leave customers without a working API. Fix the memory issue first; extra replicas alone could also run out of memory.
4. **Review the passenger-search database query.** Ask the database/application team to inspect its query plan and suitable indexing for case-insensitive name searches; verify any change with testing.
5. **Alert on memory-killed containers, repeated restarts and high API latency**, not only on completed request failures.

**Confidence:** High that memory-limit exhaustion and repeated API restarts were the immediate cause. I could not confirm the exact container memory limit, why memory reached it, whether there was a leak, or whether any change triggered the problem.
