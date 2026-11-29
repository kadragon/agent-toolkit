#!/usr/bin/env python3
"""migrate_backlog.py — move a github.com repo's backlog.md queue onto GitHub issues.

Usage:
  python3 migrate_backlog.py [--repo PATH] [--keep-file] [--json]   # dry run (default)
  python3 migrate_backlog.py [--repo PATH] --apply [--keep-file] [--expect-plan SHA] [--json]
  python3 migrate_backlog.py --test

Mapping (docs/design/github-issues-queue.md → Migration):
  - each open `- [ ]` item → one issue: title = the item's first sentence (markers stripped),
    body = the rest of the item with its wrapped lines and nested sub-bullets;
  - a `##`/`###` heading with ≥2 open items → a parent issue (the heading) with each item as a
    sub-issue; a role section's own items (Review Backlog, Security Fixes, Someday) stay lone issues
    and carry the role label (`review`, `security`, `someday`);
  - `*(blocked by: <slug>)*` → a dependency on the issue filed for the heading (or item) the slug
    names; a slug that matches nothing, or more than one heading, refuses the item;
  - `*(deferred: …)*` → label `deferred` plus a `Deferred: <reason>` body line;
  - `## Rejected — do not re-file` bullets → issues closed as not planned with the reason comment
    `queue_backend.py rejected` reads (filed `deferred` first, so a failed close never leaves a
    selectable issue);
  - `## Security Fixes` items on a public repo (or unknown visibility) → refused and listed. Any
    refused open item stops `--apply` before it files anything: one left in backlog.md keeps the
    repo on the file queue and would hide every issue filed beside it;
  - `[x]` items are dropped (the CHANGELOG is the closure record); `[>]` items and plain bullets
    outside the Rejected section stay in place and are listed.

Each issue's initial `create` key is `backlog-migrated:<sha1 of heading path + item>`. Before filing,
`--apply` records each open checkbox's key in a Markdown comment on its source line. Keep the
comment with the item when editing it between attempts so a retry can find the issue and
report any content discrepancy. `--apply` files under the standing `queue-write` grant, then deletes a backlog.md line only
once its issue exists and every parent/blocker relation it needs is confirmed; unconfirmed lines
stay. The deletion is a working-tree change for the user to commit; the file is deleted when only
headings remain unless `--keep-file` was passed. `--expect-plan` checks the fingerprint printed
in a text dry run against the current plan and target before writing.

Exit: 0 = dry run printed, or every planned line migrated (refused lines are listed, not an error);
1 = error; 3 = --apply left unconfirmed lines in backlog.md (re-run to finish).
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
import textwrap
from typing import Literal, NamedTuple

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import backlog_candidates as bc  # noqa: E402
import queue_backend as qb  # noqa: E402
import task_nodes as tn  # noqa: E402

TITLE_MAX = 240  # GitHub caps titles at 256; a longer first sentence is cut and kept whole in the body
EXIT_OK, EXIT_ERROR, EXIT_PARTIAL = 0, 1, 3
ROLE_LABELS = (("review backlog", "review"), ("security fixes", "security"), ("someday", "someday"))
REJECT_DEFAULT_REASON = "rejected in backlog.md before the move to issues"
_SENTENCE_END_RE = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9`\"'(\[*])")
_ABBREV_RE = re.compile(r"(?:\b(?:e\.g|i\.e|etc|vs|cf|approx|incl|no|fig)\.)$", re.IGNORECASE)
_MARKER_SPAN_RE = re.compile(bc._BLOCK_MARKER_RE.pattern, re.IGNORECASE | re.DOTALL)
_PLAIN_BULLET_RE = re.compile(r"^[-*+]\s+(.*)$")


class MigrateError(Exception):
    pass


def migration_key(*parts: str) -> str:
    return qb.MIGRATION_KEY_PREFIX + hashlib.sha1("\n".join(parts).encode("utf-8")).hexdigest()


def _role(path: list[dict]) -> str | None:
    for h in path:
        title = h["title"].lower()
        for prefix, label in ROLE_LABELS:
            if title.startswith(prefix):
                return label
    return None


def _is_role_heading(h: dict) -> bool:
    return any(h["title"].lower().startswith(prefix) for prefix, _ in ROLE_LABELS)


def _is_rejected(h: dict) -> bool:
    return h["title"].strip().lower() == bc.REJECTED_HEADING


def _paths(headings: list[dict]) -> dict[int, list[dict]]:
    stack: list[dict] = []
    out: dict[int, list[dict]] = {}
    for h in headings:
        while stack and stack[-1]["level"] >= h["level"]:
            stack.pop()
        stack.append(h)
        out[h["line"]] = list(stack)
    return out


def _owner_heading(headings: list[dict], line: int) -> dict | None:
    above = [h for h in headings if h["line"] < line]
    return above[-1] if above else None


def _item_span(lines: list[str], masked: list[str], owners: dict[int, int], i: int) -> list[int]:
    """0-based line indices of the item opened at `i`: its wrapped lines (`tokenize`'s folding) and the
    nested sub-bullets right after them — what `task_nodes.prune_lines` deletes with it."""
    span = sorted(j for j, o in owners.items() if o == i)
    stop = span[-1]
    content = tn._indent(masked[i]) + 2  # task_nodes' own measure (tabs expanded), so both cut alike
    while (stop + 1 < len(lines) and lines[stop + 1].strip() and tn._indent(lines[stop + 1]) >= content
           and not tn._CHECKBOX_LINE_RE.match(masked[stop + 1])):
        stop += 1
        span.append(stop)
    return span


def _strip_markers(text: str) -> str:
    return _MARKER_SPAN_RE.sub(lambda m: m.group(0) if m.group(1).lower() == "blocked by"
                               and bc._is_placeholder_payload(m.group(2)) else "", text)


class SplitTitle(NamedTuple):
    title: str
    rest: str


def split_title(text: str) -> SplitTitle:
    """(title, rest): the first sentence of `text` as one line, and what follows it. A sentence past
    `TITLE_MAX` is cut at a word with an ellipsis and the whole text becomes the rest."""
    end = None
    for m in _SENTENCE_END_RE.finditer(text):
        if not _ABBREV_RE.search(text[:m.start()]):
            end = m
            break
    head, rest = (text[:end.start()], text[end.end():]) if end else (text, "")
    title = " ".join(head.split())
    if len(title) > TITLE_MAX:
        cut = title[:TITLE_MAX - 1]
        title = (cut.rsplit(" ", 1)[0] if " " in cut else cut).rstrip(",;:—- ") + "…"
        rest = text
    return SplitTitle(title, rest.strip())


_META_LINE_RE = re.compile(r"^\s*(?:[-*+]\s|\d+\.\s|[A-Z][\w /-]{0,30}:\s)")


def _title_and_rest(clean: str) -> tuple[str, str]:
    """The title comes from the item's first paragraph only — its checkbox line and wrapped prose,
    up to a sub-bullet or a `Key:` metadata line (`Source:`, `Done when:`) — so a line with no
    sentence end never runs into its metadata."""
    lines = clean.split("\n")
    n = next((k for k in range(1, len(lines)) if _META_LINE_RE.match(lines[k]) or not lines[k].strip()), len(lines))
    title, rest = split_title("\n".join(lines[:n]))
    tail = "\n".join(lines[n:]).strip()
    return title, (rest + "\n" + tail if rest and tail else rest or tail)


def _body(parts: list[str]) -> str:
    return "\n\n".join(p.strip() for p in parts if p and p.strip())


def _source_line(path: list[dict]) -> str:
    trail = " → ".join(h["title"] for h in path if h["level"] > 1)
    return "Migrated from `backlog.md`" + (f" → {trail}." if trail else ".")


def _rejected_entries(lines: list[str], masked: list[str], headings: list[dict]) -> list[dict]:
    out: list[dict] = []
    for h in headings:
        if not _is_rejected(h):
            continue
        end = bc._region_end(h, [x for x in headings if x["level"] <= h["level"]])
        i = h["line"]
        stop = len(lines) if end == float("inf") else int(end) - 1
        while i < stop:
            m = _PLAIN_BULLET_RE.match(masked[i])
            if m and not bc._CHECKBOX_RE.match(masked[i]):
                span = [i]
                while i + 1 < stop and lines[i + 1][:1].isspace() and lines[i + 1].strip():
                    i += 1
                    span.append(i)
                # an inline comment is markup, not part of the entry; a multi-line one cannot be cut
                text = " ".join(" ".join(masked[j].split()) for j in span)[2:].strip()
                safe = all(tn._inline_comments_only(lines[j], masked[j]) for j in span)
                out.append({"heading": h, "span": span, "text": text, "safe": safe})
            i += 1
    return out


def _unprunable_reason(text: str, line: str) -> str | None:
    _, problems = tn.prune_lines(text, [line])
    return "; ".join(problems) if problems else None


class BlockerResolution(NamedTuple):
    kind: Literal["none", "heading", "item"]
    match: dict | str


def _resolve_blocker(payload: str, groups: list[dict], items: list[dict], me: dict) -> BlockerResolution:
    tokens = tn._blocker_tokens(payload)
    if not tokens:
        return BlockerResolution("none", f"blocker {payload.strip()!r} names nothing resolvable")
    exact = [g for g in groups if tn._blocker_tokens(g["heading"]["title"]) == tokens]
    hits = exact or [g for g in groups if tn._contains_run(tn._slug_tokens(g["heading"]["title"]), tokens)]
    if len(hits) == 1:
        return BlockerResolution("heading", hits[0])
    if len(hits) > 1:
        return BlockerResolution("none", f"blocker {payload.strip()!r} matches {len(hits)} headings")
    found = [it for it in items if it is not me and tn._contains_run(tn._slug_tokens(it["clean"]), tokens)]
    if len(found) == 1:
        return BlockerResolution("item", found[0])
    if len(found) > 1:
        return BlockerResolution("none", f"blocker {payload.strip()!r} matches {len(found)} items")
    return BlockerResolution("none", f"blocker {payload.strip()!r} matches no heading or item in backlog.md")


def _settle_refusals(items: list[dict], headings: list[dict], paths: dict[int, list[dict]],
                     inflight: list[list[dict]], bad: dict[int, str]) -> tuple[list[dict], dict[int, str]]:
    """Propagate refusals through blockers until the issue groups stabilize."""
    while True:
        live = [it for it in items if it["line"] not in bad]
        by_heading: dict[int, list[dict]] = {}
        for it in live:
            h = it["heading"]
            lone = h is None or h["level"] == 1 or _is_role_heading(h)
            if not lone:
                by_heading.setdefault(h["line"], []).append(it)
        groups = [{"heading": next(it["heading"] for it in its), "items": its}
                  for _, its in sorted(by_heading.items())]
        all_groups = groups + [{"heading": h, "items": []} for h in headings
                               if h["level"] > 1 and not _is_role_heading(h) and not _is_rejected(h)
                               and h["line"] not in by_heading]
        parent_of: dict[int, str] = {}
        parents: list[dict] = []
        changed = False
        for g in groups:
            if len(g["items"]) >= 2:
                path = paths[g["heading"]["line"]]
                key = migration_key("group", *(x["title"] for x in path))
                twin = next((p for p in parents if p["key"] == key), None)
                if twin:  # one key, one parent issue: a repeated heading path cannot be told apart
                    for it in g["items"]:
                        bad[it["line"]] = f"heading path repeats line {twin['heading']['line']}: rename one heading"
                    changed = True
                    continue
                parents.append({"key": key, "heading": g["heading"], "path": path})
                for it in g["items"]:
                    parent_of[it["line"]] = key
        for it in live:
            if it["line"] in bad:
                continue
            keys, notes = [], []
            for payload in it["blockers"]:
                kind, hit = _resolve_blocker(payload, all_groups, items, it)
                if kind == "none":
                    bad[it["line"]] = str(hit)
                    changed = True
                    break
                if kind == "heading":
                    # every open item in the heading's region, sub-headings included
                    region = [x for x in items if x is not it
                              and any(p["line"] == hit["heading"]["line"] for p in x["path"])]
                    if any(x["line"] in bad for x in region):
                        bad[it["line"]] = f"blocker {payload.strip()!r} is refused itself"
                        changed = True
                        break
                    if any(any(p["line"] == hit["heading"]["line"] for p in path) for path in inflight):
                        bad[it["line"]] = (f"blocker {payload.strip()!r} has a [>] item still in a sprint: "
                                           "migrate once it lands")
                        changed = True
                        break
                    if not region:
                        notes.append(f"blocker {payload.strip()!r} has no open item left: dependency dropped")
                        continue
                    for x in region:
                        key = parent_of.get(x["line"]) or x["key"]
                        if key != it["key"] and key != parent_of.get(it["line"]) and key not in keys:
                            keys.append(key)
                    continue
                else:
                    if hit["line"] in bad:
                        bad[it["line"]] = f"blocker {payload.strip()!r} is refused itself"
                        changed = True
                        break
                    key = hit["key"]
                if key != it["key"] and key != parent_of.get(it["line"]) and key not in keys:
                    keys.append(key)
            it["blocked_by"], it["notes"] = keys, notes
        if not changed:
            break
    return parents, parent_of


def build_plan(text: str, visibility: str) -> dict:
    """The issue plan for `text` (backlog.md). Pure: no gh, no file writes."""
    lines = text.splitlines()
    masked = bc._strip_fenced_blocks(bc._strip_html_comments(text)).splitlines()
    if len(masked) != len(lines):
        raise MigrateError("internal: masked line count does not match backlog.md")
    tokens = bc.tokenize(text)
    headings = bc._headings(tokens)
    paths = _paths(headings)
    owners, _ = tn._line_owners(text)

    items: list[dict] = []
    inflight: list[list[dict]] = []  # heading paths of [>] items: work still running in a sprint
    left: list[dict] = []
    done: list[dict] = []
    refused: list[dict] = []
    for t in tokens:
        if t["type"] != "checkbox":
            continue
        i = t["line"] - 1
        h = _owner_heading(headings, t["line"])
        path = paths[h["line"]] if h else []
        entry = {"line": t["line"], "source": lines[i], "text": t["text"]}
        if t["state"] in "xX":
            why = _unprunable_reason(text, lines[i])
            if why:
                left.append(dict(entry, reason=f"[x] item that cannot be deleted mechanically ({why})"))
            else:
                done.append(entry)
            continue
        if t["state"] == ">":
            left.append(dict(entry, reason="[>] item (moved to a sprint): not migrated"))
            inflight.append(path)
            continue
        span = _item_span(lines, masked, owners, i)
        pins = bc._MIGRATION_ITEM_KEY_RE.findall(lines[i])
        checkbox = bc._MIGRATION_ITEM_KEY_RE.sub("", lines[i])
        raw_body = checkbox.split("]", 1)[1].strip() + "\n" + textwrap.dedent("\n".join(lines[j] for j in span[1:]))
        markers = list(_MARKER_SPAN_RE.finditer(raw_body))
        deferred = [" ".join(m.group(2).split()) for m in markers if m.group(1).lower() == "deferred"]
        blockers = [m.group(2) for m in markers if m.group(1).lower() == "blocked by"
                    and not bc._is_placeholder_payload(m.group(2))]
        clean = _strip_markers(raw_body)
        title, rest = _title_and_rest(clean)
        role = _role(path)
        items.append(dict(entry, heading=h, path=path, span=span, role=role, deferred=deferred,
                          blockers=blockers, clean=" ".join(clean.split()), title=title, rest=rest,
                          key=pins[0] if pins else migration_key(*(x["title"] for x in path), t["text"]),
                          pins=len(pins)))

    for t in tokens:  # plain bullets outside the Rejected section are not queue items
        if t["type"] == "bullet":
            h = _owner_heading(headings, t["line"])
            in_item = owners.get(t["line"] - 1) is not None or any(t["line"] - 1 in it["span"] for it in items)
            if not in_item and not (h and _is_rejected(h)) and _PLAIN_BULLET_RE.match(masked[t["line"] - 1]):
                left.append({"line": t["line"], "source": lines[t["line"] - 1],
                             "reason": "plain bullet (not a - [ ] item): not migrated"})

    bad: dict[int, str] = {}
    for it in items:
        why = _unprunable_reason(text, it["source"])
        if why:
            bad[it["line"]] = f"cannot be deleted mechanically ({why})"
        elif it["pins"] > 1:
            bad[it["line"]] = "multiple migration keys on one item; reconcile them before retrying"
        elif not it["title"].strip():
            bad[it["line"]] = "no title left once its markers are stripped"
        elif it["role"] == "security" and visibility != "private":
            bad[it["line"]] = (f"security item on a {visibility} repository: never filed there "
                               "(report it privately, or fix it with /dev:task-new)")

    parents, parent_of = _settle_refusals(items, headings, paths, inflight, bad)

    def path_notes(path: list[dict]) -> str:
        """Prose of each heading on `path` that the deletion may drain away, outermost first."""
        return _body([_orphan_heading_prose(lines, masked, headings, x, owners, items) for x in path
                      if x["level"] > 1 and not _is_role_heading(x) and not _is_rejected(x)])

    issues: list[dict] = []
    for p in parents:
        h = p["heading"]
        role = _role(p["path"])
        members = [it for it in items if parent_of.get(it["line"]) == p["key"]]
        issues.append({"kind": "parent", "key": p["key"], "title": h["title"],
                       "body": _body([path_notes(p["path"]), _source_line(p["path"])]),
                       "labels": [role] if role else [], "parent_key": None, "blocked_by": [],
                       "line": h["line"], "lines": [], "children": [m["line"] for m in members]})
    for it in items:
        if it["line"] in bad:
            refused.append({"line": it["line"], "source": it["source"], "reason": bad[it["line"]]})
            continue
        labels = ([it["role"]] if it["role"] else []) + (["deferred"] if it["deferred"] else [])
        h = it["heading"]
        notes = "" if it["line"] in parent_of or h is None else path_notes(it["path"])
        body = _body([it["rest"], f"Deferred: {'; '.join(it['deferred'])}" if it["deferred"] else "",
                      notes, _source_line(it["path"])])
        issues.append({"kind": "item", "key": it["key"], "title": it["title"], "body": body, "labels": labels,
                       "parent_key": parent_of.get(it["line"]), "blocked_by": it["blocked_by"],
                       "line": it["line"], "lines": [j + 1 for j in it["span"]], "source": it["source"],
                       "notes": it["notes"], "pinned": bool(it["pins"])})
    for r in _rejected_entries(lines, masked, headings):
        if not r["safe"]:
            refused.append({"line": r["span"][0] + 1, "source": lines[r["span"][0]],
                            "reason": "Rejected entry inside a multi-line HTML comment: move it by hand"})
            continue
        title, reason, bar = qb._split_rejected(r["text"])
        title = split_title(title).title if len(title) > TITLE_MAX else title
        body = _body([f"Reason: {reason}" if reason else "", f"Re-file only with: {bar}" if bar else "",
                      "Deferred: rejected before the move to issues; closed as not planned on migration",
                      _source_line(paths[r["heading"]["line"]])])
        issues.append({"kind": "rejected", "key": migration_key("rejected", r["text"]), "title": title or r["text"][:TITLE_MAX],
                       "body": body, "labels": ["deferred"], "parent_key": None, "blocked_by": [],
                       "line": r["span"][0] + 1, "lines": [j + 1 for j in r["span"]], "source": lines[r["span"][0]],
                       "reason": reason or REJECT_DEFAULT_REASON, "refile_bar": bar})
    issues.sort(key=lambda x: (x["line"], x["kind"] != "parent"))
    first: dict[str, int] = {}
    for i in list(issues):  # one key, one issue: `create` refuses a batch with a repeated key
        if i["key"] in first:
            issues.remove(i)
            refused.append({"line": i["line"], "source": i["source"],
                            "reason": f"duplicate of line {first[i['key']]}: delete one by hand"})
        else:
            first[i["key"]] = i["line"]
    refused.sort(key=lambda x: x["line"])
    left.sort(key=lambda x: x["line"])
    return {"visibility": visibility, "source_sha1": hashlib.sha1(text.encode("utf-8")).hexdigest(),
            "issues": issues, "refused": refused, "left": left, "done": done}


def _orphan_heading_prose(lines: list[str], masked: list[str], headings: list[dict], h: dict, owners: dict[int, int],
                          items: list[dict]) -> str:
    """Prose under `h` before its next heading that belongs to no item (lost with the heading otherwise)."""
    end = bc._region_end(h, headings)
    stop = len(lines) if end == float("inf") else int(end) - 1
    owned = {j for it in items for j in it["span"]} | set(owners)  # every checkbox's lines, [x]/[>] too
    prose = [lines[j] for j in range(h["line"], stop) if j not in owned and masked[j].strip()
             and not bc._CHECKBOX_RE.match(masked[j])]
    return textwrap.dedent("\n".join(prose)).strip()


def _draft(issue: dict) -> dict:
    return {k: issue[k] for k in ("key", "title", "body", "labels", "parent_key", "blocked_by")}


def _pin_item_keys(text: str, plan: dict) -> str:
    lines, eols = tn._split(text)
    for item in plan["issues"]:
        if item["kind"] == "item" and not item["pinned"]:
            lines[item["line"] - 1] += f" <!-- migration-key: {item['key']} -->"
    return "".join(line + eol for line, eol in zip(lines, eols))


def _check_source(path: str, expected: str) -> None:
    with open(path, encoding="utf-8", newline="") as source:
        if source.read() != expected:
            raise MigrateError("backlog.md changed while migrating; rebuild the plan and retry")


def _write_backlog(path: str, original: str, text: str) -> None:
    path = os.path.realpath(path)
    mode = stat.S_IMODE(os.stat(path).st_mode)
    fd, temporary = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".backlog-migration-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as output:
            output.write(text)
        os.chmod(temporary, mode)
        _check_source(path, original)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def _delete_lines(text: str, plan: dict, confirmed: set[str], prune_done: bool) -> tuple[str, list[str]]:
    # [x] lines only on a complete run: a heading holding only [x] items may be what a kept item's blocker names
    lines = text.splitlines(keepends=True)
    drop: set[int] = set()
    rejected = [i for i in plan["issues"] if i["kind"] == "rejected"]
    for r in rejected:
        if r["key"] in confirmed:
            drop.update(j - 1 for j in r["lines"])
    if drop:
        kept = [ln for j, ln in enumerate(lines) if j not in drop]
        # a Rejected heading this run emptied goes too, with the blank lines it leaves
        masked_kept = bc._strip_html_comments("".join(kept)).splitlines()
        heads = [h for h in bc._headings(bc.tokenize("".join(kept))) if _is_rejected(h)]
        for h in reversed(heads):
            end = bc._region_end(h, [x for x in bc._headings(bc.tokenize("".join(kept))) if x["level"] <= h["level"]])
            stop = len(kept) if end == float("inf") else int(end) - 1
            region = masked_kept[h["line"]:stop]
            if all(not x.strip() or x.strip() == "" for x in region) and all(r["key"] in confirmed for r in rejected):
                del kept[h["line"] - 1:stop]
                masked_kept = bc._strip_html_comments("".join(kept)).splitlines()
        text = "".join(kept)
    targets = [i["source"] for i in plan["issues"] if i["kind"] == "item" and i["key"] in confirmed]
    targets += [d["source"] for d in plan["done"]] if prune_done else []
    if not targets:
        return text, []
    headings = bc._headings(bc.tokenize(text))
    uncommented = bc._strip_html_comments(text)
    unfenced = bc._strip_fenced_blocks(uncommented).splitlines()
    fenced_lines = [i for i, (raw, masked) in enumerate(zip(uncommented.splitlines(), unfenced), start=1)
                    if raw.strip() and not masked.strip()]
    keep_prose = set()
    for heading in headings:
        end = bc._region_end(heading, headings)
        if _is_role_heading(heading) or any(heading["line"] < i < end for i in fenced_lines):
            keep_prose.add(heading["line"] - 1)
    return tn.prune_lines(text, targets, keep_prose_under=frozenset(keep_prose))


def _only_headings(text: str) -> bool:
    masked = bc._strip_html_comments(text).splitlines()
    return all(not ln.strip() or bc._HEADING_RE.match(ln) for ln in masked)


def _deletable(plan: dict, confirmed: set[str]) -> set[str]:
    """Confirmed keys whose lines may go now. A group's lines go together, and a blocker's lines stay
    while an item blocked by it stays: a re-run rebuilds the plan from what is left in backlog.md,
    so a heading a kept item names must still be there to resolve to the same issue key."""
    issues = [i for i in plan["issues"] if i["kind"] in ("item", "parent")]
    members: dict[str, set[str]] = {}
    for i in issues:
        if i["parent_key"]:
            members.setdefault(i["parent_key"], {i["parent_key"]}).add(i["key"])
    group = {k: g for g in members.values() for k in g}
    keep = {i["key"] for i in issues if i["key"] not in confirmed}
    while True:
        grown = set(keep)
        for i in issues:
            if i["key"] in grown:
                grown |= group.get(i["key"], set())
                for b in i["blocked_by"]:
                    grown |= group.get(b, {b})
        if grown == keep:
            break
        keep = grown
    return {k for k in confirmed if k not in keep}


def apply_plan(repo: str, plan: dict, runner=qb.gh_runner, *, keep_file: bool = False) -> dict:
    path = os.path.join(repo, "backlog.md")
    held = [r for r in plan["refused"] if bc._CHECKBOX_RE.match(r["source"].strip())]
    if held:
        # An open item left behind keeps the repo on the file queue, which would hide every issue
        # filed here from selection: move all of them, or none.
        raise MigrateError(f"{len(held)} open item(s) cannot be migrated, and one left in backlog.md keeps the "
                           "repo on the file queue, hiding the issues filed now — resolve these first (dry run "
                           "lists why): " + "; ".join(f"line {r['line']}: {r['reason']}" for r in held))
    active = [r for r in plan["left"]
              if (item := bc._CHECKBOX_RE.match(r["source"].strip())) and item[1] == ">"]
    if active:
        lines = ", ".join(str(r["line"]) for r in active)
        raise MigrateError(f"resolve legacy [>] items on line(s) {lines} before --apply: finish the sprint, "
                           "or run reconcile-harness.py with AGENT_QUEUE_BACKEND=backlog for confirmed file work. "
                           "Remove obsolete markers before retrying.")
    with open(path, encoding="utf-8", newline="") as fh:
        original = fh.read()
    if hashlib.sha1(original.encode("utf-8")).hexdigest() != plan["source_sha1"]:
        raise MigrateError("backlog.md changed while migrating; rebuild the plan and retry")
    pinned_text = _pin_item_keys(original, plan)
    if pinned_text != original:
        pinned_plan = build_plan(pinned_text, plan["visibility"])
        if pinned_plan["refused"] != plan["refused"] or (
            [_draft(i) for i in pinned_plan["issues"]] != [_draft(i) for i in plan["issues"]]
        ):
            raise MigrateError("recording migration keys changed the plan; backlog.md was preserved")
        _write_backlog(path, original, pinned_text)
        plan = pinned_plan
    report: dict = {"created": [], "incomplete": [], "pending": [], "rejected_closed": [], "deleted": [],
                    "kept": [], "file_deleted": False}
    drafts = [_draft(i) for i in plan["issues"]]
    if not drafts:
        res = {"created": [], "incomplete": [], "pending": []}
    else:
        res = qb.github_create({"contract": qb.CONTRACT, "repo": repo, "items": drafts}, runner, legacy_import=True)
    report.update(created=res["created"], incomplete=res["incomplete"], pending=res["pending"])
    if res.get("error"):
        report["error"] = res["error"]
    if res.get("pending_path"):
        report["pending_path"] = res["pending_path"]
    unsettled = set(res["pending"]) | {i["key"] for i in res["incomplete"]}
    refs = {c["key"]: c["ref"] for c in res["created"]}
    confirmed = {k for k in refs if k not in unsettled}

    deletable = _deletable(plan, confirmed)
    rejected = [i for i in plan["issues"] if i["kind"] == "rejected" and i["key"] in confirmed]
    if rejected:
        try:
            closed = {e["ref"] for e in qb.github_rejected({"repo": repo}, runner)["entries"]}
        except qb.QueueError as e:
            closed = None
            report.setdefault("error", str(e))
        for r in rejected:
            ref = refs[r["key"]]
            if closed is None:
                confirmed.discard(r["key"])
                deletable.discard(r["key"])
                continue
            if ref not in closed:
                try:
                    qb.github_reject({"repo": repo, "ref": ref, "reason": r["reason"],
                                      "refile_bar": r["refile_bar"] or None}, runner)
                except qb.QueueError as e:
                    confirmed.discard(r["key"])
                    deletable.discard(r["key"])
                    report["incomplete"].append({"key": r["key"], "relation": "close", "ref": ref, "error": str(e)})
                    continue
            report["rejected_closed"].append(ref)

    with open(path, encoding="utf-8", newline="") as fh:
        text = fh.read()
    if hashlib.sha1(text.encode("utf-8")).hexdigest() != plan["source_sha1"]:
        raise MigrateError("backlog.md changed while migrating; no line was deleted. The filed issues are "
                           "reused on a re-run — run migrate_backlog.py --apply again")
    prune_done = not plan["refused"] and all(i["key"] in deletable for i in plan["issues"])
    new_text, problems = _delete_lines(text, plan, deletable, prune_done)
    if problems:
        raise MigrateError("no line was deleted; prune refused: " + "; ".join(problems))
    by_key = {i["key"]: i for i in plan["issues"]}
    for key in sorted(deletable, key=lambda k: by_key[k]["line"]):
        if by_key[key]["kind"] != "parent":
            report["deleted"].append({"line": by_key[key]["line"], "ref": refs[key], "title": by_key[key]["title"]})
    report["deleted"] += [{"line": d["line"], "ref": None, "title": "[x] " + d["text"]}
                          for d in plan["done"] if prune_done]
    report["kept"] = [{"line": i["line"], "key": i["key"], "title": i["title"],
                       "reason": "issue or relation not confirmed" if i["key"] not in confirmed
                       else "filed; kept until the items it groups or blocks are confirmed"}
                      for i in plan["issues"] if i["kind"] != "parent" and i["key"] not in deletable]
    if not keep_file and _only_headings(new_text):
        _check_source(path, text)
        os.remove(path)
        report["file_deleted"] = True
    elif new_text != text:
        _write_backlog(path, text, new_text)
    return report


def visibility(repo: str, runner=qb.gh_runner) -> str:
    code, data = qb.github_op("describe", {"contract": qb.CONTRACT, "repo": repo}, runner)
    return data["visibility"] if code == qb.EXIT_OK and data else "unknown"


def render_plan(plan: dict, target: str, path: str) -> str:
    out = [f"migrate_backlog: {path} → {target} ({plan['visibility']})", ""]
    issues = plan["issues"]
    by_key = {i["key"]: i for i in issues}

    def label(i: dict) -> str:
        return f" [{', '.join(i['labels'])}]" if i["labels"] else ""

    out.append(f"Issues to file ({sum(i['kind'] != 'rejected' for i in issues)}):")
    for i in issues:
        if i["kind"] == "rejected":
            continue
        indent = "    └ " if i["parent_key"] else "  "
        what = "parent " if i["kind"] == "parent" else ""
        out.append(f"{indent}L{i['line']:<4} {what}{i['title']}{label(i)}")
        for b in i["blocked_by"]:
            out.append(f"{' ' * len(indent)}       blocked by L{by_key[b]['line']}: {by_key[b]['title']}")
        for n in i.get("notes") or []:
            out.append(f"{' ' * len(indent)}       note: {n}")
    rej = [i for i in issues if i["kind"] == "rejected"]
    if rej:
        out += ["", f"Rejected → closed as not planned ({len(rej)}):"]
        out += [f"  L{i['line']:<4} {i['title']} — {i['reason']}" for i in rej]
    for name, rows in (("Refused, kept in backlog.md", plan["refused"]), ("Left in place", plan["left"])):
        if rows:
            out += ["", f"{name} ({len(rows)}):"]
            out += [f"  L{r['line']:<4} {r['reason']}: {r['source'].strip()[:100]}" for r in rows]
    if plan["done"]:
        out += ["", f"[x] lines deleted with the migration ({len(plan['done'])}):"]
        out += [f"  L{d['line']:<4} {d['source'].strip()[:100]}" for d in plan["done"]]
    return "\n".join(out)


def _opt(argv: list[str], name: str) -> str | None:
    if name in argv:
        i = argv.index(name)
        if i + 1 >= len(argv):
            raise MigrateError(f"{name} needs a value")
        return argv[i + 1]
    return None


def plan_fingerprint(plan: dict, target: str, keep_file: bool) -> str:
    payload = json.dumps([target.lower(), keep_file, plan], sort_keys=True)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def main(argv: list[str], runner=qb.gh_runner) -> int:
    if argv[:1] == ["--test"]:
        return run_tests()
    known = {"--apply", "--keep-file", "--expect-plan", "--json", "--repo"}
    unknown = [a for i, a in enumerate(argv) if a.startswith("--") and a not in known]
    if unknown:
        sys.stderr.write(f"migrate_backlog: unknown option {unknown[0]}\nusage: migrate_backlog.py "
                         "[--repo PATH] [--keep-file] [--apply [--expect-plan SHA]] [--json] | --test\n")
        return EXIT_ERROR
    try:
        repo = _opt(argv, "--repo") or qb._git(os.getcwd(), "rev-parse", "--show-toplevel")
        if not repo:
            raise MigrateError("not inside a git repository; pass --repo")
        repo = os.path.abspath(repo)
        owner, name = qb.github_slug(repo)
        path = os.path.join(repo, "backlog.md")
        try:
            with open(path, encoding="utf-8", newline="") as fh:
                text = fh.read()
        except FileNotFoundError:
            raise MigrateError(f"{path} does not exist: nothing to migrate") from None
        if bc.unclosed_fence_line(text):
            raise MigrateError(f"{path} has an unclosed code fence at line {bc.unclosed_fence_line(text)}; fix it first")
        apply = "--apply" in argv
        keep_file = "--keep-file" in argv
        approved_plan = _opt(argv, "--expect-plan")
        if approved_plan is not None and not apply:
            raise MigrateError("--expect-plan requires --apply")
        vis = visibility(repo, runner) if apply else _try_visibility(repo, runner)
        plan = build_plan(text, vis)
        target = f"{owner}/{name}"
        fingerprint = plan_fingerprint(plan, target, keep_file)
        if not apply:
            if "--json" in argv:
                print(json.dumps(plan, ensure_ascii=False, indent=2))
            else:
                print(render_plan(plan, target, path))
                print(f"\nDry run plan fingerprint: {fingerprint}")
                print("Check the plan against backlog.md before applying.")
            return EXIT_OK
        if approved_plan is not None and approved_plan != fingerprint:
            raise MigrateError("the approved plan no longer matches; run a new dry run and confirm its plan")
        report = apply_plan(repo, plan, runner, keep_file=keep_file)
    except (MigrateError, qb.QueueError) as e:
        sys.stderr.write(f"migrate_backlog: {e}\n")
        return EXIT_ERROR
    report["refused"] = plan["refused"]
    report["left"] = plan["left"]
    if "--json" in argv:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(_render_report(report, path, keep_file=keep_file))
    return EXIT_PARTIAL if _partial(report) else EXIT_OK


def _try_visibility(repo: str, runner) -> str:
    try:
        return visibility(repo, runner)
    except qb.QueueError as e:
        sys.stderr.write(f"migrate_backlog: visibility unknown ({e}); security items are refused in this plan\n")
        return "unknown"


def _partial(report: dict) -> bool:
    return bool(report["kept"] or report["incomplete"] or report.get("error"))


def _render_report(report: dict, path: str, *, keep_file: bool = False) -> str:
    out = [f"migrate_backlog --apply: {path}"]
    made = [c for c in report["created"] if not c["reused"]]
    out.append(f"  filed {len(made)} issue(s), reused {len(report['created']) - len(made)}")
    if report["rejected_closed"]:
        out.append(f"  closed as not planned: {', '.join(report['rejected_closed'])}")
    out.append(f"  deleted {len(report['deleted'])} backlog.md item(s)"
               + ("; backlog.md deleted (nothing left)" if report["file_deleted"] else ""))
    for k in report["kept"]:
        out.append(f"  kept L{k['line']}: {k['title']} — {k['reason']}")
    for r in report["refused"]:
        out.append(f"  refused L{r['line']}: {r['reason']}")
    for i in report["incomplete"]:
        out.append(f"  incomplete {i['key']}: {i['relation']} {i.get('ref') or ''} {i.get('error', '')}".rstrip())
    if report.get("error"):
        out.append(f"  error: {report['error']}")
    if report.get("pending_path"):
        out.append(f"  pending drafts: {report['pending_path']}")
    if _partial(report):
        flags = " --keep-file" if keep_file else ""
        out.append(f"  Refresh the dry run{flags} before retrying --apply{flags}. Filed issues are reused.")
    out.append("  Commit the backlog.md change yourself.")
    return "\n".join(out)


PASS = 0
FAIL = 0


def _assert(cond: bool, label: str) -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  PASS: {label}")
    else:
        FAIL += 1
        print(f"  FAIL: {label}")


FIXTURE = """# Backlog

<!-- template
## Feature Name
- [ ] Simplest case
-->

## 1 — alpha feature

- [ ] [FEAT] First alpha item. More detail here.
  Wrapped continuation line.
  - nested note
- [ ] [FEAT] Second alpha item

## 2 — beta work

- [ ] [FIX] Beta fix needs alpha. Body text. *(blocked by: 1-alpha-feature)*

## 3 — gamma

- [ ] [DOCS] Gamma doc waits on a missing ticket *(blocked by: 9-missing-ticket)*

## 4 — delta

- [ ] [DOCS] Delta waits on gamma *(blocked by: 3-gamma)*

## Review Backlog

### PR #5 — thing (2026-01-01)

- [ ] [debt] Deferred thing, e.g. Firefox only. Needs a browser. *(deferred: needs a
  real browser)*
- [x] [debt] Done thing

### PR #6 — other

- [ ] [debt] Lone review item — `src/x.py`
- [>] [debt] Item already in a sprint

## Security Fixes — repo

- [ ] [SECURITY] Patch CVE-1 in lib

## Someday

- [ ] Someday idea one
- [ ] Someday idea two
- a plain note, not an item

## Rejected — do not re-file

- **Use a database** (2026-01-01) — overkill for a static site. Re-file only with a write path.
"""


# FIXTURE without refused items or the legacy sprint marker, which both block --apply.
FIXTURE_APPLY = re.sub(r"## 3 — gamma\n\n.*?\n\n## 4 — delta\n\n.*?\n\n", "", FIXTURE, flags=re.DOTALL)
FIXTURE_APPLY = re.sub(r"## Security Fixes — repo\n\n.*?\n\n", "", FIXTURE_APPLY, flags=re.DOTALL)
FIXTURE_APPLY = FIXTURE_APPLY.replace("- [>] [debt] Item already in a sprint\n", "")


class _FakeGh(qb._FakeGitHub):

    def __init__(self, private: bool = False):
        super().__init__(private=private)
        self.refuse_blockers = False

    def _graphql(self, query, v):
        if query == qb.ADD_BLOCKED_BY and self.refuse_blockers:
            return self._ok({"data": None, "errors": [{"message": "dependency limit reached"}]})
        return super()._graphql(query, v)


def run_tests() -> int:
    import tempfile

    print("=== migrate_backlog.py --test ===\n")
    selectors = {"GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR", qb.ENV_VAR, "XDG_CONFIG_HOME"}
    env = {k: v for k, v in os.environ.items() if k not in selectors}
    env.update({"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
                "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
                "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid"})
    saved_env = dict(os.environ)
    os.environ.clear()
    os.environ.update(env)

    def git(cwd: str, *args: str) -> None:
        subprocess.run(["git", "-c", "commit.gpgsign=false", "-c", "core.hooksPath=" + os.devnull,
                        "-C", cwd, *args], check=True, capture_output=True)

    def write(path: str, text: str) -> None:
        with open(path, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)

    def read(path: str) -> str:
        with open(path, encoding="utf-8") as fh:
            return fh.read()

    def make_repo(tmp: str, name: str, origin: str, text: str = FIXTURE_APPLY) -> str:
        repo = os.path.realpath(os.path.join(tmp, name))
        os.makedirs(repo)
        git(repo, "init", "-q", "-b", "main")
        write(os.path.join(repo, "backlog.md"), text)
        git(repo, "add", "backlog.md")
        git(repo, "commit", "-q", "--no-verify", "-m", "base")
        git(repo, "remote", "add", "origin", origin)
        return repo

    try:
        with tempfile.TemporaryDirectory() as tmp:
            _plan_tests()
            _apply_tests(tmp, make_repo, read, write)
            _review_regression_tests(tmp, make_repo, read, write)
            _retry_regression_tests(tmp, make_repo, read, write)
            _warning_tests(tmp, make_repo)
    finally:
        os.environ.clear()
        os.environ.update(saved_env)
    print(f"\n{PASS} passed, {FAIL} failed")
    return 0 if FAIL == 0 else 1


def quiet(fn, *args, **kwargs):
    import contextlib
    import io
    with contextlib.redirect_stdout(io.StringIO()):
        return fn(*args, **kwargs)


def _by_title(plan: dict, prefix: str) -> dict:
    hits = [i for i in plan["issues"] if i["title"].startswith(prefix)]
    assert len(hits) == 1, (prefix, [i["title"] for i in plan["issues"]])
    return hits[0]


def _plan_tests() -> None:
    print("Test 1: plan — groups, blockers, deferred, rejected, security, keys")
    plan = build_plan(FIXTURE, "public")
    parent = _by_title(plan, "1 — alpha feature")
    first = _by_title(plan, "[FEAT] First alpha item.")
    second = _by_title(plan, "[FEAT] Second alpha item")
    _assert(parent["kind"] == "parent" and first["parent_key"] == parent["key"] == second["parent_key"],
            "a heading with 2 open items → parent issue + 2 sub-issues")
    _assert(first["body"].startswith("More detail here.\nWrapped continuation line.\n- nested note")
            and "Migrated from `backlog.md` → 1 — alpha feature." in first["body"],
            "title = first sentence; body = the rest, wrapped lines, nested bullets and the source")
    beta = _by_title(plan, "[FIX] Beta fix needs alpha.")
    _assert(beta["blocked_by"] == [parent["key"]] and beta["parent_key"] is None and "blocked by" not in beta["body"],
            "blocked by a ticket slug → a dependency on that heading's parent issue; marker stripped")
    refused = {r["line"]: r["reason"] for r in plan["refused"]}
    gamma_line = next(n for n, ln in enumerate(FIXTURE.splitlines(), 1) if "Gamma doc" in ln)
    delta_line = gamma_line + 4
    _assert("matches no heading" in refused.get(gamma_line, ""), "a blocker slug that matches nothing refuses the item")
    _assert("refused itself" in refused.get(delta_line, ""), "an item blocked by a refused item is refused too")
    deferred = _by_title(plan, "[debt] Deferred thing, e.g. Firefox only.")
    _assert(deferred["labels"] == ["review", "deferred"] and "Deferred: needs a real browser" in deferred["body"]
            and "*(deferred" not in deferred["body"],
            "deferred → label + Deferred: line (a wrapped marker too); e.g. does not end the title")
    lone = _by_title(plan, "[debt] Lone review item")
    _assert(lone["parent_key"] is None and lone["labels"] == ["review"], "a 1-item review heading → lone issue, label review")
    someday = [i for i in plan["issues"] if i["title"].startswith("Someday idea")]
    _assert(len(someday) == 2 and all(i["parent_key"] is None and i["labels"] == ["someday"] for i in someday),
            "a role section's own items stay lone issues with the role label")
    security_line = next(n for n, ln in enumerate(FIXTURE.splitlines(), 1) if "CVE-1" in ln)
    _assert("public" in refused.get(security_line, ""), "a Security Fixes item on a public repo is refused")
    priv = build_plan(FIXTURE, "private")
    _assert(_by_title(priv, "[SECURITY] Patch CVE-1")["labels"] == ["security"],
            "the same item on a private repo is filed with label security")
    _assert("unknown" in {r["line"]: r["reason"] for r in build_plan(FIXTURE, "unknown")["refused"]}[security_line],
            "unknown visibility refuses security items too")
    rej = _by_title(plan, "Use a database")
    _assert(rej["kind"] == "rejected" and rej["reason"] == "overkill for a static site."
            and rej["refile_bar"] == "a write path" and rej["labels"] == ["deferred"],
            "a Rejected bullet → a deferred issue to close not planned, with reason and re-file bar")
    _assert(not any("Simplest case" in i["title"] for i in plan["issues"]), "an item inside an HTML comment is not migrated")
    _assert([d["text"] for d in plan["done"]] == ["[debt] Done thing"], "[x] items are listed for deletion, not filed")
    left = [r["source"] for r in plan["left"]]
    _assert(any("[>]" in s for s in left) and any("plain note" in s for s in left),
            "[>] items and plain bullets are left in place and listed")
    keys = [i["key"] for i in plan["issues"]]
    _assert(all(re.fullmatch(r"backlog-migrated:[0-9a-f]{40}", k) for k in keys) and len(set(keys)) == len(keys)
            and keys == [i["key"] for i in build_plan(FIXTURE, "public")["issues"]],
            "keys are backlog-migrated:<sha1>, unique, and stable across runs")
    long = "- [ ] [FEAT] " + "word " * 60 + "end. Second sentence."
    t, rest = split_title(long[6:])
    _assert(len(t) <= TITLE_MAX and t.endswith("…") and rest.startswith("[FEAT] word"),
            "an over-long first sentence is cut with an ellipsis and kept whole in the body")
    for indent in ("  ", "\t"):
        text = ("# Backlog\n\n## Group\n\n- [ ] First task\n"
                f"{indent}Wrapped detail\n{indent}- Nested detail\n- [ ] Keep this task\n")
        item = _by_title(build_plan(text, "public"), "First task")
        pruned, problems = tn.prune_lines(text, [item["source"]])
        expected = "".join(line for n, line in enumerate(text.splitlines(keepends=True), 1)
                           if n not in item["lines"])
        _assert(not problems and pruned == expected,
                f"the planned item span matches exactly what prune_lines removes ({indent!r})")


def _review_regression_tests(tmp: str, make_repo, read, write) -> None:
    print("\nTest 6: review regressions — title scope, sub-heading blockers, [x] safety, comments, keys")
    plan = build_plan("## 7 — t\n\n- [ ] [FEAT] Short item\n  Source: x.md\n  Done when: y passes. More.\n", "public")
    item = _by_title(plan, "[FEAT] Short item")
    _assert(item["title"] == "[FEAT] Short item" and item["body"].startswith("Source: x.md\nDone when: y passes."),
            "a checkbox line with no sentence end never runs into its Source:/Done when: lines")
    plan = build_plan("## 5 — big\n\n### 5a\n\n- [ ] [FEAT] a1\n- [ ] [FEAT] a2\n\n## 6 — next\n\n"
                      "- [ ] [FEAT] n1 *(blocked by: 5-big)*\n", "public")
    parent = _by_title(plan, "5a")
    _assert(_by_title(plan, "[FEAT] n1")["blocked_by"] == [parent["key"]],
            "a blocker heading whose items sit under a sub-heading → dependency on that sub-heading's issue")
    text = "## A\n\n- [x] fixed\n- [ ] one\n\n## C\n\n- [x] fixed\n- [ ] two\n"
    plan = build_plan(text, "public")
    _assert(not plan["done"] and sum("[x] item" in r["reason"] for r in plan["left"]) == 2,
            "identical [x] lines are left and listed in the dry run, never an --apply prune failure")
    repo = make_repo(tmp, "dupdone", "git@github.com:owner/repo.git")
    path = os.path.join(repo, "backlog.md")
    write(path, text)
    report = apply_plan(repo, build_plan(read(path), "public"), _FakeGh())
    _assert(not report["kept"] and "- [ ] one" not in read(path) and read(path).count("- [x] fixed") == 2,
            "--apply still deletes the migrated items around them")
    plan = build_plan("## Rejected — do not re-file\n\n- **Use X** <!-- note --> — too big.\n"
                      "- **Use Y** — meh.\n- **Use Y** — meh.\n", "public")
    rej = [i["title"] for i in plan["issues"] if i["kind"] == "rejected"]
    _assert(rej == ["Use X", "Use Y"] and any("duplicate of line" in r["reason"] for r in plan["refused"]),
            "a Rejected bullet with an inline comment is migrated; a duplicate bullet is refused, not batched")
    plan = build_plan("## Someday\n\n- [ ] *(deferred: later)*\n", "public")
    _assert(not plan["issues"] and "no title" in plan["refused"][0]["reason"], "an item with no title is refused")
    plan = build_plan("## 5 — big\n\n- [>] [FEAT] in a sprint\n\n## 6 — next\n\n"
                      "- [ ] [FEAT] n1 *(blocked by: 5-big)*\n", "public")
    _assert("still in a sprint" in plan["refused"][0]["reason"],
            "a blocker heading with a [>] item still running refuses the blocked item")
    plan = build_plan("## Export\n\nShared done-when: CSV opens in Excel.\n\n### UI\n\n- [ ] [FEAT] button\n"
                      "- [ ] [FEAT] dialog\n", "public")
    _assert("Shared done-when: CSV opens in Excel." in _by_title(plan, "UI")["body"],
            "an outer heading's prose the deletion drains away is carried into the issue")
    plan = build_plan("## Review Backlog\n\n### Cleanup\n\n- [ ] [debt] a\n- [ ] [debt] b\n\n"
                      "### Cleanup\n\n- [ ] [debt] c\n- [ ] [debt] d\n", "public")
    _assert(len([i for i in plan["issues"] if i["kind"] == "parent"]) == 1
            and sum("repeats line" in r["reason"] for r in plan["refused"]) == 2,
            "a repeated heading path is filed once; the twin's items are refused, never merged")
    plan = build_plan("## 7 — t\n\n- [ ] [FEAT] Tabbed item\n\t- tab-indented detail\n", "public")
    _assert("tab-indented detail" in _by_title(plan, "[FEAT] Tabbed item")["body"],
            "a tab-indented sub-bullet lands in the body (prune deletes it too)")


def _apply_tests(tmp: str, make_repo, read, write) -> None:
    print("\nTest 2: --apply — files, closes rejected, deletes confirmed lines only")
    repo = make_repo(tmp, "refused", "https://github.com/owner/repo.git", FIXTURE)
    gh = _FakeGh()
    try:
        apply_plan(repo, build_plan(read(os.path.join(repo, "backlog.md")), "public"), gh)
        gated = False
    except MigrateError as e:
        gated = "3 open item(s)" in str(e)
    _assert(gated and not gh.issues and read(os.path.join(repo, "backlog.md")) == FIXTURE,
            "a refused open item stops --apply before anything is filed (it would hide the filed issues)")
    active = FIXTURE_APPLY + "\n- [>] [debt] Finish the legacy sprint\n"
    repo = make_repo(tmp, "inflight", "https://github.com/owner/repo.git", active)
    gh = _FakeGh()
    try:
        apply_plan(repo, build_plan(active, "public"), gh)
        gated = False
    except MigrateError as e:
        gated = "reconcile-harness.py with AGENT_QUEUE_BACKEND=backlog" in str(e)
    _assert(gated and not gh.issues and read(os.path.join(repo, "backlog.md")) == active,
            "an in-flight marker stops --apply before any issue creation or file deletion")
    repo = make_repo(tmp, "apply", "https://github.com/owner/repo.git")
    path = os.path.join(repo, "backlog.md")
    gh = _FakeGh()
    plan = build_plan(read(path), visibility(repo, gh))
    report = apply_plan(repo, plan, gh)
    text = read(path)
    by_title = {i["title"]: n for n, i in gh.issues.items()}
    parent_n = by_title["1 — alpha feature"]
    _assert(gh.issues[by_title["[FEAT] First alpha item."]]["parent"] == parent_n
            and gh.issues[by_title["[FEAT] Second alpha item"]]["parent"] == parent_n,
            "sub-issues are linked to their parent")
    _assert(gh.issues[by_title["[FIX] Beta fix needs alpha."]]["blockedBy"] == [parent_n],
            "the blocked-by marker became addBlockedBy on the heading's issue")
    rej = gh.issues[by_title["Use a database"]]
    _assert(rej["state"] == "CLOSED" and rej["stateReason"] == "NOT_PLANNED"
            and any("Reason: overkill for a static site." in c["body"] for c in rej["comments"]),
            "a rejected entry is closed not planned with the reason comment")
    listed = qb.github_rejected({"repo": repo}, gh)["entries"]
    _assert([e["title"] for e in listed] == ["Use a database"] and listed[0]["refile_bar"] == "a write path",
            "queue_backend rejected lists the migrated entry")
    _assert(all(qb.QUEUE_LABEL in i["labels"] for i in gh.issues.values()), "every filed issue carries task-queue")
    _assert(not any(s in text for s in ("First alpha", "Beta fix", "Lone review", "Someday idea", "Use a database",
                                        "nested note", "Wrapped continuation")),
            "confirmed items, their wrapped lines and rejected bullets are deleted")
    _assert("Done thing" not in text, "a complete run deletes the [x] lines too")
    _assert("plain note" in text, "plain-bullet lines stay")
    _assert("## 1 — alpha feature" not in text and "## Rejected" not in text and "## Someday" in text,
            "emptied headings go; headings with surviving lines stay")
    _assert(not report["kept"] and not report.get("error"), "a clean apply keeps nothing it planned to move")

    print("\nTest 3: --apply — re-run reuses; a partial run keeps every unconfirmed line")
    repo = make_repo(tmp, "partial", "git@github.com:owner/repo.git")
    path = os.path.join(repo, "backlog.md")
    gh = _FakeGh()
    gh.refuse_blockers = True
    report = apply_plan(repo, build_plan(read(path), "public"), gh)
    text = read(path)
    _assert("Beta fix" in text and "First alpha" in text and "Second alpha" in text and "Lone review" not in text,
            "a failed blocker relation keeps that line and its blocker's group (so a re-run resolves it); others go")
    kept = {k["title"]: k["reason"] for k in report["kept"]}
    _assert(kept.get("[FIX] Beta fix needs alpha.") == "issue or relation not confirmed"
            and kept.get("[FEAT] First alpha item.", "").startswith("filed; kept until"),
            "the report names the unconfirmed line and the filed lines held for it")
    _assert(quiet(main, ["--repo", repo, "--apply", "--json"], runner=gh) == EXIT_PARTIAL, "the CLI exits 3 on a partial run")
    gh.refuse_blockers = False
    n_before = len(gh.issues)
    checkbox = next(line for line in text.splitlines() if "*(blocked by: 1-alpha-feature)*" in line)
    edited = text.replace(checkbox + "\n", checkbox + "\n  - edited nested note\n")
    write(path, edited)
    edited_plan = build_plan(edited, "public")
    beta = _by_title(edited_plan, "[FIX] Beta")
    beta_n = next(n for n, i in gh.issues.items() if i["title"] == beta["title"])
    filed_body = gh.issues[beta_n]["body"]
    report = apply_plan(repo, edited_plan, gh)
    _assert(read(path) == edited and len(gh.issues) == n_before and gh.issues[beta_n]["body"] == filed_body
            and any(i["key"] == beta["key"] and i["relation"] == "content" and i["ref"] == f"#{beta_n}"
                    for i in report["incomplete"]),
            "a same-key edit keeps the backlog text and identifies the differing GitHub issue")
    gh.issues[beta_n]["body"] = filed_body.replace("Body text.", "Body text.\n- edited nested note").replace("\n", "\r\n")
    report = apply_plan(repo, build_plan(read(path), "public"), gh)
    _assert(len(gh.issues) == n_before and all(c["reused"] for c in report["created"])
            and bool(gh.issues[beta_n]["blockedBy"]) and "Beta fix" not in read(path) and "First alpha" not in read(path),
            "a re-run reuses the filed issue, completes the relation and deletes the line")

    repo = make_repo(tmp, "dropped", "git@github.com:owner/repo.git")
    path = os.path.join(repo, "backlog.md")
    gh = _FakeGh()
    gh.fail_after = 12  # gh dies part-way through filing
    report = apply_plan(repo, build_plan(read(path), "public"), gh)
    survivors = read(path)
    _assert(bool(report.get("error")) and "Someday idea two" in survivors and "Use a database" in survivors,
            "gh failing mid-run → unfiled items stay in backlog.md")
    gh.fail_after = None
    gh.calls.clear()
    n_before = len(gh.issues)
    report = apply_plan(repo, build_plan(read(path), "public"), gh)
    titles = [i["title"] for i in gh.issues.values()]
    _assert(len(titles) == len(set(titles)), "re-run after a dropped gh files no duplicate issue")
    _assert("Someday idea two" not in read(path) and not report["kept"], "the re-run finishes the migration")

    print("\nTest 4: --apply — file deleted when only headings remain; changed file refuses deletion")
    repo = make_repo(tmp, "empty", "git@github.com:owner/repo.git")
    path = os.path.join(repo, "backlog.md")
    write(path, "# Backlog\n\n## 7 — one\n\n- [ ] [FEAT] Only item\n- [x] [FEAT] Shipped\n\n## Someday\n\n- [ ] Idea\n")
    gh = _FakeGh()
    report = apply_plan(repo, build_plan(read(path), "public"), gh)
    _assert(report["file_deleted"] and not os.path.exists(path), "nothing left → backlog.md is deleted, [x] lines too")

    repo = make_repo(tmp, "keep-file", "git@github.com:owner/repo.git", "# Backlog\n\n## Now\n\n- [ ] Move this task\n")
    path = os.path.join(repo, "backlog.md")
    gh = _FakeGh()
    original = read(path)
    plan = build_plan(original, visibility(repo, gh))
    fingerprint = plan_fingerprint(plan, "owner/repo", keep_file=True)
    args = ["--repo", repo, "--apply", "--expect-plan", fingerprint]
    other_visibility = plan_fingerprint(build_plan(original, "private"), "owner/repo", keep_file=True)
    _assert(quiet(main, [*args[:-1], other_visibility, "--keep-file"], runner=gh) == EXIT_ERROR
            and not gh.issues and read(path) == original, "a changed visibility invalidates the approved plan")
    _assert(quiet(main, args, runner=gh) == EXIT_ERROR and not gh.issues and read(path) == original,
            "leaving out --keep-file invalidates the approved plan without changing any state")
    code = quiet(main, [*args, "--keep-file"], runner=gh)
    _assert(code == EXIT_OK and _only_headings(read(path)) and len(gh.issues) == 1
            and all(qb.QUEUE_LABEL in issue["labels"] for issue in gh.issues.values()),
            "--keep-file migrates and prunes the queue while retaining the file for separate approval")
    write(path, "# Backlog\n\n- [ ] [FEAT] Moving target\n")
    plan = build_plan(read(path), "public")
    write(path, "# Backlog\n\n- [ ] [FEAT] Moving target\n- [ ] [FEAT] added meanwhile\n")
    try:
        apply_plan(repo, plan, gh)
        changed = False
    except MigrateError as e:
        changed = "changed while migrating" in str(e)
    _assert(changed and "added meanwhile" in read(path), "a backlog.md edited mid-run is never pruned")
    _assert(quiet(main, ["--repo", repo, "--json"], runner=gh) == EXIT_OK and "Moving target" in read(path),
            "the default run is a dry run: nothing deleted")


def _retry_regression_tests(tmp: str, make_repo, read, write) -> None:
    from unittest.mock import patch

    print("\nTest 7: --apply — edited retries, deferral metadata and retained source content")
    linked_text = ("# Backlog\n\n## Work\n\n- [ ] [FIX] Blocker\n\n## Follow-up\n\n"
                   "- [ ] [FIX] Dependent. Keep this context. *(blocked by: work)*\n")
    for name in ("edited-title", "remote-deferral"):
        repo = make_repo(tmp, name, "https://github.com/owner/repo.git", linked_text)
        path = os.path.join(repo, "backlog.md")
        gh = _FakeGh()
        gh.refuse_blockers = True
        apply_plan(repo, build_plan(read(path), "public"), gh)
        dependent = next(n for n, i in gh.issues.items() if i["title"] == "[FIX] Dependent.")
        gh.refuse_blockers = False
        if name == "edited-title":
            write(path, read(path).replace("Dependent.", "Renamed dependent."))
            report = apply_plan(repo, build_plan(read(path), "public"), gh)
            retained = os.path.exists(path) and "Renamed dependent." in read(path)
            conflicted = any(i["relation"] == "content" and i["ref"] == f"#{dependent}" for i in report["incomplete"])
            _assert(len(gh.issues) == 2 and retained and conflicted,
                    "editing a retained checkbox identifies the original issue instead of creating a duplicate")
            if not retained:
                continue
            gh.issues[dependent]["title"] = "[FIX] Renamed dependent."
        else:
            blocker = next(n for n, i in gh.issues.items() if i["title"] == "[FIX] Blocker")
            qb.github_defer({"repo": repo, "ref": f"#{blocker}", "reason": "wait for vendor"}, gh)
            body = gh.issues[blocker]["body"]
            gh.issues[blocker]["body"] = "User-authored content.\n\n" + body
            report = apply_plan(repo, build_plan(read(path), "public"), gh)
            _assert(any(i["relation"] == "content" and i["ref"] == f"#{blocker}" for i in report["incomplete"]),
                    "a queue deferral does not hide user edits before the key marker")
            gh.issues[blocker]["body"] = body
        report = apply_plan(repo, build_plan(read(path), "public"), gh)
        _assert(not report["kept"] and report["file_deleted"] and len(gh.issues) == 2
                and bool(gh.issues[dependent]["blockedBy"]),
                f"retry completes the original dependency and prunes the source ({name})")

    text = "# Backlog\n\n## Work\n\n- [ ] First\n- [ ] Second\n"
    plan = build_plan(text, "public")
    first_key = _by_title(plan, "First")["key"]
    pinned_text = _pin_item_keys(text, plan)
    edited = "".join(line for line in pinned_text.splitlines(keepends=True) if not line.startswith("- [ ] Second"))
    retry = build_plan(edited, "public")
    _assert(not retry["refused"] and [i["key"] for i in retry["issues"]] == [first_key],
            "deleting one checkbox removes its migration key with it")
    first = next(line for line in pinned_text.splitlines() if line.startswith("- [ ] First"))
    pruned, problems = tn.prune_lines(pinned_text, [first])
    _assert(not problems and "- [ ] First" not in pruned and "- [ ] Second" in pruned,
            "the file-queue pruner accepts a retained checkbox with migration metadata")
    edited_first = first + " *(deferred: wait for vendor)*"
    edited = pinned_text.replace(first, edited_first)
    retry = build_plan(edited, "public")
    _assert(not retry["refused"] and any(i["key"] == first_key and "Deferred: wait for vendor" in i["body"]
                                         for i in retry["issues"]),
            "text appended after a migration key preserves the item's identity")
    pruned, problems = tn.prune_lines(edited, [edited_first])
    _assert(not problems and "- [ ] First" not in pruned and "- [ ] Second" in pruned,
            "the file-queue pruner accepts a checkbox with a deferred marker after its key")

    text = "# Backlog\n\n- [ ] Explain the `<!--` syntax\n- [ ] Another item\n"
    repo = make_repo(tmp, "literal-comment", "https://github.com/owner/repo.git", text)
    path = os.path.join(repo, "backlog.md")
    gh = _FakeGh()
    plan = build_plan(text, "public")
    report = apply_plan(repo, plan, gh)
    _assert(report["file_deleted"] and [i["title"] for i in gh.issues.values()] ==
            ["Explain the `<!--` syntax", "Another item"],
            "writing source keys preserves a literal HTML comment opener in a checkbox")

    repo = make_repo(tmp, "concurrent-edit", "https://github.com/owner/repo.git", text)
    path = os.path.join(repo, "backlog.md")
    edited = text + "- [ ] Concurrent edit\n"
    gh = _FakeGh()
    original_build_plan = build_plan

    def edit_during_replan(pinned, visibility):
        write(path, edited)
        return original_build_plan(pinned, visibility)

    with patch(f"{__name__}.build_plan", side_effect=edit_during_replan):
        try:
            apply_plan(repo, plan, gh)
        except MigrateError as error:
            detected_edit = "changed while migrating" in str(error)
        else:
            detected_edit = False
    _assert(detected_edit and read(path) == edited and not gh.issues,
            "an edit during migration key planning is retained before any remote filing")

    text = linked_text.replace("[FIX] Blocker", "[FIX] Blocker *(deferred: source reason)*")
    repo = make_repo(tmp, "edited-deferral", "https://github.com/owner/repo.git", text)
    path = os.path.join(repo, "backlog.md")
    gh = _FakeGh()
    gh.refuse_blockers = True
    apply_plan(repo, build_plan(read(path), "public"), gh)
    blocker = next(n for n, i in gh.issues.items() if i["title"] == "[FIX] Blocker")
    gh.issues[blocker]["body"] += "\n\nUser note."
    qb.github_defer({"repo": repo, "ref": f"#{blocker}", "reason": "first queue reason"}, gh)
    qb.github_defer({"repo": repo, "ref": f"#{blocker}", "reason": "current queue reason"}, gh)
    body = gh.issues[blocker]["body"]
    _assert("User note." in body and "first queue reason" not in body
            and qb._deferred_reason(gh.issues[blocker]) == "current queue reason",
            "a user note after the migration key survives replacement of queue-owned deferral")
    gh.issues[blocker]["body"] = body.replace("\n\nUser note.", "")
    gh.refuse_blockers = False
    original = read(path)
    write(path, original.replace("source reason", "new source reason"))
    report = apply_plan(repo, build_plan(read(path), "public"), gh)
    _assert(any(i["relation"] == "content" and i["ref"] == f"#{blocker}" for i in report["incomplete"])
            and "new source reason" in read(path),
            "a queue deferral does not hide a changed source deferral")
    write(path, original)
    report = apply_plan(repo, build_plan(read(path), "public"), gh)
    _assert(report["file_deleted"] and len(gh.issues) == 2
            and qb._deferred_reason(gh.issues[blocker]) == "current queue reason",
            "queue deferral preserves source content and reports the latest queue reason")

    role_text = "# Backlog\n\n## Someday\n\nShared conditions for later.\n\n- [ ] [FIX] Idea\n"
    repo = make_repo(tmp, "role-notes", "https://github.com/owner/repo.git", role_text)
    path = os.path.join(repo, "backlog.md")
    gh = _FakeGh()
    report = apply_plan(repo, build_plan(read(path), "public"), gh)
    surviving_source = "" if report["file_deleted"] else read(path)
    _assert("Shared conditions for later." in surviving_source or
            any("Shared conditions for later." in i["body"] for i in gh.issues.values()),
            "pruning the last checkbox preserves shared role-section prose")

    fence_text = "# Backlog\n\n```text\nFollow this procedure.\n```\n"
    repo = make_repo(tmp, "standalone-fence", "https://github.com/owner/repo.git", fence_text)
    path = os.path.join(repo, "backlog.md")
    gh = _FakeGh()
    report = apply_plan(repo, build_plan(read(path), "public"), gh)
    _assert(not report["file_deleted"] and read(path) == fence_text and not gh.issues,
            "a standalone fenced procedure keeps the backlog and is preserved verbatim")
    text = "# Backlog\n\n## Procedure\n\nShared context.\n\n" + fence_text.split("\n\n", 1)[1]
    write(path, text + "\n- [ ] [FIX] Item below the fence\n")
    report = apply_plan(repo, build_plan(read(path), "public"), gh)
    _assert(not report["file_deleted"] and read(path).rstrip() == text.rstrip() and len(gh.issues) == 1,
            "pruning a checkbox preserves prose and fences in the same section")

    for stored in (False, True):
        text = "# Backlog\n\n- [ ] [FIX] Existing item\n"
        repo = make_repo(tmp, f"content-conflict-{stored}", "https://github.com/owner/repo.git", text)
        path = os.path.join(repo, "backlog.md")
        plan = build_plan(read(path), "public")
        item = plan["issues"][0]
        gh = _FakeGh()
        if stored:
            qb.github_create({"repo": repo, "items": [_draft(item)], "queue_limits": qb.NO_QUEUE_WRITE},
                             gh, legacy_import=True)
        gh.add(item["title"], qb._issue_body("Different body", qb._KEY_MARKER.format(item["key"])))
        report = apply_plan(repo, plan, gh)
        _assert(report["kept"] and report["incomplete"][0]["relation"] == "content"
                and not report["pending"] and not qb.read_pending(repo) and "- [ ] [FIX] Existing item" in read(path),
                f"content conflict keeps the source and retires its automatic draft (already stored: {stored})")
        write(path, "# Backlog\n")
        published = qb.github_publish({"repo": repo}, gh)
        _assert(not published["pending"] and not published["incomplete"] and len(gh.issues) == 1,
                "publish never retries an abandoned conflicting draft")


def _warning_tests(tmp: str, make_repo) -> None:
    print("\nTest 5: queue_backend list warns on a github.com repo still on the file queue")
    repo = make_repo(tmp, "warn", "https://github.com/owner/repo.git")
    code, data = qb.handle("list", {"contract": 1, "repo": repo, "full_scan": True}, {})
    assert data is not None
    n = qb.backlog_open_items(repo)
    want = f"backlog.md has {n} open item(s); this repo stays on the file queue until you run migrate_backlog.py"
    _assert(code == 0 and want in data["warnings"], f"the warning names the open item count ({n})")
    other = make_repo(tmp, "elsewhere", "https://git.example.org/owner/repo.git")
    code, data = qb.handle("list", {"contract": 1, "repo": other, "full_scan": True}, {"XDG_CONFIG_HOME": tmp})
    assert data is not None
    _assert(code == 0 and not any("migrate_backlog" in w for w in data["warnings"]),
            "a non-GitHub repo on the file queue gets no migration warning")


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
