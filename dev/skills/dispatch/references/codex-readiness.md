# Codex readiness

## Skills and hooks

Codex children load skills from `~/.agents/skills/<name>`, linked from the local agent-toolkit
checkout under bare names (`$task-next`, `$dispatch`). A `git pull` in the checkout updates every
later child, with no plugin cache to refresh or pin; rerun the loop after a pull that adds or renames
a skill, and move a copied skill directory of the same name out of `~/.agents/skills` first. Live children read the checkout directly, so pull or switch branches only between waves,
never while a child is live (use a dedicated clone on the default branch for other work).

```sh
mkdir -p ~/.agents/skills &&
for dir in "<checkout>"/dev/skills/*/ "<checkout>"/prod/skills/*/; do
  ln -sfn "${dir%/}" ~/.agents/skills/"$(basename "$dir")"
done
```

Do not also install `dev@kadragon` or `prod@kadragon` in Codex: the plugin copy would shadow
or duplicate the linked skills (`codex plugin remove <plugin>`). Claude keeps the plugin.

The guard hooks (`commit-guard`, `memory-guard`, `session-start`) reach Codex through the hooks
configuration the README's *Codex* section describes (the author's home repo syncs them from
`global/codex-hooks.json`). Dispatch no longer inspects the plugin cache or the hook inventory, so
a child without them runs unguarded: check the hook sync before a wave.

A pinned wave created by an earlier release cannot be released by this one. Close its children
with `collect --close`, then delete the wave directory (its receipt, snapshot and private `home`,
which may hold file-backed credentials) by hand (`chmod -R u+w` first: the snapshot is read-only),
and drop `ref` from `[marketplaces.kadragon]` in `config.toml` if an earlier pin left one.

## Approval checks before a wave

Dispatch's `--approve-for-me` selects workspace-write sandboxing, on-request approval and
`approvals_reviewer = "auto_review"`. Codex evaluates the proposed action and conversation
history. The command path and arguments help identify what the action does. Repository
visibility can inform the risk assessment, while the user supplies transfer authorization.
On Codex CLI 0.172.0, a generic PR review request and a Git-only handoff produced declined
Claude and agy launches. Their approval checks cited the absence of a grant covering the
data and destination. Comparable calls reached the shell with an explicit review request and
scoped approval descriptions. Those observed decisions are specific to their call context.

