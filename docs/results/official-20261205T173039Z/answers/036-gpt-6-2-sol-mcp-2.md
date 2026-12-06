# 036-gpt-6-2-sol-mcp-2 — GPT-6.2 Sol (mcp #2)

- **Outcome:** `answered`
- **Duration:** 89.1 s
- **Requests / Tool calls:** 10 / 32
- **Cost (list price):** US$ 0.2864

---

## 1. What happened

The airline API went offline three times on Saturday, 5 December, at about **15:55, 16:03, and 16:11 UTC**. It recovered automatically after each restart, which explains why the errors came and went.

The gateway—the front door to the API—recorded **697 failed requests out of 11,010 (6.3%)** during the reported window. These were “service unavailable” errors (HTTP 503), affecting functions including passenger search and airport and departure lookups. That’s a count of failed requests, not individual customers. The last recorded failure was at **16:11:45 UTC**, and I found no further gateway errors through **18:46 UTC**.

## 2. Root cause

The API’s only running copy hit its **512 MiB container memory limit** three times. Each time, the operating system stopped the Java process, and Kubernetes restarted it. With no second copy to take over, requests failed until the API was listening again.

The memory settings didn’t fit together: Java was configured to use **up to 1 GiB for its heap alone**, even though the entire container—including the heap and everything else Java needs—was capped at 512 MiB. That mismatch was already present at **13:20 UTC**, and all three restarts used the same application image. I found no sign of a deployment during the incident.

I’m **highly confident** about why the API stopped and why customers saw errors. I can’t confirm what drove total memory use over the limit at those particular moments. Traffic volume was steady, and the available Java memory samples don’t establish a heap leak.

## 3. Evidence

| Time the process was stopped (UTC) | Failed requests in that burst | Last failed request (UTC) |
|---|---:|---|
| 15:55:08 | 142 | 15:55:25 |
| 16:03:08 | 245 | 16:03:37 |
| 16:11:08 | 310 | 16:11:45 |

The host logs show the container at its 512 MiB limit at each stop, and Kubernetes recorded all three restarts as `OOMKilled` (“killed for running out of memory”). The gateway logged connections being dropped or refused. The API’s own dashboard showed zero failed requests because those failures happened at the gateway, before the API could record a failed response.

## 4. What to do about it

1. **Fix the memory settings first.** Have the team size the container’s memory reservation and limit together with Java’s heap cap. Leave measured room for memory outside the heap, including the monitoring agent. Validate the settings with a sustained, production-like load test rather than just checking that the app starts.
2. **Remove the single point of failure.** Run at least two API copies on different nodes where possible, and make sure the gateway only sends traffic to copies that are ready. Test that customer requests still succeed when one copy is stopped.
3. **Alert on what customers experience.** Monitor gateway 503s and run automated checks through the same public route customers use. Also alert when container memory approaches its limit, when a process is killed for running out of memory, or when only one healthy copy remains.
4. **Investigate the memory growth during the load test.** Measure both heap and non-heap memory to see what grew before the stops. The automatic restarts restored service, but the memory limit and Java settings remained unchanged, so recovery wasn’t a permanent fix.
