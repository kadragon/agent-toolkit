---
name: dispatch
version: 5.0.1
description: >-
  Dispatch work from a home repo to a child Codex or Claude Code session in another repo listed in
  the home's repos/*.md, using Herdr (`hc run`). Use when the user asks to
  run a listed repo's queue, start a task there, or have that repo handle a request, e.g. "다른 레포에서
  다음 작업 진행해" or "대상 레포 큐 돌려줘". Also use to watch, relaunch, or escalate a child session started by
  dispatch. Work on the home repo stays in that session.
---

# Dispatch

Run dispatch from the home repo. In commands, `<dispatch>` is the directory of this installed
`SKILL.md`. Use the current installed script if an update replaced that path. Keep each child's
address and receipt; use `dispatch.py <command> --help` for command options.

## 1. Resolve the repo

Find the repo by name or description in `repos/*.md`. Ask on ambiguous matches. If the local
path is missing, clone from the listed URL or stop if the entry is marked "Local only".

## 2. Choose the session layout and first message

Default to one child per repo. Keep dependent or overlapping work in one session. The first line
invokes the requested workflow; use `$task-next` and `$task-new` for Codex, and these equivalents
for Claude:

| Request | Claude first message |
|---------|----------------------|
| Next queue item | `/dev:task-next` |
| Queue batch | `/dev:task-next --all` |
| New task | `/dev:task-new <verbatim request>` |
| Standalone question, review or debug | Verbatim request |

Use separate worktrees only with user direction and independently verifiable assignments with
disjoint edits. Separate PRs need authority for each. Before dispatching, read the chosen
child CLI's installed `task-next/SKILL.md` or `task-new/SKILL.md`.
Look for `Dispatch mode: parallel-worktree` and confirm that it restricts the run to the assigned
unit. If the file is unreadable or lacks that handling, report the worktree layout as unsupported.

