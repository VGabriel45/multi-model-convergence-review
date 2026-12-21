# Multi-Model Convergence Review

Ask two to four models to review the same change independently. See which problems they can reproduce, then choose what to fix. **Nothing gets fixed automatically.**

![Claude, GPT and Grok review the same code. A second reviewer challenges each claim. Tests separate confirmed problems from false alarms and blocked checks.](assets/how-it-works.png)

## 1. Install

Pick the app where you want to start reviews. Run **one** of these blocks in your terminal. You need GitHub access to this private repo and a recent version of your chosen CLI.

### Claude Code

```bash
claude plugin marketplace add VGabriel45/multi-model-convergence-review
claude plugin install multi-model-convergence-review@convergence-review
claude plugin list
```

### Codex

```bash
codex plugin marketplace add VGabriel45/multi-model-convergence-review
codex plugin add multi-model-convergence-review@convergence-review
codex plugin list
```

Look for **multi-model-convergence-review** marked **enabled**. Start a new session in the project you want reviewed.

<details>
<summary>Private repo access failed? Install with GitHub CLI instead.</summary>

Run `gh auth status`. If you’re signed out, run `gh auth login` with an account that can read the repo. In a folder where you keep your tools, run this once and keep the downloaded folder.

```bash
gh repo clone VGabriel45/multi-model-convergence-review
cd multi-model-convergence-review
```

For Claude Code, run these commands in the same terminal.

```bash
claude plugin marketplace add ./
claude plugin install multi-model-convergence-review@convergence-review
claude plugin list
```

For Codex, run these instead.

```bash
codex plugin marketplace add ./
codex plugin add multi-model-convergence-review@convergence-review
codex plugin list
```

</details>

## 2. Set up verification once

The built-in verifier runs on **macOS with Python 3.11**. It tests standalone JavaScript functions with numeric or boolean inputs and results. Paste this into your new chat before your first review.

```text
Set up the verifier for the installed multi-model-convergence-review plugin.
In the installed plugin folder, create a Python 3.11 environment named .venv,
install the pinned packages from requirements.txt using binary wheels only,
and run tests/test_review.py. Show me the result. Leave my project untouched.
```

Expect **38 tests** and **OK** in version 0.3.0. If the app replaces the plugin folder during an update, repeat setup.

## 3. Start a review

Use the example for your app. Change the first sentence to describe what you want checked and what should happen.

**Claude Code**

```text
/multi-model-convergence-review:convergence-review Review my latest change to charge(). Retrying a payment must charge the customer only once. Use Claude, GPT and Grok. Keep it Simple.
```

**Codex**

```text
Use the convergence-review skill to review my latest change to charge(). Retrying a payment must charge the customer only once. Use Claude, GPT and Grok. Keep it Simple.
```

Choose **two to four** of Claude, GPT, Grok and Gemini. You need access to each one you name. The plugin coordinates reviews through your app. It doesn’t include model subscriptions. If your app can’t reach a reviewer, it may ask you to [use a separate chat](skills/convergence-review/reviewers.md). A missing reviewer makes the review **Incomplete**.

Choose **Simple** for findings and proof, **Medium** to add suggested fixes, or **Long** for reproduction steps and reviewer decisions.

## 4. Decide what to fix

Here’s an example result from the [sample billing function](tests/fee.js).

> **Changes needed · F1 — A retry doubles the charge**
>
> One attempt cost 2 units. Two attempts should still cost 2. The test returned 4 in all three runs.
>
> Which confirmed IDs may I fix?

To approve just that finding, send this message.

```text
Fix F1 only. Repeat the test and have the same reviewers check the change again.
```

You can also stop after the report. If a check needs a live service, unsupported runtime or unavailable sandbox, the review stays **Incomplete** and explains what’s missing. Never send credentials or production data.

[Verification rules](skills/convergence-review/verification.md) · [Reviewer instructions](skills/convergence-review/reviewers.md)

## License

MIT. See [LICENSE](LICENSE).
