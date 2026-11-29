---
name: task-review-cycle
description: >-
  Internal review-cycle primitive for `task-review`. Not a standalone entry
  point — do not invoke without an explicit caller argument.
version: 1.29.1
---
# Dev Review Cycle
Review workflow adapted from [How the Claude Code team does code review](https://claude.dev/blog/solving-code-review-at-anthropic/) (2026-10-15).

## Caller gate

Require `--from <caller>` before Setup; absent → stop without Git writes and direct the human
to `/task-review`. Any caller name is a trace, not authentication. Before Setup, read
`../task-next/references/git-authorization.md`: verify the originating user instruction,
recover the original contract with approval source/actions/limits verbatim, and establish the
allowed route. No-push selects `--no-hub` for every preflight call before auth probes.
Missing legacy authority denies affected actions; flags never expand approval.

## Arguments
- `--from <caller>` — required caller trace only.
- `--auto` — approve in-scope P0/P1 review fixes, not Git effects.
- `--no-hub` — local commit/review only; still requires commit permission.
- `--lite` / `--pr` — request a path within authority and mandatory CI/risk gates.
- `--panel` — force the panel (`references/risk-routing.md` → *Panel*).

**Sprint Contract.** Recover the archive and evidence before writes:

```bash
STATE="<absolute parent directory of the loaded SKILL.md>/../task-next/scripts/cycle_state.py"
[[ -r "$STATE" ]] || { echo "Bundled state helper unavailable: $STATE" >&2; exit 1; }
python3 "$STATE" inspect
```

Recover missing implementation contracts. Only standalone `task-review` without a contract
can grade the diff alone; archive verified authority and disclose the limit. Preserve the archive
through merge. For check reuse, see the shared cycle's *Validation evidence*.

## Prerequisites and Setup
Set `SKILL_DIR` to the absolute parent of the loaded `SKILL.md`. Preflight reports hub auth errors.

```bash
SKILL_DIR="<absolute parent directory of the loaded SKILL.md>"
[[ -f "$SKILL_DIR/scripts/preflight.sh" ]] || { echo "Bundled preflight unavailable: $SKILL_DIR/scripts/preflight.sh" >&2; exit 1; }
LOCAL_FLAG="<from authorization route: --no-hub or empty>"
PREFLIGHT=$(bash "$SKILL_DIR/scripts/preflight.sh" "$LOCAL_FLAG")   # append --no-hub when that flag is set
BASE_BRANCH=$(jq -r '.base_branch' <<<"$PREFLIGHT")
FEATURE_BRANCH=$(jq -r '.feature_branch' <<<"$PREFLIGHT")
CLAUDE_CLI_AVAILABLE=$(jq -r '.claude_cli_available' <<<"$PREFLIGHT")
MERGE_STRATEGY=$(jq -c '.merge_strategy' <<<"$PREFLIGHT")
jq -r '.hub_type' <<<"$PREFLIGHT" >&2
```

Stop on missing scripts or `has_errors: true`. Carry the printed hub type into the CI wait.

## Step 1: Commit, route, PR

Derive `COMMIT_MESSAGE` from `git diff --cached --stat` (empty index: `--stat HEAD`) and
`git log -5`; the `[TYPE]` prefix is mandatory (commit-guard in the script rejects otherwise).
Capture it — and the Step 2 contract — with a **quoted** heredoc delimiter, never an interpolated
assignment (`docs/conventions.md`). A clean resumed branch reuses its commit; if its diff against
the base is empty and no review remains, report no work and stop here. End the body with
`Verification:` and the exact commands and exits from the hand-off's targeted evidence
or cycle notes, if they match the candidate tree. Use `none recorded` if no evidence matches.
Issues backend: just above `Verification:`, keep one `close_ref_template` line per covered ref
(`Closes #12`) in every message. Use the hand-off refs, else the archived `## Covers`. Exclude
uncovered refs. See `../task-next/references/cycle.md` → *Covered refs* and *Cleanup*.

```bash
SKILL_DIR="<absolute parent directory of the loaded SKILL.md>"
[[ -d "$SKILL_DIR/scripts" ]] || { echo "Bundled scripts unavailable: $SKILL_DIR/scripts" >&2; exit 1; }
COMMIT_MESSAGE=$(cat <<'COMMIT_MSG'
<[TYPE] derived message>
COMMIT_MSG
)
DIRTY=$(git status --porcelain)
if [[ -n "$DIRTY" ]]; then
  BASE_BRANCH="<from Setup>"
  RESULT=$(bash "$SKILL_DIR/scripts/commit-and-push.sh" --no-push --prefer-staged --base "${BASE_BRANCH}" --message "${COMMIT_MESSAGE}")
else
  RESULT=$(bash "$SKILL_DIR/scripts/commit-and-push.sh" --verify-head)
fi
```

`unstaged_left` lists dirt left out (in scope → stage, re-run). Non-zero exit → HEAD rejected;
`guard_skipped: true` → report.

**Route by risk** — check lite's Git authority first using `cycle_state.py authorize --action base-merge`
and `--action base-push`; both must pass. Pass `--hub-required` when either fails and hub is allowed.
Run `references/risk-routing.md` → *Floor* for every candidate and explicit request. Apply judgment
when the route is `lite-eligible`. Announce path, reasons, required checks, and panel on/off.
Hub path — push and open the PR before any review:

```bash
SKILL_DIR="<absolute parent directory of the loaded SKILL.md>"
BASE_BRANCH="<from Setup>"
COMMIT_MESSAGE=$(cat <<'COMMIT_MSG'
<[TYPE] message from above>
COMMIT_MSG
)
RESULT=$(bash "$SKILL_DIR/scripts/commit-and-push.sh" --pr --no-commit --base "${BASE_BRANCH}" --message "${COMMIT_MESSAGE}")
PR_NUMBER=$(jq -r '.pr_number' <<<"$RESULT")
PR_URL=$(jq -r '.pr_url' <<<"$RESULT")
```

`pr_number` null but `pr_url` not → take `basename "$PR_URL"`. Both null → halt.

## Step 2: Review
Before launching reviewers, use `references/consolidation-guide.md` → *Resume checkpoints* and
record the attempt for a dispatched task per *Dispatch timing*.
Apply `references/review-sources.md` → *Data-sharing policy* to every primary, panel, and fallback reviewer.
**Lite or single-reviewer dispatch → one reviewer, the engine that did not drive this cycle
(`references/risk-routing.md` → *Lite reviewer*), then the advisory pass below.** Otherwise
**one Claude reviewer in a foreground shell-out.** Use `EFFORT="high"` when the latest floor
reports `claude_effort: "high"` or the behavioral risk is material. Otherwise pass empty. Supply passing
evidence for checks already run. Leave execution-only criteria without results pending full
verification at Step 6. Bash `timeout: 600000`:

```bash
CLAUDE_ALLOWED="<true only when the policy permits Claude>"
[[ "$CLAUDE_ALLOWED" == true ]] || { echo '{"code_review_slot":"policy-excluded"}'; exit 0; }
SKILL_DIR="<absolute parent directory of the loaded SKILL.md>"
BASE_BRANCH="<from Setup>"
EFFORT="<high from the latest floor or material risk, else empty>"
CONTRACT=$(cat <<'SPRINT_CONTRACT'
<Sprint Contract verbatim and archive path. Label check results "Lint/test evidence:" only for
 the criteria each result directly grades. Label other results "Targeted evidence:". List any
 execution-only criteria awaiting the final suite as pending, with no verdict yet.
 Include commit/tree, command, environment, exit code, and log location for each result.>
SPRINT_CONTRACT
)
bash "$SKILL_DIR/scripts/claude-review.sh" "${BASE_BRANCH}" "${EFFORT}" "${CONTRACT}" \
  || echo '{"code_review_slot":"inner-run-unavailable","detail":"claude-review.sh exited non-zero"}'
```

`CLAUDE_CLI_AVAILABLE` `false`, a `code_review_slot` sentinel, or timeout → record `Reviewers Skipped: <reason>`.
Use the permitted lite fallback or grade the contract inline. Apply the same review scope.
Disclose self-grading and satisfy required independence with an allowed reviewer.

**Panel** — when Step 1 selects the panel, launch per `references/review-sources.md` one turn
before the reviewer call.
**Never wait on or stop** panel runs. Reclaim per `references/late-source-reclaim.md`.

**Advisory comments** — follow `references/review-sources.md` → *Advisory comments pass*
once per cycle, including the prose-only skip. The pass leaves the blocking verdict unchanged.

## Step 3: Consolidate and confirm
Follow `references/consolidation-guide.md` for findings, advisory results, and dispatch verdicts.

## Step 4: Apply

1. Apply the approved findings and run targeted checks on the changed code. Follow
   `references/consolidation-guide.md` → *Fix rounds and re-review* for the one general
   re-review cap and focused confirmation. Commit the repair locally in Step 5 and refresh
   the floor for that candidate before any further review.
2. A fix newly touched another plugin or skill `SKILL.md` → follow the shared cycle's *Version bump*.
3. **Retrospect (signal-gated).** A user correction, recurring gotcha, or reusable workflow this
   cycle → call the Skill tool with "dev:harness-capture" now. Review has already run, so it
   writes auto-memory only and files every docs/`AGENTS.md`/skill delta through the queue backend.

## Step 5: Commit
```bash
SKILL_DIR="<absolute parent directory of the loaded SKILL.md>"
[[ -f "$SKILL_DIR/scripts/commit-and-push.sh" ]] || { echo "Bundled commit helper unavailable: $SKILL_DIR/scripts/commit-and-push.sh" >&2; exit 1; }
FILES_TO_STAGE="<exact files changed in Step 4, verified against git status --short>"
COMMIT_MESSAGE=$(cat <<'COMMIT_MSG'
<[TYPE] message from Step 1, closing lines kept, its Verification: section rebuilt from current targeted evidence>
COMMIT_MSG
)
bash "$SKILL_DIR/scripts/commit-and-push.sh" --no-push --files "${FILES_TO_STAGE}" --message "${COMMIT_MESSAGE}"
```

When a hub repair passes the applicable review gate, publish it with the same helper and
`--no-commit --message "${COMMIT_MESSAGE}"`. Authorize `pr-write` before updating PR metadata
with `gh pr edit`, keeping every closing line. Skip Step 5 when there is no repair.

## Step 6: Merge

**Local-only or PR-only** — apply `references/consolidation-guide.md` → *Final verification*.
`--no-hub` stops with remote checks pending. PR-only, unverified base-merge authority and dispatch
pre-merge stops finish CI and preserve the archive. Use the guide's *Dispatch pre-merge report*
for every dispatched PR, whichever CLI runs it. Other PR-only runs report ready after final verification.

**Lite path** — refresh the base ref and re-run `references/risk-routing.md` → *Floor*.
A `local` result takes the local stop. A `hub` result or a non-ancestor base takes the hub path:
open the PR, launch unused sources once, and follow Steps 3–5 under the existing cap. Otherwise
apply *Final verification* without panel reclaim before the local merge:

```bash
FEATURE_BRANCH="<from Setup>"
BASE_BRANCH="<from Setup>"
FLOOR_BASE="<base SHA from the lite floor result>"
FLOOR_HEAD="<head SHA from the lite floor result>"
REVIEWED_HEAD="<verified candidate SHA covering the review and final checks>"
STATE="<absolute task-next skill directory>/scripts/cycle_state.py"
MERGE_MESSAGE=$(cat <<'MERGE_MSG'
<merge title and final Verification: commands and exit codes>
MERGE_MSG
)
[[ -n "$MERGE_MESSAGE" && "$FLOOR_HEAD" == "$REVIEWED_HEAD" ]] || exit 1
python3 "$STATE" authorize --branch "$FEATURE_BRANCH" --action base-merge || exit 1
python3 "$STATE" authorize --branch "$FEATURE_BRANCH" --action base-push || exit 1
BASE_REF="refs/remotes/origin/$BASE_BRANCH"
git fetch --no-write-fetch-head origin "refs/heads/$BASE_BRANCH:$BASE_REF" || exit 1
LATEST_BASE=$(git rev-parse --verify "$BASE_REF^{commit}") || exit 1
LATEST_FEATURE=$(git rev-parse --verify "refs/heads/$FEATURE_BRANCH^{commit}") || exit 1
[[ "$LATEST_BASE" == "$FLOOR_BASE" && "$LATEST_FEATURE" == "$REVIEWED_HEAD" ]] || exit 1
git merge-base --is-ancestor "$FLOOR_BASE" "$REVIEWED_HEAD" || exit 1
git checkout "$BASE_BRANCH" && git merge --ff-only "$FLOOR_BASE" || { git checkout "$FEATURE_BRANCH"; exit 1; }
MERGE_BASE=$(git rev-parse --verify HEAD) || exit 1
[[ "$MERGE_BASE" == "$FLOOR_BASE" ]] || { git checkout "$FEATURE_BRANCH"; exit 1; }
git merge --no-ff "$REVIEWED_HEAD" -m "$MERGE_MESSAGE" || { git merge --abort; git checkout "$FEATURE_BRANCH"; exit 1; }
python3 "$STATE" authorize --branch "$FEATURE_BRANCH" --action base-push || exit 1
git push origin "$BASE_BRANCH" && git branch -d "$FEATURE_BRANCH"
```

On a changed SHA, re-run the floor and final verification. An ancestry failure takes the hub
route. A rejected push preserves the local merge and feature branch for recovery. Confirm the push.

**Retire the archive only after confirming merge on either path**, including a user-run merge:
`python3 "<SKILL_DIR>/../task-next/scripts/cycle_state.py" retire --branch "<FEATURE_BRANCH>"`.

**Hub path** — first, in the feature checkout (its worktree, if any), `python3
"$SKILL_DIR/scripts/pre_merge_resync.py" --base <BASE_BRANCH>`: `up-to-date` → go on; `resynced`
pushed a merge of base, reapplied the bump and file-queue CHANGELOG entries, and restarted CI. `conflict`/`denied`/`error` →
stop, keep the PR. Merge refused as behind → once more. Rebase-only `MERGE_STRATEGY` → skip; behind → stop.
Apply *Final verification*. On dispatched PRs, follow *Dispatch pre-merge report* with `status: working`.
On GitHub, append `--expected-head <REVIEWED_HEAD>` after the optional worktree path.
Issue the merge separately, starting with the literal printed path to match the auto-mode rule.
Exit 126/127 → stop and report; never retry as `bash <path>`:

```bash
SKILL_DIR="<absolute parent directory of the loaded SKILL.md>"
[[ -x "$SKILL_DIR/scripts/merge-and-cleanup.sh" ]] && echo "$SKILL_DIR/scripts/merge-and-cleanup.sh" || { echo "Bundled merge helper not executable" >&2; exit 1; }
<printed path> <PR_NUMBER> <BASE_BRANCH> <FEATURE_BRANCH> '<MERGE_STRATEGY_JSON>' [<WORKTREE_PATH>] [--expected-head <REVIEWED_HEAD>] [--dispatch-run <receipt>]
```

## Error handling
| Failure | Action |
|---------|--------|
| Bundled script unresolvable, or preflight `has_errors` | Stop, report |
| Commit rejected by commit-guard (`{"error": "commit blocked…"}`) | Fix the branch or the `[TYPE]`; never retry the same call |
| Guard crashed (traceback) or `guard_skipped: true` | Treat as unchecked — report; fix `guard.py`, do not work around it |
| Reviewer sentinel, non-zero exit, or 600s timeout (Codex: marker/empty output) | Record `Reviewers Skipped`; lite → its fallback (*Lite reviewer*); hub, or both lite reviewers failed → review inline (self-grading, disclosed); report it |
| Panel source fails, exits 75, or has not reported when the reviewer returns | Record `Reviewers Skipped: <reason>`, proceed without waiting; codex failure or late return → reclaim before merge |
| Contract or security finding still open after focused confirmation | Stop; no merge |
| CI `rework-cap`, or a second consecutive `timeout` | Stop, ask the user |
| CI first `timeout` | Re-run `ci-wait.sh` once |
| CI `checks-never-registered` | Re-run `ci-wait.sh` once; recurs → stop, ask the user; never merge on it |
| Merge fails (`merge_ok: false`; `queued` = enqueued, `unconfirmed` = state unknown) | Report; never force-delete |
| Merge/push denied by the auto-mode classifier or a missing allow rule | Never retry another way; keep PR, branch, archive. Quote the denied command as issued (paths and values resolved) and ask the user to allow it in their own permission config; for the merge helper suggest `Bash(/…/dev/*/skills/task-review-cycle/scripts/merge-and-cleanup.sh *)` (version directory as `*`; a `bash`-led rule is dropped). Never write the rule yourself. On their go-ahead re-run once as that literal command; denied again → stop, report |
| Merge/push blocked by an explicit deny rule or managed policy | An allow rule cannot override it: stop, report the blocking source; keep PR, branch, archive |
