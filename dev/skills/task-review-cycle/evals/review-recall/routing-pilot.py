#!/usr/bin/env python3
"""Collect fixture reviews for the routing pilots in isolated checkouts."""

import argparse
import concurrent.futures
import json
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPTS = HERE.parent.parent / "scripts"
FIXTURES = {
    "f02": "The version bump must update a skill version in an LF file and in a CRLF file.",
    "f07": "An exact transcript directory match must win over a populated fuzzy sibling.",
    "f08": "Both the commit and the push may print diagnostics, but launcher stdout must contain only JSON.",
}
DOCUMENT = """# Export operations

Export writes the selected records to the requested path.
On failure the command returns a nonzero exit code.
"""
COMMENT_CODE = """def export_count(records):
    # Return the number of records.
    return len(records)


# Append the supplied record to the collection.
def remember(records, record):
    records.append(record)
"""
SYNTHETIC = {
    "docs": ("EXPORT.md", DOCUMENT, "Document the guarantees for output path, failure status and dry-run preserving existing output."),
    "comments": ("export_count.py", COMMENT_CODE, "Return the number of records and append a record without changing the order of earlier records."),
}
CASES = (*FIXTURES, *SYNTHETIC)
SYNTHETIC_DATE = "2026-11-29T08:06:54+09:00"


def git(cwd, *args, env=None):
    return subprocess.check_output(["git", *args], cwd=cwd, env=env, text=True).strip()


def prepare(out):
    out.mkdir(mode=0o700, parents=True, exist_ok=True)
    repo = git(HERE, "rev-parse", "--show-toplevel")
    commits = dict(line.split("\t")[:2] for line in (HERE / "fixtures.tsv").read_text().splitlines()[1:])
    commit_env = dict(os.environ, GIT_AUTHOR_DATE=SYNTHETIC_DATE, GIT_COMMITTER_DATE=SYNTHETIC_DATE)
    for case in CASES:
        cwd = out / case / "checkout"
        cwd.mkdir(parents=True)
        git(cwd, "init", "-q", "-b", "bench")
        if case in FIXTURES:
            sha = git(repo, "rev-parse", commits[case])
            git(cwd, "fetch", "-q", "--depth=2", repo, sha)
            git(cwd, "checkout", "-q", "-b", "bench", "FETCH_HEAD")
            rule = FIXTURES[case]
        else:
            name, source, rule = SYNTHETIC[case]
            git(cwd, "-c", "user.name=Pilot", "-c", "user.email=pilot@example.invalid",
                "commit", "-q", "--allow-empty", "-m", "Initialize fixture", env=commit_env)
            (cwd / name).write_text(source, encoding="utf-8")
            git(cwd, "add", name)
            git(cwd, "-c", "user.name=Pilot", "-c", "user.email=pilot@example.invalid",
                "commit", "-q", "-m", "Add export fixture", env=commit_env)
        git(cwd, "branch", "base", "HEAD^")
        head = git(cwd, "rev-parse", "HEAD")
        base = git(cwd, "rev-parse", "base")
        git(cwd, "diff", "--check", "base...HEAD")
        (cwd.parent / "contract.md").write_text(
            f"**Scope:** {case} fixture\n**Acceptance criteria:**\n"
            f"- [ ] {rule}\n"
            "- [ ] The diff passes the whitespace check.\n"
            f"Lint/test evidence: HEAD {head}, git diff --check base...HEAD, exit 0 "
            "(whitespace criterion only).\n", encoding="utf-8")
        (cwd.parent / "refs.json").write_text(json.dumps({"base": base, "head": head}) + "\n")


def adapter(provider, executable, slot, raw):
    args = sys.argv[1:]
    if provider == "claude":
        if slot in {"focused", "confirmation"}:
            _, contract = args[-1].split("Sprint Contract:\n", 1)
            args[-1] = (
                "Grade the current branch diff against base against only the Sprint Contract below. "
                "Read the changed files and relevant context. Read root REVIEW.md once if present and "
                "apply its guidance within this scope. Use read-only git and file reads. Do not invoke "
                "any review skill, run tests or report unrelated code findings. Report each criterion "
                "the diff demonstrably fails as a JSON object with file, line, severity P0, confidence, "
                "problem, failure, fix and source contract. Grade execution-only criteria using "
                "supplied evidence only. Return only a JSON array, empty if none.\n\n" + contract
            )
        cmd = [executable, "--model", "sonnet", "--effort", "medium", *args]
    elif provider == "codex":
        cmd = [executable, "exec", "review", "--json", "-c", 'model_reasoning_effort="medium"', *args[1:]]
    else:
        root = Path.cwd()
        base = git(root, "rev-parse", "base")
        head = git(root, "rev-parse", "HEAD")
        diff = git(root, "diff", "--no-ext-diff", "--no-textconv", base, head, "--")
        _, scope = args[1].split("## What to flag", 1)
        args[1] = (
            f"Review the supplied patch between base {base} and head {head}. "
            "Use the supplied patch as source material. Do not call tools.\n\n"
            f"## What to flag{scope}\n\nAppendix: Git patch\n{diff}"
        )
        cmd = [executable, *[arg for arg in args if arg != "--dangerously-skip-permissions"],
               "--mode", "plan", "--sandbox", "--output-format", "json",
               "--settings", json.dumps({"permissions": {
                   "deny": ["command(*)", "write_file(*)", "mcp(*)", "read_url(*)", "execute_url(*)"],
               }, "useG1Credits": False})]
    result = subprocess.run(cmd, stdout=subprocess.PIPE, check=False)
    raw.write_bytes(result.stdout)
    if result.returncode:
        sys.stdout.buffer.write(result.stdout)
        return result.returncode
    if provider == "claude":
        sys.stdout.buffer.write(result.stdout)
    elif provider == "codex":
        for line in result.stdout.splitlines():
            event = json.loads(line)
            item = event.get("item", {})
            if event.get("type") == "item.completed" and item.get("type") == "agent_message":
                print(item["text"])
    else:
        envelope = json.loads(result.stdout)
        message = envelope.get("response")
        if envelope.get("status") == "SUCCESS" and not envelope.get("denied_actions") and message:
            print(message)
        else:
            print("Antigravity JSON has no review text", file=sys.stderr)
            return 1
    return 0


