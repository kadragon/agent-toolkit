# Queue backend contract (version 1)

Every queue read or write goes through `../scripts/queue_backend.py`; callers never parse
`backlog.md` or call an issue tracker for queue data directly. Design record:
`docs/design/github-issues-queue.md` in the agent-toolkit repo.

## Invocation

```bash
QB="<absolute directory of this file>/../scripts/queue_backend.py"
printf '%s' '{"contract": 1, "repo": "/abs/toplevel", "full_scan": false, "parked": false}' \
  | python3 "$QB" list
```

`<op>` is the only argument; one JSON object on stdin, one JSON object on stdout, diagnostics on
stderr. Every request carries `"contract": 1` and `"repo"` (the absolute repo toplevel).

| Exit | Meaning | Caller action |
|------|---------|---------------|
| 0 | ok — stdout holds the response | use it |
| 2 | op unsupported by the resolved backend | report the item and the requested action for the user to do by hand |
| 1 | error (bad request, unreadable queue, backend failure) | stop and relay stderr |

## Backend resolution

First match wins:

1. `AGENT_QUEUE_BACKEND` — `backlog`, `github`, or an adapter command line (shell-split; on
   Windows backslashes stay literal).
2. `origin` host `github.com` → `github`, **unless `backlog.md` has open `- [ ]` items**
   (including parked items) **or legacy `- [>]` items with a file sprint claim** in
   `tasks.md` under `## Covers`. For a
   `list` with `ref`, the check reads `backlog.md` as committed at `ref`. An unreadable (not
   absent) `backlog.md` is an error, never a switch to `github`. `describe` honors `ref` the same way,
   so a caller resolves the backend its `list` calls will use. `describe` and `list` on such a repo include the
   warning `backlog.md has N open item(s); this repo stays on the file queue until you run
   migrate_backlog.py` for unchecked items (*Moving a file queue to issues*).
   For legacy in-flight items, they warn to finish the sprint or reconcile it before migration.
   The dry run lists these items and `migrate_backlog.py --apply` stops until they are resolved.
   A legacy marker without a file claim leaves the issues backend active and emits a recovery
   warning. Use the explicit `backlog` backend for reconciliation only when the marker is confirmed file work.
3. `${XDG_CONFIG_HOME:-~/.config}/agent-toolkit/queue-backends.json`, keyed by `origin` host:
   `{"hosts": {"git.example.org": ["python3", "/abs/path/adapter.py"]}}` → that command.
4. `backlog`.

An adapter is run as `<command...> <op>` with the request on stdin; its stdout, stderr and exit
code (0 / 2, anything else → 1) pass through. Stdout on exit 0 must be one JSON object.

## Ops

| Op | Required | Input | Output |
|----|----------|-------|--------|
| `describe` | yes | optional `ref` (resolve as a `list` with that `ref` would), `verify_visibility` (boolean) | `backend`, `contract`, `visibility` (`public`/`private`/`unknown`), `ops`, `close_ref_template`, optional `warnings[]` and `grooming_writes` (boolean) |
| `list` | yes | `full_scan`, `parked`, optional `ref` (read the queue as committed at that rev), `tasks` (path) | `candidates[]`, `parked[]`, `claimed[]`, `warnings[]` |
| `show` | yes | `ref`, optional `rev` (`backlog`: the `rev` a `list` returned) | `ref`, `title`, `body`, `labels`, `blocked_by[]`, `parent`, `url` |
| `create` | yes | `items[]`: `key`, `title`, `body`, `labels`, `parent_key`, `blocked_by[]`; optional `queue_limits` | `created[]` (`key`, `ref`, `url`, `reused`), `incomplete[]`, `pending[]` (+ `pending_path`, `error`, `withheld_security` when applicable) |
| `rejected` | yes | optional `rev` (historical file queue) | `entries[]`: `ref`, `title`, `reason`, `refile_bar` |
| `reject` | no | `ref`, `reason`, `refile_bar`, optional `expected_updated_at` and `queue_limits` for grooming | `ref` |
| `defer` | no | `ref`, `reason`, optional `expected_updated_at` and `queue_limits` for grooming | `ref` |
| `publish` | no | optional `queue_limits` | as `create`, for the pending store's drafts |
| `inventory` | no | optional `ref` (resolve as a `list` with that `ref` would), `grooming` (boolean) | `entries[]`: `ref`, `title`, `body`, `url` for every open queue item, including claimed and parked items |
| `edit` | no | `ref`, `expected_updated_at`, at least one of `title`, `add_labels` or `remove_labels`, optional `queue_limits` | `ref` |

