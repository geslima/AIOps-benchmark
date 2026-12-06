# 047-claude-haiku-5-5-mcp-2 — Claude Haiku 5.5 (mcp #2)

- **Outcome:** `answered`
- **Duration:** 58.4 s
- **Requests / Tool calls:** 9 / 18
- **Cost (list price):** US$ 0.0952

---

## 1. What happened

The airline API crashed and restarted three times during the window, at roughly 15:54, 16:02 and 16:10 UTC. Each time it was down for a short period, and any customer request that arrived then got an error. Between restarts it worked normally, which is why some things worked and others failed. The gateway logged about 700 failed requests across the three bursts, with the largest at about 16:11. The API has been running normally since the last restart, and I saw no errors after about 16:12. The cause has not been fixed, so it can happen again.

## 2. Root cause

The airline API runs in a container with a hard memory limit of 512 MiB. When its memory use goes above that limit, the operating system kills the process. The container then restarts, which takes about 15 seconds, and requests sent during that time fail.

The memory pressure appears to come from the passenger search (`GET /api/passengers`). That endpoint is slow, averaging about 2.8 seconds, and it has been slow for hours before the incident, not just during it. The database log shows the search running as a last-name `LIKE` match that cannot use an index. Searches like that build up memory in the application while they run.

The memory limit and the Java settings also don't agree. The Java process is allowed a heap of about 683 MiB, which is larger than the 512 MiB container limit. So Java can grow past what the container allows, and the operating system kills it before Java can handle the shortage itself.

## 3. Evidence

- **Kernel log at 16:11:08:** the operating system reported a memory-limit kill on the airline API's Java process. The container limit was 524,288 KB (512 MiB), and usage was at the limit with 5,739 failed allocation attempts.
- **Container restart pattern:** the API's startup logs appear in bursts at 15:55, 16:03 and 16:11, matching the three restarts.
- **Gateway errors:** the gateway returned 503 "connection refused" responses in bursts of 142, 245 and 310 log lines at 15:55, 16:03 and 16:11. No 503s appear outside those bursts.
- **Database:** the database logged "unexpected EOF on client connection with an open transaction" at 15:55 and 16:11. That is what happens when the application is killed while a query is running.
- **Slow passenger search:** the same search query takes 2.7–2.8 seconds in every sample I checked, from 13:00 through 16:19.
- **Java memory settings:** the heap maximum of about 715 MB (715,849,728 bytes) is larger than the container's 512 MiB limit.

## 4. What to do about it

Short term:
1. Raise the airline API's memory limit (for example to 1 GiB or more), and set the Java heap so it fits inside the limit with headroom. A heap of about 60–70% of the container limit is a common starting point.
2. Add an alert for container restarts and for memory use above about 80% of the limit, so this is visible before customers see errors.

Medium term:
3. Fix the passenger search. Options include an index that supports the name search, a required minimum search length or prefix-only matching, and a hard cap and pagination on results. This removes the slowness and most of the memory spike.
4. Check the Kubernetes deployment history for what changed recently. I could not see it with these tools, and it would help confirm whether anything about the limit or the workload changed on 5 December.

## Confidence and gaps

- **High confidence** that the crashes were caused by the container hitting its memory limit. The kernel log confirms it for 16:11, and the restart pattern and the gateway errors match the other two bursts.
- **Medium confidence** that the passenger search is what drives memory up. The timing and the query behaviour point that way, but I could not see the search values customers used, and I could not measure memory per request.
- **Not confirmed:**
  - The kernel logs for the 15:54 and 16:03 kills, which I inferred from the restart pattern.
  - The pod's restart counter and the exact configured limits in Kubernetes.
  - Whether anything changed in the deployment before 15:54. The incident started at a point where nothing I can see changed in the logs.
- A startup-probe failure in the logs is attributed to a different pod (the OpenTelemetry collector), but it points to the same IP address as the airline API's management port. It may be a side effect rather than a separate problem.
