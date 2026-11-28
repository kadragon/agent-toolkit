#!/usr/bin/env python3
"""Run and measure the optional Antigravity Sonnet regression-test review."""

import argparse
import json
import os
import shlex
import subprocess
import sys
import time
import uuid
from pathlib import Path
from tempfile import NamedTemporaryFile

MODEL = "claude-sonnet-5-5-medium"
WINDOWS = {"3p-weekly": "weekly", "3p-5h": "5h"}
QUOTA_TIMEOUT = 30
REVIEW_TIMEOUT = 900
SHUTDOWN_GRACE = 10
CANDIDATE_FIELDS = ("code", "coverage", "setup", "expected")
OUTCOMES = {"duplicate", "dismissed", "actionable", "adopted"}


def git(*args):
    return subprocess.check_output(["git", *args], encoding="utf-8").strip()


def agy(prompt, timeout, *options):
    return subprocess.run(
        ["agy", "-p", prompt, "--output-format", "json", "--print-timeout", f"{timeout}s", *options],
        stdin=subprocess.DEVNULL, capture_output=True, encoding="utf-8",
        timeout=timeout + SHUTDOWN_GRACE,
        env={**os.environ, "NO_COLOR": "1", "TERM": "dumb"},
    )


def quota_status(result):
    if result.returncode:
        return "quota-unavailable"
    try:
        data = json.loads(result.stdout)
        command = data["command"]
        if data["status"] != "SUCCESS" or command["name"] != "usage":
            return "quota-unavailable"
        remaining = {}
        for group in command["data"]["groups"]:
            for bucket in group["buckets"]:
                key = bucket["id"]
                if key not in WINDOWS:
                    continue
                value = bucket["remaining_fraction"]
                if key in remaining or bucket["window"] != WINDOWS[key]:
                    return "quota-unavailable"
                if type(value) not in (int, float) or not 0 <= value <= 1:
                    return "quota-unavailable"
                remaining[key] = value
        if remaining.keys() == WINDOWS.keys():
            return "available" if all(remaining.values()) else "quota-exhausted"
    except (KeyError, TypeError, ValueError):
        pass
    return "quota-unavailable"


def review_commands(root, head, merge_base):
    at_repo = f"git --no-pager -C {shlex.quote(str(root))}"
    diff = f"{at_repo} diff --no-ext-diff --no-textconv {merge_base} {head} --"
    grep = f"{at_repo} grep -n -F -e"
    show = f"{at_repo} show --no-ext-diff --no-textconv"
    return diff, grep, show


def review_prompt(base, head, merge_base, diff, grep, show):
    return f"""Find up to three distinct missing regression tests for the behavior changed by this diff.
The reviewed base is {base}, the reviewed head is {head}, and their merge base is {merge_base}.
Read the changed behavior using `{diff}`.
Find relevant existing tests, including unchanged tests, using `{grep} '<symbol>' {head} --`
and `{show} {head}:<path>`. Read prior behavior at {base} when relevant.
Use these command forms with the immutable revisions. Do not edit files or run any tests.

Report only cases where the existing tests could all pass despite a concrete user-visible
regression. Prioritize compatibility, error recovery, and caller-visible defaults when warranted.
Return a JSON array with up to three objects. Each object has four nonempty string fields:
"code" (the relevant code path and line), "coverage" (relevant test path and line and what
it misses, or the evidence that no test covers it), "setup" (specific input or state),
and "expected" (the observable result). Return [] if there are no grounded gaps.
"""


def parse_candidates(response):
    response = response.strip()
    lines = response.splitlines()
    if len(lines) >= 2 and lines[0].lower() in {"```", "```json"} and lines[-1] == "```":
        response = "\n".join(lines[1:-1])
    items = json.loads(response)
    if not isinstance(items, list) or len(items) > 3:
        raise ValueError("expected a list of at most three candidates")
    candidates = []
    for item in items:
        if not isinstance(item, dict) or not all(
            isinstance(item.get(field), str) and item[field].strip() for field in CANDIDATE_FIELDS
        ):
            raise ValueError("candidate is missing code, coverage, setup, or expected result")
        candidate = {field: item[field].strip() for field in CANDIDATE_FIELDS}
        if candidate not in candidates:
            candidates.append(candidate)
    return candidates


def write_record(path, record):
    with NamedTemporaryFile(dir=path.parent, mode="w", encoding="utf-8", delete=False) as output:
        temporary = Path(output.name)
        json.dump(record, output, ensure_ascii=False)
        output.write("\n")
    try:
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def read_record(path):
    return json.loads(path.read_text(encoding="utf-8"))


