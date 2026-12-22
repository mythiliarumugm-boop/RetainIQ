# RetainIQ: executive summary

**For:** HR leadership · **Data:** IBM HR Analytics sample (1,470 employees, fictional) · **Numbers:** `python -m retainiq.recommendations`

## The problem

**237 of 1,470 employees left (16.1%).** At a replacement cost of half a year's salary, that is **$6.8M a year**.
Attrition is concentrated:
- People working **overtime** leave at 30.5%, vs 10.4% for those who don't.
- People in their **first two years** leave at 29.8%, vs 12.0% for everyone after that.
- **Sales Representatives** leave at 39.8%.

**Pay alone is not the lever.** Once employees are compared with peers in the same role and level, pay gaps
are not a significant driver. Across-the-board raises would cost a lot and fix little.

## Three recommendations

| # | Recommendation | Who it reaches | Est. annual savings* | Why we believe it |
|---|---|---|---|---|
| 1 | **Rebalance overtime:** cap sustained overtime; rebalance workload or staffing | 416 employees, 127 of the leavers | **$715k** ($357k–$1.07M) | Strongest driver; the gap holds for new and long-tenured staff alike |
| 2 | **Monthly stay interviews with the 20% of staff ranked highest by the risk model**, using its top 3 reasons per person | 295 employees, 144 of the leavers | **$684k gross, $537k net** after $148k of manager time | The list reaches 61% of leavers, and half the people on it really left. **Pays for itself if just 4.3% of reached leavers stay** |
| 3 | **Strengthen the first two years:** structured onboarding, 90-day and 12-month check-ins, a buddy | 342 employees, 102 of the leavers | **$418k** ($209k–$626k) | Years at company is a significant driver; 0–1 year staff are a third of all leavers |

\* Savings = the group's leaver replacement cost × the share of those leavers a program keeps: 20% in the headline,
10–30% in the range. That share is an **assumption**, because this data cannot measure what a program achieves.
The groups overlap, so savings don't add up. **Counted once per leaver, the three together are worth about
$1.0M a year (range $0.5M–$1.5M).**

## How to start

1. **Run a 90-day pilot** of recommendations 1 and 2 in a few teams, with comparison teams that carry on as
   usual. The results are associations from a snapshot, and only a pilot shows what actually works.
2. **Track the share of reached leavers who stay.** For stay interviews, the bar is 4.3%. Above it, roll out.
3. **Keep the list fair.** The model reaches only 35% of leavers aged 50+ vs 71% of under-30s, so the list should
   prioritise conversations, never decide who gets them. Age, gender and marital status are never model inputs, and
   the action service never acts on features that stand in for them.

## How sure are we?

- **Drivers:** 13 tested, 10 significant after correcting for multiple tests. Every effect is small, so no single
  fix will solve attrition.
- **Risk model:** ROC-AUC 0.80 on employees it never saw. The 0.7998 holdout misses the 0.80 target by 0.0002,
  well within noise (95% CI 0.72–0.87). Scores rank risk; they are not probabilities.
- **Data:** fictional and a single snapshot. The 237 leavers are treated as one year. The method transfers to
  real data; these numbers do not.
