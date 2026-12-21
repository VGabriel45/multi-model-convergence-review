# Synthetic checks · 2026-12-21

No provider calls or model charges. Times are local wall time.

- Run 1 — 13/13 passed in 1.61 seconds.
- Run 2 — 13/13 passed in 1.57 seconds.
- Run 3 — 13/13 passed in 1.60 seconds.

## Evidence

Reviewer identities in these cases are simulated.

```json
{"status": "reproduced", "revision": "c79529a4821f374302f127956adc28119c2bc5fffb70e80968e393d9191506eb", "evidence": {"control": {"args": [1], "expected": 2, "observed": [2, 2, 2]}, "probe": {"args": [2], "expected": 2, "observed": [4, 4, 4]}}}
{"status": "not_reproduced", "revision": "893bb761c1e805870ae34ea31dcc2755a638217cab236fcda8b667550fc38bff", "evidence": {"control": {"args": [1], "expected": 2, "observed": [2, 2, 2]}, "probe": {"args": [2], "expected": 2, "observed": [2, 2, 2]}}}
{"status": "blocked", "reason": "need two independent reviews and a challenge on this revision"}
```
