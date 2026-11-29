#!/usr/bin/env python3
"""Regression tests for claude-review.sh's prompt assembly and output contract.

This script is the Claude review slot for every runtime, called in the foreground under a Bash
timeout. It replaced an in-process Agent spawn that had no timeout of its own, so a hung inner
run — or one whose completion notification was lost (upstream claude-code #49150, #58637,
#68117) — stalled the review cycle with no bound.

The case that earns this file is the Sprint Contract argument. The prompt is built in an
UNQUOTED heredoc, which expands `$` and backticks; a contract legitimately carries both (a
lint/test command, a shell snippet inside an acceptance criterion), so appending it there would
execute the contract's `$(...)` in this shell. The contract must be concatenated by parameter
expansion instead. `case_contract_is_not_executed` is the red-capable proof of that: move the
append back inside the heredoc and it fails.

`case_script_parses` guards a second trap found the same way. The prompt used to be read as
`PROMPT=$(cat <<EOF ...)`, and inside a command substitution bash 3.2 scans the heredoc body for
quotes instead of taking it literally — the apostrophes in it (run's, branch's) opened a quote
that swallowed the rest of the file, so the script exited 127 running its own comments as
commands. That was already true before this slot became the primary review path; it never showed
because bash 5 on the CI runner parses it correctly. The body is now read with `read -r -d ''`.

Also covered: the contract section is absent when no contract is passed, effort reaches the
prompt, a clean array passes through, an array wrapped in prose is recovered, unparseable output
becomes the `code_review_slot` sentinel rather than a silent `[]`, and a missing `claude` CLI
exits non-zero.

The `claude` CLI is stubbed on PATH by a POSIX shebang script, so these cases are skipped on
Windows; CI runs them on ubuntu.

Run: python3 dev/skills/task-review-cycle/scripts/test_claude_review.py
"""

import json
import os
import runpy
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent / "claude-review.sh"

PASS = "\033[92mPASS\033[0m"
FAIL = "\033[91mFAIL\033[0m"
_results = []

STUB = """#!/usr/bin/env python3
import os, sys
with open(os.environ["CLAUDE_STUB_CAPTURE"], "w") as fh:
    fh.write(sys.argv[-1])
sys.stdout.write(os.environ.get("CLAUDE_STUB_STDOUT", ""))
sys.exit(int(os.environ.get("CLAUDE_STUB_EXIT", "0")))
"""


def check(name, condition, detail=""):
    label = PASS if condition else FAIL
    print(f"  {label}  {name}" + (f"\n       {detail}" if detail and not condition else ""))
    _results.append(condition)


def envelope(result_text):
    """The `--output-format json` wrapper the script reads `.result` out of."""
    return json.dumps({"result": result_text})


def run(tmp, args, stdout="", exit_code=0, with_cli=True):
    """Run claude-review.sh with a stubbed `claude`. Returns (completed_process, prompt_seen)."""
    bin_dir = tmp / "bin"
    bin_dir.mkdir(exist_ok=True)
    capture = tmp / "prompt.txt"
    capture.unlink(missing_ok=True)

    if with_cli:
        stub = bin_dir / "claude"
        stub.write_text(STUB)
        stub.chmod(0o755)

    env = {
        **os.environ,
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        "CLAUDE_STUB_CAPTURE": str(capture),
        "CLAUDE_STUB_STDOUT": stdout,
        "CLAUDE_STUB_EXIT": str(exit_code),
    }
    proc = subprocess.run(
        ["bash", str(SCRIPT), *args],
        capture_output=True,
        text=True,
        cwd=tmp,
        env=env,
        timeout=60,
    )
    prompt = capture.read_text() if capture.exists() else ""
    return proc, prompt


CONTRACT = """**Tag:** [FIX]
**Acceptance criteria:**
- [ ] `pytest -q` exits 0
**Lint/test command:** make test"""


def case_script_parses(_tmp):
    """The contract append sits after a heredoc whose body contains backticks.

    bash 3.2 mis-tracks quoting from there on, so an apostrophe or a backtick in the appended
    block rejects the WHOLE file — on macOS only, while bash 5 on the CI runner stays green.
    This case caught exactly that during development; on a bash 5 runner it degrades to a plain
    syntax check, which is still worth having.
    """
    print("\ncase: the script parses (bash 3.2 quoting-state trap)")
    proc = subprocess.run(["bash", "-n", str(SCRIPT)], capture_output=True, text=True, timeout=60)
    check("bash -n exits 0", proc.returncode == 0, proc.stderr)


