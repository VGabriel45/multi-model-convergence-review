"""Reproduce a narrow behavioral claim. No source writes or patch commands."""
import hashlib
import json
import math
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile

WORKER = Path(__file__).resolve().with_name("worker.py")
FAMILIES = {"claude", "gpt", "grok", "gemini"}
CAP = 32768


class Blocked(Exception):
    pass


def need(condition, reason="invalid case"):
    if not condition:
        raise Blocked(reason)


def read_small(path):
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
        info = os.fstat(stream.fileno())
        need(stat.S_ISREG(info.st_mode) and info.st_size <= CAP, "need a small regular file")
        data = stream.read(CAP + 1)
        need(len(data) <= CAP)
        return data


def scalar(value):
    return (type(value) in (bool, float, int) and abs(value) <= 2**53-1
            and math.isfinite(value))


def same(a, b):
    """JavaScript Object.is for the supported finite numbers and booleans."""
    if type(a) is bool or type(b) is bool:
        return a is b
    return a == b and (a != 0 or math.copysign(1, a) == math.copysign(1, b))


def parse_integer(token):
    # JSON.parse("-0") preserves its sign. Python int("-0") does not.
    return -0.0 if token == "-0" else int(token)


def review_panel(case, requested):
    # The coordinator supplies the original request independently of case data.
    need(2 <= len(requested) <= len(FAMILIES)
         and len(set(requested)) == len(requested) and set(requested) <= FAMILIES,
         "need two to four distinct requested families")
    need(type(case["panel"]) is list,
         "missing or invalid case panel")
    need(len(case["panel"]) == len(requested) and set(case["panel"]) == set(requested),
         "case panel differs from original request")
    need(case["author"] in FAMILIES, "identify the author family")
    reviews = case["reviews"]
    need(type(reviews) is list and 2 <= len(reviews) <= len(FAMILIES),
         "need at least two independent model families")
    families = [row["family"] for row in reviews]
    need(len(requested) == len(reviews)
         and len(set(families)) == len(reviews)
         and set(requested) == set(families) <= FAMILIES,
         "need one review from each requested family")
    roles = {r["decision"] for r in reviews}
    need({"propose", "challenge"} <= roles <= {"propose", "challenge", "review"}
         and all(r["revision"] == case["revision"] for r in reviews),
         "need a proposal and independent challenge on this revision")
    return families


def invoke(source, name, args):
    packet = json.dumps([source, name, args], ensure_ascii=False).encode()
    need(len(packet) <= 64000)
    with tempfile.TemporaryDirectory() as cwd:
        result = subprocess.run(
            [sys.executable, "-IB", str(WORKER), "--isolated"],
            input=packet, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            timeout=3, env={}, cwd=cwd, close_fds=True)
    need(result.returncode != 3, "macOS isolation unavailable")
    need(result.returncode != 5, "need a standalone named function")
    need(result.returncode == 0, "need supported runtime or smaller synchronous fixture")
    value = json.loads(result.stdout)
    need(scalar(value))
    return value


def check(source_path, case, requested):
    need("panel" in case, "missing case panel")
    need(set(case) == {"panel", "revision", "author", "reviews", "function", "control", "probe"})
    families = review_panel(case, requested)
    raw = read_small(source_path)
    digest = hashlib.sha256(raw).hexdigest()
    need(digest == case["revision"], "source changed, repeat review")
    name = case["function"]
    need(re.fullmatch(r"[a-zA-Z_$][a-zA-Z0-9_$]{0,80}", name))
    source = raw.decode("utf8")
    control, probe = case["control"], case["probe"]
    for row in (control, probe):
        need(set(row) == {"args", "expected"} and scalar(row["expected"]))
        need(type(row["args"]) is list and len(row["args"]) <= 32 and
             all(scalar(x) for x in row["args"]))
    left, right = control["args"], probe["args"]
    need(len(left) != len(right) or any(not same(a, b) for a, b in zip(left, right)),
         "need distinct inputs")
    evidence = {}
    for label, row in (("control", control), ("probe", probe)):
        runs = [invoke(source, name, row["args"]) for _ in range(3)]
        need(all(same(v, runs[0]) for v in runs), "inconsistent results")
        evidence[label] = dict(row, observed=runs)
        if label == "control":
            need(same(runs[0], row["expected"]), "control failed, check the fixture")
    need(raw == read_small(source_path), "source changed, repeat review")
    status = "not_reproduced" if same(runs[0], probe["expected"]) else "reproduced"
    return dict(status=status, revision=digest, families=families, evidence=evidence)


def main(argv):
    try:
        if len(argv) == 2 and argv[0] == "snapshot":
            print(hashlib.sha256(read_small(argv[1])).hexdigest())
            return 0
        need(len(argv) == 5 and argv[0] == "check" and argv[3] == "--panel",
             "use snapshot FILE or check FILE CASE --panel FAMILY,FAMILY,...")
        requested = argv[4].split(",")
        report = check(argv[1], json.loads(read_small(argv[2]), parse_int=parse_integer),
                       requested)
    except Blocked as exc:
        report = dict(status="blocked", reason=str(exc))
    except Exception:
        report = dict(status="blocked", reason="check input, timeout or runtime availability")
    print(json.dumps(report, allow_nan=False))
    return 2 if report["status"] == "blocked" else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