def launch(directory, marker, base_ref, head_ref):
    base, head = (git("rev-parse", "--verify", "--end-of-options", f"{ref}^{{commit}}")
                  for ref in (base_ref, head_ref))
    merge_base = git("merge-base", base, head)
    if not git("diff", "--name-only", merge_base, head, "--"):
        return {"status": "no-changes"}
    run_id = uuid.uuid4().hex
    directory.mkdir(mode=0o700, exist_ok=True)
    try:
        with marker.open("x", encoding="utf-8") as output:
            output.write(run_id)
    except FileExistsError:
        return {"status": "already-attempted"}

    path = directory / f"{run_id}.json"
    started = time.time()
    record = {"base": base, "head": head, "model": MODEL, "eligible": False,
              "started_at": started, "deadline": started + QUOTA_TIMEOUT + SHUTDOWN_GRACE,
              "status": "pending"}
    write_record(path, record)
    try:
        quota = quota_status(agy("/usage", QUOTA_TIMEOUT))
    except (OSError, UnicodeError, subprocess.TimeoutExpired):
        quota = "quota-unavailable"
    if quota != "available":
        record["status"] = quota
    else:
        eligible_at = time.time()
        record.update(eligible=True, eligible_at=eligible_at,
                      deadline=eligible_at + REVIEW_TIMEOUT + SHUTDOWN_GRACE)
        write_record(path, record)
        try:
            root = Path(git("rev-parse", "--show-toplevel"))
            commands = review_commands(root, head, merge_base)
            settings = json.dumps({"permissions": {
                "allow": [f"command({command})" for command in commands],
                "deny": ["write_file(*)", "mcp(*)", "read_url(*)", "execute_url(*)"],
            }, "useG1Credits": False})
            result = agy(review_prompt(base, head, merge_base, *commands), REVIEW_TIMEOUT, "--model", MODEL,
                         "--mode", "plan", "--sandbox", "--add-dir", str(root),
                         "--settings", settings)
            envelope = json.loads(result.stdout) if result.returncode == 0 else {}
            if envelope.get("status") != "SUCCESS" or envelope.get("denied_actions"):
                raise ValueError("review did not complete")
            record["candidates"] = parse_candidates(envelope["response"])
            record["status"] = "ok"
        except (OSError, ValueError, KeyError, TypeError, AttributeError, subprocess.TimeoutExpired):
            record["status"] = "review-failed"
    write_record(path, record)
    return {"status": record["status"], "path": str(path)}


def run_status(record):
    if record["status"] == "pending" and time.time() > record["deadline"]:
        return "interrupted"
    return record["status"]


def collect(path):
    record = read_record(path)
    status = run_status(record)
    if record["head"] != git("rev-parse", "HEAD"):
        if status == "ok" and record["candidates"] and "outcomes" not in record:
            path.with_suffix(".stale").touch()
        return {"status": "stale", "head": record["head"]}
    return {**record, "path": str(path)} if status == "ok" else {"status": status}


def record_outcomes(path):
    record = collect(path)
    if record["status"] != "ok":
        return record
    outcomes = json.load(sys.stdin)
    candidates = record["candidates"]
    if not isinstance(outcomes, list) or len(outcomes) != len(candidates):
        raise ValueError("record one disposition per candidate, in candidate order")
    for row in outcomes:
        if not isinstance(row, dict) or row.get("outcome") not in OUTCOMES:
            raise ValueError("use duplicate, dismissed, actionable, or adopted")
        fields = ("test", "fails_without_fix", "passes_with_fix") if row["outcome"] == "adopted" else ("reason",)
        if not all(isinstance(row.get(field), str) and row[field].strip() for field in fields):
            raise ValueError("disposition is missing its reason or adoption evidence")
    record.pop("path")
    record["outcomes"] = outcomes
    write_record(path, record)
    return {"status": "recorded", "path": str(path)}


def pilot_report(directory):
    eligible = [(path, record) for path in directory.glob("*.json") if (record := read_record(path))["eligible"]]
    sample = sorted(eligible, key=lambda entry: entry[1]["eligible_at"])[:5]
    outcomes = [row["outcome"] for _, record in sample for row in record.get("outcomes", [])]
    reviews = []
    for path, record in sample:
        status = run_status(record)
        if "outcomes" not in record and path.with_suffix(".stale").exists():
            status = "stale"
        reviews.append({
            "head": record["head"],
            "status": status,
            "adjudicated": "outcomes" in record or (status != "pending" and not record.get("candidates")),
        })
    return {
        "eligible_reviews": len(sample),
        "new_actionable_gaps": outcomes.count("actionable") + outcomes.count("adopted"),
        "adopted_regression_tests": outcomes.count("adopted"),
        "reviews": reviews,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("launch", "collect", "record", "report"))
    parser.add_argument("--contract", type=Path)
    parser.add_argument("--base")
    parser.add_argument("--head")
    parser.add_argument("--agy-allowed", action="store_true")
    args = parser.parse_args()
    try:
        result = execute(args)
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        print(f"Sonnet test-gap advisory unavailable: {error}", file=sys.stderr)
        result = {"status": "unavailable"}
    print(json.dumps(result, ensure_ascii=False))


def execute(args):
    if args.action == "launch":
        if os.environ.get("AGY_TEST_GAPS") != "1":
            return {"status": "disabled"}
        if not args.agy_allowed:
            return {"status": "policy-excluded"}
    directory = Path(git("rev-parse", "--git-common-dir")).resolve() / "agy-test-gaps"
    if args.action == "report":
        return pilot_report(directory)
    if args.contract is None or not args.contract.is_file():
        return {"status": "no-contract"}
    marker = args.contract.parent / "agy-test-gaps.run"
    if args.action == "launch":
        if not args.base or not args.head:
            raise ValueError("launch requires --base and --head")
        return launch(directory, marker, args.base, args.head)
    run_id = marker.read_text(encoding="utf-8") if marker.exists() else ""
    if not run_id:
        return {"status": "no-run"}
    path = directory / f"{uuid.UUID(hex=run_id).hex}.json"
    if not path.exists():
        deadline = marker.stat().st_mtime + QUOTA_TIMEOUT + SHUTDOWN_GRACE
        return {"status": "interrupted" if time.time() > deadline else "pending"}
    return collect(path) if args.action == "collect" else record_outcomes(path)


if __name__ == "__main__":
    main()
