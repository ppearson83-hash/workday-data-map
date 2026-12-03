# What-if scenarios (ASM-015)

Leaders choose between fixes. A scenario changes one input, reruns the affected finding through the assessment
engine, and says what the change would mean for the organisation as a whole.

| Scenario | Changes | Recomputes | Adds |
|---|---|---|---|
| `span TARGET` | the target span of control | ASM-ORG-01 (narrow spans) | teams below the target by layer, after project span |
| `range LOW HIGH` | the compa-ratio range | ASM-RW-01 (pay outside range) | the yearly cost of lifting everyone to the new floor, by grade |
| `remediation GAP` | the target median pay gap per grade and job family | ASM-PE-02 style category gaps | the yearly budget to reach the target, and the headline gap before and after |

```
python3 assessment/scenarios/scenario.py extract.tsv span 6 --annotations annotations.json --guard-store ~/wdmap-private
python3 assessment/scenarios/scenario.py extract.tsv range 0.9 1.1 --guard-store ~/wdmap-private
python3 assessment/scenarios/scenario.py extract.tsv remediation 0.02 --format json --guard-store ~/wdmap-private
```

Every command-line run goes through the differencing guard ([ASM-026](../guard/README.md)), so a figure that differs from one already published for the same extract by fewer than 5 people is held back.

Each report opens with **Key insights** that say why the result matters, then the table behind them.

## Charts (ASM-028)

`page.py` draws the scenarios and a rerun diff as one page on the design system, so a leader sees the difference
before reading the table behind it:

| Chart | Shows |
|---|---|
| Span | teams below the target by layer (stacked, with project span lifting some) and the average line span per layer |
| Range | people below, inside and above the new range by grade, and the yearly cost to the floor by grade |
| Remediation | the headline median gap before and after, and the budget by grade and family |
| Rerun | new, resolved, withheld and unchanged findings; how far each measured finding moved; a card per new or worse finding |

```
python3 assessment/scenarios/scenario.py extract.tsv span 6 --format json --guard-store ~/wdmap-private > span.json
python3 assessment/rerun/rerun.py diff last.json new.json json > diff.json
python3 assessment/scenarios/page.py --scenario span.json --diff diff.json > ~/wdmap-private/whatif.html
python3 assessment/scenarios/page.py --sample > assessment/sample/whatif.html   # the synthetic tenant only
```

Every chart carries the design system's insight rule: a takeaway, why it matters and what to do; `page.py` refuses
to draw one without them. The page only draws outputs that already went through the guard; it never runs a scenario
itself, so it cannot step an input past the differencing rule. A page built from a customer's runs holds their
figures and stays in the private store. [`assessment/sample/whatif.html`](../sample/whatif.html) is drawn from the
synthetic tenant and a second synthetic snapshot six months on. `tests/test_whatif_page.py` covers it.

## Privacy rules

- **Small counts and totals (ASM-030).** A count of 1 to 4 in a layer or grade row is held back, with the figures in
  its row it could be worked out from (below on line span is below target plus lifted). So is a count the row implies
  without showing it (inside the range is n less below and above; teams not below is n less below), and a grade where
  everyone sits below the floor or everyone above the ceiling. Under a shown total, the reader knows the total, the
  shown parts, that a part held as small is 1 to 4, that any other part is 0 or 5 and over, and the size of the
  suppressed groups: worked through, every held part must keep its whole range. While one would not, the next shown
  part (in a fixed order that says nothing of its size) is held too; with nothing left to hold, the total is held. A
  part an earlier run of the snapshot held stays held unless it was published before with the same people, and a part
  already published with the same people is never used to hide another. A total the guard holds back holds its parts:
  grade costs under a held range total, category costs and women raised under a held remediation budget. A row the
  guard holds loses its average line span too. JSON, markdown and the page all carry the same holds, as "held back".

- **Organisation level only.** No scenario lists a person, a manager, a team or a role. The span scenario gives
  how many teams sit below the target and how far, never which ones, and no figure is expressed as posts or people
  to remove.
- **Minimum cohort.** Every group goes through the engine, so groups under 5 people are suppressed with secondary
  suppression, exactly as in a normal run.
- **Costs.** A grade's or category's cost is shown only where at least 5 people share it, rounded to the nearest
  thousand. Every total is the sum of the shown rows only; held-back rows are reported as a count of rows, never
  folded into a total, so nothing can be worked out by subtraction or by comparing two runs. A count of women raised
  is shown only beside its cost.
- **A coarse grid of inputs.** Range bounds move in steps of 0.05 and the target gap in steps of 0.01, so two runs a
  hair apart cannot be differenced to work out one person's pay. Scenario findings carry no red, amber or green
  status, because the thresholds were set for the baseline definitions.
- **Remediation.** A category with fewer than 5 women or 5 men is not assessed. The headline gap after remediation
  applies the raises in the shown categories only.
- **Project span and annotations.** A manager whose project span or combined span reaches the target is not counted
  below it. Team annotations explain a team but never change a figure (the engine's rule): counting annotated teams
  apart would let whoever writes the annotations step the target and learn one team's span.
- **Population.** The range scenario counts the same people as ASM-RW-01 (everyone with a compa-ratio). People
  without usable base pay are counted but not costed, and reported as a number only from 5.

## Reading the remediation result

Raising women below the category line closes gaps inside each grade and family. It does not close a headline gap
that comes from who sits in which grade; that needs progression and hiring, not pay. A negative headline gap means
women's median pay is above men's.
