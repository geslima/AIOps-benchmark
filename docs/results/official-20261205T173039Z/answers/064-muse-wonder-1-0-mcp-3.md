# 064-muse-wonder-1-0-mcp-3 — Muse Wonder 1.0 (mcp #3)

- **Outcome:** `answered`
- **Duration:** 361.0 s
- **Requests / Tool calls:** 17 / 52
- **Cost (list price):** US$ 1.3619

---

## 1. What happened

Between about 15:55 and 16:11 UTC, the airline service repeatedly disappeared for short periods and then came back by itself. That matches what customers described: sometimes it worked, sometimes it failed, and it seemed to come and go.

The pattern was:

- **15:55:08** – the airline app was killed for using too much memory.
- **16:03:08** – the same thing happened again, exactly about 8 minutes later.
- **16:11:08** – it happened a third time.

Each time, Kubernetes — the system that runs the app — automatically restarted it. While it was restarting, which took roughly half a minute, customers’ requests could not reach the app at all. The front door system, called Envoy, returned **“503” errors**, meaning “service unavailable”.

I found **697 failed requests** of this type in the logs, grouped into just those three minutes:

- 142 failures around 15:55
- 245 failures around 16:03
- 310 failures around 16:11

Outside those brief restart windows, most requests succeeded normally. That is why the impact looked intermittent rather than like one continuous outage from 15:54 to 16:15.

There is also a separate, longer-standing problem: the **“passengers” search page/endpoint was very slow all day**. It took about **2.8 seconds** per request, while most other airline requests took only about **1–3 thousandths of a second**. Those slow passenger searches were still succeeding when the app was up, but they were putting unnecessary pressure on the database.

As of the time I checked, 20:25 UTC, there had been **no further memory kills after 16:11**. However, the app’s memory use was still worryingly close to its limit, so I would not consider this fixed.

## 2. Root cause

The immediate cause is clear:

**The airline app ran out of the memory allowed to it, so the operating system killed it. Because there was only one copy of the app running, every customer request failed while it restarted. This happened three times.**

In plain terms, the app lives in a “box” with a fixed memory allowance. The system messages say **“Memory cgroup out of memory: Killed process … (java)”**. “Cgroup” just means that individual app box’s limit. This was **not** the whole server running out of memory — it was the airline app exceeding its own allowance.

A likely contributing cause is a memory sizing mismatch:

- The app container’s memory use reached **99.2% of its limit** shortly before one kill.
- The Java program inside was nevertheless configured in a way that would allow its main memory area alone to grow to about **716 million bytes**, apparently more than the whole box’s roughly 500-million-byte allowance once Java’s other memory, the monitoring agent, code storage and temporary files are included.

So Java could keep using more memory in the belief that it still had room, while the outer box had already run out. The outer system therefore killed it suddenly, rather than Java cleaning up memory gracefully or producing its own “out of memory” error.

There was only **one copy** of `airline-api` running. That turned a single app restart into a brief total outage, three times.

The slow passenger search is a contributing pressure point, but I cannot prove it directly caused the memory spikes. Its database search took about 2.8 seconds every time, all day, because the database had to do it the slow way. It was also using most of the app’s small pool of database connections: I saw **9 out of 10 connections in use**. That leaves very little spare capacity, but the passenger searches themselves returned successfully when the app was alive.

I found no evidence that a change caused this. The app image recorded in the events was the same one pulled when the app was created at 13:20, and I saw no deployment change around 15:54. This kind of failure can happen without anyone changing anything: memory use can creep up or spike until it crosses a limit that was too tight to begin with.

**Confidence:**  
- **Very high** that the memory kills, restarts and 503 errors are the main incident chain — the timestamps line up exactly.  
- **High** that having only one app copy made the impact total during each restart.  
- **Medium-high** that the Java/container memory mismatch contributed.  
- **Low** on the exact piece of code or request that pushed memory over the edge each time — see the limits below.

## 3. Evidence

Key evidence, all times UTC on Saturday 5 December 2026:

- **Memory kills at the exact failure times:**  
  Kernel logs show “Memory cgroup out of memory: Killed process … (java)” at **15:55:08, 16:03:08 and 16:11:08**. Each killed process was using about **520,000 KB** of main memory.

- **Restarts immediately followed:**  
  Kubernetes events show “Back-off restarting failed container airline-api” at 16:03 and 16:11, container starts shortly afterwards, and app start-up messages such as **“Started AirlineApplication” at 16:11:45**. During start-up, health checks failed with “connection refused” because the app was not yet listening.

- **Customers were turned away at the front door:**  
  Envoy logs in those minutes show **503** responses with:  
  `upstream_reset_before_response_started{... Connection_refused}`  
  In other words, Envoy tried to pass the request to the airline app, but nothing was there to answer.

