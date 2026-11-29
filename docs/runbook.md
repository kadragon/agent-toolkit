# Runbook

## Quick Start

### Prerequisites

- Claude Code CLI (`claude --version`)
- `gh` GitHub CLI (`gh auth login`)
- Python 3.x (for harness scripts)
- `jq` (for hook scripts)

### Plugin Install (local dev)

```bash
# Install plugins from local path
claude plugin install ./dev
claude plugin install ./prod
claude plugin install ./guard
claude plugin install ./mods   # Claude Code only; needs a build with function hooks
```

To try a mod without installing it: `claude --plugin-dir ./mods` loads it for that session and
reloads on save.

### Codex Skill Links

Link a dedicated clone's skills (on the default branch, not this development checkout) into
`~/.agents/skills` under bare names; hooks and the loop are in the README's *Codex* section.
Move a copied skill directory of the same name out of `~/.agents/skills` first.

```bash
CLONE="<absolute path of the dedicated clone>"
mkdir -p ~/.agents/skills && for dir in "$CLONE"/dev/skills/*/ "$CLONE"/prod/skills/*/; do ln -sfn "${dir%/}" ~/.agents/skills/"$(basename "$dir")"; done
```

## Validate

| Command | Purpose |
|---------|---------|
| `bash dev/skills/harness-init/scripts/validate-harness.sh` | Full harness structural validation + maturity level |
| `bash tools/sweep.sh` | Garbage collection: lint scan, doc drift, principle violations |
| `python3 scripts/ci/check_harness_drift.py` | Over shipped skills: plugin-root portability, capture-before-use, `§`/`Signal N`/`<file>.md` → *Section* refs, `$SKILL_DIR/scripts/*` refs, and `(bundled with <plugin>:<skill>)` attributions; WARN-only `[context-pointer]` on SKILL.md-relative pointers left in `references/*.md` |
| `python3 scripts/ci/check_asset_hygiene.py` | Over every tracked file in `dev/`/`prod/`/`mods/`: invisible/control characters, Cyrillic homoglyphs in Latin tokens, hardcoded personal paths |
| `python3 scripts/ci/check_skill_frontmatter.py` | Skill/agent/command frontmatter parses as YAML, required keys present (needs PyYAML) |
| `python3 scripts/ci/check_skill_size.py` | Enforce the 250-line limit or a listed exception ceiling. Stale exceptions produce warnings |
| `python3 scripts/ci/check_skill_triggers.py` | Validate trigger fixture coverage and structure. TF-IDF ranking misses and description collisions produce warnings (needs PyYAML) |
| `python3 scripts/ci/check_test_suites_wired.py` | Every tracked `test_*.py` or `--test`/`--selftest` self-test under `dev/`/`prod/`/`scripts/` has an enabled `run: python3 <path> [flag]` step in `harness-check.yml` (needs PyYAML) |
| `python3 scripts/ci/check_skill_version_bump.py` | A new `references/` or `scripts/` file in a skill needs a minor bump on that skill's `version:` vs `origin/main`, or a `Skill-Bump-Exempt: <skill> — <reason>` commit trailer |
| `python3 dev/skills/task-next/scripts/test_cycle_state.py` | Contract/evidence/notes archive durability, criterion-check refusal, base-branch refusal, retirement, and the review cycle's clean-tree resume guard |
| `python3 scripts/ci/test_bump_version.py` | `bump-version.sh` rewrites both manifests and `SKILL.md` on LF **and** CRLF checkouts |
| `claude plugin validate ./dev` | Cross-check against the real loader (also flags manifest issues) |
| `python3 scripts/check_mods.py` | The `mods/` gate: runs `claude plugin validate ./mods` (reads the hooks module as the engine will) and `claude plugin test ./mods` (every `*.test.ts(x)` against the engine), and fails on any `error TS`, test files included — `validate` alone prints those as warnings and still passes — and when `count.ts` imports from `claude-code`. **Local only — no CI job runs it** (CI runs only its `--test` self-test: the parser, each listed hook file's SECTION MAP against its top-level functions, and the pure modules' imports), so run it before every `mods/` PR |

**`git add` a new file before you trust these checkers.** Every one of them walks
`git ls-files`, so an untracked file is invisible to all of them: a new shipped asset passes
the whole battery, then fails the same jobs in CI once it is committed. Stage new files first,
or re-run the battery after the commit. Observed in PR #254, where a clean local
`check_asset_hygiene.py` run became five `[personal-path]` errors the moment the file was
tracked.

`check_skill_frontmatter.py` needs PyYAML. macOS system `python3` is PEP 668
externally-managed, so install it into a venv rather than globally:

```bash
python3 -m venv .venv && .venv/bin/pip install pyyaml
.venv/bin/python scripts/ci/check_skill_frontmatter.py
```

## Release Workflow

