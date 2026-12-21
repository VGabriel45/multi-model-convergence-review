# Multi-Model Convergence Review

Ask two to four model families to review the same version independently. Test disputed
behavior in isolation. See the evidence before deciding whether to fix anything.

## Start

Load this folder for one Claude Code session with `claude --plugin-dir /absolute/path/to/multi-model-convergence-review`.
Invoke `/multi-model-convergence-review:convergence-review` with the scope and
requirement. A Codex plugin manifest also points to the same skill. Choose
Simple, Medium or Long on first use. Example request:

> Review charge() for duplicate billing on retries. One logical request must
> cost two units, even if retried. Use Claude, GPT and Grok. Keep it Simple.

The [skill](skills/convergence-review/SKILL.md) coordinates the review through
the host. Choose distinct families from Claude, GPT, Grok and Gemini.
Specify the panel before review. For example, request Claude Opus 5.5
Medium, Codex GPT-6.3 Astra Medium and Grok 4.7 High. All requested reviews
must complete. Each claim needs a proposal and a challenge from different
families. Extra reviewers may record a neutral review. See the [three-model
fixture](tests/panel.json). Version 0.3 requires the original reviewer list in
`--panel` and a matching `panel` array in every case. The host must preserve
the original request before dispatch. Never derive the flag from returned
reviews or the case. Older cases without a panel are blocked. Recreate
them from the original request, or ask for the list if it is unavailable.

There is no bundled provider client. If the host cannot dispatch all reviewers, follow
the [handoff](skills/convergence-review/reviewers.md) or report incomplete.
External sharing requires permission. Review labels are assertions from the
coordinator. The verifier cannot authenticate them.

## Local verification

For macOS with Python 3.11, set up a dedicated environment from this trusted
directory. Installation downloads three pinned dependencies. No installation runs
automatically. Keep the environment outside any untrusted checkout.

```sh
python3.11 -m venv .venv
.venv/bin/python -m pip install --only-binary=:all: -r requirements.txt
.venv/bin/python -IB tests/test_review.py
.venv/bin/python -IB scripts/verify.py check tests/fee.js tests/panel.json --panel claude,gpt,grok
```

The example uses simulated reviewer metadata. Its control should return 2
three times and the retry should return 4 three times against an expectation
of 2. See [the case format](tests/case.json) and [verification rules](skills/convergence-review/verification.md).

The runner accepts small standalone synchronous JavaScript functions with
finite safe-range numeric or boolean inputs and results. Tree-sitter checks
plain scripts for named function declarations, directives and comments,
including line-start `<!--` and `-->` comments supported by QuickJS.
The worker preserves the source's own strictness. Inputs and outputs use
JavaScript Object.is equality, including distinct positive and negative zero. Every call starts a separate QuickJS-NG
context in a fresh process with an empty inherited environment, no host bindings
and a macOS deny-all sandbox. Limits per call are 16 MiB of JS heap, 256 KiB
of JS stack, 250 ms of JS execution and three seconds wall time. These limits
do not bound total OS memory. The macOS sandbox interface is deprecated and
can be unavailable in nested sandboxes. Failure blocks verification. Never
disable isolation to force a result. Other languages, service integrations,
production tests and hostile code are outside this runner's scope.

## Decisions

The verifier has two operations, `snapshot` and `check`. It cannot patch files.
The host skill stops after reporting. Only a new user message approving specific
confirmed findings on the current revision permits a separate editing step.
This conversational permission check depends on the host following the skill.
Run all requested reviews again after a repair. No automatic git operations.
