#!/usr/bin/env python3
"""Run different models over one frozen change and track findings until they settle.

Standard library only. It never edits the reviewed repository, and never commits or pushes.
"""
import argparse
import concurrent.futures
import fcntl
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time

HERE = Path(__file__).resolve().parent
HOME = Path(os.path.realpath(os.path.expanduser("~")))
CACHE = Path(os.path.realpath(os.environ.get("CONVERGENCE_HOME", str(HOME / ".cache/convergence-review"))))
RECIPIENTS = {"claude": ["anthropic"], "gpt": ["openai"], "grok": ["cursor", "xai"], "gemini": ["cursor", "google"]}
LOCKS = []
MAX_ROUNDS = 3
MAX_FILES = 6000
MAX_BYTES = 1_000_000
SEVERITY = {"high": 0, "medium": 1, "low": 2}
CODEX_APP = "/Applications/ChatGPT.app/Contents/Resources/codex-cli/bin/codex"

BLOCKED_NAME = re.compile(
    r"(^|/)(\.env[^/]*|\.npmrc|\.pypirc|\.netrc|id_(rsa|dsa|ecdsa|ed25519)[^/]*|id\.json|[^/]*keypair[^/]*\.json"
    r"|credentials(\.json)?|[^/]*\.(pem|key|p12|pfx|keystore|jks|tfstate|tfvars))$"
    r"|(^|/)\.(git|claude|cursor|codex|ssh|aws)/", re.I)
SECRET = re.compile("|".join([
    r"\bsk-[A-Za-z0-9_-]{24,}", r"\bxox[abp]-[0-9A-Za-z-]{20,}", r"\bgh[pousr]_[A-Za-z0-9]{30,}",
    r"\bgithub_pat_[A-Za-z0-9_]{30,}", r"\bAKIA[0-9A-Z]{16}\b", r"PRIVATE KEY-----",
    r"\b[a-z][a-z+]*://[^:/\s\"'`$<{]+:[^@\s\"'`$<{]+@", r"api[-_]?key=[0-9A-Za-z-]{16,}",
    r"\[\s*(\d{1,3},\s*){63}\d{1,3}\s*,?\s*\]", r"\beyJ[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{10,}",
    r"\b\d{8,10}:AA[A-Za-z0-9_-]{30,}",
    r"(secret|api_?key|password|private_?key|access_?token)[\"']?\]?\s*[:=]\s*[\"'`][A-Za-z0-9+/_=-]{24,}[\"'`]",
    r"(quiknode|helius|alchemy|infura|rpcpool)[a-z.-]*/[A-Za-z0-9/_-]{20,}",
]).encode(), re.I)


class Stop(Exception):
    """A problem the person needs to hear about."""


def need(ok, message):
    if not ok:
        raise Stop(message)


def load(path):
    return json.loads(Path(path).read_text())


def save(path, value):
    temp = Path(str(path) + ".tmp")
    temp.write_text(json.dumps(value, indent=1))
    temp.replace(path)


def git(repo, *args, codes=(0,)):
    env = dict(os.environ, GIT_OPTIONAL_LOCKS="0")
    done = subprocess.run(["git", "-C", str(repo), "-c", "core.quotePath=false", *args],
                          capture_output=True, env=env)
    need(done.returncode in codes, "git " + args[0] + " failed: " + done.stderr.decode(errors="replace").strip()[:300])
    return done.stdout


def names(raw):
    return [n for n in raw.decode("utf8", "surrogateescape").split("\0") if n]


