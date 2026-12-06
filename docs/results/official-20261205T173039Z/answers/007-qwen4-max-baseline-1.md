# 007-qwen4-max-baseline-1 — Qwen4-Max (baseline #1)

- **Outcome:** `answered`
- **Duration:** 41.2 s
- **Requests / Tool calls:** 1 / 0
- **Cost (list price):** US$ 0.0138

---

Hello — no need to apologise. The detail you've given (the exact window, and the fact that failures were patchy rather than total) is genuinely useful, and it's the sort of pattern that narrows things down.

One thing I should be upfront about: I have no access to your system, logs or monitoring, so I can't tell you definitively what broke. What I can do is explain what your description most likely means, tell you exactly what to ask your technical team for, and give you a sensible plan. Please treat the causes below as a ranked shortlist to check, not a diagnosis.

## 1. What happened

For roughly 21 minutes (15:54–16:15 UTC), some customer requests succeeded and others failed, and the failures came and went rather than being constant. It then stopped on its own, without anyone intervening.

That shape tells us something important. A total outage looks like "everything broken for everyone." What you're describing — partial, on-and-off, self-recovering — is the classic signature of **one part of the system being unhealthy while the rest kept working**. Typically either:

- a few of the servers handling requests were sick, so customers were fine or not depending on which one they landed on; or
- one thing the system depends on (a database, a payment provider, a partner airline or reservations system) was struggling, so only the journeys that touch it failed; or
- the system was hitting a limit — too many requests, or ran out of connections to something — so it succeeded when there was headroom and failed when there wasn't.

The clean start and stop times also hint at something time-boxed: a scheduled job, an automatic restart or failover, a rate limit window, or a supplier's maintenance — rather than something purely random.

## 2. Root cause

**Not yet established.** In order of likelihood, based on the pattern:

1. **A dependency outside your system was briefly unwell.** Airline platforms lean heavily on third parties — payment gateways, global distribution systems (Amadeus/Sabre/Travelport), fare and schedule data feeds, check-in or departure control systems. If one of those degraded, only the customer journeys using it would fail, and retries would sometimes get through. This fits your description best.
2. **A subset of your own servers or a single database/cache node was unhealthy**, and the load balancer kept sending some customers to it. This produces exactly the "works for me, not for you" effect.
3. **Resource exhaustion under load** — the system ran out of database connections, worker threads or memory during a busy patch (Saturday late afternoon is a plausible booking peak), shed some requests, recovered, and repeated.
4. **A scheduled background job** — a fare or schedule load, a reconciliation or reporting extract — competing for the same resources as live traffic. These often run at fixed clock times and finish after a set period, which would explain the tidy 21-minute window.
5. **Something expired or rotated** — a security certificate, an access token, or a connection to a partner — causing failures until it refreshed automatically.

On "nobody changed anything": I'd gently push back on that, because the changes that cause this are often invisible to the team. They include a supplier deploying on their side, an automatic scaling event, a certificate or credential renewing itself, a scheduled job, a feature flag flipping, or simply traffic or data volume growing past a threshold. "No change on our side" is not the same as "no change."

## 3. Evidence

What I actually have is your account and the timings. That's enough to describe the failure pattern, but not to name a cause. Here's what would settle it — and it's worth requesting **today**, because some logs are only kept for a few days:

- **The error messages themselves**, grouped by type and by minute, for 15:45–16:30. Timeouts point one way, "connection refused" another, "rate limited" or authentication errors another. This single breakdown usually cracks the case.
- **Which customer journeys failed** — searching, pricing, booking, paying, check-in, seat selection? If it's only payment, or only check-in, that isolates the dependency immediately.
- **Whether failures clustered on particular servers** or were spread evenly. Clustered = your infrastructure. Even = a shared dependency.
- **Any alerts that fired**, and any automated restarts, failovers or scaling events in that window.
- **Supplier status pages and incident notices** for your payment provider, distribution partners and cloud host, for that window.
- **The scheduled job calendar** — anything set to run around 15:54 or on a 15/30-minute cycle.
- **Traffic and resource graphs** — request volume, response times, database connections, CPU/memory — for the hour either side.

Things I could not confirm and you shouldn't assume: that the problem is genuinely finished rather than quiet; whether any customer was charged twice or left with a booking that half-exists; whether a third party was involved; and whether a change really did occur somewhere.

## 4. What to do about it

**In the next hour or two**

- Ask your team to **preserve the logs and metrics** for 15:30–16:45 before they age out.
- Ask for the **error breakdown by type and by journey** described above. That's the highest-value single request.
- **Reconcile bookings and payments** in that window. When a system fails intermittently, the dangerous leftovers are duplicate charges, payments taken with no booking confirmation, and seats held but never released. This is a customer-trust and refund issue, and it won't fix itself.
- Confirm whether it's truly recovered, and check the supplier status pages.

**This week**

- Get a short written timeline: what failed, what the trigger was, what ended it. If it ended by itself, nobody has actually fixed anything yet — recurrence is likely.
- Ask which single dependency, if it wobbles again, would cause the same customer-visible breakage.

**To stop it recurring**

- **Fail gracefully.** If a non-essential dependency (say, seat maps or ancillary offers) is unwell, customers should still be able to search and book. Partial degradation beats error pages.
- **Tune timeouts and retries** so a slow dependency doesn't drag everything down, and retries don't stampede a struggling system. Retries on payments must be made safe against double-charging.
- **Alert on partial failure, not just total outage.** A 5–10% error rate for a few minutes should page someone. Twenty-one minutes of customer-visible errors that nobody noticed is arguably the bigger finding here.
- **Add synthetic checks** — a robot that runs a test search and booking every minute — so you find out before customers do.
- **Move heavy scheduled jobs off peak**, and keep a shared log of supplier maintenance and credential expiry dates.

**Confidence:** fairly high that this was a partial failure of one dependency or a subset of servers, rather than a full outage — your description is quite characteristic. Low confidence on the specific cause; I'd be guessing to name one. Everything in section 2 needs the evidence in section 3 before you act on it.

If you can get me the error messages and tell me which customer journeys failed, I can narrow this down considerably.