def case_no_contract_omits_grading(tmp):
    print("\ncase: two args -> no contract section in the prompt")
    _, prompt = run(tmp, ["main", ""], stdout=envelope("[]"))
    check("prompt was captured", bool(prompt))
    check("no Sprint Contract heading", "Sprint Contract:" not in prompt)
    check('no contract source rule', '"source":"contract"' not in prompt)


def case_contract_reaches_prompt(tmp):
    print("\ncase: third arg -> contract graded, verbatim, read-only")
    _, prompt = run(tmp, ["main", "", CONTRACT], stdout=envelope("[]"))
    check("contract text appears verbatim", CONTRACT in prompt, prompt[-400:])
    check('contract findings tagged', '"source":"contract"' in prompt)
    check("P0 severity stated", "severity P0" in prompt)
    # The prompt is hard-wrapped, so match against a whitespace-collapsed copy.
    flat = " ".join(prompt.split())
    check(
        "lint/test command explicitly not run here",
        "Do NOT run the lint/test command named in the contract" in flat,
        prompt[-400:],
    )
    check("read-only reason given", "this session is read-only" in flat, prompt[-400:])
    # A read-only reviewer can never gather evidence for "pytest exits 0". Grading its absence as
    # P0 would make every contract with an execution-based criterion unmergeable, since Step 4
    # refuses to merge on an open contract finding.
    check(
        "execution-based criteria are graded against supplied evidence",
        "Lint/test evidence" in flat,
        prompt[-500:],
    )
    check(
        "absence of a run is never itself a finding",
        "Never report a criterion as unmet merely because this session could not run it" in flat,
        prompt[-500:],
    )


def case_contract_is_not_executed(tmp):
    """The heredoc is unquoted; a contract must never be interpolated into it."""
    print("\ncase: contract containing $(...) and backticks is inert")
    marker_a = tmp / "pwned-dollar"
    marker_b = tmp / "pwned-backtick"
    hostile = (
        "**Lint/test command:** $(touch " + str(marker_a) + ")\n"
        "- [ ] backtick form `touch " + str(marker_b) + "` stays literal\n"
        "- [ ] a bare $VAR and $HOME survive unexpanded"
    )
    _, prompt = run(tmp, ["main", "", hostile], stdout=envelope("[]"))
    check("$(...) did not execute", not marker_a.exists())
    check("backticks did not execute", not marker_b.exists())
    check("$(...) reached the prompt literally", "$(touch " + str(marker_a) + ")" in prompt)
    check("backtick text reached the prompt literally", "`touch " + str(marker_b) + "`" in prompt)
    check("$HOME was not expanded", "$HOME" in prompt)


def case_blocking_scope_and_failure_field(tmp):
    """Require failure evidence for blocking and pre-existing bugs.

    consolidation-guide.md keys off both: P2/P3 never gate a merge, and a code-review finding
    with an empty failure field is folded into the low-confidence note.
    """
    print("\ncase: prompt covers actionable defects and requires a failure field")
    _, prompt = run(tmp, ["main", ""], stdout=envelope("[]"))
    flat = " ".join(prompt.split())
    check("scoped to actionable defects and touched pre-existing bugs",
          "actionable defects introduced or worsened by the diff and concrete pre-existing bugs" in flat)
    check("schema accepts introduced P2 and P3", '"severity":"P0"|"P1"|"P2"|"P3"|"pre_existing",' in flat)
    check("introduced P2 stays in the PR", "introduced P2 as in-PR fixes or advisory PR comments without issue filing" in flat)
    check("concrete P3 asks for exposure evidence",
          "For concrete P3 defects, name the everyday path or cite evidence from real use" in flat)
    check("pre-existing edge cases without exposure stay in PR comments",
          "everyday path with its failing condition or cite reproduction evidence from real use" in flat
          and "With neither, treat the bug as a PR comment only." in flat)
    check("pre-existing findings include their priority", '"priority":"P0"|"P1"|"P2"|"P3"' in flat)
    check("schema carries a failure field", '"failure":"' in flat, prompt[:800])
    check("failure is defined as a concrete demonstration", "how to show it fails" in flat, prompt[:800])
    check("passthrough never drops a blocking finding", "never re-rank, re-judge, merge, summarize or drop a blocking finding" in flat, prompt[:1600])
    check("passthrough includes actionable P2 and P3", "Include actionable P2 and P3 findings as well." in flat)
    check("regular review excludes comment rules", '"source":"comments"' not in prompt and "## Keep list" not in prompt)


