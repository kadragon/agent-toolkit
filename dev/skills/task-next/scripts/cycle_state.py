#!/usr/bin/env python3
"""Preserve a branch's contract and check evidence across sessions; report clues, never completion.

save [--file PATH] reads the approved contract from PATH or stdin. Existing different
contracts are refused; --replace is for an explicitly approved scope revision, and clears the
old contract's notes and evidence. Every
**Acceptance criteria:** checkbox must name its check after an arrow (`- [ ] X → pytest -k x`),
so "done" is decided by a runnable signal rather than by how the diff looks. save is
refused on main/master: the archive is keyed by branch name, so a contract written from
the base branch (a --tree run whose Bash CWD reset to the main checkout) would be keyed
where the next cycle looks for its own and would block it.
evidence --command TEXT --exit N [--log PATH] [--env TEXT] records a validation run beside
the contract, with HEAD and the index tree, so a later session can judge reuse. One record is
kept per command: a rerun replaces that command's record, never another command's failure.
note reads text from stdin and appends it to the branch's notes, so a stuck or interrupted
run hands its failed approaches to a fresh session instead of re-trying them.
authorize --action ACTION [--branch NAME] checks explicit Git authority from the existing
Markdown contract; missing/legacy or unknown authority denies affected writes.
inspect reports the current branch, HEAD, all dirty state, the saved contract, the saved
evidence records, the notes, and whether every recorded tree still matches the working index
(an index that cannot be written matches nothing).
retire [--branch NAME] extracts review dispositions and deletes the branch's active archive
after a confirmed merge, so a reused
branch name cannot resurrect a completed cycle's contract. --branch names the merged
branch when the caller has already switched back to the base or deleted it.
Archives live in the common Git directory so removing a worktree cannot erase them.
"""
import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import NamedTemporaryFile

BASE_BRANCHES = ("main", "master")
CRITERIA_HEADING = "**Acceptance criteria:**"
CHECKBOX = re.compile(r"^\s*[-*+] \[[ xX]\]\s*(.*)$")
FIELD = re.compile(r"^\*\*[^*]+:\*\*")
# The inline template form, or the `## Acceptance criteria` heading a tasks.md sprint block uses.
CRITERIA_START = re.compile(
    r"^(?:\*\*Acceptance criteria(?::\*\*|\*\*:?)|#{1,6}\s+Acceptance criteria:?\s*$)", re.I)
# The check is a separate segment: whitespace before the arrow, so `a->b` in prose is not one.
ARROW = re.compile(r"\s(?:→|->)\s*\S")


def check_criteria(text):
    """Refuse a contract whose acceptance criteria do not each name a check."""
    lines = text.splitlines()
    starts = [i for i, line in enumerate(lines) if CRITERIA_START.match(line.strip())]
    if not starts:
        raise ValueError(f"Contract has no {CRITERIA_HEADING} section")
    for start in starts:
        items = []
        for line in lines[start + 1:]:
            if FIELD.match(line.strip()) or line.startswith("#"):
                break
            match = CHECKBOX.match(line)
            if match:
                items.append(match.group(1))
            elif items and line[:1].isspace() and line.strip():
                items[-1] += " " + line.strip()   # a wrapped criterion's continuation line
        if not items:
            raise ValueError(f"{CRITERIA_HEADING} section at line {start + 1} lists no criteria")
        for item in items:
            if not ARROW.search(item):
                raise ValueError(
                    f"Criterion names no check: '{item}' — append '→ <test, command, or "
                    "observation that proves it>'"
                )


GIT_ACTIONS = {"commit", "feature-push", "pr-write", "base-merge", "base-push", "integrate"}
LIMIT_ACTIONS = {
    "none": GIT_ACTIONS,
    "no-push": {"commit", "integrate"},
    "pr-only": {"commit", "feature-push", "pr-write", "integrate"},
    "implementation-only": set(),
    "unknown": set(),
}


