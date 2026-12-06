# 043-muse-wonder-1-0-mcp-2 — Muse Wonder 1.0 (mcp #2)

- **Outcome:** `answered`
- **Duration:** 390.3 s
- **Requests / Tool calls:** 21 / 58
- **Cost (list price):** US$ 1.6201

---

## 1. What happened

Between 15:54 and 16:15 UTC on Saturday 5 December 2026, the airline service repeatedly stopped, restarted on its own, worked again for a few minutes, then stopped again.

That matches what your customers described — "some things worked and some just failed, and it seemed to come and go":

* At **15:55**, **16:03**, and **16:11 UTC** — almost exactly 8 minutes apart — the computer process that runs the airline system was forcibly shut down because it had run out of its allotted memory.
* Each time that happened, the front door that passes customer requests to the system (called "Envoy") could not reach it, and turned customers away with an error. We counted **697 failed requests** in total: 142 in the minute from 15:55, 245 in the minute from 16:03, and 310 in the minute from 16:11. At all other minutes in that period, every request succeeded.
* Each failure burst lasted only a few tens of seconds, while the system restarted itself (roughly 20–40 seconds before it could serve customers again). So whether a customer saw an error simply depended on whether they happened to ask during one of those short outages.
* No errors were seen after 16:15, up to when we checked (19:08), but the underlying problem has not been fixed, so it could happen again.

In short, the system did not partially break — it was either fully up or fully down, three times in about 16 minutes.

## 2. Root cause

**High confidence:** the system ran out of memory because it had been given too little memory for its own settings, and there was only one copy of it running.

In plain terms:

1. **The settings contradicted each other.** The program (a "Java" application called `airline-api`) was told it could use up to **1,024 MB** of memory, but the box it runs in (its "container") was limited to **512 MB** — half that amount. On top of the main memory there are other inescapable memory uses (around 180 MB of additional program overhead was measured), so the program was bound to bump into the 512 MB ceiling in normal running.
2. **It was living dangerously close to the limit the whole time.** Long before the first failure, the program was already using about 456 MB of its 512 MB allowance (about 89%). Memory use after each restart started lower (roughly 380–410 MB), climbed steadily over a few minutes, and hit the ceiling again — which is why the failure repeated every ~8 minutes, like clockwork.
3. **There was only one copy.** The system runs as a single instance. So whenever that one instance was killed and restarting, 100% of customer requests failed. With two or more copies, a single restart would have been invisible to customers.
4. **Nothing suggests anyone changed anything, or that traffic suddenly surged.** Requests arrived at the normal steady rate all day (about 500 every minute), the same program version was restarted each time, and the machines themselves were lightly loaded. This looks like a problem that had been waiting to happen, not something triggered by a person.

One extra finding worth knowing about: searching passengers by surname (requests to `/api/passengers`) is extremely slow — about **2.8 seconds per search**, compared with a few thousandths of a second for flights, airports and bookings. The database logs show the same slow surname search taking ~2.8 seconds every time. This wastes system resources and makes things worse under pressure, but we could **not** prove it was the trigger for running out of memory, so it should be treated as a contributing problem to fix, not the main cause.

## 3. Evidence

* **Memory killings recorded by the computer itself** (server `k8s-app`): at 15:55:08, 16:03:08 and 16:11:08 UTC, messages read *"Memory cgroup out of memory: Killed process … (java) … anon-rss:520500kB"* and *"VM Thread invoked oom-killer"*. "Cgroup" means the program exceeded its own individual allowance — notably, the server as a whole was only using about 30% of its memory, so the machine was not out of memory; the program's personal quota was.
* **Restart loop:** the management system logged "Back-off restarting failed container airline-api" and "Startup probe failed … connection refused" after each killing, and the program's own logs show it starting up from scratch at 16:03 and 16:11. The container's restart counter reached 3.
* **Customer-facing errors:** the front-door (Envoy) logs show 697 responses of *"503 … upstream_reset_before_response_started{…Connection_refused}"* — meaning "I could not connect to the airline system at all" — clustered exactly in the 15:55, 16:03 and 16:11 minutes, and none at other times.
* **The contradictory settings:** platform records show the container's memory limit **and** request were both 536,870,912 bytes (512 MB), while the program's start-up log says *"Picked up JAVA_TOOL_OPTIONS: -Xmx1024m"* — the program believing it could use 1,024 MB.
* **Memory climbing to the ceiling:** the instance's memory usage rose between restarts and reached about 536 MB — the limit — just before the 16:03 killing (16:02:58), then dropped back to ~407 MB after the restart.
* **Single point of failure:** the deployment records show 1 copy desired, 1 available at best, dropping to 0 during restarts.
* **Normal demand:** request volumes per quarter-hour were steady all afternoon, including during the incident, ruling out a sudden rush of customers.

## 4. What to do about it

**Fix the memory contradiction (the main action):**
- Either give the system more memory — keeping the 1,024 MB program setting would need a container allowance comfortably above that, around 1.5 GB as a starting point, proven by testing — **or** reduce the program's 1,024 MB setting so the total comfortably fits in 512 MB. The two numbers must be set together so the program's allowance plus its unavoidable overhead (currently ~180 MB+) stays well below the container limit.
- Then run it under normal load for at least a few hours (not just a few minutes — the failure took ~8 minutes to appear) and watch memory use to confirm it settles safely below the limit.

**Remove the single point of failure:**
- Run at least 2 copies of the airline system at all times, and confirm the front door only sends customers to copies that have finished starting up. Then a memory killing of one copy causes a brief slowdown, not an outage.

**Add an early-warning system:**
- There were no automatic alerts during this incident — the monitoring recorded no alerts at all. Set alerts for: a container being killed for memory reasons, repeated restarts, memory usage above ~80% of its limit, and front-door "503" errors. The internal error counters oddly showed 0% failures during the incident because failed requests never reached the program — so alerting must be based on the front-door errors and restarts.
- When it restarts, capture diagnostic information (a memory snapshot) so engineers can see exactly what was using memory.

**Fix the slow passenger search:**
- Have a database engineer review the surname search (`/api/passengers`, taking ~2.8 seconds vs a few milliseconds for everything else). The way it searches (matching surnames case-insensitively) likely cannot use the database's fast lookup methods; adding an appropriate index should make it quick. This is worth doing in its own right, and reduces strain on the system.

**Confidence and what we could not confirm:** We are highly confident in the chain "out of memory → program killed → customers turned away → automatic restart," because those events line up to the same minutes, three times, in independent records (kernel logs, container events, gateway logs). We could not confirm exactly which internal activity pushed memory over the edge in the final minutes before each killing — the detailed memory measurements do not point to one specific feature or request, and do not look like a classic ever-growing memory leak — and the data only goes back to when the system started that day (13:20), so we cannot say whether this had happened on earlier days or whether the conflicting settings were recently introduced.