def case_comment_rules_reach_prompt(tmp):
    """The comments axis is appended from references/comment-rules.md verbatim, backticks inert."""
    print("\ncase: comment rules appended verbatim with their own source tag")
    rules = (SCRIPT.parent.parent / "references" / "comment-rules.md").read_text()
    _, prompt = run(tmp, ["main", "--comments"], stdout=envelope("[]"))
    check("rules text appears verbatim", rules in prompt, prompt[-400:])
    check('comment findings tagged', '"source":"comments"' in prompt)
    check("comment mode excludes blocking and contract grading", 'Skill "code-review"' not in prompt and
          "Sprint Contract:" not in prompt and "All these findings are advisory" in prompt)


def case_comments_routes_committed_diffs(tmp):
    print("\ncase: skip comments only for a committed Markdown-only diff")
    repo = tmp / "comment-routes"
    repo.mkdir()

    def git(*args):
        subprocess.run(
            ["git", "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
             "-c", "core.hooksPath=/dev/null", "-c", "commit.gpgsign=false", *args],
            cwd=repo, check=True, timeout=60,
        )

    pilot = SCRIPT.parent.parent / "evals" / "review-recall" / "routing-pilot.py"
    fixtures = runpy.run_path(str(pilot))["SYNTHETIC"]
    git("init", "-q")
    git("commit", "-q", "--allow-empty", "-m", "Base")
    git("branch", "base")

    def commit_fixture(case):
        name, contents, _ = fixtures[case]
        (repo / name).write_text(contents, encoding="utf-8")
        git("add", "--", name)
        git("commit", "-qm", case)

    def check_comments_run(label, base="base"):
        proc, prompt = run(repo, [base, "--comments"], stdout=envelope("[]"))
        check(label, proc.returncode == 0 and proc.stdout.strip() == "[]" and
              '"source":"comments"' in prompt, proc.stdout + proc.stderr)

    check_comments_run("empty diff keeps the pass")
    commit_fixture("docs")
    git("branch", "docs")
    (repo / "uncommitted.py").write_text("# Working-tree input is outside the committed diff.\n")
    git("add", "uncommitted.py")
    proc, prompt = run(repo, ["base", "--comments"], stdout=envelope("[]"))
    check("prose-only diff keeps the findings array and reports an advisory skip without calling Claude",
          proc.returncode == 0 and proc.stdout.strip() == "[]" and proc.stderr.strip() ==
          '{"comments_review":"skipped","reason":"prose-only committed diff"}' and not prompt,
          proc.stdout + proc.stderr)
    git("rm", "-qf", "--", "uncommitted.py")
    proc, prompt = run(repo, ["base", "", CONTRACT], stdout=envelope("[]"))
    check("primary review still invokes code and contract grading on prose-only diffs",
          proc.returncode == 0 and 'Skill "code-review"' in prompt and CONTRACT in prompt)
    check_comments_run("unresolvable base keeps the pass", "missing-ref")

    commit_fixture("comments")
    check_comments_run("pilot prose and comment-impact fixtures together keep the pass")
    check_comments_run("pilot comment-impact fixture alone keeps the pass", "docs")

    (repo / "Makefile").write_text("# An extensionless path cannot be classified as prose.\n")
    git("add", "Makefile")
    git("commit", "-qm", "Unknown path")
    check_comments_run("unknown path keeps the pass", "HEAD^")

    (repo / "link.md").symlink_to("Makefile")
    git("add", "link.md")
    git("commit", "-qm", "Non-regular Markdown path")
    check_comments_run("Markdown symlink keeps the pass", "HEAD^")

    git("mv", "export_count.py", "export_count.md")
    git("commit", "-qm", "Rename source to Markdown")
    check_comments_run("rename across source and Markdown keeps the pass", "HEAD^")

    name = "notes.py\ncontinued.md"
    (repo / name).write_text("# Notes\n", encoding="utf-8")
    git("add", "--", name)
    git("commit", "-qm", "Add Markdown with a newline in the path")
    proc, prompt = run(repo, ["HEAD^", "--comments"], stdout=envelope("[]"))
    check("NUL-delimited parsing handles a Markdown path containing a newline",
          proc.returncode == 0 and '"comments_review":"skipped"' in proc.stderr and not prompt)

    (repo / "binary.md").write_bytes(b"\x00\x01\x02")
    git("add", "binary.md")
    git("commit", "-qm", "Add binary with a Markdown extension")
    check_comments_run("binary Markdown path keeps the pass", "HEAD^")