def check_authority(text, action):
    """Read explicit Markdown authority; never infer permission from flags or legacy scope.

    The orchestrator must verify the source against the actual user message before
    archiving it. This validates the recorded boundary, not the identity of its author.
    Duplicate, commented and fenced fields cannot manufacture an approval.
    """
    visible = re.sub(r"<!--.*?(?:-->|\Z)", "", text, flags=re.S)
    fields = {}
    fence = None
    for line in visible.splitlines():
        marker = re.match(r"^\s*(`{3,}|~{3,})", line)
        if marker:
            token = marker.group(1)
            if fence is None:
                fence = token
            elif token[0] == fence[0] and len(token) >= len(fence):
                fence = None
            continue
        if fence or line[:1].isspace():
            continue
        match = re.fullmatch(r"\*\*(Approval source|Allowed Git actions|Git limits):\*\*\s*(.+)", line)
        if match:
            name, value = match.groups()
            if name in fields:
                raise ValueError(f"Git authority denied: duplicate {name}")
            fields[name] = value.strip()
    source = fields.get("Approval source", "")
    if not re.match(r"^(user-invoked|explicit-user):\s*\S", source):
        raise ValueError("Git authority denied: unknown approval source; verify the actual user instruction")
    actions = {value.strip() for value in fields.get("Allowed Git actions", "").split(",")}
    limit = fields.get("Git limits", "unknown")
    if limit not in LIMIT_ACTIONS or not actions <= GIT_ACTIONS or action not in actions & LIMIT_ACTIONS[limit]:
        raise ValueError(f"Git authority denied: {action} is not established (Git limits: {limit})")


def git(*args):
    return subprocess.check_output(["git", *args], text=True).rstrip("\n")


def index_tree():
    """The tree the checks actually ran against. None when the index cannot be written."""
    try:
        return git("write-tree")
    except subprocess.CalledProcessError:
        return None


def read_evidence(path):
    """The per-command records, oldest first; a legacy single-record file reads as one."""
    if not path.exists():
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    return [data] if isinstance(data, dict) else data