`candidates[]` entries: `id`, `ref`, `title`, `tag`, `labels`, `items[]`, `url`, and `counts`
(`open`/`deferred`/`blocked`), in selection order. `parked[]`: `ref`, `kind`
(`blocked`/`deferred`/`needs-decision`), `payload`. `claimed[]`: `ref`, `by` (the worktree holding it). A
`backlog` `list` also returns `rev`: the commit SHA its `ref` resolved to, or `null`.
With automatic backend selection on GitHub, a historical file `show` or `rejected` request
reads that snapshot even when it has no open items. An explicit backend override still applies.

Forge constraints the contract keeps: a claim needs no remote write, closing happens through the
PR/commit closing keyword (`close_ref_template`), and no required op removes a label or edits an
existing item.

## Local wave reservations

The built-in queues share a reservation store in the Git common directory. Reservations
participate in normal queue claims across linked worktrees. These operations have no remote
write side effects. The generic adapter contract is unchanged.

| Op | Additional input | Output |
|----|------------------|--------|
| `prepare-wave` | None | Full queue snapshot with pinned `base` and `backend` |
| `reserve-wave` | `base`, exact candidate objects in `units[]` | `base`, `reservations[]` with one ID per unit |
| `bind-wave` | `assignments[]` containing `reservation`, `ref`, absolute `delivery` receipt path | Revalidated reservations bound to their receipts |
| `claim-reservation` | `reservation`, `base`, `ref`, `delivery` | `worktree`, `branch`, `candidate`, `base`, `covers[]` after writing the worktree claim |
| `release-reservation` | `reservation` | `released` (false if already released or claimed) |

Prepare and reserve use the locally fetched `origin/HEAD`. Binding rechecks that base and
the selection before delivery. Claim checks current eligibility and creates the worktree at
the reserved commit. Retry interrupted publication with the same reservation and receipt.
If only the success output was lost, verify the branch, base and active claim in the handoff's
worktree before resuming there. Release changes only the reservation store. A lock during
publication preserves the worktree for retry. Normal claim diagnostics include reservation IDs.

## Filing findings

Send `create` a stable key within the writer's scope and enough evidence in the body to act on
the finding. Read prior decisions through `rejected` wherever the writer checks for them. When
`create` returns `edit_file`, use the writer's existing file template and file-presence rules.
For GitHub, the standing grant in `git-authorization.md` → *Queue writes* covers interactive,
`--auto`, dispatched and unattended runs. Pass the archived `queue_limits` (default `none`).
In a standalone run, pass `no-queue-write` if the user expressly forbade queue writes.
Report created refs, incomplete relations and pending keys with their `pending_path`. Let
`create` manage the failure-only store. An error or unsupported op is never an `edit_file` response.
For GitHub, start each issue title, including a parent's, with a prefix from *Triage validation*
below. Assign exactly one priority label `p0`–`p3` per draft, defaulting to `p2` when no specific
priority is established. Add source and parking labels where applicable. Convert commit tags
such as `[DOCS]` and `[REFACTOR]` to the queue's `[DOC]` and `[DEBT]` respectively.

Before persisting a security finding, read `describe` with `"verify_visibility": true`. On
public repositories, keep the finding out of queue items, file edits and pending drafts. Hold
the finding in-session if verification fails. A non-GitHub file queue reporting `unknown`
keeps its existing behavior. Mark private security drafts with the `security` label. GitHub
`create` and `publish` recheck visibility for these drafts. If visibility is public or
unverified, they return a `withheld_security` count that callers report without item details.
`publish` removes a previously private draft when the repository is confirmed public, and
retains it for retry when the check is unavailable. Consult the review cycle's consolidation
guide for the draft advisory route.

## Built-in `backlog` backend

- `describe`: `visibility` `unknown` by default. With `verify_visibility: true` and a
  `github.com` origin, it checks visibility through GitHub and keeps the same file backend.
  `close_ref_template` is `null` (closure is the cycle's `prune-backlog` plus the
  `CHANGELOG.md` entry), and `ops` excludes `reject`/`defer` (exit 2).
