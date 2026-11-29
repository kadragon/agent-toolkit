# kadragon/agent-toolkit

Personal agent plugin marketplace by kadragon.

Four plugins

### `dev` — development

| Skill | Description | Claude Code | Codex |
|---|---|---|---|
| `harness-init` | Bootstraps agent infrastructure (AGENTS.md, docs/, hooks) | ✅ | ❌ |
| `task-review` | Orchestrates Claude/Antigravity/Codex reviewers, merges | ✅ | ❌ |
| `harness-curate` | Mines transcripts to manage harness assets | ✅ | ❌ |
| `repo-dependabot` | Bulk Dependabot PR operations | ✅ | ⚠️ |

**Commands:**

| Command | Description | Claude Code | Codex |
|---|---|---|---|
| `/security-overview` | Reports GitHub security alerts for public repos and queues fixes through private issues or the legacy backlog | ✅ | ❌ |

### `prod` — document authoring

| Skill | Description | Claude Code | Codex |
|---|---|---|---|
| `hwpx` | Korean HWPX document creation and editing | ✅ | ✅ |
| `persona-debate` | Structured debate among Korean personas | ✅ | ⚠️ |

### `guard` — lifecycle hooks

Commit and memory guards and session-start maintenance for Claude Code and Codex.
Install `guard@kadragon` to keep these hooks when upgrading from a dev release that bundled them.

### `mods` — Claude Code interface mods

Claude Code only. Built on the early-access function-hooks API, so it needs a recent Claude Code
build and may break on an update; `dev` and `prod` do not depend on it.

| Mod | Description | Setting |
|---|---|---|
| `status-band` | Two rows above the prompt, each figure in its own color: model and effort, directory and git branch, then the context fill as a percentage, the 5-hour and 7-day rate limits with their resets, and the prompt-cache time left. A figure the engine has no reading for is left out. | `Status band` (on by default), `Status band cache TTL (minutes)` (`60`) |
| `limit-notice` | Hides the dim usage warning Claude Code shows as a rate-limit window fills (`You've used 75% of your weekly limit · resets … · Run /usage-credits …`). A reached limit (100%) and every other notice still show. | `Hide the usage-limit warning` (on by default) |
| `agent-flow` | `/flow` opens a pane with this session's subagents as a live tree, each nested under the agent that started it: a status mark (● running, ◐ waiting, ✓ done, ✗ failed), its type and task, elapsed time and tokens, and the first line of a running agent's progress. From the first subagent (or `/flow`) it reads the agent list every two seconds, so an agent that ends while the pane is closed still gets its time (one that ended before the session's first reading shows none); the status band's ASCII setting draws it in plain marks too. | `Agent flow pane` (on by default) |

`status-band` shows what a `statusLine` command such as claude-hud
(github.com/jarrodwatts/claude-hud, whose layout it follows) shows, so running both draws the same
figures twice: remove the `statusLine` entry from your `settings.json` if you switch. The mod never
edits your settings. It redraws once a minute and after each turn.

The cache figure is an estimate: the engine tells a mod neither the cache's lifetime nor what is
left of it, so the band counts the setting's minutes down from the last main-thread response. Set
it to `5` where your session runs on the short cache. The hook count is the hook handlers in your
merged settings plus those of every enabled plugin, read off the files that declare them; hooks
modules such as this one's are not counted. Both counts are read again after each turn. A branch name over 24
characters is cut so the figures after it stay on the row, and a blank row keeps the band off the
line above it.

## Installation

> **Upgrading from a dev release with bundled hooks?** Refresh the marketplace and
> install `guard@kadragon` alongside the dev update before starting a working session.
> A dev update by itself removes the previous hook registrations.

> **Migrating from `toolkit@kadragon`?** The former single plugin is now split into
> `dev@kadragon` and `prod@kadragon`. Remove the old plugin
> (`claude plugin uninstall toolkit@kadragon`) and install the plugins below.
> Remove any separate SessionStart registration for `toolkit:harness-maintenance`.
> The `guard` plugin now runs maintenance from `hooks/session-start/run.sh`.

### npx skills

```bash
# All skills
npx skills add kadragon/agent-toolkit

# Specific skills
npx skills add kadragon/agent-toolkit --skill hwpx
npx skills add kadragon/agent-toolkit --skill persona-debate
npx skills add kadragon/agent-toolkit --skill task-review
npx skills add kadragon/agent-toolkit --skill task-review-cycle  # required — task-review only forwards to it
npx skills add kadragon/agent-toolkit --skill harness-init
```

### Claude Code

```bash
claude plugin marketplace add kadragon/agent-toolkit
claude plugin install dev@kadragon
claude plugin install prod@kadragon
claude plugin install guard@kadragon
claude plugin install mods@kadragon   # optional
```

Via `~/.claude/settings.json`:

```json
{
  "enabledPlugins": {
    "dev@kadragon": true,
    "prod@kadragon": true,
    "guard@kadragon": true
  },
  "extraKnownMarketplaces": {
    "kadragon": {
      "source": {
        "source": "github",
        "repo": "kadragon/agent-toolkit"
      },
      "autoUpdate": true
    }
  }
}
```

### Codex

Codex loads skills from `~/.agents/skills/<name>`. Link them from a local checkout under bare
names (`$task-next`, `$dispatch`). Keep the checkout on the default branch, and rerun the loop
after a `git pull` that adds or renames a skill (remove any dangling link). Move a copied skill
directory of the same name out of `~/.agents/skills` first: `ln -sfn` would nest the link inside it.

```bash
git clone https://github.com/kadragon/agent-toolkit.git
mkdir -p ~/.agents/skills &&
for dir in "$PWD"/agent-toolkit/dev/skills/*/ "$PWD"/agent-toolkit/prod/skills/*/; do
  ln -sfn "${dir%/}" ~/.agents/skills/"$(basename "$dir")"
done
```

Register the three `guard` hooks (`guard/hooks.json`) in your Codex hooks configuration. In each
command, replace `${CLAUDE_PLUGIN_ROOT:-${PLUGIN_ROOT:?…}}` (and `$env:PLUGIN_ROOT` in each
`commandWindows`, written with forward slashes) with the checkout's absolute `guard/` path: a variable
set in one terminal does not reach Codex sessions started elsewhere.

Coming from `codex plugin add`? Keep `guard@kadragon` enabled until `/hooks` in a new Codex session
lists each of the three hooks with your checkout's `guard/` path in its command and shows it trusted
and active. Then remove `dev@kadragon`,
`prod@kadragon` and `guard@kadragon` with `codex plugin remove <name>` so the plugin copy does not
duplicate the links.

Install only ✅/⚠️ skills from the tables above.

## Prerequisites

- [GitHub CLI (`gh`)](https://cli.github.com/) — `gh auth login`
- [Claude Code](https://claude.ai/code)
- [Codex](https://github.com/openai/codex)

## License

MIT