1. Make changes to skill/agent files
2. Bump versions: `bash scripts/bump-version.sh <plugin> <major|minor|patch>` (see `docs/conventions.md` — semver rules)
3. Run harness validate
4. Commit + push + PR via `dev:task-review-cycle` with `args: --from <your skill name> --auto` — the `--from` token is required (`dev:task-review-cycle` → *Caller gate*). Or run `/task-review` yourself; it is user-invoked and supplies the token for you
5. Merge triggers marketplace update

### Version bump check

```bash
# Check which plugin.json versions are on this branch vs main
git diff main -- dev/.claude-plugin/plugin.json prod/.claude-plugin/plugin.json mods/.claude-plugin/plugin.json
```

## Common Failures

### CI fails: "plugin.json version unchanged"

**Symptom:** `harness-check.yml` exits 1 with "version not bumped"
**Cause:** A plugin directory changed without the required manifest version increment
**Fix:** `bash scripts/bump-version.sh <plugin> patch` (or minor/major per semver table in `docs/conventions.md`)

### `check_skill_triggers.py` passes locally, then fails in CI

**Symptom:** the local run prints `Ratchet: no */skills/*/SKILL.md changed vs origin/main — nothing to require`, but CI reports `skill 'X' changed on this branch but has no evals/trigger-eval.json`.
**Cause:** the ratchet diffs **committed** state against the **local** `origin/main` ref. Two ways to get a false green: run it before committing (no changed `SKILL.md` yet), or run it in a clone whose `origin/main` was never fetched this session (the diff base is stale, so the change looks absent).
**Fix:** re-run it after the commit and push (and after `git fetch origin main`). Any branch touching a skill's `SKILL.md` must leave that skill with an `evals/trigger-eval.json`.

### plugin.json version conflict after pulling remote changes

**Symptom:** `git stash pop` (or rebase) conflicts on the `"version"` line in `plugin.json` — local had an uncommitted bump, remote advanced the same file further.
**Fix:** resolve to remote's version, then re-run `bash scripts/bump-version.sh <plugin> <patch|minor|major>` from that new base — don't hand-pick a version number.

### Skill not auto-invoking

**Symptom:** Skill not auto-invoked on a matching prompt
**Cause:** Auto-invocation is description-driven (no router in this repo) — the `description:` triggers are too vague, collide with a neighbor skill, or lack the user's phrasing
**Fix:** Sharpen the skill's `description:` — add the concrete trigger phrases and explicit `NOT for …` exclusions that distinguish it from neighbors. See `docs/eval-criteria.md` Trigger Accuracy.

### `validate-harness.sh` reports FAIL

**Symptom:** `FAIL AGENTS.md missing` or `FAIL CLAUDE.md is not @AGENTS.md`
**Cause:** File missing or CLAUDE.md has content other than `@AGENTS.md`
**Fix:** Create missing file or restore `CLAUDE.md` to single line `@AGENTS.md`

### Commit blocked by ruff errors you didn't introduce

**Symptom:** `git commit` fails with `ruff: checking staged scripts...` followed by violations (`EXE001`, `RUF100`, `BLE001`, `TRY004`, …) on lines your edit never touched.
**Cause:** the local pre-commit hook (`.git/hooks/pre-commit` — not version-controlled) runs `ruff check` on each **staged file whole**, not on the diff. Staging a long-lived script for a one-line change therefore surfaces every pre-existing violation it carries.
**Fix:** decide by where the change belongs. If the edit can live elsewhere (e.g. the same guidance in the calling `SKILL.md`), move it and leave the script unstaged. If the script itself must change, clean its violations in the same commit and say so in the message. Never reach for `--no-verify` — that disables the gate for every other staged file too.

### `.agents/skills` symlink broken

**Symptom:** Skill lookup fails; `validate-harness.sh` reports symlink warning
**Fix:**
```bash
bash dev/skills/harness-init/scripts/symlink-guard.sh
```

## Harness Scripts

| Script | Purpose |
|--------|---------|
| `scripts/bump-version.sh` | Bump plugin + skill versions atomically across both platforms |
| `tools/sweep.sh` | Garbage collection sweep |
| Validate: see above | Structural validation |

## Scratchpad Convention

Intermediate artifacts live in the session scratchpad directory (path given in the system prompt).
Naming: `{phase:02d}_{agent}_{artifact}.{ext}`

Ephemeral — gone at session end, no cross-session resume.

## Sweep Trigger Policy

**Manual** (default): run `bash tools/sweep.sh` between features or before releases.
No SessionStart hook — sweep is too heavy for every session on this repo.

During a periodic sweep, revisit open Low (P3) review follow-ups. Close items that nobody
has taken up using the GitHub queue's [`reject` operation](../dev/skills/task-next/references/queue-backend-contract.md#github-writes).
Record the reason and the evidence needed to re-file under the
[filing threshold](../dev/skills/task-review-cycle/references/consolidation-guide.md#recording-out-of-scope-and-non-blocking-findings).
Keep work that has been claimed or has a reviewable fix in progress.

Git effects follow the original contract's approval source/actions/limits, not `--from` or
`--auto`; read `dev:task-next` → `references/git-authorization.md` before writes.