Queue, new and `task-review` launches carry the standing review transfer approval. The
`task-review` invocation approves sending the target repository's diff, relevant source, Sprint
Contract and `REVIEW.md` to Anthropic Claude, OpenAI Codex and Google Antigravity, so do not ask
before dispatch. Pass a separate user grant verbatim with `--review-transfer-approval`; it
replaces the standing line. When the user restricted transfers, keep the restriction in the
original request and pass `--no-standing-review-approval`. The receipt preserves the field for
the first send and any first-message retry. Git authority, public visibility and hook trust each have
their own scope. The child follows [Data-sharing policy](../../task-review-cycle/references/review-sources.md#data-sharing-policy)
for approval requests and reports a denial to the merge owner as `blocked`.

For approvals that need human review, an operator may use `approvals_reviewer = "user"` with
`approval_policy = "on-request"`, when managed policy permits. This changes who handles an
approval, while rules determine which command prefixes can run without one. With dispatch's
`--approve-for-me` still active, do not assume a user-level setting takes precedence. Verify the
effective launch configuration. Command rules match argument prefixes and run before a
matching command would prompt. Keep reviewer launchers, generic interpreters and reviewer CLIs
under the normal approval policy so each transfer can be checked in context. A replacement
auto-review policy has a broader scope than the per-task handoff and is subject to managed
requirements.

Run local `git --no-optional-locks status`, `git log`, `git show`, and `git rev-parse`
inside the sandbox. The status flag skips an optional index refresh in the protected Git
directory. Use the sandbox for reading the assigned result and for writing a temporary
sibling and renaming it over `result.json` in the receipt's writable temporary directory.

For direct network reads of an existing PR during a review or resume, an
operator can add a temporary `.rules` file under the active user layer's `rules/` directory
(`~/.codex/rules/` by default) and start a child. Review the rule before
installing it, substitute the intended host, repository and numeric PR number in both the
rule and the invocations, and remove the file when the review ends.

```python
prefix_rule(
    pattern=[
        "gh", "pr", "view", "--repo", "github.com/kadragon/agent-toolkit",
        "--json", "number,title,headRefOid,statusCheckRollup", "--", "615",
    ],
    decision="allow",
)
prefix_rule(
    pattern=["gh", "pr", "checks", "--repo", "github.com/kadragon/agent-toolkit", "--", "615"],
    decision="allow",
)
```

Run these commands directly in non-interactive tool calls.

```sh
gh pr view --repo github.com/kadragon/agent-toolkit --json number,title,headRefOid,statusCheckRollup -- 615
gh pr checks --repo github.com/kadragon/agent-toolkit -- 615
```

The explicit JSON field list keeps older GitHub CLI clients from requesting retired
Projects (classic) fields. Codex matches argument prefixes and permits a suffix. A fixed
numeric selector scopes the read to one PR, and `--` makes every suffix positional. Each GitHub CLI command accepts at
most one positional argument, so a suffix such as `--web` or a second `--repo` fails argument
validation. Recheck these parser limits after upgrading GitHub CLI. Review and CI scripts
that call GitHub CLI internally go through approval for the outer command.

Run `codex execpolicy check --rules <file> --` followed by each invocation above to confirm
that an explicit rule matches. Confirm that changing the selector, inserting `--web` before
`--`, or using `gh pr create` or `git push origin` misses
the rule. Also verify that GitHub CLI rejects an appended option. Rule matching and argument
validation were checked with Codex CLI 0.172.0 and GitHub CLI 2.45.0.
Both reads succeeded against PR 615.

Use the reservation's pinned base at dispatched intake. It supplies the worktree base
without another child fetch. When a later step needs a fresh ref, run `git fetch origin`
through normal approval. Fetch writes `FETCH_HEAD` and can update remote-tracking refs.
An allow rule for the fetch prefix would also accept explicit refspecs that update local refs.
Keep Git pushes and PR writes under normal approval.

The approval path for a fresh dispatch through PR creation remains unverified. Its PR number
becomes available at creation, so the optional rule applies to later reads of the existing
PR. For a fresh dispatch, inspect the transcript up to PR creation for approval reviews on
local reads and result I/O. Record fetches as Git writes. For an existing PR, inspect the
restarted child's transcript for the two allowed direct reads.

Sources: [Codex command rules](https://developers.openai.com/codex/rules) and
[configuration reference](https://developers.openai.com/codex/config-reference).

## Windows worktree readiness

`dispatch.py launch` sets `PYTHONUTF8=1` and `PYTHONIOENCODING=utf-8` for Codex shell
commands. Run Bash-labeled task-cycle snippets through Git Bash on Windows. Python's
environment settings govern Python I/O. PowerShell console encoding is configured separately.

`git fetch origin` requires network access and permission to write `FETCH_HEAD` in the Git
directory. Worktree creation also writes to the shared Git directory. If a child receives
`Permission denied`, use normal approval for the affected Git command. On a machine that
allows these commands inside its sandbox, check the child's effective local Codex permissions
for the exact Git directory (`git rev-parse --path-format=absolute --git-dir --git-common-dir`).
The machine's permission policy may protect `.git` even within a writable checkout. Configure
any approved write access in the machine's Codex permission profile and confirm it from the
child. See the [Codex sandbox documentation](https://learn.chatgpt.com/docs/sandboxing).

## Hook trust at launch

Herdr's `dispatch.py launch --trust-hooks` passes `--dangerously-bypass-hook-trust` to Codex
with or without `--task`. Check `codex --help` for support (verified on Codex CLI 0.172.0).
Verify the enabled hook sources and commands and get explicit authorization for the bypass.
The flag runs enabled hooks without requiring persisted trust for this process and does not
save approval. Repository trust, hook failures and delivery checks still apply.
Dispatch opens the warning viewer with F2 and reads each page in order. All send paths can
dismiss the native weekly-limit notice labeled `Warning`, which reports the remaining quota
threshold and directs the user to `/status`. The first send for a verified opt-in receipt can
also dismiss these startup notices:

- The `--dangerously-bypass-hook-trust` notice that enabled hooks may run without review.
- The `Under-development features enabled:` notice, with the feature list and the
  `suppress_unstable_features_warning = true` setting in the Codex config path. Dispatch checks
  the full message template.

Dispatch closes the viewer with Esc after recognizing every page. If any startup notice
appears, the bypass notice must also be present. Dispatch then rechecks the composer and
the delivery conditions for that send. An unrecognized page leaves the viewer open for
manual review.
Omit `--trust-hooks` to use the manual review below.

## Readiness blockers

Read the live screen with `hc read --lines 0 <address>` before resolving a blocked send.

- **Hooks need review** — select **Review hooks** in the startup dialog. In the event list,
  select each event with pending review, then press Enter to inspect its hooks. Check the
  source and command of each new or modified hook. Press `t` to trust an individual hook you
  are authorized to approve and verify that it shows **Trusted** and is active. Use Esc to
  return to the event list and close it once review is complete.
- **Warning in the footer** — press `hc keys <address> f2` to read the warning. For hook
  warnings, close the warning view and open the local `/hooks` command from a clear composer
  with `hc keys <address> / h o o k s enter`. Review and approve as above. F2 only opens the
  warnings view. Dismiss an unrelated warning after confirming it does not affect hook trust.
- **Hook failed, blocked, or stopped** — inspect the cause before any task. For a changed-hook warning or failure,
  if the live `/hooks` view has nothing to approve, restart the child without a task and use
  **Review hooks** at startup. Restart after approval if the failure remains on screen or if
  a SessionStart hook had already been skipped.
- **Hook approval required after a send** — stop the affected child before it proceeds
  with hooks disabled. Keep its receipt, preserve any work already produced, and review the
  hooks in a fresh idle child once the other Codex cycles have finished. Check what the affected
  child already did before deciding whether to resend the task.
- **Repository trust** — tell the user before accepting a known target directory. Select
  **Yes, continue** in its own dialog and then check for hook review.

Retry with `dispatch.py send --run <receipt> -- <address> '<first message>'` once the hooks are
active, all blockers are resolved, and the composer is clear. If the source cannot be verified,
approval is unavailable during manual review, or a warning remains, report the blocker and
withhold the task. For an unconfirmed send, check for work with `dispatch.py peek <receipt>`.
If no work is visible, inspect the raw screen for the submitted prompt, drafts, or dialogs before retrying.

By default an unconfirmed receipt blocks another scripted send until
the child writes a new result or starts a turn past the one recorded at send; then `send`
accepts it as delivered. Otherwise inspect the transcript and result file first. If the task
started and its hooks are trusted, let the existing session finish. If the text is still in its
composer, confirm that it is the intended task and submit it once there. If the task never
started, the composer is clear, and the child is still on the recorded turn, use
`dispatch.py send --run <receipt> --resend -- <address> '<same message>'`.
The child must be idle or on the previous completed turn of a follow-up. A matching prompt in
the transcript blocks resend. Relaunch only after verifying that the task never started and
preserving any changes. A startup can report turn 1.
For older receipts missing the delivery phase, a resend on turn 1 requires the startup screen.

## Send recovery

- A paste left in the idle composer gets one Enter if its text matches the message or Herdr
  acknowledged sending it.
- A stray draft in an owned child's composer before its first task (turn 0, or the startup
  screen at turn 1) is cleared with `ctrl+u` — up to five presses a second apart, for a stale
  frame or several rows — and named on stderr. Any other draft is reported and the task withheld.
- A submit that left no trace — composer clear, same turn, still idle for two seconds, the task
  not echoed in the transcript — is sent once more. A paste, Enter retry, or working status seen
  after the send rules that out.
- An unconfirmed receipt is accepted as delivered once the child writes a new result. After
  Herdr acknowledges a send, a clear composer and a working or completed turn can also
  confirm it. The send checks for hook approval failures for two seconds after
  delivery first appears confirmed. If the failure appears later while watching the child,
  follow the same stop and review procedure under *Readiness blockers*.

Codex documents [hook trust and the /hooks browser](https://learn.chatgpt.com/docs/hooks).
