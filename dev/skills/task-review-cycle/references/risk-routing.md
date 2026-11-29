# Review cycle — route by risk

Step 1's path decision, in two layers: a mechanical floor that no judgment call may lower, then a
judgment table that may only escalate above it. The reviewer count follows the path (*Panel*).

Evaluate on every run, including explicit path flags.

**Floor** — run this block for the committed candidate in Step 1 and again after repairs.
For the Step 6 lite recheck, update the base's remote-tracking ref:
`git fetch --no-write-fetch-head origin "refs/heads/$BASE_BRANCH:refs/remotes/origin/$BASE_BRANCH"`.

Set `RISK_BASE` to the base branch from Setup or its remote-tracking ref in Step 6. After opening a
`risk-based` GitHub dispatch PR, confirm `baseRefOid` and `headRefOid` with `gh pr view` and
re-run the floor using that base SHA before launching reviewers. If the PR comparison is
unavailable, keep the base from Setup and require the panel.
For a dispatched run, set `DISPATCH_RUN` to the absolute
`run.json` path beside the assigned `result.json`, including when the receipt is missing. Use
an empty string for other runs. Set `ROUTE_FLAGS` from these inputs:

| Input | Flag |
|---|---|
| Explicit route or panel request | Forward `--no-hub`, `--lite`, `--pr`, or `--panel` as supplied |
| Local-only Git authority | `--no-hub` |
| Git authority permits hub and restricts lite | `--hub-required` |
| Required remote checks | `--ci-required` |
| Panel source still running for this cycle | `--panel-running` |

```bash
SKILL_DIR="<absolute parent directory of the loaded SKILL.md>"
RISK_BASE="<base branch from Setup or refreshed base ref>"
DISPATCH_RUN="<assigned absolute run.json path, or empty for a non-dispatched run>"
ROUTE_FLAGS=()  # populate from the table above
python3 "$SKILL_DIR/scripts/risk_floor.py" --base "$RISK_BASE" \
  --dispatch-run "$DISPATCH_RUN" "${ROUTE_FLAGS[@]}" || exit 1
```

Read the JSON for the `base` and `head` SHAs, `route`, `reasons` (stable reason codes and a
representative path when applicable), `ci_required`, `panel_required`, and `claude_effort`. Stop on a failed
check and resolve the reported error before routing.

| Route | Action |
|---|---|
| `local` | Local review only. Report any required remote checks as pending. |
| `hub` | Hub review with CI. Report the reason codes, even when lite was requested. |
| `lite-eligible` | Apply judgment and the existing Git authorization checks before selecting lite. |

Security and operational paths (deployment, migrations, production databases and cache integrity),
binary changes, mode changes, renames, shipped scripts, linked worktrees and
three-source dispatch receipts force hub when remote Git authority permits it. An assigned
receipt path whose file is missing retains the three-source default. A security path also sets
`claude_effort` to `high`. A shipped script gets panel review for quoting, shell expansion
and interpreter-shim defects.

**Judgment** — escalate above the floor, never below it. Inspect the diff for execution rules,
deletion, permissions, deployment, state transitions, security, and how well the changed behavior
can be checked. Markdown can change executable agent behavior. Line count is a secondary signal;
it chooses neither a route nor a reviewer count alone.

| Condition | Path/review |
|-----------|-------------|
| Required remote checks, or uncertain risk | **hub** with required CI |
| Low-risk, readily verified change, floor is `lite-eligible`, no panel source running, and repo policy permits bypassing remote CI | **lite** eligible, regardless of prose length |
| Execution/deletion rules or scripts with material behavioral risk | **hub** |
| Large but mechanical/documentary diff | Judge review surface; size alone picks no route |

`--no-hub` remains local-only and stops before merge; report required remote checks as pending.
Unknown risk defaults to hub with the panel. For a `risk-based` receipt, assess behavioral
risk even if `panel_required` is false. Use the panel if a diff changes sensitive behavior
that path-based checks cannot identify.

**Panel** — for Codex queue and new-work receipts with `review_policy: risk-based`, use
`panel_required` to choose three required sources or one independent reviewer. The
`dispatch-ci` reason preserves the PR and CI requirement even outside a linked worktree.
Without that receipt policy, the agy + Codex sources run by default on hub and on `--no-hub`.
Announce panel on/off with the route. A route judged lite runs one reviewer only (*Lite
reviewer* below): lite skips `ci-wait.sh`, so a panel there would still be `.pending` at the
pre-merge reclaim. An explicit `--panel` forces hub on an otherwise lite-eligible diff.
With `--no-hub`, reclaim once at the local stop point. Skip engines that preflight reports unavailable.

**Lite reviewer** — lite and single-reviewer dispatch runs use the engine that did **not** drive this cycle, so the
diff is never graded by the model that wrote it (model inversion: each model family misses
different defect classes, and a same-model review shares the author's blind spots).

| Orchestrator | Lite reviewer | Fallback when it fails |
|---|---|---|
| Claude Code | Codex — the codex block from `review-sources.md`; a low-risk diff spends no Claude tokens on review (user-approved trade, 2026-10-05) | SKILL.md Step 2's Claude reviewer block |
| Codex | SKILL.md Step 2's Claude reviewer block (user-approved, 2026-11-12) | the codex block, disclosed as a same-engine review |

Run it in the **foreground** with Bash `timeout: 600000`: lite has no `ci-wait.sh` runway, so
the findings must land before Step 3, and a background task would hang the cycle on a lost
completion notification (SKILL.md Step 2). The codex block always exits 0, so read its outcome
from the output, not the exit status: a `{"codex_review":"failed"}`, `"locked"`, or
`"unavailable"` marker, no review text, or the 600s timeout is a failure; so is the Claude
reviewer's sentinel or timeout. Record `Reviewers Skipped: <reason>` and run the fallback; both
failed → review inline (SKILL.md Step 2). A timeout kills the foreground run, leaving no sidecar
result, so lite has no pre-merge reclaim.

The Claude reviewer grades the Sprint Contract itself. Codex reviews the diff only and takes no
contract, so when Codex is the lite reviewer the orchestrator grades each acceptance criterion
inline against the recorded evidence and reports each unmet one as a `contract` finding.
Leave execution-only criteria pending until their own checks run. Use the same inline re-grade
for focused contract confirmation and disclose it as self-grading
(SKILL.md Step 2).
