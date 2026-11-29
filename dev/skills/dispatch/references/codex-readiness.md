# Codex readiness

## Skills and hooks

Follow the toolkit README's *Codex* section to install linked skills and sync the guard hooks.
Check that the hooks are active before a wave. Live children read the linked checkout, so
update it between waves or use a dedicated checkout for the links.

For a pinned wave left by an earlier release, close its children with `collect --close`.
Remove the run-owned directory only after checking for needed evidence and credentials in its
private `home`. Its snapshot may need `chmod -R u+w`. Remove any obsolete marketplace `ref`
from the Codex config that was pinned.

## Approval checks before a wave

Review transfers follow the [Data-sharing policy](../../task-review-cycle/references/review-sources.md#data-sharing-policy)
and [handoff rules](launch-handoff.md#git-authority-in-the-handoff). For each shell escalation,
name the repository and compared refs, permitted data and reviewer destination. Report any
denial to the merge owner. For human review instead of `--approve-for-me`, use
`approvals_reviewer = "user"` with `approval_policy = "on-request"` where managed policy permits
and verify the effective configuration.

Read Git state inside the sandbox with `git --no-optional-locks status`, `git log`, `git show`
and `git rev-parse`. Write the result via a temporary sibling in the receipt directory.
Use the reservation's pinned base at intake; use normal approval when a later fetch must
write protected Git metadata.

If an operator uses temporary Codex command rules for existing PR reads, scope each rule to
one repo, one numeric PR selector after `--`, and the exact read arguments. Use explicit fields
with `gh pr view` and check matching with `codex execpolicy check --rules <file> -- <command>`.
Verify writes and a changed selector miss the rule. Keep fetch, push, PR writes and external
review launchers under normal approval. Remove the temporary rules when the review ends.
See [Codex command rules](https://developers.openai.com/codex/rules).

## Windows worktree readiness

Use Git Bash for Bash snippets in the task cycle. If sandboxing blocks a fetch or worktree
creation, resolve the protected Git directory with
`git rev-parse --path-format=absolute --git-dir --git-common-dir` and use normal approval for
the affected operation. Python UTF-8 settings at launch do not configure the PowerShell console.

## Hook trust at launch

`--trust-hooks` applies to one launch and does not persist trust. Repository trust and hook
failures still apply. Use [Readiness blockers](#readiness-blockers) for an unresolved warning.

## Readiness blockers

Inspect the live screen with `hc read --lines 0 <address>`.

- **Hooks need review:** Select **Review hooks** at startup or open `/hooks` from a clear
  composer. Inspect pending events and review the source and command. Press `t` only for a
  hook you are authorized to trust and verify that it shows **Trusted** and is active.
- **Warning in the footer:** Press F2 to inspect it. For hook warnings, close the viewer and
  open `/hooks`. Dismiss unrelated warnings only after checking their impact.
- **Hook failed, blocked or stopped:** Diagnose before delivery. If nothing appears in
  `/hooks`, restart idle and use startup review. Restart if SessionStart was skipped.
  If approval fails after delivery, stop that child, preserve the receipt and its work,
  and review hooks in a fresh idle child before deciding whether to resend.
- **Repository trust:** Tell the user before accepting a known repo, then check hook review.

Once blockers are resolved, retry a withheld send with
`dispatch.py send --run <receipt> -- <address> '<first message>'`.
For an unconfirmed send, check the receipt, result and transcript. If work started, watch it.
If the intended message is still in the composer, submit it once. If no work started and the
composer is clear, use `dispatch.py send --run <receipt> --resend -- <address> '<same message>'`.
Use the exact prompt from `send-wave` for a reserved delivery. Verify that the task never
started and preserve any changes before relaunching.

See [Codex hook trust and the /hooks browser](https://learn.chatgpt.com/docs/hooks).
