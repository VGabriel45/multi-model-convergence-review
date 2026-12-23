# What has been measured

## Pilot · 22 December 2026

Two real bugs from a private TypeScript codebase, each reviewed at the commit that introduced it. Later fixes were hidden. This ran before the plugin was rebuilt, with the same prompts and isolation idea.

| Reviewer | Known bugs found | Findings |
|---|---|---|
| Claude Opus 5.5, two runs | 0 of 2 | 5 |
| GPT-6.3 | 2 of 2 | 16 |
| Grok 4.7 | 1 of 2 | 12 |

What it changed in the design:

- One bug was found by a single model. A majority vote would have hidden it.
- When another model was asked to refute each finding, only 2 of 33 were refuted, and one of those was later handled in the real code. So a refutation needs quoted evidence, and does not dismiss anything alone.

## Acceptance run of 0.4.0 · 23 December 2026

The rebuilt plugin on the same two bugs, two rounds each, with Claude Opus 5.6, GPT-6.3 and Grok 4.7.

| | Reported | Found by | Outcome |
|---|---|---|---|
| Collateral bug | Yes, round 1 | Grok only | Likely. Claude and GPT answered "unclear" |
| Timestamp bug | Yes, round 1 | GPT only | Proven by a failing test |

- GPT found the collateral bug in the pilot and missed it here, so one model's result changes between runs.
- Grok rejected the first timestamp test because its setup was unrealistic. It accepted the corrected one.
- Grok rejected a second test because the project's docs allow the behavior. That finding stayed "likely".
- A planted false claim about correct code was refuted and not marked proven.
- The two reports held 16 and 23 findings, with none dismissed. Neither run settled within two rounds, and round 3 was not run.

These bugs were used to design the plugin, so this shows that it works, not how well it does on new code.

**Not measured:** false alarms on clean changes, and anything beyond two bugs. Don't quote these numbers as a success rate.