- `list` runs `backlog_candidates.py --json --counts` (plus `--full-scan`, `--ref`, `--tasks`)
  and maps each row: `ref` = `id` = `<source>:<line>` (`backlog.md:14`, `tasks.md:1`), `title` =
  heading, `items[]` = the group's open, unparked, unclaimed item texts in document order
  (tokenizer-folded: wrapped lines joined, checkbox prefix dropped), `tag` = the `[TYPE]` every
  listed item shares (else `""`), `labels` = `[]`, `url` = `""`, `counts` from `--counts`. A
  `tasks.md` h1 sprint block carries `items: []`. `parked[]` comes from `--parked --json`, one
  entry per marker; `claimed[]` from the same `.worktrees/` claim scans (items and sprint
  blocks); `warnings[]` is the script's stderr (claim skips, truncation, zero-candidate
  diagnosis, fence warnings).
- `list` pins `ref` to one SHA for every read; on the working tree, a queue that changes between
  its reads fails with exit 1 (retry) rather than pairing one group's title with another's items.
- `show` takes `backlog.md:<line>` or `tasks.md:<line>` naming a heading or a checkbox item.
  Line numbers are those of the queue `list` read: pass `list`'s `rev` back as `rev` when it
  listed with `ref`. A heading gives its region as `body` (a `tasks.md` h1 runs to the next h1) and the nearest enclosing heading as `parent`; an item
  gives its raw lines as `body`, its text without markers as `title`, its
  `*(blocked by: …)*` payloads as `blocked_by`, and its heading as `parent`.
- `create` answers `{"edit_file": "backlog.md"}`: the caller writes the item by hand with the
  existing templates (`harness-init/references/backlog-template.md`). File queues retain their
  heading order and markers and have no triage labels or GitHub title validation.
- `rejected` reads the plain bullets under `## Rejected — do not re-file`
  (`- **<title>** — <reason>. Re-file only with <bar>.`) into `title` / `reason` / `refile_bar`.

## `github` backend

Reads `origin`'s `owner/name` and queries `gh api graphql`. `gh` missing or unauthenticated is a
hard error (exit 1, naming `gh auth login`) on a read, never a `backlog.md` fallback.

- `describe`: `visibility` from GitHub, `ops` every op above, `close_ref_template`
  `"Closes {ref}"`. Pass `verify_visibility: false` for local checks that only need the
  backend. It skips the GitHub request and reports `visibility: unknown`.
- **Trust gate.** Only open issues labelled `task-queue` **and** authored by
  `OWNER`/`MEMBER`/`COLLABORATOR` are queue items; another author's labelled issue is skipped
  with a warning. Comments are never read.
- **Refs.** `#N` for this repo, `owner/name#N` for a linked issue elsewhere.
- **Groups.** An open sub-issue of a queue issue is never a standalone candidate. A queue issue
  with open sub-issues is one candidate whose `items[]` are its eligible sub-issues' titles —
  each a same-repo queue item that is not claimed, blocked or parked by label — with `item_refs[]`
  (parallel refs) and `excluded[]` (`ref`, `reason`) naming the rest. `counts` cover every open
  sub-issue, with `counts.deferred` covering both parking labels. A lone issue carries itself:
  `items` `[title]`, `item_refs` `[ref]`. A parent with no eligible sub-issue is left out when
  all are claimed. When all non-claimed children are parked by label, its kind is
  `needs-decision` if any need a decision or `deferred` otherwise. Its kind is
  `blocked` for other exclusions. `tag` is the `[TYPE]` title prefix the items share.
- **Parking.** An open `blockedBy` issue parks it (`blocked`, payload: the open blocker refs); a
  closed blocker is ignored. Either parking label also parks the issue. `needs-decision` takes
  precedence over `deferred` if both labels exist. Its kind is `needs-decision` and its payload
  is the optional `Needs decision: <reason>` body line. For `deferred`, the payload is its
  `Deferred: <reason>` body line. A missing reason yields an empty payload.
