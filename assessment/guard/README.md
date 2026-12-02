# Differencing guard (ASM-026)

The ASM-015 reviews showed that coarse inputs and rounding narrow the leak from comparing many runs of one snapshot
but do not close it. Two runs a step apart can differ by a single person, and then the difference between the two
published figures belongs to that one person.

The guard closes this gap with a private log for each snapshot. The log records every figure a run published,
together with the people behind it. People are stored as salted hashes, never as ids. Before a new run publishes a
figure, the guard compares it with every logged figure of the same family, such as the cost for grade G4 or the
range total. If the two groups differ by 1 to 4 people (k - 1), the new figure is held back and the suppression log
gives the reason. A figure built from exactly the same people is fine, so an identical rerun is not affected.

```
python3 assessment/scenarios/scenario.py extract.tsv range 0.9 1.1 --guard-store ~/wdmap-private
```

| Scenario | Families guarded |
|---|---|
| span | the share below the target; below on line span, lifted by project span, below target and reports short, per layer |
| range | the share outside the range; below floor, above ceiling and cost to floor, per grade; the total cost |
| remediation | each category's raise; the total budget, the number of women raised and the headline gap after remediation |

Figures that add up are held together. On a layer, below on line span is below target plus lifted by project span.
The share outside the range is the sum of every grade's below and above counts. So if one figure in a row is held,
the guard holds the whole row and the overall share too, and none of them can be rebuilt from the others.

Only published figures are recorded. A figure held back for any reason never becomes a baseline for a later comparison.

On the command line the guard is mandatory. `--guard-store` names the private store, and the log goes in
`<store>/guard/<fingerprint>/`, where the fingerprint is a hash of the extract. Each snapshot therefore always gets
the same log, and a log written for another extract is refused. The folder holds:

- `guard_log.jsonl`, the published figures as hashes;
- `guard_salt`, written whole or not at all;
- `guard.json`, the fingerprint;
- a lock file, so two runs never screen against a stale log.

Files are mode 0600. A damaged salt, or a salt or log that others can read, is refused. The guard also refuses a
folder inside a git work tree or under `public/` (any case). A rerun with a `prior` is guarded by the engine's own
rule (ASM-003).

It narrows what an operator can publish, not what they can read: whoever runs the scenarios holds the extract. Its
job is to keep the figures that leave the store from being differenced.