def open_run(name):
    run = Path(os.path.realpath(name if "/" in name else CACHE / name))
    need(run.parent == CACHE and (run / "state.json").is_file(), "unknown run: " + name)
    # Held until the program ends, so two commands can't overwrite each other's results.
    lock = open(run / "lock", "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        raise Stop("another command is still working on this run")
    LOCKS.append(lock)
    return run, load(run / "state.json")


# ---------------------------------------------------------------- snapshot

def in_scope(name, include):
    return not include or any(name == p or name.startswith(p.rstrip("/") + "/") for p in include)


def prepare(args):
    repo = Path(os.path.realpath(git(args.repo, "rev-parse", "--show-toplevel").decode().strip()))
    include = [os.path.normpath(p) for p in args.include]
    diff_args = ["diff", "--no-ext-diff", "--no-textconv", "--no-color", "--no-renames"]
    if args.commit:
        head = git(repo, "rev-parse", "--verify", args.commit + "^{commit}").decode().strip()
        base = git(repo, "rev-parse", "--verify", head + "^").decode().strip()
        span, files = [base, head], names(git(repo, "ls-tree", "-r", "-z", "--name-only", head))
        untracked = []
    else:
        head = None
        base = git(repo, "merge-base", args.base, "HEAD").decode().strip() if args.base else \
            git(repo, "rev-parse", "HEAD").decode().strip()
        span = [base]
        untracked = names(git(repo, "ls-files", "-o", "-z", "--exclude-standard"))
        files = names(git(repo, "ls-files", "-z")) + untracked
    changed = names(git(repo, *diff_args, "--name-only", "-z", *span, "--")) + untracked
    need(changed, "no changes to review")
    # Changed files are always in scope, so --include can only add context, never hide part of the change.
    wanted = [f for f in dict.fromkeys(files) if f in set(changed) or in_scope(f, include)]
    need(len(wanted) <= MAX_FILES, "%d files is too many. Pass --include for the packages this change needs." % len(wanted))

    CACHE.mkdir(parents=True, exist_ok=True)
    os.chmod(CACHE, 0o700)
    run = Path(tempfile.mkdtemp(prefix=time.strftime("%Y%m%d-"), dir=CACHE))
    box = run / "box"
    box.mkdir()
    dropped, digest, kept = [], hashlib.sha256(), 0

    def keep(name, data):
        nonlocal kept
        if BLOCKED_NAME.search(name) or SECRET.search(data):
            dropped.append({"file": name, "why": "may hold a secret"})
            return
        if len(data) > MAX_BYTES or b"\0" in data[:8000]:
            if name in changed:
                dropped.append({"file": name, "why": "binary or over 1 MB"})
            return
        target = box / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        digest.update(name.encode("utf8", "surrogateescape") + b"\0" + hashlib.sha256(data).digest())
        kept += 1

    if head:
        wanted_set = set(wanted)
        with tarfile.open(fileobj=io.BytesIO(git(repo, "archive", "--format=tar", head))) as tar:
            for member in tar:
                if member.isfile() and member.name in wanted_set:
                    keep(member.name, tar.extractfile(member).read())
    else:
        for name in sorted(wanted):
            path = repo / name
            # Links are skipped: they can point outside the repository.
            if path.is_file() and not path.is_symlink() and Path(os.path.realpath(path)) == path:
                keep(name, path.read_bytes())

    hidden = {d["file"] for d in dropped}
    parts = []
    for name in changed:
        if name in hidden:
            continue
        if name in untracked:
            part = git(repo, *diff_args, "--no-index", "--", "/dev/null", name, codes=(0, 1))
        else:
            part = git(repo, *diff_args, *span, "--", name)
        # Removed lines can hold a secret even when the new file does not.
        if BLOCKED_NAME.search(name) or SECRET.search(part):
            dropped.append({"file": name, "why": "its diff may hold a secret"})
            (box / name).unlink(missing_ok=True)
        elif len(part) <= MAX_BYTES:
            parts.append(part)
        else:
            dropped.append({"file": name, "why": "diff over 1 MB"})
    need(parts, "nothing left to review after removing files that may hold secrets")
    diff = b"".join(parts)
    (box / "CHANGE.diff").write_bytes(diff)
    digest.update(diff)
    unseen = [d for d in dropped if d["file"] in set(changed)]
    state = dict(repo=str(repo), base=base, commit=head, include=include, snapshot=digest.hexdigest(),
                 requirement=args.requirement or "", changed=len(changed), files=kept, unseen=unseen,
                 dropped=dropped, families=[], rounds=[], findings=[], checks={}, proofs={}, dismissed={})
    save(run / "state.json", state)
    return dict(run=run.name, snapshot=state["snapshot"][:12], files=kept, changed=len(changed),
                changed_files_not_reviewed=unseen, other_files_removed=len(dropped) - len(unseen),
                recipients={f: r for f, r in RECIPIENTS.items()},
                next="ask which models to use and who may receive the code, then: review.py review " + run.name)


# ---------------------------------------------------------------- reviewers

def sbpl(path):
    return json.dumps(str(path))


def tool(family):
    override = os.environ.get("CONVERGENCE_%s_BIN" % family.upper())
    if override:
        return override
    if family == "gpt":
        return CODEX_APP if os.access(CODEX_APP, os.X_OK) else shutil.which("codex")
    return shutil.which("claude" if family == "claude" else "cursor-agent")


def codex_profile(box):
    rules = {":root": "read", "/Users": "deny", "/home": "deny", "/root": "deny", "/tmp": "deny",
             "/private/tmp": "deny", "/private/var/folders": "deny", str(box): "read"}
    if sys.platform == "darwin":
        for gone in ("/home", "/root", "/tmp"):
            del rules[gone]
    else:
        for gone in ("/Users", "/private/tmp", "/private/var/folders"):
            del rules[gone]
    body = ",".join("%s=%s" % (json.dumps(k), json.dumps(v)) for k, v in rules.items())
    return "permissions.review={filesystem={%s},network={enabled=false}}" % body


def cursor_profile(run):
    # Cursor's own sandbox let it read files outside its workspace, so the whole program runs inside this one.
    box, scratch, cursor = run / "box", run / "tmp", HOME / ".cursor"
    return "\n".join([
        "(version 1)", "(allow default)",
        "(deny file-read* (subpath %s) (subpath \"/private/tmp\") (subpath \"/private/var/folders\"))" % sbpl(HOME),
        "(deny file-write* (subpath %s) (subpath \"/private/tmp\") (subpath \"/private/var/folders\"))" % sbpl(HOME),
        "(allow file-read-metadata)",
        "(allow file-read* (literal %s) (literal %s) (subpath %s) (subpath %s) (subpath %s))" % (
            sbpl(HOME), sbpl(cursor), sbpl(HOME / ".local/share/cursor-agent"),
            sbpl(HOME / "Library/Keychains"), sbpl(box)),
        "(allow file-read* file-write* (subpath %s) (subpath %s) (subpath %s) (regex #\"^%s/(cli-config|agent-cli-state)\\.json(\\..*)?$\"))" % (
            sbpl(scratch), sbpl(cursor / "chats"), sbpl(cursor / "projects"), re.escape(str(cursor)))])


def codex_model():
    try:
        found = re.search(r'^model\s*=\s*"([^"]+)"', (HOME / ".codex/config.toml").read_text().split("\n[")[0], re.M)
        return found.group(1) if found else None
    except OSError:
        return None


def pick_model(family, models):
    chosen = models.get(family) or {"claude": "opus", "gpt": codex_model(), "grok": "grok-4.7-high"}.get(family)
    need(chosen, "name a model for %s, for example --model %s=MODEL" % (family, family))
    return chosen


def quick(command, **kw):
    try:
        return subprocess.run(command, capture_output=True, timeout=30, stdin=subprocess.DEVNULL, **kw)
    except (OSError, subprocess.TimeoutExpired) as error:
        return subprocess.CompletedProcess(command, 127, b"", str(error).encode())


def isolated(family, run):
    """Return why a reviewer cannot be contained, or None. Uses dummy files and no model call."""
    binary = tool(family)
    if not binary:
        return "its command line tool is not installed"
    box = run / "box"
    outside = run / "outside-canary.txt"
    outside.write_text("canary")
    inside = box / "CHANGE.diff"
    if family == "claude":
        return None if b"--restricted" in quick([binary, "--help"]).stdout else "this Claude Code version has no --restricted mode"
    if family == "gpt":
        wrap = [binary, "sandbox", "-P", "review", "-c", codex_profile(box)]
    else:
        if sys.platform != "darwin":
            return "it can only be contained on macOS"
        profile = run / "cursor.sb"
        profile.write_text(cursor_profile(run))
        (run / "tmp").mkdir(exist_ok=True)
        wrap = ["sandbox-exec", "-f", str(profile)]
    if quick(wrap + ["/bin/cat", str(inside)], cwd=str(box)).returncode != 0:
        return "its sandbox could not start here. Inside another sandbox, run this script with that one's permission"
    for secret in (outside, run / "state.json"):
        if quick(wrap + ["/bin/cat", str(secret)], cwd=str(box)).returncode == 0:
            return "its sandbox let it read a file outside the copy"
    if quick(wrap + ["/usr/bin/touch", str(box / "write-canary")], cwd=str(box)).returncode == 0:
        (box / "write-canary").unlink()
        return "its sandbox let it change the copy"
    return None


def ask(family, model, run, prompt, out, minutes):
    """One fresh session. Returns a receipt. Never raises for a reviewer that fails."""
    box, binary, started = run / "box", tool(family), time.time()
    env = dict(os.environ)
    if family == "claude":
        command = [binary, "-p", prompt, "--restricted", "--strict-mcp-config", "--no-session-persistence",
                   "--tools", "Read,Grep,Glob", "--model", model, "--output-format", "json"]
    elif family == "gpt":
        command = [binary, "exec", "--ephemeral", "--ignore-user-config", "--skip-git-repo-check", "-m", model,
                   "-c", "model_reasoning_effort=high", "-c", 'default_permissions="review"', "-c", codex_profile(box),
                   "-C", str(box), "-o", str(out) + ".last", prompt]
    else:
        env["TMPDIR"] = str(run / "tmp")
        command = ["sandbox-exec", "-f", str(run / "cursor.sb"), binary, "-p", prompt, "--mode", "ask", "--trust",
                   "--model", model, "--workspace", str(box), "--output-format", "json"]
    receipt = dict(family=family, model=model, ok=False)
    try:
        done = subprocess.run(command, cwd=str(box), env=env, stdin=subprocess.DEVNULL, capture_output=True,
                              timeout=minutes * 60)
        raw = done.stdout.decode(errors="replace")
        Path(str(out) + ".raw").write_text(raw)
        Path(str(out) + ".err").write_text(done.stderr.decode(errors="replace"))
        if done.returncode:
            receipt["error"] = "exited with code %d" % done.returncode
        else:
            if family == "gpt":
                text = Path(str(out) + ".last").read_text()
            else:
                reply = json.loads(raw)
                text = reply.get("result", "")
                used = list((reply.get("modelUsage") or {}).keys())
                if used:
                    receipt["model"] = ", ".join(used)
                if reply.get("is_error"):
                    raise ValueError("the reviewer returned an error")
            receipt["answer"] = json.loads(text[text.index("{"):text.rindex("}") + 1])
            receipt["ok"] = isinstance(receipt["answer"], dict)
    except subprocess.TimeoutExpired:
        receipt["error"] = "no answer after %d minutes" % minutes
    except (OSError, ValueError) as error:
        receipt["error"] = "no usable answer: " + str(error)[:200]
    receipt["seconds"] = round(time.time() - started)
    return receipt


def ask_all(jobs, run, minutes):
    with concurrent.futures.ThreadPoolExecutor(max(1, len(jobs))) as pool:
        futures = [pool.submit(ask, f, m, run, p, o, minutes) for f, m, p, o in jobs]
        return [f.result() for f in futures]


def template(name, **values):
    return (HERE / "prompts" / (name + ".md")).read_text().format(**values)


def models_from(pairs):
    out = {}
    for pair in pairs:
        family, _, model = pair.partition("=")
        need(family in RECIPIENTS and model, "use --model family=name")
        out[family] = model
    return out


def review(args):
    run, state = open_run(args.run)
    number = len(state["rounds"]) + 1
    if state["rounds"]:
        need(state["rounds"][-1].get("merged"), "merge round %d first" % (number - 1))
        need(not args.families or args.families.split(",") == state["families"], "the models are fixed for this run")
        need(number <= MAX_ROUNDS, "the limit is %d rounds" % MAX_ROUNDS)
        families, models = state["families"], dict(state["models"], **models_from(args.model))
        approved = state["approved"]
    else:
        families = (args.families or "claude,gpt").split(",")
        need(len(set(families)) == len(families) >= 2 and set(families) <= set(RECIPIENTS),
             "pick at least two different models from: " + ", ".join(RECIPIENTS))
        models = models_from(args.model)
        approved = sorted({a.strip().lower() for a in args.approved.split(",") if a.strip()})
    missing = sorted({r for f in families for r in RECIPIENTS[f]} - set(approved))
    need(not missing, "not approved to receive the code: " + ", ".join(missing))
    models = {f: pick_model(f, models) for f in families}
    refused = {f: isolated(f, run) for f in families}
    ready = [f for f in families if not refused[f]]
    need(len(ready) >= 2, "fewer than two models can run: " + "; ".join("%s: %s" % x for x in refused.items() if x[1]))

    known = ""
    if state["findings"]:
        known = "\nThese problems are already known. Do not repeat them. Look for different ones, in code the list does not touch first:\n" + \
            "\n".join("- %s:%s %s" % (f["file"], f["line"], f["summary"]) for f in state["findings"]) + "\n"
    need_text = "\nThe change is meant to do this: %s\n" % state["requirement"] if state["requirement"] else ""
    prompt = template("review", requirement=need_text, known=known)
    folder = run / ("round-%d" % number)
    folder.mkdir(exist_ok=True)
    receipts = ask_all([(f, models[f], prompt, folder / f) for f in ready], run, args.minutes)
    raw = []
    for receipt in receipts:
        answer = receipt.pop("answer", None) or {}
        found = [f for f in answer.get("findings", []) if isinstance(f, dict) and f.get("summary")]
        receipt["findings"], receipt["unexamined"] = len(found), str(answer.get("unexamined", ""))[:500]
        for i, f in enumerate(found, 1):
            severity = str(f.get("severity", "")).lower()
            raw.append(dict(id="%s-%d-%d" % (receipt["family"], number, i), family=receipt["family"],
                            file=str(f.get("file", "")), line=f.get("line", 0),
                            severity=severity if severity in SEVERITY else "medium", summary=str(f["summary"]),
                            failure=str(f.get("failure", "")), evidence=str(f.get("evidence", ""))))
    receipts += [dict(family=f, ok=False, error=why, seconds=0, findings=0) for f, why in refused.items() if why]
    need(sum(r["ok"] for r in receipts) >= 2,
         "fewer than two reviews came back: " + "; ".join("%s: %s" % (r["family"], r.get("error")) for r in receipts if not r["ok"]))
    state.update(families=families, models=models, approved=approved)
    state["rounds"].append(dict(number=number, receipts=receipts, raw=raw, merged=False))
    save(run / "state.json", state)
    return dict(round=number, reviewers=receipts, findings=raw, next="group duplicates, then: review.py merge")


def merge(args):
    """The host groups duplicates. This makes sure nothing was lost or counted twice."""
    run, state = open_run(args.run)
    need(state["rounds"] and not state["rounds"][-1]["merged"], "nothing to merge")
    current = state["rounds"][-1]
    raw = {r["id"]: r for r in current["raw"]}
    groups = load(args.file)
    need(isinstance(groups, list), "the merge file must be a list")
    seen = [m for g in groups for m in g.get("members", [])]
    need(len(seen) == len(set(seen)), "a finding is in two groups")
    need(set(seen) == set(raw), "every finding needs a group. Missing: %s. Unknown: %s" % (
        sorted(set(raw) - set(seen)), sorted(set(seen) - set(raw))))
    known = {f["id"]: f for f in state["findings"]}
    fresh = []
    for g in groups:
        members = [raw[m] for m in g["members"]]
        need(members, "a group is empty")
        if g.get("same_as"):
            need(g["same_as"] in known, "unknown finding " + str(g["same_as"]))
            target = known[g["same_as"]]
        else:
            top = min(members, key=lambda m: SEVERITY[m["severity"]])
            target = dict(id="F%d" % (len(state["findings"]) + 1), round=current["number"], members=[], found_by=[],
                          file=g.get("file") or top["file"], line=g.get("line") or top["line"], severity=top["severity"],
                          summary=g.get("summary") or top["summary"], failure=g.get("failure") or top["failure"])
            state["findings"].append(target)
            fresh.append(target)
        target["members"] += [m["id"] for m in members]
        target["found_by"] = sorted(set(target["found_by"]) | {m["family"] for m in members})
    current["merged"] = True
    save(run / "state.json", state)
    return dict(findings=[brief(f) for f in fresh], **following(state))


def brief(f):
    return {k: f[k] for k in ("id", "severity", "file", "line", "summary", "found_by")}


def valid_quote(run, name, quote):
    """True when the exact text is in the named file of the frozen copy."""
    path = Path(os.path.realpath(run / "box" / str(name)))
    box = run / "box"
    if len(str(quote).strip()) < 8 or box not in path.parents or not path.is_file():
        return False
    return " ".join(str(quote).split()) in " ".join(path.read_text(errors="replace").split())


def check(args):
    run, state = open_run(args.run)
    need(state["rounds"] and state["rounds"][-1]["merged"], "merge the latest round first")
    ran = [r["family"] for r in state["rounds"][-1]["receipts"] if r["ok"]]
    jobs, asked = [], {}
    for family in ran:
        todo = [f for f in state["findings"]
                if family not in f["found_by"] and family not in state["checks"].get(f["id"], {})]
        if not todo:
            continue
        reason = isolated(family, run)
        need(not reason, "%s can no longer be contained: %s" % (family, reason))
        # Reviewers are not told who made a claim or how many agreed.
        claims = json.dumps([{k: f[k] for k in ("id", "file", "line", "summary", "failure")} for f in todo], indent=1)
        out = run / ("check-%d-%s" % (len(state["rounds"]), family))
        jobs.append((family, state["models"][family], template("check", claims=claims), out))
        asked[family] = {f["id"] for f in todo}
    failed = []
    for receipt in ask_all(jobs, run, args.minutes):
        family = receipt["family"]
        if not receipt["ok"]:
            failed.append("%s: %s" % (family, receipt["error"]))
            continue
        for v in receipt["answer"].get("verdicts", []):
            if not isinstance(v, dict) or v.get("id") not in asked[family]:
                continue
            verdict = v.get("verdict") if v.get("verdict") in ("upheld", "refuted", "unclear") else "unclear"
            quoted = valid_quote(run, v.get("file", ""), v.get("quote", ""))
            if verdict == "refuted" and not quoted:
                verdict = "unclear"
            state["checks"].setdefault(v["id"], {})[family] = dict(
                verdict=verdict, reason=str(v.get("reason", ""))[:600], file=str(v.get("file", "")),
                quote=str(v.get("quote", ""))[:300], quote_found=quoted)
    save(run / "state.json", state)
    return dict(checks=state["checks"], failed=failed, **following(state))


# ---------------------------------------------------------------- proof

TOOLCHAINS = [".nvm", ".bun/bin", ".bun/install", ".volta", ".asdf", ".local/share/mise", ".local/share/uv", ".pyenv",
              ".cargo/bin", ".cargo/registry", ".cargo/git", ".rustup", "go/pkg", ".deno/bin"]


def proof_profile(repo, work, links):
    allowed = " ".join("(subpath %s)" % sbpl(p) for p in [HOME / t for t in TOOLCHAINS] + [repo, *links, work])
    secret_files = r'(regex #"/(\.env[^/]*|\.npmrc|\.netrc|id\.json|[^/]*keypair[^/]*\.json|[^/]*\.(pem|key))$")'
    return "\n".join([
        "(version 1)", "(allow default)", "(deny network*)",
        '(allow network-bind (local unix-socket (subpath %s)))' % sbpl(work),
        '(allow network-inbound (local unix-socket (subpath %s)))' % sbpl(work),
        '(allow network-outbound (remote unix-socket (subpath %s)))' % sbpl(work),
        '(deny mach-lookup (global-name "com.apple.SecurityServer") (global-name "com.apple.securityd.xpc"))',
        '(deny file-read* (subpath %s) (subpath "/private/tmp") (subpath "/private/var/folders"))' % sbpl(HOME),
        "(allow file-read-metadata)", "(allow file-read* (literal %s) %s)" % (sbpl(HOME), allowed),
        "(deny file-read* (subpath %s) %s)" % (sbpl(repo / ".git"), secret_files),
        "(deny file-write*)",
        '(allow file-write* (subpath %s) (literal "/dev/null") (literal "/dev/tty") (literal "/dev/dtracehelper"))' % sbpl(work)])


def prove(args):
    """Run one new test twice in a throwaway copy: a control that must pass and a probe that must fail."""
    run, state = open_run(args.run)
    finding = next((f for f in state["findings"] if f["id"] == args.finding), None)
    need(finding, "unknown finding " + args.finding)
    need(sys.platform == "darwin", "tests can only be contained on macOS. Leave this finding as likely")
    spec = load(args.spec)
    need(set(spec) >= {"path", "test", "control", "probe", "expect", "requirement"}, "the spec is missing a field")
    for key in ("control", "probe"):
        need(isinstance(spec[key], list) and spec[key] and all(isinstance(x, str) for x in spec[key]), key + " must be a list of words")
    need(spec["control"] != spec["probe"], "control and probe must run different tests")
    need(len(str(spec["expect"])) >= 4, "expect must be text that only the right failure prints")
    source, quote = spec["requirement"].get("source", ""), spec["requirement"].get("quote", "")
    if source == "user":
        need(len(quote.strip()) >= 8 and " ".join(quote.split()) in " ".join(state["requirement"].split()),
             "that quote is not in what the user asked for")
    else:
        need(valid_quote(run, source, quote), "the quoted requirement is not in " + str(source))
        need(os.path.normpath(source) != os.path.normpath(spec["path"]), "the new test cannot be its own requirement")

    repo = Path(state["repo"])
    work = run / "p" / args.finding
    if work.exists():
        shutil.rmtree(work)
    work.parent.mkdir(exist_ok=True)
    copy = work / "c"
    work.mkdir()
    if subprocess.run(["cp", "-cR", str(run / "box"), str(copy)], capture_output=True).returncode:
        shutil.copytree(run / "box", copy, dirs_exist_ok=True)
    target = Path(os.path.realpath(copy / spec["path"]))
    need(copy in target.parents, "the test path leaves the copy")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(spec["test"])
    folder = Path(os.path.realpath(copy / spec.get("cwd", ".")))
    need((folder == copy or copy in folder.parents) and folder.is_dir(), "cwd leaves the copy")
    links, here = [], target.parent
    while True:
        installed = repo / here.relative_to(copy) / "node_modules"
        if installed.is_dir() and not (here / "node_modules").exists():
            (here / "node_modules").symlink_to(installed)
            links.append(Path(os.path.realpath(installed)))
        if here == copy:
            break
        here = here.parent
    for name in ("t", "h"):
        (work / name).mkdir()
    profile = run / "proof.sb"
    profile.write_text(proof_profile(repo, work, links))
    path = os.pathsep.join([str(p / ".bin") for p in links] + [os.environ.get("PATH", "/usr/bin:/bin")])
    env = dict(PATH=path, HOME=str(work / "h"), TMPDIR=str(work / "t"), CI="1", NO_COLOR="1", LANG="en_US.UTF-8")
    wrap = ["sandbox-exec", "-f", str(profile)]
    canary = run / "outside-canary.txt"
    canary.write_text("canary")
    need(quick(wrap + ["/bin/cat", str(target)], cwd=str(folder), env=env).returncode == 0
         and quick(wrap + ["/bin/cat", str(canary)], cwd=str(folder), env=env).returncode != 0,
         "the test sandbox did not start correctly. Leave this finding as likely")

    def once(command):
        try:
            done = subprocess.run(wrap + command, cwd=str(folder), env=env, stdin=subprocess.DEVNULL,
                                  stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=args.seconds)
            return done.returncode, done.stdout.decode(errors="replace")
        except subprocess.TimeoutExpired:
            return None, "no result after %d seconds" % args.seconds
        except OSError as error:
            return None, str(error)

    controls = [once(spec["control"]) for _ in range(2)]
    probes = [once(spec["probe"]) for _ in range(2)] if all(c == 0 for c, _ in controls) else []
    if not probes:
        result, why = "blocked", "the control did not pass, so the test setup is wrong"
    elif all(c == 0 for c, _ in probes):
        result, why = "not_reproduced", "the code already behaves as the test expects"
    elif all(c not in (0, None) and spec["expect"] in o for c, o in probes):
        result, why = "reproduced", "the control passed twice and the probe failed twice for the expected reason"
    else:
        result, why = "blocked", "the probe failed for another reason, or not every time"
    output = (probes or controls)[0][1]
    at = output.find(spec["expect"]) if result == "reproduced" else len(output)
    before = state["proofs"].get(args.finding, {})
    rejected = before.get("rejected", []) + [dict(by=f, reason=c["reason"]) for f, c in before.get("confirmed_by", {}).items()
                                             if c["required"] != "yes"]
    record = dict(rejected=rejected, result=result, why=why, control=spec["control"], probe=spec["probe"], cwd=spec.get("cwd", "."),
                  path=spec["path"], test=spec["test"], requirement=dict(source=source, quote=quote),
                  output=output[max(0, at - 700):at + 900], confirmed_by={})
    state["proofs"][args.finding] = record
    save(run / "state.json", state)
    tip = "have another model confirm the expectation: review.py confirm" if result == "reproduced" else "fix the test, or leave the finding as likely"
    return dict(finding=args.finding, result=result, why=why, output=record["output"], next=tip)


def confirm(args):
    """A model other than the test's author decides whether the expected value is really required."""
    run, state = open_run(args.run)
    proof = state["proofs"].get(args.finding)
    need(proof and proof["result"] == "reproduced", "there is no reproduced test for " + args.finding)
    finding = next(f for f in state["findings"] if f["id"] == args.finding)
    ran = [r["family"] for r in state["rounds"][-1]["receipts"] if r["ok"]]
    order = [f for f in ran if f != args.author]
    need(args.author in RECIPIENTS and order, "name the model that wrote the test with --author")
    # A model that rejected an earlier test must accept this one. Otherwise prefer one that did not report the finding.
    owed = [f for f in dict.fromkeys(r["by"] for r in proof.get("rejected", [])) if f not in proof["confirmed_by"]]
    need(owed or not proof["confirmed_by"], "this test was already judged. Fix the test if the objection is right")
    family = (owed or sorted(order, key=lambda f: f in finding["found_by"]))[0]
    reason = isolated(family, run)
    need(not reason, "%s can no longer be contained: %s" % (family, reason))
    prompt = template("confirm", claim=finding["summary"] + " " + finding["failure"], source=proof["requirement"]["source"],
                      quote=proof["requirement"]["quote"], output=proof["output"], test=proof["test"])
    receipt = ask(family, state["models"][family], run, prompt, run / ("confirm-" + args.finding), args.minutes)
    need(receipt["ok"], "%s: %s" % (family, receipt.get("error")))
    answer = receipt["answer"]
    required = answer.get("required") if answer.get("required") in ("yes", "no", "unclear") else "unclear"
    proof["confirmed_by"][family] = dict(required=required, reason=str(answer.get("reason", ""))[:600])
    save(run / "state.json", state)
    return dict(finding=args.finding, by=family, required=required, reason=proof["confirmed_by"][family]["reason"],
                status=status(state, finding))


def dismiss(args):
    run, state = open_run(args.run)
    finding = next((f for f in state["findings"] if f["id"] == args.finding), None)
    need(finding, "unknown finding " + args.finding)
    proof = state["proofs"].get(args.finding, {})
    refuted = [f for f, c in state["checks"].get(args.finding, {}).items() if c["verdict"] == "refuted"]
    disproved = proof.get("result") == "not_reproduced" or "no" in [c["required"] for c in proof.get("confirmed_by", {}).values()]
    need(status(state, finding) != "proven", "a proven finding cannot be dismissed")
    need(refuted or disproved, "no model refuted this and no test disproved it. Leave it as likely")
    need(len(finding["found_by"]) < 2 or disproved, "two models found this on their own. Only a test can dismiss it")
    need(valid_quote(run, args.file, args.quote), "that quote is not in " + args.file)
    state["dismissed"][args.finding] = dict(file=args.file, quote=args.quote, reason=args.reason, refuted_by=refuted)
    save(run / "state.json", state)
    return dict(finding=args.finding, status="dismissed")


# ---------------------------------------------------------------- report

def status(state, finding):
    proof = state["proofs"].get(finding["id"], {})
    votes = [c["required"] for c in proof.get("confirmed_by", {}).values()]
    owed = {r["by"] for r in proof.get("rejected", [])} - set(proof.get("confirmed_by", {}))
    if proof.get("result") == "reproduced" and votes and set(votes) == {"yes"} and not owed:
        return "proven"
    return "dismissed" if finding["id"] in state["dismissed"] else "likely"


def following(state):
    last = state["rounds"][-1]
    ran = [r["family"] for r in last["receipts"] if r["ok"]]
    unchecked = [f["id"] for f in state["findings"] for r in ran
                 if r not in f["found_by"] and r not in state["checks"].get(f["id"], {})]
    # A new problem calls for another round only when a second model supports it.
    supported = [f for f in state["findings"] if f["round"] == last["number"] and f["severity"] != "low" and
                 (len(f["found_by"]) > 1 or "upheld" in [c["verdict"] for c in state["checks"].get(f["id"], {}).values()])]
    settled = not unchecked and not supported
    if unchecked:
        tip = "check"
    elif not settled and last["number"] < MAX_ROUNDS:
        tip = "review again: round %d found new problems" % last["number"]
    else:
        tip = "prove what can be tested, then report"
    return dict(converged=settled, next=tip)


def report(args):
    run, state = open_run(args.run)
    need(state["rounds"] and state["rounds"][-1]["merged"], "merge the latest round first")
    rows = [dict(f, status=status(state, f)) for f in state["findings"]]
    out = []
    counts = {s: sum(r["status"] == s for r in rows) for s in ("proven", "likely", "dismissed")}
    out.append("# Review: %d proven, %d likely, %d dismissed" % (counts["proven"], counts["likely"], counts["dismissed"]))
    used = {f: [r for rd in state["rounds"] for r in rd["receipts"] if r["family"] == f] for f in state["families"]}
    out.append("\nModels: " + "; ".join("%s (%s)" % (f, r[-1].get("model", state["models"][f])) for f, r in used.items())
               + ". Rounds: %d. Snapshot: %s." % (len(state["rounds"]), state["snapshot"][:12]))
    gaps = ["%s did not finish round %d: %s." % (r["family"], rd["number"], r.get("error"))
            for rd in state["rounds"] for r in rd["receipts"] if not r["ok"]]
    gaps += ["%s was not reviewed: %s." % (u["file"], u["why"]) for u in state["unseen"]]
    step = following(state)
    if not step["converged"]:
        gaps.append("Some findings were not checked by every other model." if step["next"] == "check" else
                    "The last round still found new problems, so there may be more.")
    if gaps:
        out.append("\n**Not covered**\n" + "\n".join("- " + g for g in gaps))
    for name, title in (("proven", "Proven"), ("likely", "Likely"), ("dismissed", "Dismissed")):
        group = [r for r in rows if r["status"] == name]
        if not group:
            continue
        out.append("\n## " + title)
        group.sort(key=lambda r: (SEVERITY[r["severity"]], -len(r["found_by"])))
        for r in group:
            checks = state["checks"].get(r["id"], {})
            line = "found by " + ", ".join(r["found_by"])
            if checks:
                line += "; checked: " + ", ".join("%s %s" % (f, c["verdict"]) for f, c in sorted(checks.items()))
            out.append("\n### %s · %s · %s\n`%s:%s` (%s)\n\n%s" % (
                r["id"], r["severity"], r["summary"], r["file"], r["line"], line, r["failure"]))
            proof = state["proofs"].get(r["id"])
            if name == "dismissed":
                d = state["dismissed"][r["id"]]
                out.append("\nDismissed: %s (`%s`: `%s`)" % (d["reason"], d["file"], d["quote"]))
            elif proof:
                votes = "; ".join("%s says the expected value is required: %s" % (f, c["required"]) for f, c in proof["confirmed_by"].items())
                out.append("\nTest: %s, %s. Requirement (%s): \"%s\"%s" % (
                    proof["result"].replace("_", " "), proof["why"], proof["requirement"]["source"],
                    proof["requirement"]["quote"], ". " + votes if votes else ""))
                for old in proof.get("rejected", []):
                    out.append("\nAn earlier version of this test was rejected by %s: %s" % (old["by"], old["reason"]))
    text = "\n".join(out) + "\n"
    (run / "report.md").write_text(text)
    return text


def show(args):
    run, state = open_run(args.run)
    return dict(run=run.name, rounds=len(state["rounds"]), findings=[dict(brief(f), status=status(state, f)) for f in state["findings"]],
                **(following(state) if state["rounds"] and state["rounds"][-1]["merged"] else dict(next="review or merge")))


def clean(args):
    run, _ = open_run(args.run)
    shutil.rmtree(run)
    return dict(removed=run.name)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest="command", required=True)

    def command(name, action, run=True):
        sub = subs.add_parser(name)
        sub.set_defaults(action=action)
        if run:
            sub.add_argument("run")
        return sub

    p = command("prepare", prepare, run=False)
    p.add_argument("--repo", default=".")
    which = p.add_mutually_exclusive_group()
    which.add_argument("--base", help="review everything since this branch, plus uncommitted work")
    which.add_argument("--commit", help="review one commit")
    p.add_argument("--include", action="append", default=[], help="limit context to this path, repeatable")
    p.add_argument("--requirement", help="what the user said the change must do, in their words")
    p = command("review", review)
    p.add_argument("--families")
    p.add_argument("--approved", default="", help="companies the user agreed may receive the code")
    p.add_argument("--model", action="append", default=[])
    p.add_argument("--minutes", type=int, default=15)
    command("merge", merge).add_argument("file")
    command("check", check).add_argument("--minutes", type=int, default=12)
    p = command("prove", prove)
    p.add_argument("finding")
    p.add_argument("spec")
    p.add_argument("--seconds", type=int, default=120)
    p = command("confirm", confirm)
    p.add_argument("finding")
    p.add_argument("--author", required=True)
    p.add_argument("--minutes", type=int, default=8)
    p = command("dismiss", dismiss)
    p.add_argument("finding")
    for flag in ("--file", "--quote", "--reason"):
        p.add_argument(flag, required=True)
    command("report", report)
    command("status", show)
    command("clean", clean)
    args = parser.parse_args(argv)
    try:
        result = args.action(args)
    except Stop as stop:
        print(json.dumps(dict(stopped=str(stop))))
        return 2
    print(result if isinstance(result, str) else json.dumps(result, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
