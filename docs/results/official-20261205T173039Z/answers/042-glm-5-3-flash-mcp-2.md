# 042-glm-5-3-flash-mcp-2 — GLM-5.3-Flash (mcp #2)

- **Outcome:** `answered`
- **Duration:** 518.9 s
- **Requests / Tool calls:** 13 / 23
- **Cost (list price):** US$ 0.0772

---

I've completed the investigation. Here's what I found.

---

## 1. What happened

Between roughly 15:55 and 16:12 UTC, your airline API (`airline-api`) went down three times in quick succession, each time for about 30–60 seconds. During each outage, the customer-facing gateway had no working server to send requests to and answered with "503 Service Unavailable" errors:

- **~15:55** – 142 of 501 requests that minute failed (~28%)
- **~16:03** – 245 of 501 requests failed (~49%)
- **~16:11** – 310 of 501 requests failed (~62%)
- Everything in between returned normal responses

That's ~700 failed customer requests in total. Because each outage lasted under a minute and requests were failing only while the server was restarting, customers experienced exactly what you described: "some things worked, some failed, and it came and went." Service fully recovered by ~16:12 and has been up since (as of 18:59 UTC), though it is not out of the woods — see below.

## 2. Root cause

The server was being **killed by the Linux out-of-memory (OOM) killer** — three times (15:55:08, ~16:03 and 16:11:08), confirmed in the system kernel logs ("Memory cgroup out of memory: Killed process … (java)"). Kubernetes restarted it each time (one restart took several attempts with "CrashLoopBackOff" delays, which is why the 16:11 outage was longer).

Why it ran out of memory: the application's container has a memory limit of about 0.5 GB, but the Java application is configured to allow itself far more than that — its maximum Java heap alone is ~683 MB, and it permits ~1 GB of non-heap memory. On top of that, the process's memory footprint grew steadily after every start (406 MB at 13:20 → 478 MB / 92% of the limit by 15:50, hitting 99% just before each kill). When it crossed the container's limit, the kernel killed it. In short: **the application's memory settings don't match the container's memory limit, and memory usage grows until it hits the ceiling.** No one changed anything at 15:54 — the pod had simply been running since 13:20 that morning and memory growth finally crossed the line, which is why it seemed to come out of nowhere.

The app also runs as a **single copy** (one pod), so every restart took the whole customer-facing API down — there was no second instance to serve requests.

## 3. Evidence

- Kernel logs at 16:11:08: "Memory cgroup out of memory: Killed process 36586 (java) … anon-rss:520500kB" (i.e., killed while using ~520 MB), for the pod `airline-api-5fc9554-6mqcg`; identical OOM records at 15:55:08 and ~16:03.
- Kubernetes events: "Back-off restarting failed container airline-api" and startup-probe failures ("connection refused" on the health port) at 15:55, 16:03 and 16:11.
- Gateway (Envoy) access logs: steady ~500 requests/minute all day with 100% HTTP 200s, except three bursts of HTTP 503s ("upstream connection failure") at 15:55, 16:03 and 16:11.
- Container memory metrics: working set climbed 406 MB → 478 MB (92% of limit) from 13:20 to 15:50; peaked at 99.2% of limit at 16:00 and 98.3% at 16:10; dropped abruptly at each restart (the signature of OOM kills).
- JVM metrics: max heap 683 MB / container limit ~0.5 GB — the mismatch; actual heap usage stayed small (30–160 MB), so most of the growth was outside the Java heap.
- App logs: the application started four times today (13:20:50, 15:55:21, 16:03:33, 16:11:41), matching the restart timeline.
- Since 16:12: no OOM events and all requests succeeding — but container memory has climbed again from 91% (17:00) to **93% of the limit at 18:50**, so another crash is likely if nothing changes.
- Notably, **no monitoring alerts fired** during the incident.

## 4. What to do about it

1. **Fix the memory sizing (the actual cause).** Either raise the container's memory limit (e.g., to 1 GB) *and/or* lower the Java heap setting so the whole JVM fits comfortably inside the container limit (heap ≈ 60–70% of the container limit is a common safe setting). This needs whoever manages the Kubernetes deployment to change the limits and restart. Until then, expect more outages — memory is already back at 93%.
2. **Investigate the memory growth itself.** Since Java heap usage stayed low, something outside the heap is growing — worth a memory profile/heap dump at the next occurrence. Also suspicious: the `GET /api/passengers` endpoint runs one database query that takes 2.75 seconds every time (`PassengerRepository.findByLastNameStartingWithIgnoreCase` — likely scanning the whole passenger table). Making that faster (index, pagination, smaller result sets) would reduce memory pressure too.
3. **Remove the single point of failure.** Run at least 2 replicas of the API so a restart or crash doesn't take the whole customer-facing service down.
4. **Set up alerts so this doesn't happen silently again.** Nothing alerted during the incident. Suggested alerts: container memory above ~85% of its limit, any OOM-killed container, and any meaningful rate of gateway 5xx responses.

**Confidence:** High on what happened and the direct cause (OOM kills → restarts → 503 bursts), backed by kernel logs, Kubernetes events, gateway logs and memory metrics. Medium on the exact *driver* of the memory growth — I could see that it wasn't Java heap, but I can't identify from observability data alone which component leaks (that needs a memory profile on the server). I also could not confirm from monitoring data why the pod was created at 13:20 that morning (e.g., whether it was a fresh deployment) — that would need a look at the deployment history by your platform team.