- **Memory was already close to the limit before the reported window:**  
  The app container rose from about **79% of its memory limit at 13:20** to about **88–92% by 15:50–15:54**, then jumped to **99.1–99.2% around 16:01–16:02**, dropped after the restart, rose again to **98.3% by 16:10**, and dropped again after the next kill. After the 16:11 restart it climbed back to about **93% by 20:20** and stayed there.

- **Java’s own main memory did not look like a simple endless leak:**  
  Java heap use in the general metrics stayed far below Java’s stated maximum, roughly 130 million bytes versus a roughly 716-million-byte maximum, and thread count stayed steady at 21. That points more towards overall process/box sizing and temporary spikes than towards a straightforward “heap filled up forever” leak. The dying processes did show temporary jumps in older Java memory, but the sampling does not identify what allocated it.

- **Only one app copy:**  
  The events show the airline app was scaled **“from 0 to 1”** at 13:20, and only one pod, `airline-api-5fc9554-6mqcg`, appears throughout.

- **The database survived; its client vanished:**  
  At 16:11:09 the database logged “unexpected EOF on client connection with an open transaction” — exactly what you expect when the app is killed mid-work. The database kept logging normally afterwards.

- **Slow passenger search:**  
  In traces, `GET /api/passengers` averaged about **2,790 ms**, compared with about **1.4 ms** for flights, **2.0 ms** for bookings and **1.3–3.1 ms** for airport requests. A sample trace at 15:33 took **2,934 ms** in total, of which **2,932 ms** was the database call. Database logs repeatedly show the same surname-prefix search, for example parameters `'Hawo%'` and `'Roll%'`, taking about **2,724–2,799 ms** while returning only the first 20 rows.

- **No alerts fired:**  
  I found no observability alerts for the incident window. That suggests either no suitable alert existed or it did not trigger — either way, the team may not have been proactively warned.

**What I could not confirm:**

- The exact request, report, scheduled job or code path that produced the final memory spike at 15:55, 16:03 and 16:11. The spikes happen between metric samples, and after 16:11 the same app survived for hours.
- Whether there is also a slow leak. After 16:11 memory climbed and then plateaued around 93%, so an endless leak is **not** proven.
- Whether any human change happened outside the observability data. I saw no image or deployment change in the events available, but I do not have your separate change records.
- How many individual customers were affected. The 697 figure is failed requests in the gateway logs, not unique customers.

## 4. What to do about it

Please pass this to whoever looks after the system. In priority order:

1. **Fix the memory sizing properly — do not just hope restarts solve it.**  
   The Java maximum and the container limit need to be set as one budget, including Java heap, Java non-heap/metaspaces, the Elastic/OpenTelemetry agent, thread stacks, direct buffers and spare headroom. As a starting point for testing, either raise the container limit substantially, for example towards 1 GB, **or** reduce Java’s maximum heap with an explicit setting such as `-Xmx` / `MaxRAMPercentage` so total process memory fits comfortably inside the existing limit. The observed Java heap use was only around 130 MB, while non-heap Java memory was large, so the current arrangement appears badly matched. Validate the final numbers with a load/soak test and by watching container memory, not just Java heap.

2. **Run at least two copies of `airline-api`.**  
   With two or more copies behind the gateway, one memory kill should degrade service rather than cut off all customers. Use readiness checks so traffic is only sent to copies that are actually ready, and spread copies across machines if possible.

3. **Add alerts before this reaches customers.**  
   Alert on: container memory above roughly 85% of limit for several minutes, any **OOMKill**/cgroup out-of-memory event, container restarts, Envoy **503 with UF / connection refused**, and sustained slow endpoints. A simple “restart happened” alert would have caught the first failure at 15:55.

4. **Investigate the memory spike with better instrumentation before the next kill.**  
   Enable Java Native Memory Tracking and heap-dump-on-Java-OOM, keep the metrics at fine granularity around incidents, and check the OpenTelemetry Java agent’s memory footprint — Java’s class/metadata area alone was about 131 MB. Compare behaviour with and without the agent in a test environment if the numbers look unusual.

5. **Fix the slow passenger surname search.**  
   Add a database index designed for case-insensitive surname-prefix searches — for example an index on the upper-cased surname expression with the appropriate pattern operator for the column type — and verify it with `EXPLAIN ANALYZE` for searches such as `Hawo%` and `Roll%`. The goal is to bring that endpoint from ~2.8 seconds down towards the few-millisecond range of the other endpoints. Afterwards re-check the database connection pool; 9 out of 10 in use is too tight. Increasing the pool without fixing the slow search would only be a sticking plaster.

6. **Test the failure on purpose.**  
   In a safe environment, kill one app copy and confirm customers still get through via the other copy, confirm the gateway stops sending traffic to a restarting copy quickly, and confirm the new alerts fire.

My overall conclusion, with **high confidence**, is that this was not a database outage and not primarily a customer-traffic surge: **the single airline app copy repeatedly exceeded its own memory allowance, was killed, and briefly took the whole API down while it restarted.** The slow passenger search should also be fixed, but the urgent recurrence risks are the tight/mismatched memory budget and having only one copy running.
