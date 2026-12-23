# Multi-Model Convergence Review

Claude, GPT, Grok and Gemini miss different bugs. This plugin has two or more of them review the same change, check each other's findings and test what they can, then repeats, up to three rounds, until nothing new and important turns up. **Nothing gets fixed until you choose.**

![Claude, GPT and Grok review the same code. Other models check each finding and a test settles it where possible. Findings end up proven, likely or dismissed.](assets/how-it-works.png)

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

## 2. Check what you need

- **Python 3.9 or later.** There is nothing else to install for the plugin itself.
- **At least two of these**, signed in:

| Model | Runs through | Who receives your code |
|---|---|---|
| Claude | Claude Code | Anthropic |
| GPT | Codex, or the ChatGPT desktop app | OpenAI |
| Grok | Cursor's `cursor-agent` (macOS) | Cursor, xAI |
| Gemini | Cursor's `cursor-agent` (macOS) | Cursor, Google |

Reviews use those accounts and count toward their limits. Cursor may charge extra once your included usage runs out.

## 3. Start a review

**Claude Code**

```text
/multi-model-convergence-review:convergence-review Review my uncommitted changes with Claude and GPT. Retrying a payment must charge the customer only once.
```

**Codex**

```text
Use the convergence-review skill to review my uncommitted changes with Claude and GPT. Retrying a payment must charge the customer only once.
```

You can also ask for a branch ("everything since main") or one commit. Saying what the change must do helps: a test can only prove a bug against a stated rule.

A round takes about 2 to 15 minutes, depending on the models and the size of the change. Grok was the slowest in our tests. In Codex, allow the script to run outside its sandbox when asked, because it starts the other reviewers.

## 4. Read the result

| Label | What it means |
|---|---|
| **Proven** | A test fails because of the bug, a normal case passes, the broken rule is quoted, and a different model agrees with that rule. |
| **Likely** | At least one model found it and nothing has disproved it. The report shows who found it and who disagrees. |
| **Dismissed** | Code or a test shows it's wrong. It stays in the report with the reason. |

A finding from only one model is kept. In our [acceptance run](evals/history.md), each of the two real bugs was found by just one model. The cost is a longer list: large changes can produce 15 to 25 findings, so start with the proven and high ones.

To approve a fix, name it:

```text
Fix F1 only, then review it again with the same models.
```

## How your code is protected

- Reviewers get a copy without git history. Files such as `.env`, private keys and anything that looks like a credential are removed first. This catches common patterns, not every possible secret.
- Before each review, the plugin checks with dummy files that GPT, Grok and Gemini can't read outside the copy or change it. If that check fails, that model doesn't run. Claude runs in Claude Code's restricted mode with file reading and search only.
- Tests run on macOS in a separate copy with no network and no access to your home folder. On other systems, findings stay "likely".
- Copies stay in `~/.cache/convergence-review` until you ask for them to be deleted.

A clean result means these models found nothing in the code they saw. It doesn't mean the change is safe.

[Skill instructions](skills/convergence-review/SKILL.md) · [How findings are proven](skills/convergence-review/proof.md) · Run the tests with `python3 tests/test_review.py`

## License

MIT. See [LICENSE](LICENSE).
