# Panel Review Sources

The non-Claude engines (agy, Codex).

## Data-sharing policy

Before selecting a primary, panel, or fallback reviewer, check the repository policy and user
authorization for sharing source, diffs, contracts and any root `REVIEW.md` the engine can read.
Codex and agy receive guidance from the committed root file; Claude's local skill can read its
working copy. If that working copy is outside the approved scope, exclude that Claude run. Set each block's
`*_ALLOWED` only from that decision. Record exclusions without probing prohibited engines.
Select an allowed independent reviewer for any gate that requires one. If none can satisfy
the gate, stop before merge. Keep all required CI and validation checks. A rejected transfer
must not be retried through another tool.

**Standing transfer approval.** Invoking `task-review`, directly or through a `task-next` or
`task-new` cycle that hands off to it, attended or dispatched, is the user's approval (2026-11-28)
for that repository. It covers sending the change diff, relevant source, Sprint Contract and root
`REVIEW.md` to the required independent reviewers: Anthropic Claude CLI, OpenAI Codex CLI and
Google Antigravity. Do not ask per run. Only an explicit user prohibition for the run or repository,
or a repository data-sharing policy that excludes an engine or data, overrides it. A user grant
forwarded verbatim in a dispatch handoff replaces it and limits transfers to the engines and data
that grant names. A dispatched task-cycle handoff that carries neither the standing nor a verbatim
field means the home session dropped the standing approval for a user restriction; follow the
original request and request approval per transfer. On a public
repository, security findings stay out of queue items as before
(`../../task-next/references/queue-backend-contract.md` → *Filing findings*).

For a dispatched Codex child, check the original request, the standing approval and any
verbatim review transfer grant from the handoff. Each shell escalation names the repository and PR or compared refs,
the review data the launcher can access, the reviewer destination (Anthropic Claude, Google
Antigravity, or OpenAI Codex), and the source of the user's approval: the verbatim grant when forwarded, else the standing approval the handoff carries. Submit one reviewer per
approval request. On denial, retain the exact error as that source's reason in the dispatch
pre-merge report.

## Advisory comments pass

After the primary review returns, run `claude-review.sh <base> --comments` as a separate read-only
pass using the same data-sharing policy as Step 2 and a foreground timeout at most 600 seconds.
The launcher skips the Claude call only for a nonempty committed diff confined to regular,
non-executable `*.md` files that Git classifies as text. Stdout remains a findings array.
For a skip, stderr carries `{"comments_review":"skipped","reason":"prose-only committed diff"}`.
Record that reason in the advisory review summary and PR verification, when applicable, and
omit the inline pass for this result. It does not count toward the required reviewer slots.
If Claude is excluded, unavailable, times out or returns a sentinel, record the reason and apply
`comment-rules.md` inline when possible. Tag both forms `comments`. The pass cannot request changes
or trigger a blocking re-review. Cleanup decisions follow `comment-rules.md` → *Applying*.
Measure their dispositions before changing where the pass runs. The separate pass follows
https://claude.dev/blog/solving-code-review-at-anthropic/ (2026-10-15).

## Panel source launch

Lite reuses the codex block below, run in the foreground, whenever `risk-routing.md` → *Lite reviewer* selects it — as the reviewer or as the fallback (`risk-routing.md` → *Lite
reviewer*); the rest of this section is the panel. Launch the panel sources (when
`risk-routing.md` → *Panel* runs it) in the turn **before** the reviewer call, `run_in_background:
true`, so they run while the reviewer holds the foreground for up to its 600s.

**The cycle never waits on them.** When the reviewer's array is in hand, whichever sources have
reported are consolidated and each one that has not is recorded as
`Reviewers Skipped: still running`; Step 3 begins there. A source that failed or exited 75 is
recorded with that reason instead. Nothing here is ever stopped — see SKILL.md Step 2 and
`late-source-reclaim.md`, which is what makes not waiting safe for codex and agy.

Launch agy and codex as **two separate background tasks**, one block each. A single task id
cannot serve both: stopping it to close a breached agy would kill the codex child mid-run, and
`late-source-reclaim.md` then finds a `.pending` whose pid is dead — the late findings the reclaim
exists to recover are gone. Neither is stopped by the cycle (SKILL.md Step 2); the split is what
keeps that safe.

