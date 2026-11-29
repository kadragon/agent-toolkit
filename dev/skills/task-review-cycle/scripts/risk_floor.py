#!/usr/bin/env python3
"""Report the mechanical routing floor for a committed review candidate."""

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

SECURITY_PATH = re.compile(
    rb"auth|crypto|secret|permission|network|\.env\Z|/env[./]|/env\Z|environment|"
    rb"\.github/workflows|(^|/)(dev|prod|guard|mods)/hooks|(^|/)\.claude/hooks/|(^|/)\.githooks/",
    re.IGNORECASE,
)
SHIPPED_SCRIPT = re.compile(rb"^(dev|prod|guard|mods)/.*\.(sh|py|ps1|cjs|ts|tsx)\Z", re.DOTALL)
OPERATIONAL_PATH = re.compile(
    rb"(?:^|/)(?:deploy(?:ment)?s?|migrat(?:e|ions?)|prod(?:uction)?[/_-](?:db|database)|"
    rb"cache[/_-]integrity)(?:/|[._-]|\Z)|\.(?:sql|tf|tfvars)\Z",
    re.IGNORECASE,
)


def git(*args):
    return subprocess.check_output(["git", *args])


def display(path):
    return path.decode("utf-8", errors="backslashreplace")


def changed_paths(revision):
    # Raw records contain one path, or source and destination paths for a rename or copy.
    raw = git("diff", "--raw", "-z", "--no-relative", revision, "--")
    fields = iter(raw.split(b"\0")[:-1])
    for header in fields:
        old_mode, new_mode, _, _, status = header.split()
        old_mode = old_mode.removeprefix(b":")
        path = next(fields)
        previous_path = None
        if status.startswith((b"R", b"C")):
            previous_path, path = path, next(fields)
        yield path, previous_path, status, old_mode, new_mode


def binary_path(revision):
    stats = git("diff", "--numstat", "-z", "--no-relative", "--no-ext-diff", revision, "--")
    fields = iter(stats.split(b"\0")[:-1])
    for entry in fields:
        added, deleted, path = entry.split(b"\t", 2)
        if not path:  # Rename/copy stats use separate NUL-delimited paths.
            next(fields)
            path = next(fields)
        if b"-" in (added, deleted):
            return display(path)
    return None


def diff_reasons(revision):
    reasons = {}
    changes = list(changed_paths(revision))
    for path, previous_path, status, old_mode, new_mode in changes:
        for changed in (path, previous_path):
            if changed is None:
                continue
            if SECURITY_PATH.search(changed):
                reasons.setdefault("security-path", {"path": display(changed)})
            if SHIPPED_SCRIPT.search(changed):
                reasons.setdefault("shipped-script", {"path": display(changed)})
            if OPERATIONAL_PATH.search(changed):
                reasons.setdefault("operational-path", {"path": display(changed)})
        if status.startswith(b"R"):
            reasons.setdefault("rename", {"path": display(path), "previous_path": display(previous_path)})
        if old_mode != new_mode and b"000000" not in (old_mode, new_mode):
            reasons.setdefault("mode-change", {"path": display(path)})
    binary = binary_path(revision)
    if binary is not None:
        reasons["binary"] = {"path": binary}
    return reasons, bool(changes)


def dispatch_reasons(receipt):
    if not receipt:
        return {}
    try:
        data = json.loads(Path(receipt).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {"three-source-review": {}}
    if not isinstance(data, dict):
        raise ValueError("dispatch receipt must be a JSON object")
    if "review_policy" in data:
        if data["review_policy"] == "risk-based":
            return {"dispatch-ci": {}}
        if data["review_policy"] == "head-bound":
            return {}
    else:
        legacy = data.get("require_review_sources")
        if legacy is None or legacy is False:
            return {}
    return {"three-source-review": {}}


def classify(args):
    base = git("rev-parse", "--verify", "--end-of-options", f"{args.base}^{{commit}}").decode("ascii").strip()
    head = git("rev-parse", "--verify", "--end-of-options", f"{args.head}^{{commit}}").decode("ascii").strip()
    reasons, has_changes = diff_reasons(f"{base}...{head}")
    diff_requires_panel = bool(reasons)
    if git("rev-parse", "--path-format=absolute", "--git-dir") != git(
        "rev-parse", "--path-format=absolute", "--git-common-dir"
    ):
        reasons["linked-worktree"] = {}
    reasons.update(dispatch_reasons(args.dispatch_run))
    for applies, code in (
        (args.pr, "pr-requested"),
        (args.panel, "panel-requested"),
        (args.panel_running, "panel-running"),
        (args.hub_required, "hub-required"),
        (args.ci_required, "ci-required"),
    ):
        if applies:
            reasons[code] = {}

    route = "hub" if reasons else "lite-eligible"
    if args.no_hub:
        route = "local"
    return {
        "base": base,
        "head": head,
        "route": route,
        "has_changes": has_changes,
        "panel_required": diff_requires_panel or any(
            reason in reasons for reason in ("three-source-review", "panel-requested", "panel-running")
        ),
        "reasons": [{"code": code, **detail} for code, detail in reasons.items()],
        "ci_required": bool(reasons),
        "claude_effort": "high" if "security-path" in reasons else None,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", required=True)
    parser.add_argument("--head", default="HEAD")
    parser.add_argument("--dispatch-run", default="")
    parser.add_argument("--no-hub", action="store_true")
    parser.add_argument("--lite", action="store_true", help="request lite subject to the floor")
    parser.add_argument("--pr", action="store_true")
    parser.add_argument("--panel", action="store_true")
    parser.add_argument("--panel-running", action="store_true")
    parser.add_argument("--hub-required", action="store_true")
    parser.add_argument("--ci-required", action="store_true")
    args = parser.parse_args()
    try:
        print(json.dumps(classify(args)))
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        print(f"risk_floor: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
