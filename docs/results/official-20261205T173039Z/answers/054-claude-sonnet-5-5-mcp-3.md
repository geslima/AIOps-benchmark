# 054-claude-sonnet-5-5-mcp-3 — Claude Sonnet 5.5 (mcp #3)

- **Outcome:** `answered`
- **Duration:** 72.7 s
- **Requests / Tool calls:** 10 / 20
- **Cost (list price):** US$ 0.4776

---

**1. What happened**

The airline API crashed and restarted three times, at about 15:55, 16:03 and 16:11 UTC. Each restart took it offline for roughly 10 to 40 seconds.

- **During those gaps:** the front door (the Envoy gateway) had nowhere to send requests. It returned "503 – connection refused" to 697 requests between 15:55 and 16:12. These came in three bursts, one per restart.
- **Between the gaps:** the API worked, but it was slow. After each restart, the flight, booking, airport and departure pages took 2 to 5 times longer than normal for several minutes. In the worst minutes, individual pages averaged 6 to 13 seconds.

That is why some things worked and some failed, and why it came and went. A customer's experience depended on whether their request landed during a restart or just after one.

I found no alerts and no application error logs for this, so nothing flagged it.

**2. Root cause**

The API ran out of memory and was killed by Kubernetes. Kubernetes records the reason as "OOMKilled".

- The API's container has a memory limit of about 513 MB, and it was already running at about 90% of that before the incident.
- Memory rose in sudden jumps of about 60 to 70 MB within a minute. It hit about 99.8% of the limit at 16:01–16:02, then at 16:09–16:10, and was killed each time.
- Each restart wiped the memory and the app's warm-up state. That explains the slowness afterwards.

The leftover question is why the memory suddenly jumped. I could not confirm the trigger.

- **Possible contributors:** a few heavy operations stand out. `GET /api/passengers` takes about 2.8 seconds on every call, because the database does a slow name search each time. The occupancy report is also heavy.
- **Why I'm not naming one:** I did not prove that either of these caused the memory jumps.
- **Possible mismatch:** the Java app reports a maximum heap of about 716 MB, which is larger than the container's roughly 513 MB limit. This may be a configuration mismatch, and it would let the app grow until Kubernetes kills it. I did not check the deployment settings, so treat this as a lead.

"Nobody changed anything" fits with this. The memory was creeping up on its own. Over the afternoon the app crept from about 84% (around 13:00) to about 93%, with sudden jumps on top of that.

**3. Evidence**

- **Restart count:** the pod's restart counter went from 0 to 1 at 15:55, 2 at about 16:00–16:05 and 3 at about 16:10–16:15. Kubernetes logged "Back-off restarting failed container airline-api", and the API's startup log reappeared at 15:55, 16:03 and 16:11.
- **Termination reason:** the cluster metrics report the last termination reason of the airline-api container as `OOMKilled`.
- **Memory:** the container's memory use dropped sharply at each restart: 478 MB → 410 MB at 15:55, 512 MB → 384 MB at 16:03, and 507 MB → 394 MB at 16:11.
- **Errors:** the gateway logs show the 503s with `Connection_refused`, `response_flags: UF`, in three bursts at 15:55, 16:03 and 16:11. Request failure rates in the tracing data read 0%, because requests that never reached the app were not traced.
- **Slowness:** after each restart, latency spiked and then slowly recovered. For example, flight lookups went from about 1.3 s to 7 s at 15:55, and departures reached 13.7 s at 16:11.
- **Database:** the database logs show "unexpected EOF on client connection" at the restart times, which is consistent with the app being killed mid-request. The database itself was healthy.
- **Current state:** the API is stable now, with no further restarts after 16:11. But memory is still about 93–94% of the limit, so it could happen again.

**4. What to do about it**

1. **Raise the API's memory limit now.** This is the quickest protection against a repeat. Ask whoever manages the deployment to increase it, with more headroom than about 513 MB.
2. **Check the Java memory settings.** The maximum heap should sit comfortably below the container limit, so the app slows itself down before Kubernetes kills it.
3. **Find what causes the memory jumps.** Look at what traffic ran at 16:01 and 16:09. The passengers search and the occupancy report are the first suspects. The passengers search would also benefit from a database index on last name, since it takes about 2.8 seconds per call.
4. **Add alerts** for container memory above about 85% and for any container restarting. Nothing alerted during this incident.
5. **Consider running two or more copies of the API.** With one copy, every restart is a full outage. With more, customers would mostly not notice.

**Confidence:** high that the cause was the API running out of memory, because the OOMKilled record, the memory curve, the restart times and the 503 bursts all line up. Medium to low on what pushed memory up each time, and on whether the heap/limit mismatch is real. I could not see the deployment configuration or which requests were running at the moments of the jumps.