When `AGY_TEST_GAPS=1`, also follow `agy-test-gaps.md` for the policy-gated Sonnet
regression-test advisory.

```bash
AGY_ALLOWED="<true only when the policy permits agy>"
[[ "$AGY_ALLOWED" == true ]] || { echo '{"agy_review":"policy-excluded"}' >&2; exit 0; }
SKILL_DIR="<absolute parent directory of the loaded SKILL.md>"
[[ -d "$SKILL_DIR/scripts" ]] || { echo "Bundled scripts unavailable: $SKILL_DIR/scripts" >&2; exit 1; }
LOCAL_FLAG="<from authorization route: --no-hub or empty>"
PREFLIGHT=$(bash "$SKILL_DIR/scripts/preflight.sh" "$LOCAL_FLAG")
BASE_BRANCH=$(jq -r '.base_branch' <<<"$PREFLIGHT")
AGY_AVAILABLE=$(jq -r '.agy_available' <<<"$PREFLIGHT")
agy_status=0
if [[ "$AGY_AVAILABLE" == "true" ]]; then
  bash "$SKILL_DIR/scripts/agy-review.sh" "${BASE_BRANCH}" || agy_status=$?
else
  echo '{"agy_review":"unavailable"}' >&2   # not run — distinct from a run that returned no findings
fi
if [ "$agy_status" -ne 0 ] && [ "$agy_status" -ne 75 ]; then
  echo '{"agy_review":"failed"}' >&2
fi
```

```bash
CODEX_ALLOWED="<true only when the policy permits Codex>"
[[ "$CODEX_ALLOWED" == true ]] || { echo '{"codex_review":"policy-excluded"}' >&2; exit 0; }
SKILL_DIR="<absolute parent directory of the loaded SKILL.md>"
[[ -d "$SKILL_DIR/scripts" ]] || { echo "Bundled scripts unavailable: $SKILL_DIR/scripts" >&2; exit 1; }
LOCAL_FLAG="<from authorization route: --no-hub or empty>"
PREFLIGHT=$(bash "$SKILL_DIR/scripts/preflight.sh" "$LOCAL_FLAG")
BASE_BRANCH=$(jq -r '.base_branch' <<<"$PREFLIGHT")
CODEX_AVAILABLE=$(jq -r '.codex_available' <<<"$PREFLIGHT")
CODEX_MODE=$(jq -r '.codex_mode' <<<"$PREFLIGHT")
CODEX_COMPANION_PATH=$(jq -r '.codex_companion_path' <<<"$PREFLIGHT")
codex_status=0
if [[ "$CODEX_AVAILABLE" == "true" ]]; then
  bash "$SKILL_DIR/scripts/codex-review.sh" "${CODEX_MODE}" "${BASE_BRANCH}" "${CODEX_COMPANION_PATH}" || codex_status=$?
else
  echo '{"codex_review":"unavailable"}' >&2   # not run — distinct from a run that returned no findings
fi
if [ "$codex_status" -eq 75 ]; then
  echo '{"codex_review":"locked"}' >&2      # another cycle holds the workspace slot — skipped, not failed
elif [ "$codex_status" -ne 0 ]; then
  echo '{"codex_review":"failed"}' >&2
fi
```

`codex_status` 75 is the workspace lock held by another cycle: skipped, not failed.
`unavailable` (either source) means preflight found no such CLI: the block never ran a review.
`agy-review.sh` exits 75, emits `{"agy_review":"quota-exhausted","reset":...}` on stdout, and
stores `status=quota-exhausted` in the invocation metadata when the final error is a quota or
rate limit. Bind the skip to the head captured for that invocation or recovered from its metadata.
A null reset means the CLI supplied no recognized reset value. This is a skipped review.
Only this agy outcome can satisfy its slot on a three-source route with complete Claude and Codex
reviews and green CI on the final head. A crash, malformed result, policy denial, missing CLI,
or other missing required source still blocks. Apply the reporting and PR disclosure in
`consolidation-guide.md` → *Dispatch pre-merge report* and *Final verification*.
`codex-review.sh` and `agy-review.sh` both persist a result; a run still going when the cycle
moves on is reclaimed before merge per `late-source-reclaim.md`.
