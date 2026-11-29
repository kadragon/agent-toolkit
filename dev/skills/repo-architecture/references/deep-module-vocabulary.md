# Deep-Module Vocabulary

Condensed from [mattpocock/skills](https://github.com/mattpocock/skills/blob/bbadaa631c37af594e5a05c9cefacd9956136b18/skills/engineering/codebase-design/SKILL.md)
`skills/engineering/codebase-design` (glossary, principles, rejected framings). Kept as a
reference rather than a skill: this repo needs the *language* for architecture proposals, not a
second design-discipline entry point.

Prefer these terms over generic nouns ("component", "service", "API", "boundary") —
consistent language is the whole point, and a proposal that drifts into generic nouns cannot be
compared against another one.

## Glossary

**Module** — anything with an interface and an implementation. Deliberately scale-agnostic: a
function, a class, a package, a tier-spanning slice. *Avoid*: unit, component, service.

**Interface** — everything a caller must know to use the module correctly. Not just the type
signature: invariants, ordering constraints, error modes, required configuration, performance
characteristics. *Avoid*: API, signature — both name only the type-level surface.

**Implementation** — what is inside the module. Distinct from **adapter**: a thing can be a small
adapter with a large implementation (a Postgres repository) or a large adapter with a small one
(an in-memory fake).

**Depth** — leverage at the interface: how much behavior a caller or a test can exercise per unit
of interface it has to learn. **Deep** = a lot of behavior behind a small interface. **Shallow** =
an interface nearly as complex as the implementation.

**Seam** *(Michael Feathers)* — a place where behavior can be altered without editing in that
place; the *location* at which a module's interface lives. Where the seam goes is a separate
decision from what sits behind it. *Avoid*: boundary — overloaded by DDD's bounded context.

**Adapter** — a concrete thing satisfying an interface at a seam. Names a *role* (which slot it
fills), not a substance (what is inside).

**Leverage** — what callers get from depth: more capability per unit of interface learned. One
implementation pays back across N call sites and M tests.

**Locality** — what maintainers get from depth: change, bugs, knowledge, and verification
concentrate in one place instead of spreading across callers. Fix once, fixed everywhere.

## Principles

- **Depth is a property of the interface, not the implementation.** A deep module may be built
  internally from small swappable parts; they are simply not part of its interface. A module can
  carry **internal seams** (private, used by its own tests) as well as the **external seam** at
  its interface.
- **The deletion test.** Imagine deleting the module and ask where its knowledge goes. Three
  outcomes, kept apart:
  - **Pass-through** — the complexity vanishes. With evidence it plays no role, offer it as a
    removal candidate; that is a removal, not a deepening.
  - **Earns its keep** — the knowledge reappears across N callers. The module is in the right
    place; leave it, or move only the part that leaked.
  - **Consolidates** — several modules' knowledge would collapse behind one smaller interface
    that truly localizes the complexity. Only this outcome is a deepening candidate.
  A public, compatibility, or composition-root adapter can look like a pass-through yet carry a
  role (outside callers, one wiring point); name the role before concluding.
- **The interface is the test surface.** Callers and tests cross the same seam. Wanting to test
  *past* the interface means the module is the wrong shape.
- **One adapter is a hypothetical seam; two adapters is a real one.** Do not introduce a seam
  unless something actually varies across it.

## Designing for testability

- **Accept dependencies, do not construct them** — a function handed its gateway is testable; one
  that news up a client inside is not.
- **Return results, do not mutate in place** — a computed value is assertable; a side effect on a
  caller's object is not.
- **Small surface area** — fewer entry points means fewer tests; fewer parameters means simpler
  setup.

## Rejected framings

- **Depth as a ratio of implementation lines to interface lines** (Ousterhout) — rewards padding
  the implementation. Use depth-as-leverage instead.
- **"Interface" as a language `interface` keyword or a class's public methods** — too narrow;
  interface here includes every fact a caller must know.
- **"Boundary"** — overloaded with DDD's bounded context. Say *seam* or *interface*.

## Calibration examples

- **Thin compatibility adapter.** `legacy_client.py` re-exports `client.create` under an old name
  and is imported by three published plugins outside this repo. Trace: no policy, order, or
  ownership sits in its callers. Verdict: protect it — its thinness is the compatibility role, and
  deleting it would break the outside callers, not simplify anything. Not a candidate.
- **Zero qualifying candidates.** The hot spot is a lockfile and a generated schema; the one
  module that looked shallow earns its keep — deleting it would spread its ordering rules across
  three callers. Verdict:
  report **no architecture investment now**, name the signal (a repeated defect, co-change, or
  planned work) that would justify a rescan, and do not ask the user to pick a candidate.

## Sources

Ideas adopted into `SKILL.md` from reviewed external skills, pinned to the reviewed revision:

- [citypaul/.dotfiles](https://github.com/citypaul/.dotfiles/blob/67d1b74409be1023016e2e6bc8731a33ce0ed4a9/claude/.claude/skills/improve-codebase-architecture/SKILL.md)
  — counterevidence per candidate, protected thin edges, a "no architecture investment now" result,
  multi-signal scoping.
- [MercatorProj/codebase-architecture-governance](https://github.com/MercatorProj/codebase-architecture-governance/blob/1898434c35171079404780c3b97c7ed1f9ff7fb9/SKILL.md)
  — evidence from call sites and tests rather than filename or size; thin adapters kept.
- [helderberto/agent-skills](https://github.com/helderberto/agent-skills/blob/47fb10b707cc44bedef8ce4d3912e58ac9a28280/skills/architecture-audit/SKILL.md)
  — deletion-test outcomes (pass-through vs earns its keep); a prior decision returns only when the
  friction justifies reopening it.
- [Aijo24/ralph-architecture-sweep](https://github.com/Aijo24/ralph-architecture-sweep/blob/76eeee4151aba12a6d085a33cc30d38ee9a930d5/skills/mudguard/SWEEP.md)
  — strength earned from replayable evidence, an explicit zero result, a recheck before filing.

## Upstream notice

The glossary and principles above are condensed from mattpocock/skills at
`bbadaa631c37af594e5a05c9cefacd9956136b18` (reviewed revision), whose license is reproduced
below as that project requires. Source:
`https://github.com/mattpocock/skills/blob/bbadaa631c37af594e5a05c9cefacd9956136b18/LICENSE`

```text
MIT License

Copyright (c) 2026 Matt Pocock

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```
