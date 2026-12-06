# 011-claude-fable-5-2-mcp-1 — Claude Fable 5.2 (mcp #1)

- **Outcome:** `answered`
- **Duration:** 124.2 s
- **Requests / Tool calls:** 10 / 26
- **Cost (list price):** US$ 1.7392

---

## 1. What happened

The airline application (`airline-api`) crashed and restarted three times, at 15:55:08, 16:03:08 and 16:11:08 UTC. Each time it was down for roughly 20 to 40 seconds, and every customer request in that gap got a "503 service unavailable" error. Between crashes everything worked normally, which is why it seemed to come and go.

About 700 requests failed in total (142, 245 and 310 across the three crashes). Each outage was longer than the last because the platform waits longer before restarting something that keeps crashing.

## 2. Root cause

Two things combined:

- **The application is allowed to use more memory than its container has.** It is started with a 1024 MB Java memory ceiling (`-Xmx1024m`), but the container is capped at 512 MB. When the application grows past 512 MB, the operating system kills it instantly, with no chance to recover.
- **A large report request pushed it over the edge.** Something began calling the occupancy report (`/api/reports/occupancy` for JFK) every two minutes from 15:35. Reports covering 1, 2 or 5 days succeeded. The 7-day report (29 July to 4 August 2024) was requested three times, and the application was killed within a second each time.

The application was already sitting at about 88–92% of its memory cap in normal running, so there was very little headroom.

Nobody changing anything is consistent with this: it was the same software version and the same instance running since 13:20. What changed was usage, because the report requests only started at 15:35.

## 3. Evidence

- **Kernel logs on `k8s-app`:** "Memory cgroup out of memory: Killed process (java)" at 15:55:08, 16:03:08 and 16:11:08, each showing usage 524288 kB against a limit of 524288 kB.
- **Application startup log:** "Picked up JAVA_TOOL_OPTIONS: -Xmx1024m", against a container memory limit of 512 MiB in the Kubernetes metrics.
- **Gateway (envoy) logs:** 503 errors appear only in the minutes 15:55, 16:03 and 16:11; every other minute is 100% successful.
- **Report requests:** 20 in total, between 15:35 and 16:13, none before or after. All 17 shorter-range requests succeeded; all 3 seven-day requests failed, each starting 0.2–0.7 seconds before a kill.
- **Memory growth with report size:** responses grew from 0.66 MB (1 day) to 4.5 MB (5 days), and the application's long-lived memory jumped by about 55 MB after each 5-day report.
- **Restarts:** Kubernetes recorded 3 restarts and "Back-off restarting failed container"; the service has only one instance, so availability dropped to zero each time.
- **Database:** "unexpected EOF on client connection" at the same three moments, which is the application vanishing mid-query. The database itself was healthy.

## 4. What to do about it

1. **Now:** find out who or what was running the occupancy reports and ask them not to request 7-day or longer ranges until this is fixed. The errors stopped because the requests stopped at 16:13, not because anything was repaired, and memory is at about 92% of the cap as I write.
2. **Fix the memory settings:** make the container limit and the Java ceiling agree. Either raise the container limit well above the Java ceiling (about 1.5 GB for a 1024 MB heap), or lower the ceiling to fit. Given normal running is already near 90% of 512 MB, raising the limit is the safer choice.
3. **Fix the report:** cap the date range it accepts, and have it summarise in the database or return results in pages rather than loading everything into memory.
4. **Run at least two instances** of `airline-api`, so one crash does not take the whole service down.
5. **Add alerts:** no alerts fired during this incident. Alert on container restarts or out-of-memory kills, on 503s at the gateway, and on memory above about 85% of the limit. The application's own monitoring showed a 0% error rate throughout, because the failures happened while it was down.

Separately, passenger search by last name takes about 2.8 seconds per request all day. It did not cause this incident but is worth a look.

**Confidence:** high that the errors were caused by the application being killed for exceeding its memory cap, and that the memory settings are mismatched; both are directly logged. Fairly high that the 7-day report was the trigger (three out of three, with matching timing).

**What I could not confirm:**
- The killed requests left no application trace, so I could not see inside the fatal report request itself.
- I could not identify who sent the report requests; they came from the same address and browser signature as all other traffic.
- I inferred the memory settings from logs and metrics, not from the deployment configuration, which I could not read directly.