- **Claims** (`claimed[]`, no remote write): (a) a live `.worktrees/` worktree's
  `## Covers` in its `tasks.md` or an archived contract registered to that worktree
  (this checkout and the main worktree too when the request has `ref`); (b) an open PR in
  `closedByPullRequestsReferences` by an `OWNER`/`MEMBER`/`COLLABORATOR` author, `by` = its URL
  (another author's PR is ignored with a warning); (c) a closing keyword in a commit on the local
  default branch not yet on `origin` (`origin/HEAD`, else `origin/main`/`origin/master`;
  unresolvable → a warning, never a failed `list`).
- **Order.** `someday` candidates stay after the regular queue. Within each partition, order by
  `security` first, then `p0` through `p3`, then issue number ascending. No priority means
  `p2`, and an existing issue with conflicting priorities uses the most urgent label.
  A group ranks by the best security and priority pair from its eligible children and any
  explicit security or priority label on its parent. It ignores `someday` children in the
  regular queue. A parent labelled `someday` or a group whose
  eligible children are all `someday` stays in the tail. Ties use the parent's issue number.
  The fast path caps this order at 3 and `full_scan` returns it uncapped.
- **Paging.** Every connection selection reads (issues, labels, blockers, sub-issues, closing
  PRs) is paged up to a page limit. Hitting it sets `incomplete: true` with a warning, leaves out
  any issue read only in part, any child whose same-repo parent was unread, and any parent with
  a same-repo open queue child that was unread. It fails with exit 1 when no candidate remains.
  `ref` and `tasks` in a `list` request are ignored.
- `show` takes `#N`, refuses an issue that fails the trust gate, and returns `blocked_by` as its
  open blockers plus the issue `state`.
- `inventory` reads the trusted open issue connection to the end, including sub-issues and
  parents. Use it to check for duplicates regardless of whether an issue can be picked. Failed
  or stalled pagination returns exit 1 without a partial response.
  For grooming, `"grooming": true` adds `labels`, `updated_at` (UTC timestamp),
  `queue_filed` (boolean from the filing marker), `decision_reason`, `deferred_reason`, and
  `blocked` (boolean for an open blocker). This read returns exit 1 if a nested connection
  exceeds the paging limit. Callers can recognize an adapter that lacks grooming inventory
  by an unsupported response or by absent grooming fields.

### `github` writes

Writes run under the standing `queue-write` grant (`git-authorization.md` → *Queue writes*): no
per-run approval, in attended and unattended runs alike, and no working-tree change.

- `create` validates every item's shape and triage first (one-line `key` without `-->`, unique
  in the batch, never its own parent or blocker; `title`; string `body`; `parent_key` and each `blocked_by` entry a
  batch key, a known `queue-key`, or `#N` / `owner/name#N`) — a bad request is exit 1 and stores
  nothing. It scans issue bodies for the batch's own and referenced
  `<!-- queue-key: <key> -->` markers on issues filed by trusted authors (open or closed, any
  label). The scan stops when all needed matches are found or the connection ends. It reads
  relation details only for reused issues, creates missing labels (`task-queue` plus the items'
  labels), files unmatched items with their marker, and reports matches with `reused: true`.
  A recurring finding can set `refile_completed: true` on its item.
  When its match was closed as completed, `create` files the recurrence with a marker derived
  from its key and the completed issue number. Retries find the same recurrence. A match closed
  without completion is reported in `incomplete[]` as `relation: "rejected"` and is not stored.
  Relations follow: `parent_key` → `addSubIssue`, `blocked_by` →
  `addBlockedBy`, each skipped when the issue already has it. An item with relations is filed
  **without** `task-queue` and gets the label only once every relation landed, so `list` never
  offers it half-linked. A relation GitHub refuses lands in `incomplete[]` (`key`, `relation`
  `parent`/`blocked_by`, `ref`, `error`). An issue GitHub refuses as invalid (HTTP 400/422) lands
  there as `relation: "create"` and is not stored — the same draft can never succeed.
- **Triage validation.** Each new draft title starts with `[FEAT]`, `[FIX]`, `[DEBT]`,
  `[TEST]`, `[DOC]`, or `[HARNESS]`. The backend trims surrounding whitespace and
  canonicalizes recognized prefixes to uppercase. Legacy installed Sweep drafts, recognized
  by their content hash key and original title, get a `[HARNESS]` or `[FIX]` prefix.
  Labels accept at most one of `p0`–`p3`, plus
  `review`, `security`, `needs-decision`, `deferred`, and `someday`. Names are normalized
  to lowercase. `review-followup` is accepted as an alias for `review`. `pre-existing` and
  `harness` are accepted as legacy metadata with no effect on selection. `task-queue` is
  managed by the backend. Missing priority and decision labels are bootstrapped with
  descriptions and colors on first use. Existing labels and titles remain readable. The
  file-queue import and pending-draft replay preserve legacy titles and labels.
