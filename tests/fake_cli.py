#!/usr/bin/env python3
"""Stands in for a reviewer's command line tool. No network, no model."""
import json
import os
from pathlib import Path
import sys

args = sys.argv[1:]
family = Path(sys.argv[0]).name.split("-")[1]
if args == ["--help"]:
    print("--restricted")
    sys.exit(0)
if args[0] == "sandbox":  # codex: allow reads inside the copy only, unless told to leak
    program, path = args[-2:]
    inside = str(Path(os.getcwd())) in str(Path(path).resolve())
    sys.exit(0 if program.endswith("cat") and (inside or os.environ.get("FAKE_LEAK")) else 1)
prompt = args[args.index("-p") + 1] if "-p" in args and family == "claude" else args[-1]
kind = "check" if "claimed bugs" in prompt else "confirm" if "A test was written" in prompt else \
    "again" if "already known" in prompt else "review"
replies = json.loads(Path(os.environ["FAKE_REPLIES"]).read_text())
with open(os.environ["FAKE_REPLIES"] + ".log", "a") as log:
    log.write(json.dumps([family, kind, prompt]) + "\n")
answer = replies.get(family + ":" + kind)
if answer is None:
    sys.exit(7)
text = "Here it is:\n```json\n" + json.dumps(answer) + "\n```"
if family == "gpt":
    Path(args[args.index("-o") + 1]).write_text(text)
else:
    print(json.dumps({"result": text, "modelUsage": {"fake-model": {}}}))
