# Verification contract

Use the trusted installed plugin directory as ROOT. Use a trusted Python 3.11
virtual environment with the pinned dependencies. Never execute project scripts,
auto-install anything, read environment files, or weaken sandbox restrictions.
Only use non-sensitive synthetic numeric and boolean inputs and outputs.
Reject confidential source, untrusted native modules and adversarial payloads.
Limit tests to self-contained synchronous JavaScript functions declared by name
in one plain file. No imports, transpilation, extracted rewrites, top-level
effects, runtime-specific behavior or real services. If unsupported, identify
the smallest missing safe fixture or isolated test capability. No host fallback.

From ROOT with an absolute SOURCE path, run:

    .venv/bin/python -IB scripts/verify.py snapshot SOURCE

Use the returned SHA-256 for all reviews. Track relevant caller versions too.
Create a private temporary CASE outside the target, following tests/panel.json.
Include the mandatory panel array even for two reviewers. Supply the original
list independently with --panel, using lowercase family IDs separated by
commas without spaces. The example below assumes Claude, GPT and Grok.
Do not derive the flag from CASE or returned reviews. Verify all session
identities against the original request, including when there are no findings.
Missing receipts, a changed panel or an unavailable original list block completion. The checked
file runs as a plain script, preserving its own strict directives. Reject
modules, implicit strict wrappers or unknown loading modes. Inputs use JS
Object.is semantics, so 1 equals 1.0, while -0 differs from 0. Preserve
signed zero in the JSON file when the requirement distinguishes it.
Use real review decisions and contract-derived expected values. The test case
in the distribution is synthetic and cannot establish a real review.
Run from ROOT:

    .venv/bin/python -IB scripts/verify.py check SOURCE CASE --panel claude,gpt,grok

Check the exact revision and evidence. A failed control, error, inconsistent
output or failed isolation blocks the claim. A matching probe dismisses only
the specific allegation it tests. A repeatable mismatch proves only observed
behavior. Confirm that the input can occur, that the requirement applies and
that callers do not compensate before reporting impact. Do not extrapolate to
production losses. If any link is uncertain, request the missing evidence.
Never report raw stderr, source text or arbitrary values. Remove temporary
cases created by this run. Recheck all scoped revisions before reporting.
