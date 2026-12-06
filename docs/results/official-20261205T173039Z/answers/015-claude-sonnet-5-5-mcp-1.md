# 015-claude-sonnet-5-5-mcp-1 — Claude Sonnet 5.5 (mcp #1)

- **Outcome:** `answered`
- **Duration:** 55.8 s
- **Requests / Tool calls:** 9 / 17
- **Cost (list price):** US$ 0.3975

---

**1. What happened**

The airline API application kept crashing and restarting. This happened three times: at about 15:55, 16:03 and 16:11 UTC. Each time it was down for roughly 20–40 seconds while it restarted and re-checked its own health. Customers who hit the API during those gaps got errors. At other moments it worked normally, which is why the problem seemed to come and go. It stopped after the 16:11 restart, once the application stayed up. It has been stable since about 16:15.

**2. Root cause**

The application ran out of memory and was killed by the system. Its container has a hard limit of 512 MiB (524,288 kB). The Java process reached that limit and Linux killed it, which is an "out-of-memory kill" or OOMKill. Kubernetes restarted it each time. The repeated crashes then put it into "CrashLoopBackOff", which is Kubernetes' pause between restart attempts.

The application was already close to its limit before the incident. Its memory use was about 88% of the limit at 15:00 and rose to about 92% by 15:50. It sat at about 91–92% when I last checked at 17:40. Any small extra load could tip it over.

I could not confirm why it tipped over at 15:55 specifically. I found no deployment or configuration change, which fits what you told me. The most likely explanation is slow memory growth, plus a larger-than-usual burst of requests. The metrics show a small rise from 15:35 to 15:50.

The Java settings also look wrong. The Java heap, the memory pool the application's own data lives in, is allowed to grow to about 683 MiB. That is larger than the 512 MiB container limit. Java can therefore try to use memory the container will never give it. I did not see the actual configuration files, so this is an inference from the metrics.

**3. Evidence**

- **Kernel logs:** There were three "Memory cgroup out of memory: Killed process … (java)" events. They happened at 15:55:08, 16:03:08 and 16:11:08. Each one showed "memory: usage 524288kB, limit 524288kB". These are the only such events in the last 24 hours.
- **Kubernetes events:** After each kill, the logs show "Back-off restarting failed container airline-api" and "Startup probe failed … connection refused". The container restart counter went from attempt 1 to attempt 3. The back-off grew from 10s to 20s.
- **Application logs:** The airline-api start-up messages ("Tomcat initialized", "Starting service Tomcat") appear at the same three times. Normally there would be none.
- **Gateway (Envoy) logs:** The gateway returned HTTP 503 ("service unavailable") responses: 142 in 15:50–16:00, 245 in 16:00–16:10 and 310 in 16:10–16:20. It returned none in the 15:40 and 16:20 windows. The performance tool showed 0% failures, because requests that hit a dead application never get recorded there. The gateway logs are the better source for customer-facing errors. I did not break the 503s down by minute.
- **Latency:** Response times jumped to several times normal at the same three moments, and throughput dipped at the same time. They then recovered gradually. This happened on every endpoint, so it was the application as a whole and not one feature.
- **Other components:** There were no alerts firing. I found no warning or error logs from the database or the network that would explain it.

**4. What to do about it**

1. **Raise the memory limit now.** Give the airline-api container more headroom than 512 MiB, for example 1 GiB, as a first step. This is the quickest way to stop it recurring. It is currently at about 92% and still creeping up, so another crash is plausible.
2. **Fix the Java memory settings.** Make sure the maximum heap is well below the container limit. A common rule is 60–75% of the limit, set by percentage so it follows the container size. Your engineers should check how the heap is configured.
3. **Look for a memory leak or a heavy request.** Memory use slowly rises over time. Ask a developer to check whether memory keeps growing after each restart. They should also look at the heavier endpoints, especially `/api/passengers`. It takes about 2.8 seconds per request, and the database log shows it running a slow text search on last names. The occupancy report is another candidate.
4. **Add an alert.** Alert when the container's memory is above about 85% of its limit, and when the application restarts. Right now there was no warning that this was building up.
5. **Consider running two or more copies of the API.** With a single copy, every restart is a full outage. With more than one, customers would barely have noticed.

**Confidence:** High that the out-of-memory kills caused the outage, because the timing, kernel logs and gateway errors all line up. I could not confirm what pushed memory over the limit at 15:55. The Java configuration is an inference from the metrics, because I couldn't see the settings directly.