def archive_review_dispositions(common, notes_path):
    if not notes_path.exists():
        return None
    prefix = "Review disposition "
    lines = [line.removeprefix(prefix) for line in notes_path.read_text(encoding="utf-8").splitlines()
             if line.startswith(prefix)]
    if not lines:
        return None
    data = "\n".join(lines) + "\n"
    key = hashlib.sha256(data.encode("utf-8")).hexdigest()
    directory = common / "review-dispositions"
    directory.mkdir(exist_ok=True)
    path = directory / f"{key}.jsonl"
    with NamedTemporaryFile(dir=directory, delete=False) as temporary:
        temporary.write(data.encode("utf-8"))
    temporary_path = Path(temporary.name)
    try:
        temporary_path.replace(path)
    finally:
        temporary_path.unlink(missing_ok=True)
    return str(path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="subcommand", required=True)
    save = sub.add_parser("save")
    save.add_argument("--file", type=Path)
    save.add_argument("--replace", action="store_true")
    evidence = sub.add_parser("evidence")
    evidence.add_argument("--command", dest="check_command", required=True)
    evidence.add_argument("--exit", dest="exit_code", type=int, required=True)
    evidence.add_argument("--log")
    evidence.add_argument("--env")
    authorize = sub.add_parser("authorize", help="Deny an unestablished Git action before execution")
    authorize.add_argument("--action", choices=sorted(GIT_ACTIONS), required=True)
    authorize.add_argument("--branch")
    sub.add_parser("note")
    sub.add_parser("inspect")
    retire = sub.add_parser("retire")
    retire.add_argument("--branch")
    args = parser.parse_args()
    try:
        branch = getattr(args, "branch", None) or git("symbolic-ref", "--quiet", "--short", "HEAD")
        common = Path(git("rev-parse", "--git-common-dir")).resolve()
        key = hashlib.sha256(branch.encode("utf-8")).hexdigest()
        slot = common / "task-cycle" / key
        path = slot / "contract.md"
        evidence_path = slot / "evidence.json"
        notes_path = slot / "notes.md"
        if args.subcommand == "save":
            if branch in BASE_BRANCHES:
                raise ValueError(
                    f"Refusing to archive from base branch '{branch}' — run this from the "
                    "feature branch or worktree that owns the cycle"
                )
            text = args.file.read_text(encoding="utf-8") if args.file else sys.stdin.read()
            if not text.strip():
                raise ValueError("Empty contract refused")
            saved = path.read_text(encoding="utf-8") if path.exists() else None
            if saved != text:   # re-saving the archived text is a no-op, even from before checks
                check_criteria(text)
            if saved is not None and saved != text:
                if not args.replace:
                    raise ValueError("Saved contract differs; inspect before an approved --replace")
                archive_review_dispositions(common, notes_path)
                notes_path.unlink(missing_ok=True)   # the old cycle's notes do not bind the new one
                evidence_path.unlink(missing_ok=True)   # nor do checks run against the old scope
                (slot / "agy-test-gaps.run").unlink(missing_ok=True)
            path.parent.mkdir(parents=True, exist_ok=True)
            temporary = path.with_suffix(".tmp")
            temporary.write_text(text, encoding="utf-8")
            temporary.replace(path)
            git_dir = Path(git("rev-parse", "--git-dir")).resolve()
            if git_dir != common:
                registration = git_dir / "task-cycle-contract"
                temporary = registration.with_suffix(".tmp")
                temporary.write_text(f"{branch}\n{key}\n", encoding="utf-8")
                temporary.replace(registration)
            result = {"branch": branch, "contract_path": str(path)}
        elif args.subcommand == "authorize":
            if not path.exists():
                raise ValueError(f"Git authority denied: no archived contract for '{branch}'")
            # `commit` is left to commit-guard, which owns base-branch commits and the allow-main opt-in.
            if args.action in {"integrate", "feature-push"}:
                try:
                    remote_base = git("symbolic-ref", "--quiet", "--short", "refs/remotes/origin/HEAD")
                except subprocess.CalledProcessError:
                    remote_base = ""
                try:
                    head = git("symbolic-ref", "--quiet", "--short", "HEAD")
                except subprocess.CalledProcessError:
                    head = branch
                bases = (*BASE_BRANCHES, remote_base.removeprefix("origin/"))
                # --branch only selects the archive; the effect still lands on HEAD, so check both.
                for target in (branch, head):
                    if target in bases:
                        raise ValueError(f"Git authority denied: {args.action} cannot target base branch '{target}'")
            check_authority(path.read_text(encoding="utf-8"), args.action)
            result = {"branch": branch, "action": args.action, "authorized": True}
        elif args.subcommand == "evidence":
            if not path.exists():
                raise ValueError(f"No archived contract for '{branch}'; save it before evidence")
            record = {
                "head": git("rev-parse", "HEAD"),
                "tree": index_tree(),
                "command": args.check_command,
                "exit_code": args.exit_code,
                "log": args.log,
                "environment": args.env,
            }
            records = [r for r in read_evidence(evidence_path) if r.get("command") != args.check_command]
            slot.mkdir(parents=True, exist_ok=True)
            temporary = evidence_path.with_suffix(".tmp")
            temporary.write_text(json.dumps([*records, record], ensure_ascii=False, indent=2),
                                 encoding="utf-8")
            temporary.replace(evidence_path)
            result = {"branch": branch, "evidence_path": str(evidence_path), **record}
        elif args.subcommand == "note":
            if not path.exists():
                raise ValueError(f"No archived contract for '{branch}'; save it before a note")
            text = sys.stdin.read().strip()
            if not text:
                raise ValueError("Empty note refused")
            with notes_path.open("a", encoding="utf-8") as notes:
                notes.write(text + "\n\n")
            result = {"branch": branch, "notes_path": str(notes_path)}
        elif args.subcommand == "retire":
            existed = slot.is_dir()
            dispositions = archive_review_dispositions(common, notes_path)
            if existed:
                shutil.rmtree(slot)
            result = {"branch": branch, "retired": existed, "contract_path": str(path)}
            if dispositions:
                result["review_dispositions_path"] = dispositions
        else:
            records = read_evidence(evidence_path)
            current = index_tree()
            result = {
                "branch": branch,
                "head": git("rev-parse", "HEAD"),
                "changes": git("status", "--porcelain=v1", "--untracked-files=all"),
                "contract_path": str(path),
                "contract": path.read_text(encoding="utf-8") if path.exists() else None,
                "evidence_path": str(evidence_path),
                "evidence": records or None,
                "notes": notes_path.read_text(encoding="utf-8") if notes_path.exists() else None,
                "tree_matches_current": current is not None and bool(records)
                and all(r.get("tree") == current for r in records),
            }
        print(json.dumps(result, ensure_ascii=False))
        return 0
    except (OSError, ValueError, subprocess.CalledProcessError, json.JSONDecodeError) as error:
        print(str(error), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