def case_repo_guidance_is_loaded_once(tmp):
    print("\ncase: let the built-in load REVIEW.md first")
    subprocess.run(["git", "init", "-q", str(tmp)], check=True)
    nested = tmp / "nested"
    nested.mkdir()
    rules = "Only the root rules apply."
    (tmp / "REVIEW.md").write_text(rules, encoding="utf-8")
    (nested / "REVIEW.md").write_text("NESTED RULES", encoding="utf-8")
    _, prompt = run(nested, ["main"], stdout=envelope("[]"))
    check("wrapper does not append either file", rules not in prompt and "NESTED RULES" not in prompt)
    check("prompt prefers the built-in root guidance", "local skill can read repository-root REVIEW.md" in prompt)
    check("missing native guidance is read once", "read it once and apply its failure criteria" in prompt)
    check("already loaded guidance is not fetched again", "Do not reload guidance the skill already read" in prompt)


def case_missing_comment_rules_exits_nonzero(tmp):
    print("\ncase: script copied without its references -> non-zero, never a rule-less review")
    lone = tmp / "lone" / "scripts"
    lone.mkdir(parents=True, exist_ok=True)
    shutil.copy(SCRIPT, lone / SCRIPT.name)
    bin_dir = tmp / "bin"
    bin_dir.mkdir(exist_ok=True)
    stub = bin_dir / "claude"
    stub.write_text(STUB)
    stub.chmod(0o755)
    proc = subprocess.run(
        ["bash", str(lone / SCRIPT.name), "main", "--comments"],
        capture_output=True,
        text=True,
        cwd=tmp,
        env={**os.environ, "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
             "CLAUDE_STUB_CAPTURE": str(tmp / "unused.txt")},
        timeout=60,
    )
    check("non-zero exit", proc.returncode != 0)
    check("names the missing rules", "comment rules not found" in proc.stderr, proc.stderr)


def case_bare_name_from_own_folder(tmp):
    """`bash claude-review.sh` has no `/` in BASH_SOURCE, so `%/*` would strip nothing."""
    print("\ncase: run by bare name from its own folder -> rules still found")
    rules = (SCRIPT.parent.parent / "references" / "comment-rules.md").read_text()
    bin_dir = tmp / "bin"
    bin_dir.mkdir(exist_ok=True)
    stub = bin_dir / "claude"
    stub.write_text(STUB)
    stub.chmod(0o755)
    capture = tmp / "bare.txt"
    proc = subprocess.run(
        ["bash", SCRIPT.name, "main", "--comments"],
        capture_output=True,
        text=True,
        cwd=SCRIPT.parent,
        env={**os.environ, "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
             "CLAUDE_STUB_CAPTURE": str(capture), "CLAUDE_STUB_STDOUT": envelope("[]")},
        timeout=60,
    )
    check("exit 0", proc.returncode == 0, proc.stderr)
    check("rules reach the prompt", capture.exists() and rules in capture.read_text())


def case_effort_reaches_prompt(tmp):
    print("\ncase: effort arg lands in the skill args, not the skill name")
    _, prompt = run(tmp, ["main", "high"], stdout=envelope("[]"))
    check('effort passed as args', 'with args "high"' in prompt, prompt[:400])
    check("skill name unchanged", 'Skill "code-review"' in prompt)


