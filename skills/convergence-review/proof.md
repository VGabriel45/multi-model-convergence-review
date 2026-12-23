# Proving a finding

A finding is **proven** when a test fails for the reason you predicted, a control passes, a quoted requirement says what should happen, and a different model agrees with that expectation.

Write a spec file outside the reviewed repository:

    {"path": "packages/api/src/f1.probe.test.ts",
     "cwd": "packages/api",
     "test": "full text of the test file",
     "control": ["tsx", "--test", "--test-name-pattern=control", "src/f1.probe.test.ts"],
     "probe": ["tsx", "--test", "--test-name-pattern=probe", "src/f1.probe.test.ts"],
     "expect": "text only the right failure prints",
     "requirement": {"source": "packages/api/README.md", "quote": "exact words"}}

- **control** runs a normal case that must pass. It shows the setup works.
- **probe** runs the claimed failure and asserts the correct behavior, so it fails while the bug exists.
- **requirement** is quoted from a file in the copy, or from the user's own words with `"source": "user"`. Don't use the code you claim is wrong as the rule it breaks. If no requirement exists, don't write a test to invent one. Leave the finding as likely and ask the user.
- Build the failing state the way the app does. For example, load a record through the same code or query instead of changing it behind the app's back.
- Use the project's own test runner and helpers. Copy setup from an existing test if you need to. Use made-up data only.

Then run:

    review.py prove RUN F1 SPEC
    review.py confirm RUN F1 --author claude

`--author` is the model family you are. A different model then judges the expected value. If it says no, read the objection. If the objection is right, fix the test and prove again. The same model then has to accept the new version, and the report keeps the objection. If it is wrong or you cannot satisfy it, leave the finding as likely. Do not reword a test just to get a yes.

| Result | What it means |
|---|---|
| `reproduced` | The probe failed as predicted. Run `confirm`. |
| `not_reproduced` | The code already does the right thing. Consider dismissing. |
| `blocked` | The test proves nothing yet. Fix it, at most twice, then leave the finding as likely. |

Tests run in a throwaway copy on macOS. They have no network, no access to your home folder, `.env` files or keychain, and can't write to the repository. Installed packages come from the repository's current `node_modules`, so an old commit may not match them. Tests that need a real database server, a browser or the network can't run here.
