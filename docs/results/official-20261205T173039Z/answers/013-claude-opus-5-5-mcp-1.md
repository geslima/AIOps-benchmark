# 013-claude-opus-5-5-mcp-1 — Claude Opus 5.5 (mcp #1)

- **Outcome:** `answered`
- **Duration:** 86.8 s
- **Requests / Tool calls:** 13 / 18
- **Cost (list price):** US$ 0.8908

---

I'm highly confident about what happened. The system's main application, called **airline-api**, crashed three times because it ran out of memory. Each crash happened while it was producing a large occupancy report, which someone in a web browser kept requesting. Each time, customers got errors for up to a minute while the application restarted.

## 1. What happened
- Between 15:54 and 16:15 UTC, airline-api was stopped and restarted three times: at **15:55:08, 16:03:08 and 16:11:08**, exactly 8 minutes apart.
- Only one copy of airline-api is running, so while it restarted there was nothing to answer customers. The entry point that passes customer requests to it (called Envoy) sent back "service unavailable" (503) errors instead:
  - about 142 errors in the 15:55 minute
  - about 245 errors at 16:03
  - about 310 errors at 16:11
- In between the crashes, everything worked normally, which is why it seemed to come and go. Pages also loaded more slowly for a few minutes after each restart, while the application warmed up again.
- Nothing has crashed since 16:11, and memory use has been back to normal since then.

## 2. Root cause
There were two problems, and it took both together to cause the crashes:

1. **A heavy report request.** From 15:35, someone using the Firefox browser requested the occupancy report for JFK airport every 2 minutes, like clockwork, at hh:mm:07. It looks like a page set to refresh automatically.
   - Requests for 1 day of data succeeded.
   - Requests for 2 or 5 days succeeded, but some came back up to 4.5 MB in size and took more memory each time.
   - Every 8 minutes, the cycle asked for **7 days (29 July to 4 August 2024)**. That request was in progress at the exact moment of every crash, and all three times it failed instead of finishing.
2. **The memory settings don't match each other.** The system allows airline-api a hard limit of **512 MB**. But the application has been told it may use up to about **683 MB** for its own data storage, on top of roughly 200 MB more that it needs just to run. Before the incident it was already using about 470 MB, which left very little spare. Because the application thinks it has plenty of room, it doesn't clean up early enough. The large report tipped it over the 512 MB limit, so the system shut it down.

## 3. Evidence
- **System log:** three "out of memory: killed process (java)" messages at 15:55:08, 16:03:08 and 16:11:08. Each one says "usage 524288kB, limit 524288kB", meaning it was exactly at the 512 MB limit.
- **Restart count:** airline-api's restart count went from 0 to 3 during the incident.
- **Envoy's request log:**
  - It shows the report request for 29 July to 4 August starting at 15:55:07.9, 16:03:07.9 and 16:11:07.9.
  - Each of those failed with a 503 because the connection to airline-api was cut.
  - At the same times, hundreds of customer requests failed because there was no working copy of airline-api to send them to.
- **Memory over time:** the application's long-lived memory grew from about 58 MB to 96 MB between 15:35 and 15:54, as the reports ran. After the first restart it climbed quickly to about 155 MB. When the reports stopped after 16:13, memory went back to normal and stayed there.
- **Report history:** there were no occupancy report requests earlier in the day. They ran from 15:35 to 16:13, from a single address (10.77.0.1).

**What I couldn't confirm:**
- I can't tell who was running the report, or whether the page was set to refresh automatically. I'm inferring that from the exact 2-minute timing.
- I can't see the application's code, so I can't say exactly why the report uses so much memory. It may load every passenger record into memory at once.
- I can't see the deployment settings directly. The 683 MB figure comes from what the application reports about itself.

## 4. What to do about it
**Right now:**
- Find whoever is behind 10.77.0.1 and Firefox, and ask them to stop the automatic refresh of the occupancy report, or at least not run it for 7 days at a time.

**To stop it happening again (for your technical team):**
1. **Fix the memory settings.** Either raise the 512 MB limit to something like 1 GB, or set the application's own memory allowance to fit inside the limit (for example, 50–60% of it rather than more than 100%). That way it cleans up memory or refuses one request instead of being killed.
2. **Run at least two copies of airline-api.** Then one crash or restart doesn't take down the whole service for every customer.
3. **Make the report safer.** Limit how many days it can cover, have it process data in smaller pieces instead of loading it all at once, or move reporting to a separate service. Then one report can't harm the customer booking system.
4. **Add alerts.** There were **no alerts** during this incident. Set up alerts for the application restarting, for it running out of memory, and for a jump in 503 errors from Envoy, so you hear about the next one straight away.
