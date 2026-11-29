# Home-configured handoff lines

In the home repo, map repo path prefixes to arrays of single-line strings in the UTF-8
`repos/handoff.json` file, for example `{"~/src/team-projects":["Use the team review checklist."]}`.
Launch from the home repo. Its config takes priority over the Git root fallback. Relative
prefixes are relative to the directory owning `repos/`. Use `launch --dry-run` to preview
the first prompt.

## Git authority in the handoff

Forward the original user request verbatim. Omit `--git-limits` for queue or new work
when the user stated no limits. This uses the standing grant through merge after review.
For narrower authority, use the applicable `--git-limits` value. To forward a separate
verified grant, include its source and wording in `--request` with `--git-grant-recorded`.
Use `--no-git-writes` for implementation-only work, and `--git-limits='not specified'` for
standalone work with no Git authority. See the child cycle's
[Git authorization](../../task-next/references/git-authorization.md).

Forward reviewer restrictions in the original request and use `--no-standing-review-approval`.
If the user supplied a separate transfer grant, pass it verbatim with
`--review-transfer-approval`. See [Data-sharing policy](../../task-review-cycle/references/review-sources.md#data-sharing-policy).

## Size a wave

Add units in priority order while all four checks hold. Before reserving or launching, state
the planned number and the constraint that would prevent adding the next unit.

- **Quota:** Use the refreshed snapshot from step 3. Count live children before adding new ones.
  When `bias` is `both-hot`, allow at most two live children across the wave to conserve runway
  on both CLIs. Use `effective_bias` for routing. Each launch still needs any required critical
  approval.
- **Edit overlap:** Compare the expected changed paths and dependencies for the proposed units
  and in-flight work on the same repo. Defer units with dependencies, unknown edit scope, or
  overlapping edits. Routine release manifest bumps can share paths when they can use the
  existing pre-merge resync and version-bump flow.
- **Local reviewer load:** Check the live sessions with `hc ls` and available process capacity
  with the host's CPU and memory tools or measured prior waves. Account for ongoing processes
  and budget for the peak reviewer count per child on its review route. A hub child with the
  Claude primary and the agy and Codex panel can need three concurrent reviewer processes.
  Reduce the wave until the combined peak fits. If capacity for concurrent children is unknown,
  run one child and use its measured load when sizing the next wave.
- **Merge resync cost:** Count the PRs targeting each base, including in-flight PRs, and plan
  their merge order. Budget one resync and re-verification for every PR after the first, since
  each prior merge can advance the base. Use measured durations from earlier waves or an
  explicit count of resyncs the home session can supervise. If this budget is unknown, run
  one PR for that base before adding more.

An explicit user instruction can raise the planned size by setting a larger resync budget or
providing additional reviewer capacity. Recheck the proposed size against the actual capacity,
edit independence, the `both-hot` limit, and per-CLI approval gates.

## Reserved queue waves

For independent worktree assignments on a built-in queue, refresh the target's origin and run
`dispatch.py pick <repo> --reservable`. Select complete candidates within the wave size.
Pass the exact base and selected objects to `dispatch.py reserve-wave <repo>` on stdin:

```json
{"base":"<base>","units":[<first candidate>,<second candidate>]}
```

Launch an idle Codex child per reservation with its ref in `--unit`. Pass the returned IDs
and launch receipts to `dispatch.py send-wave <repo>` on stdin:

```json
{"deliveries":[{"reservation":"<id>","run":"/abs/first/run.json"},{"reservation":"<id>","run":"/abs/second/run.json"}]}
```

On a changed base or selection, refresh and retry the reservation. Retry a withheld delivery
through `send-wave`. For an unconfirmed send, use the exact prompt and receipt from its
delivery outcome and follow [Readiness blockers](codex-readiness.md#readiness-blockers).
Release a canceled, undelivered assignment with `dispatch.py release-reservation <repo> <id>`.
Watch with `wait --first`. Reserved children pause before merge.

## Resync a pushed child PR

If the current base is not an ancestor of the next PR's head, ask its child to resync in
its feature worktree with the review cycle's `pre_merge_resync.py --base <branch>` and repeat
final verification for the new head. Use [Continue with another phase](../SKILL.md#continue-with-another-phase).
The child owns writes to its feature branch. For a conflict, denial, error or behind
rebase-only PR, keep the PR open and report the blocker. A conflict resolution needs an
authorized owner and must preserve queue entries from both sides.

## Home merges a child PR

Merge separate PRs sequentially in the chosen order. Before each merge:

1. Match the live PR's repository, number, base and head branch to the original grant. Check
   base ancestry and [resync](#resync-a-pushed-child-pr) if needed.
2. Require full `collect` to show `result.status: ready`, `result.review.status: passed` and
   both result and review heads equal to the live PR head. Check required CI on that head.
   If review is missing or stale, have the child refresh the pre-merge report.
3. From the child's checkout, use `cycle_state.py authorize --branch <child-feature-branch>
   --action base-merge`. Its archived contract is the authority. On GitHub, use
   `gh pr merge --match-head-commit <reviewed SHA>` with the granted strategy. Confirm the
   merge before retiring the child's archive and cleaning up.