def case_array_passthrough(tmp):
    print("\ncase: a clean array is emitted as-is")
    findings = '[{"file":"a.py","line":1,"severity":"P2","confidence":80,' \
               '"problem":"x","fix":"y","source":"code-review"}]'
    proc, _ = run(tmp, ["main", ""], stdout=envelope(findings))
    check("exit 0", proc.returncode == 0, proc.stderr)
    check("stdout is the array", json.loads(proc.stdout) == json.loads(findings), proc.stdout)


def case_empty_array_passthrough(tmp):
    print("\ncase: [] survives as a real 'reviewed, found nothing'")
    proc, _ = run(tmp, ["main", ""], stdout=envelope("[]"))
    check("exit 0", proc.returncode == 0, proc.stderr)
    check("stdout is []", json.loads(proc.stdout) == [], proc.stdout)


def case_prose_wrapped_array_recovered(tmp):
    print("\ncase: an array wrapped in prose is recovered")
    wrapped = 'Here is what I found:\n[{"file":"a.py","line":2,"severity":"P1",' \
              '"confidence":90,"problem":"p","fix":"f","source":"code-review"}]\nDone.'
    proc, _ = run(tmp, ["main", ""], stdout=envelope(wrapped))
    check("exit 0", proc.returncode == 0, proc.stderr)
    parsed = json.loads(proc.stdout)
    check("array recovered", isinstance(parsed, list) and parsed[0]["file"] == "a.py", proc.stdout)


def case_unparseable_emits_sentinel(tmp):
    print("\ncase: unparseable output becomes the sentinel, never a silent []")
    proc, _ = run(tmp, ["main", ""], stdout=envelope("I could not read the diff."))
    parsed = json.loads(proc.stdout)
    check(
        "sentinel on stdout",
        parsed.get("code_review_slot") == "inner-run-unavailable",
        proc.stdout,
    )
    check("not an empty array", parsed != [], proc.stdout)


def case_missing_cli_exits_nonzero(tmp):
    print("\ncase: no claude CLI -> non-zero, so the caller records a skipped slot")
    # PATH holds bash and jq but no `claude` — emptying it entirely would fail to
    # find the interpreter instead, which is a different error than the one under test.
    bin_dir = tmp / "nocladebin"
    bin_dir.mkdir(exist_ok=True)
    for tool in ("bash", "jq"):
        found = shutil.which(tool)
        link = bin_dir / tool
        if found and not link.exists():
            link.symlink_to(found)
    proc = subprocess.run(
        [str(bin_dir / "bash"), str(SCRIPT), "main", ""],
        capture_output=True,
        text=True,
        cwd=tmp,
        env={**os.environ, "PATH": str(bin_dir)},
        timeout=60,
    )
    check("non-zero exit", proc.returncode != 0)
    check("names the missing CLI", "claude CLI not found" in proc.stderr, proc.stderr)


def case_cli_failure_propagates(tmp):
    print("\ncase: a non-zero claude run propagates instead of emitting findings")
    proc, _ = run(tmp, ["main", ""], stdout="boom", exit_code=3)
    check("exit code propagates", proc.returncode == 3, str(proc.returncode))
    check("nothing on stdout", proc.stdout.strip() == "", proc.stdout)


def main():
    if os.name == "nt":
        print("POSIX-only (the claude stub uses a shebang) — skipped on Windows")
        return 0
    if not shutil.which("jq"):
        print("jq is required for these tests", file=sys.stderr)
        return 1
    if not SCRIPT.exists():
        print(f"missing script under test: {SCRIPT}", file=sys.stderr)
        return 1
    with tempfile.TemporaryDirectory() as raw:
        tmp = Path(raw)
        for case in (
            case_script_parses,
            case_no_contract_omits_grading,
            case_contract_reaches_prompt,
            case_contract_is_not_executed,
            case_comment_rules_reach_prompt,
            case_comments_routes_committed_diffs,
            case_missing_comment_rules_exits_nonzero,
            case_bare_name_from_own_folder,
            case_effort_reaches_prompt,
            case_blocking_scope_and_failure_field,
            case_array_passthrough,
            case_empty_array_passthrough,
            case_prose_wrapped_array_recovered,
            case_unparseable_emits_sentinel,
            case_missing_cli_exits_nonzero,
            case_cli_failure_propagates,
            case_repo_guidance_is_loaded_once,
        ):
            case(tmp)
    failed = _results.count(False)
    print(f"\n{len(_results) - failed}/{len(_results)} checks passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