def review(case_dir, provider, slot):
    cwd = case_dir / "checkout"
    pinned = json.loads((case_dir / "refs.json").read_text(encoding="utf-8"))
    if git(cwd, "rev-parse", "HEAD", "base").splitlines() != [pinned["head"], pinned["base"]]:
        raise ValueError(f"{case_dir.name}: comparison refs changed")
    shim = case_dir / slot
    shim.mkdir(mode=0o700)
    real = shutil.which(provider)
    if not real:
        raise RuntimeError(f"{provider} not found")
    raw = shim / "provider.json"
    script = shim / provider
    script.symlink_to(Path(__file__).resolve())
    env = dict(os.environ, PATH=f"{shim}{os.pathsep}{os.environ['PATH']}",
               ROUTING_PILOT_ADAPTER=json.dumps([provider, real, slot, str(raw)]))
    contract = (case_dir / "contract.md").read_text(encoding="utf-8")
    args = {
        "claude": ["base", "--comments"] if slot == "comments" else ["base", "medium", contract],
        "codex": ["cli", "base"],
        "agy": ["base"],
    }[provider]
    start = time.monotonic()
    with (shim / "findings.txt").open("wb") as stdout, (shim / "stderr.txt").open("wb") as stderr:
        process = subprocess.Popen(
            ["bash", SCRIPTS / f"{provider}-review.sh", *args],
            cwd=cwd, env=env, stdout=stdout, stderr=stderr, start_new_session=True,
        )
        try:
            status = process.wait(timeout=600)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.wait()
            status = 124
            print(f"{case_dir.name}/{slot} timed out", file=sys.stderr)
    if status == 0 and provider == "claude":
        findings = json.loads((shim / "findings.txt").read_text(encoding="utf-8"))
        if not isinstance(findings, list):
            status = 1
    (shim / "call.json").write_text(
        json.dumps({"exit": status, "elapsed_seconds": round(time.monotonic() - start, 2)}) + "\n")
    return status


def run_case(out, case, provider, index, initial_panel):
    if provider != "claude":
        return [review(out / case, provider, provider)]
    pair = ("broad",)
    if not initial_panel:
        pair = ("focused", "broad") if index % 2 else ("broad", "focused")
    return [review(out / case, provider, slot) for slot in (*pair, "comments")]


def prepare_clean(out):
    original = out / "docs"
    repaired = out / "docs-repair"
    cwd = repaired / "checkout"
    git(out, "clone", "-q", "--no-local", str(original / "checkout"), str(cwd))
    git(cwd, "branch", "base", "origin/base")
    git(cwd, "remote", "remove", "origin")
    (cwd / "EXPORT.md").write_text(
        DOCUMENT + "A dry run preserves the existing output file.\n", encoding="utf-8")
    git(cwd, "add", "EXPORT.md")
    commit_env = dict(os.environ, GIT_AUTHOR_DATE=SYNTHETIC_DATE, GIT_COMMITTER_DATE=SYNTHETIC_DATE)
    git(cwd, "-c", "user.name=Pilot", "-c", "user.email=pilot@example.invalid",
        "commit", "-q", "-m", "Document dry-run behavior", env=commit_env)
    head = git(cwd, "rev-parse", "HEAD")
    base = git(cwd, "rev-parse", "base")
    git(cwd, "diff", "--check", "base...HEAD")
    contract = (original / "contract.md").read_text(encoding="utf-8")
    prior = git(original / "checkout", "rev-parse", "HEAD")
    (repaired / "contract.md").write_text(contract.replace(prior, head), encoding="utf-8")
    (repaired / "refs.json").write_text(json.dumps({"base": base, "head": head}) + "\n")
    return repaired


def main():
    if "ROUTING_PILOT_ADAPTER" in os.environ:
        provider, executable, slot, raw = json.loads(os.environ["ROUTING_PILOT_ADAPTER"])
        return adapter(provider, executable, slot, Path(raw))
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare", "prepare-clean", "claude", "codex", "agy", "confirm"))
    parser.add_argument("out", type=Path)
    parser.add_argument("cases", nargs="*", metavar="CASE", help=", ".join((*CASES, "docs-repair")))
    parser.add_argument("--initial-panel", action="store_true", help="Skip the focused Claude pass")
    args = parser.parse_args()
    action, out = args.action, args.out.resolve()
    if set(args.cases) - {*CASES, "docs-repair"}:
        parser.error("unknown case")
    if action == "prepare":
        prepare(out)
        return 0
    if action == "prepare-clean":
        prepare_clean(out)
        return 0
    if action == "confirm":
        return review(prepare_clean(out), "claude", "confirmation")
    cases = args.cases or CASES
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        jobs = [pool.submit(run_case, out, case, action, index, args.initial_panel) for index, case in enumerate(cases)]
        statuses = [status for job in jobs for status in job.result()]
        return int(any(statuses))


if __name__ == "__main__":
    sys.exit(main())