For a [reserved queue wave](references/launch-handoff.md#reserved-queue-waves), check *Reserved
dispatch intake* in task-next's `references/tree.md`. For individual parallel assignments,
send the appropriate task command with `--tree`, the exact assigned unit and a
`Dispatch mode: parallel-worktree` line. State that any added `--tree` is for isolation.
Leave batch selection and working-tree checks to the task skills.

## 3. Pick CLI, model and effort

Classify the task before calling `dispatch.py route --tier <tier> --task-effort <effort>`.

| Tier | Scope |
|------|-------|
| `low` | Lookups and mechanical edits with settled scope |
| `mid` | Ordinary features, fixes and code reviews |
| `top` | Open-ended design or review, uncertain diagnosis or substantial domain judgment |
| `writing` | Prose, docs, UI or image review with settled scope |

Use `medium` for clear contracts and inexpensive mistakes, `high` for implementation or review
judgment and `xhigh` for unknown-cause debugging, unresolved requirements or costly mistakes.
Use `--short-lookup` for a brief read-only lookup. Pin CLI, model or effort only when the user
chose it, and use `--approve-critical` only with explicit approval.

For top-tier work under Codex bias, pass `--bias-exception` with an applicable category
(`unknown-cause debugging`, `open grill/spec`, `security`, `auth`, `data migration`,
`production DB` or `deploy`). When `prefer_expiring_passes` is true, only `production DB`
and `deploy` qualify. The command accepts optional detail after the category and a colon.

For ordinary queue work, use `dispatch.py pick <repo>` and size for the hardest eligible item.
If there is no queue, tell the user and offer the new-work command.
For wave planning, run `python3 -I "<dispatch>/scripts/quota.py" --refresh-if-stale`, apply
[Size a wave](references/launch-handoff.md#size-a-wave), and route each reserved unit with
`--reserved-wave`. Report refused routes before reserving. Use the returned `launch_args` as
separate launch arguments. Before launch, report the chosen pair and reason, quota warnings,
and both CLIs' weekly used, elapsed and runway if either state differs from `ok`. Include
five-hour usage if it raised the state. For further routing, see
[Escalation](references/escalation.md), [Model families](references/model-effort.md) and
[Quota inputs](references/quota-snapshot.md).

## 4. Launch

Check `hc ls` for work already using the same checkout, including children of another home
session. If it is occupied, stop or use an authorized worktree. Launch from the target's
main checkout so a terminal does not hold a linked worktree open on Windows.

When the user states no Git limits, omit `--git-limits` for queue or new work. The standing
grant covers merge after review. For an explicit grant, use `none`, `no-push` or `pr-only`
as the value. For a separately verified grant, include it in `--request` and add `--git-grant-recorded`.
For standalone work that needs no Git writes and has no user-provided limits,
pass `--git-limits='not specified'`. Use `--no-git-writes` for implementation-only work.
See [Git authority](references/launch-handoff.md#git-authority-in-the-handoff).

Use a title in the user's language and expand the chosen route's `launch_args` into separate
arguments. Use a positional first message for Claude.

```sh
python3 -I "<dispatch>/scripts/dispatch.py" launch --cli claude --model <model> --effort <effort> \
  --cwd "<repo path>" --title='<short title>' --work-kind <kind> \
  --request='<verbatim request>' --unit='<assigned unit>' '<first message>'
```

Use `--task` for the first Codex message.

```sh
python3 -I "<dispatch>/scripts/dispatch.py" launch --cli codex --model <family> --effort <effort> \
  --cwd "<repo path>" --title='<short title>' --work-kind <kind> \
  --request='<verbatim request>' --unit='<assigned unit>' --task '<first message>'
```

Omit `--task` for an idle Codex launch. For recurring repo-specific guidance use
[home handoff lines](references/launch-handoff.md).
For Codex, check [skills, hooks and approvals](references/codex-readiness.md). Supply
`--trust-hooks` only after verifying enabled hook sources and commands and getting explicit
authorization. Use the readiness guide when delivery is withheld. For Claude, use `peek` to
confirm the requested skill loaded. Accept a known repo's trust prompt only after telling
the user. Use `--keep-connectors` when the task needs Claude connectors.

If `$HC_TERMINAL_ID` is stale, identify this home session in `hc ls` and pass its address in
`--parent`. For multiple non-reserved queue launches on one repo, use
`pick --tree --full-scan` to confirm the preceding child's worktree claim before delivering
the next assignment.

## 5. Watch and decide

Report each child's name, address and repo. After confirming task delivery to every new child,
watch with `dispatch.py wait --until ready,blocked,done,merged,stop <receipt>`. Use
`wait --first` for multiple receipts, and include a receipt again when continuing that child.
Use `collect --brief` for status, full `collect` for evidence, and `peek --since-last` for
transcript deltas. Act on reports only from this home's children. Report stop reasons and
measurements actually present in the receipt. See [Phase timing](references/phase-timing.md).

- **Decide:** Read the spec, contract or diff before approving it. Use `hc send` for a child
  decision, and tell the user what you chose and why. Apply the original scope and Git limits.
- **Push and merge:** Let ordinary queue and new-work children finish within their authority.
  For each PR paused at `ready`, the child resyncs it on the home session's request when
  the base has moved. Follow [Home merges a child PR](references/launch-handoff.md#home-merges-a-child-pr).
- **Leave to the user:** Destructive actions, repeated-review scope decisions, and decisions
  the user kept. Report what is waiting.

### Close the child terminal

Verify the outcome and run `dispatch.py collect <receipt> --close` before removing its
worktree or clone. If a result is unreadable, verify `state: finished` before using
`--close --force`. For a live child, use `--force` only with authorization to stop it.
Remove only run-owned checkouts that are clean, integrated and have no stashes.

Run the [wave retrospect](references/retrospect.md) before removing receipt files. Keep
receipts whose close failed. On confirmed close, preserve evidence you still need and remove
the exact `run.json` from launch, its `result.json` and `timing.json`, their locks, and any
identified temporary writes. Report unexpected leftovers. Keep active receipts and decisions
through compaction.

### Continue with another phase

For Codex use `dispatch.py send --run <receipt> --continue -- <address> '<phase and any new authorization>'`.
Reuse the receipt and worktree. Relaunch Claude with its command first, then the contract,
worktree and evidence. Carry original authority forward, archive any new grant and identify
the PR and current SHA for review.
