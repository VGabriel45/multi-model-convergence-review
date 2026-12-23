---
name: convergence-review
description: Use when the user wants several different models (Claude, GPT, Grok, Gemini) to review the same code change and converge on the findings, to catch hidden bugs or cut false positives. Also for "cross-model review", "second opinion from another model on this diff", or rechecking a fix from an earlier review. Reports findings and stops before editing.
---

# Convergence review

Different models review one frozen copy of a change, check each other's findings and test what can be tested. They repeat until a round finds nothing new that matters.

**Evidence decides, not votes.** The best bug may be found by only one model. Never drop a finding because the others missed it, and never call one proven because they agree.

This is read-only for the user's repository. Do not edit, stage, commit, push or install anything there, even if the first request said "review and fix".

`ROOT` is the plugin folder, two levels above this file. The script is `python3 ROOT/scripts/review.py`. Every command prints JSON with a `next` step. If it prints `stopped`, tell the user the reason. Do not work around it.

## 1. Agree on the review

Ask once, in one message, only for what you don't know:

- **What to review.** Default: uncommitted work. Or a branch (`--base main`) or one commit (`--commit SHA`).
- **Which models.** Default: `claude,gpt`. `grok` and `gemini` run through Cursor.
- **Permission to send the code.** Name the companies: Claude goes to Anthropic, GPT to OpenAI, Grok to Cursor and xAI, Gemini to Cursor and Google. Pass only those the user agreed to. Mention that Cursor may bill beyond the plan's included usage.

If the user said what the change must do, pass their exact words as `--requirement`.

## 2. Freeze the change

    review.py prepare --repo PATH [--base main | --commit SHA] [--include DIR ...] [--requirement "..."]

It copies the code without git history and removes files that may hold secrets. In a large repo, use `--include` for the changed packages and those they depend on. If `changed_files_not_reviewed` is not empty, tell the user.

## 3. Review blind

    review.py review RUN --families claude,gpt --approved anthropic,openai

Reviews take 2 to 15 minutes, so run this in the background. Do not add your own opinion to the prompts. If your own shell is sandboxed, this command needs permission to run outside it.

## 4. Merge duplicates

Write a JSON list and run `review.py merge RUN FILE`:

    [{"members": ["gpt-1-2", "grok-1-1"], "summary": "...", "failure": "..."},
     {"members": ["claude-1-1"]},
     {"members": ["gpt-2-1"], "same_as": "F1"}]

Group findings only when one fix would solve both. When unsure, keep them apart. Every finding must be in exactly one group.

## 5. Cross-check

`review.py check RUN` asks each model about the findings it did not report. Then follow `next`. It asks for another round when a second model supports a new high or medium problem, up to 3 rounds in total. For another round, run `review.py review RUN` with nothing else.

## 6. Test what matters

For each high or medium finding, try to write one small test, starting with the ones models disagree on. Follow [proof.md](proof.md). If a test isn't practical, leave the finding as likely and say what is missing.

Dismiss a finding only when code or a test shows it is wrong:

    review.py dismiss RUN F3 --file PATH --quote "exact code" --reason "one sentence"

Read the code yourself first. A refutation from another model is a lead, not a reason.

## 7. Report and stop

`review.py report RUN` gives the full report. Show the user:

- the counts, then every **proven** and **likely** finding with its ID, impact, location and which models found it
- **dismissed** findings in one line each, with the reason
- everything under "Not covered"

Never say the change is safe. Say what was checked. If there are findings, ask which IDs to fix, then end the turn.

## After the user picks IDs

Only a later message from the user that names IDs, or clearly approves the whole list, allows edits. Fix only those. Then run a new review on the result with the same models, and rerun the tests that proved the bugs. New findings need a new yes. Never commit or push as part of this skill.

When the user is done, `review.py clean RUN` deletes the copy.
