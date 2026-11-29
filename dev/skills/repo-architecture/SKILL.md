---
name: repo-architecture
description: >-
  Scan this repo for deepening opportunities — shallow modules whose complexity should
  collapse behind a smaller interface — and queue the ones you pick as work items.
disable-model-invocation: true
version: 1.3.0
---

# Repo Architecture

> Adapted from [mattpocock/skills](https://github.com/mattpocock/skills) (Matt Pocock, MIT),
> reviewed revision `bbadaa631c37af594e5a05c9cefacd9956136b18`:
> [`improve-codebase-architecture/SKILL.md`](https://github.com/mattpocock/skills/blob/bbadaa631c37af594e5a05c9cefacd9956136b18/skills/engineering/improve-codebase-architecture/SKILL.md)
> and its vocabulary in
> [`codebase-design/SKILL.md`](https://github.com/mattpocock/skills/blob/bbadaa631c37af594e5a05c9cefacd9956136b18/skills/engineering/codebase-design/SKILL.md).
> The upstream copyright and license notice is kept in `references/deep-module-vocabulary.md`.
> Deviations: candidates are presented as markdown in the conversation rather than as a
> Tailwind/Mermaid HTML report (this repo ships nothing that renders one), and accepted
> candidates land as work items instead of being explored inline — the queue is where
> this repo's work already lives. The evidence, counterevidence, hotspot and prior-decision
> rules below adopt ideas from other reviewed skills; see *Sources* in
> `references/deep-module-vocabulary.md`.

Surface architectural friction and propose **deepening opportunities**: changes that turn
shallow modules into deep ones. The aim is testability and agent-navigability, not tidiness.
Zero candidates is a valid result.

Read `references/deep-module-vocabulary.md` before scanning, and use its terms —
**module**, **interface**, **depth**, **seam**, **adapter**, **leverage**, **locality**, the
**deletion test**. A proposal written in generic nouns ("refactor the service layer") cannot be
compared against another one.

## Step 1 — Scope, then scan

**Scope before you scan.** Deepening pays off in future changes to the module, so weight the
parts of the codebase that keep changing for a reason that is not mechanical.

- If the user named a direction — a module, a subsystem, a pain point — take it and do not widen
  it. Skip the inference below.
- Otherwise pick a bounded review area from several signals, as many as the repo offers:
  files that **co-change** for one behavior, areas with repeated **defects** or fix commits,
  **test friction** (absent, slow, brittle, or dominated by collaborator setup), and
  **planned work** that will revisit the area (queue items, design docs). Read a bounded
  `git log` (a few hundred commits, `--name-only` or `--stat`; repo-wide to choose the area,
  then narrowed to it) and tell
  mechanical changes — lockfiles, generated files, version bumps, renames, formatting, bulk
  migrations — from real ones by reading the commits, not by filename patterns. Change counts
  are one input, never the ranking. Scattered changes with no clear hot spot, or a hot spot that
  was a one-off migration, say so and widen only as far as needed. With no signal at all (a
  fresh repo), start the traces from the main entrypoints rather than scanning by size.

Before you show or rank anything, read what the repo already decided:

- This repo's own map — `AGENTS.md`, the `docs/` index rows it points at, and wherever the
  repo records decisions and domain terms (design docs, ADRs, glossaries — follow its convention,
  do not invent a location) — so a candidate does not contradict a recorded decision.
- The queue's rejected decisions: `queue_backend.py rejected` (bundled with `dev:task-next`;
  GitHub reads closed not-planned issues, the file queue reads `## Rejected — do not re-file`;
  contract: `../task-next/references/queue-backend-contract.md`).
  A candidate that matches an entry stays out of the list unless it clears that entry's
  **re-file bar**; when it does, label it **materially changed** and say what changed. If the
  read fails or is incomplete, say the rejected check is **unconfirmed** — that is not "none" —
  and keep the final recheck in Step 4.

Then walk the code looking for friction. Do not follow a rigid checklist; note where you feel it:

- Understanding one concept requires bouncing between many small modules.
- A module's interface is nearly as complex as its implementation.
- Pure functions were extracted for testability, but the real bugs live in how they are called
  — no **locality**.
- Tightly-coupled modules leak across their seams.
- A part of the codebase is untested, or hard to test through its current interface.

Back each suspicion with a **trace**: follow one representative real flow from an entrypoint to
its observable outcome and record which callers carry policy, ordering, or ownership that the
module should hold. Count real call sites; a filename, size, or "looks shallow" is not evidence.
Check indirect entrypoints (registered at runtime, discovered by convention, exported publicly)
before calling anything unused.

Apply the **deletion test** to anything that looks shallow, and keep its three outcomes apart
(see the vocabulary reference): a **pass-through** whose complexity vanishes, an **existing
module earning its keep** whose knowledge would spread across callers, or a **consolidation**
behind a smaller interface that truly localizes complexity. A consolidation is a deepening
candidate; a pass-through with evidence that it plays no role (see below) may be offered as a
removal candidate. An earns-its-keep module is left alone, except for a part of its interface
that leaks knowledge to callers, which may be offered as a smaller move.

**Protect intentionally thin modules.** A public API, compatibility shim, or composition-root
adapter is thin on purpose: callers outside this repo depend on it, or it is the one place
wiring lives. Do not flag it unless its callers demonstrably pay for the thinness, and say what
the compatibility or composition role is when you decline. A pass-through is different: no
outside caller, registered entrypoint, or wiring role depends on it, and the trace shows it only
forwards. That evidence is what separates a removal candidate from a protected thin adapter.

## Step 2 — Present the candidates

Write the candidate list into the conversation as markdown — one block per candidate, in
recommendation order. Nothing is written to disk in this step.

```markdown
### <candidate name in the repo's own vocabulary>

**Strength:** Strong | Worth exploring | Speculative
**Files:** <modules involved, with concrete paths and symbols>
**Flow:** <the entrypoint-to-outcome trace and what the callers carry: policy, order, ownership>
**Friction:** <what the current shape costs, concretely>
**Deepening:** <what changes — which interface shrinks, where the seam moves; no signatures.
For a pass-through removal: **Removal:** the module to remove and where its callers go>
**Payoff:** <in terms of leverage, locality, and which tests become possible>
**Deletion test:** <pass-through | earns its keep | consolidates — and why>
**Counterevidence:** <the strongest reason not to do it: independent change axes, a thin-edge
role, compatibility, a prior decision>
**Preserve:** <observable behavior that must not change, and the first test or check that holds it>
**Prior decisions:** <none found | rejected check unconfirmed | materially changed since <entry>: what changed>
```

Rank by evidence, not by size or churn. Strength is earned from evidence, not a count: **Strong** needs the
trace, an observable caller burden (one important entrypoint can carry it), a deletion-test
verdict that holds when re-argued from the call sites, counterevidence that does not win, and a
first verification that can hold the behavior. A removal candidate has no caller burden to
show; it reaches **Strong** on a verified no-role trace (no outside importer, runtime
registration, or wiring role) plus that first verification. Anything weaker is **Worth exploring** or
**Speculative**; never upgrade.

Close with a **Top recommendation** line: which one you would take first, and why. When nothing
rises above **Speculative**, say **no architecture investment now** instead of promoting a weak
pick, and state what evidence or change pressure would justify looking again, and stop: with no
candidates, or only **Speculative** ones, do not ask the user to pick.

Otherwise do not design interfaces yet. Ask the user which candidate to explore.

## Step 3 — Grill the chosen candidate

Once the user picks one, call the Skill tool with "dev:task-grill" to resolve what is still
open: the constraints, the dependencies, the shape of the deepened module, what sits behind the
seam, which tests survive the move.

Two things to settle before queuing, because they decide the ticket's size:

- **For a removal:** ask what behavior must survive and which test holds it, not the shape of
  a deepened module.
- **Does the seam already vary?** One adapter is a hypothetical seam. If nothing varies across
  it yet, the honest candidate is smaller than it looked.
- **Is any existing behavior changing?** A pure restructure uses `[DEBT]` for a GitHub queue issue
  and `[REFACTOR]` for a file queue item. A behavior change needs its own test and a different tag.

## Step 4 — Queue it

Re-run `queue_backend.py rejected` immediately before filing — the list from Step 1 may be
stale, and a match without a cleared re-file bar stops the filing, and so does a recheck that fails or
is incomplete — report the candidate and the unconfirmed check in the conversation instead. Then send the accepted
candidate to `queue_backend.py create` (bundled with `dev:task-next`). Follow
`../task-next/references/queue-backend-contract.md` → *Filing findings*. On GitHub, file it
under the standing grant, with a stable key for the candidate, the agreed scope and acceptance
criterion, the observable behavior to preserve with its first verification, and the vocabulary
term for what gets deepened (a removal names the module removed instead). A candidate
that cleared a re-file bar is filed like any other, with the rejected ref and what changed in the
body — but on GitHub `create` matches closed issues by key, so give it a key that cannot resolve
to the rejected issue (the candidate key plus `:refile:<rejected ref>`, which also keeps a retry
on the same issue). Report created refs and pending keys as the contract requires; a returned issue that is closed
was not filed, so say so. On `edit_file`, copy the rejected reason and bar into the new item and
drop the matching Rejected entry in the same edit. Report the issue ref.

On `edit_file`, append the accepted candidate to `backlog.md` as a normal item — scope, the acceptance
criterion in one line, the behavior to preserve with its first verification, and the vocabulary
term for what gets deepened. Do **not** implement it here; this skill produces queued work, not
commits.

**`edit_file` and no `backlog.md` in this repo:** do not create one. The queue is scaffolding, not a side
effect of this scan — report the candidate in the conversation and send the user to
`dev:harness-init`, which owns the file.

If the candidate is large enough to span several sessions, call the Skill tool twice, for
"dev:task-spec" and "dev:task-tickets", instead of writing one oversized item by hand.

When a candidate is **rejected for a load-bearing reason** — a constraint that would make a
future scan re-propose it — record that reason where the next reader will meet it. Resolve the
backend with `describe` for a rejection that has no `create` response yet. On the file backend,
use `backlog.md` → `## Rejected — do not re-file` (format: `dev:harness-init`'s backlog template).
On GitHub, check `rejected` first to avoid duplicating a recorded decision. Call `reject` on an
existing queue issue. For a new rejection, call `create` with the candidate's stable key, the
reason and re-file bar in the body, and the `deferred` label so the item stays parked until closed.
Call `reject` with the reason and re-file bar once `create` confirms the issue. If filing or
closing cannot finish, report the pending key or parked issue ref and that closing it as
not planned remains outstanding. With `no-queue-write`, pass the limit to `create` for a new
rejection and leave existing issues untouched.
Skip ephemeral reasons ("not worth it right now") and self-evident ones.

Then tell the user to run `task-next` themselves when they want the queued item built
(`/dev:task-next` in Claude Code; the skill-picker entry in Codex) — it is user-invoked, so no
skill may call it.