- **Pending store — failure path only.** Drafts not fully filed — `gh` missing, unauthenticated or
  failing mid-write (the response carries `error`), an `incomplete[]` relation, or
  `"queue_limits": "no-queue-write"` (no remote writes) — are kept by key, bound to the
  `owner/name` they were meant for, in `$(git rev-parse --git-common-dir)/agent-queue/pending.json`
  (outside the working tree and history, indexed by target and key). A Git common directory lock
  serializes issue lookup, filing, and pending-store updates across worktrees. Drafts are
  named in `pending[]` with `pending_path`. Exit is 0: the writer reports the pending keys and the
  path. A clean run creates no pending file.
  - `create` reserves `gh-alert/<kind>/<number>` keys for GitHub security alerts. These items
    require the `security` label, no relations, and confirmed private visibility. The backend
    appends `<!-- gh-alert: <kind>/<number> -->` and reuses an open or closed issue with that
    final-line marker from a trusted author without updating it. If the visibility response does
    not confirm a private repository, independent ordinary drafts continue. `create` refuses the
    alert drafts. `publish` clears them on a confirmed public repository and keeps them pending
    when visibility is unconfirmed. A failed visibility request puts a new alert batch in the
    pending store for retry. With `no-queue-write`, batches without generic security findings
    require no visibility lookup.
- `publish` re-sends the stored drafts bound to the current `origin` through the same retry-safe
  filing path as `create`. It retires fully filed drafts before releasing the write lock and
  removes the file when it empties. A draft bound to another repository, or naming a target that no longer
  resolves, stays pending with an `incomplete[]` entry (`relation: "target"`) and never blocks the
  rest. Under `no-queue-write` it posts nothing.
- `rejected`: closed `task-queue` issues with state reason `NOT_PLANNED` and a trusted author;
  comment details are fetched only for issues that pass both filters. `reason` and `refile_bar`
  come from the latest trusted `<!-- queue-rejected -->` comment
  (`Reason: …`, `Re-file only with: …`), plus `url`.
- `reject` (a trusted queue issue): posts that comment, then closes the issue as not planned.
- `defer` (a trusted queue issue): creates the `deferred` label when missing, replaces any
  `Deferred:` body line with `Deferred: <reason>`, and adds the label.
- **Grooming writes.** `edit` and grooming calls to `reject` or `defer` take
  `expected_updated_at` from the reviewed inventory entry. Callers obtain approval for each
  proposed outcome after showing the report. The backend checks the timestamp at read time
  and requires an open trusted `task-queue` issue with a filing marker. These calls fail
  under `no-queue-write`.
  - `edit` can retitle, replace triage labels, or do both in one issue update. Pass only
    approved changes as `add_labels` and `remove_labels` arrays. Allowed labels are
    `p0`–`p3`, `review`, `security`, `needs-decision`, `deferred`, and `someday`.
    `remove_labels` also accepts `review-followup`. Label comparison is case-insensitive.
    Changes to priority or parking leave at most one label on the affected axis.
    Labels outside the requested additions and removals are preserved.
  - A grooming `defer` replaces `needs-decision` with `deferred` in the same update as the reason.
- **Adapter capabilities.** To receive grooming writes, an adapter advertises
  `"grooming_writes": true` and the op in `describe`. It must verify the timestamp and the
  issue's open, trusted, queue-filed status. The router returns exit 2 before forwarding a
  guarded write when that capability is absent. The Forgejo adapter cannot remove labels.
  Report its unsupported changes for manual handling.

## Moving a file queue to issues

`../scripts/migrate_backlog.py [--repo <toplevel>] [--apply] [--json]` moves a github.com repo's
`backlog.md` onto the `github` backend; the mapping is in its docstring. The default run is a dry
run that prints the plan — check it against `backlog.md` line by line before `--apply`, which
files through `create` under the standing `queue-write` grant. A line is deleted only once its
issue content and every relation it needs are confirmed (a group's lines and a pending item's blocker stay
together). If a reused issue's title or body differs from the plan, reconcile the GitHub issue
with `backlog.md` before retrying. Exit 3 means lines were kept — re-run, and the filed issues are reused by their
`backlog-migrated:<sha1>` keys. An item the plan refuses (a `Security Fixes` item on a public repo, an
unresolvable blocker) stops `--apply` before it files anything: left behind, it would keep the repo on
the file queue and hide the filed issues. The
deletion is a working-tree change to commit; the repo resolves to `github` once no open item is
left on the default branch.
