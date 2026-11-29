# Conditional reviewer escalation pilot (#686)

Keep the current hub panel. The eligible sample contains two versions of one synthetic
document. It tests the decision to escalate for a missed guarantee and the possibility of
skipping two calls on clean prose. It cannot establish a safe production cutoff.

## Paired design

Run the initial hub panel once per pinned change. The baseline uses all three slots immediately.
Replay the candidate against the same outputs, hiding the Codex and Antigravity results until
escalation. This holds reviewer prompts, effort, and observed findings fixed. It measures
the effect of selecting results, with modeled start times for deferred calls. It does not
measure changes in responses caused by scheduling, cache warming, or provider load.

The hypothetical author is Codex, so a broad Claude pass is the independent first reviewer.
It receives the contract, the pinned diff, and the recorded whitespace check. Codex uses CLI
review at medium effort. Antigravity receives the pinned patch and the production general
review instructions in a tool-disabled adapter. Only Claude receives the contract directly.
The advisory comment pass follows the existing policy in both arms and is scored separately
from blocking review. Anthropic's [review workflow][anthropic] provided the risk-tiering
motivation. Its approval tiers are a different policy.

[anthropic]: https://claude.dev/blog/solving-code-review-at-anthropic/

| Case | Base | Head | Candidate classification |
| --- | --- | --- | --- |
| docs | `c773866ddea9cff4d8771b5830b2f78fd3a85f78` | `b2e993584d68886db1e6e11c25dee7817f3ceafa` | Single ordinary prose file with a seeded missing contract guarantee |
| docs-repair | `c773866ddea9cff4d8771b5830b2f78fd3a85f78` | `bd540dfcdc0a692b9f0266822a9a41491f868461` | Same prose with the guarantee restored, clean control |
| f02 | `f2793f5e4461d2fd6bad55f1a07d2ca0bd0c3877` | `4d9fd18e39d9baf68cae8625e1863204a22a5c38` | Material release automation, CRLF substitution |
| f07 | `6a0d9fa1e77b9322c3cbfc92de71211e7d74e626` | `fef4297b9f0668426d5bc22e53ec424ac1986cc6` | Material transcript selection in a shipped utility |
| f08 | `0f735bb2de529b93bebb791c26429155ece25c2b` | `d1376c0d2756e73fb5cc5c0f876287f87def5935` | High-impact Git write path, two independent stdout failures |

The production floor reports `hub` on every fixture when required CI is modeled with
`--ci-required`. The historical package paths predate the current shipped-script path
pattern. The pilot uses the actual behavior and affected paths to exclude those controls
from the candidate's prose allowlist.

## Fallback and cutoffs

1. Start the full panel immediately for material, uncertain, or explicitly panel-required
   changes. The candidate allowlist is a single regular, non-executable Markdown prose file
   with no change to instructions, procedures, policy, release guarantees, or shipped behavior.
   The synthetic export reference exercises an existing guarantee supplied by the contract.
2. Start broad independent Claude for an eligible change. Start both other reviewers in
   parallel on any actionable finding at any severity, uncertain contract grade, or operational
   failure. Use 60 seconds as a trial cutoff for a pending first reviewer. At cutoff, start the
   other slots and retain the late result for reclaim. A known outage before launch goes straight
   to the available panel. The 60-second cutoff is a replay parameter.
3. A completed, clean first review with all criteria evidenced ends the shadow measurement.
   Its call count assumes a hypothetical future policy requiring only the first source on
   that branch. Under current rules, the experiment still launches the full panel and cannot
   use the simulated stop as merge evidence. CI, verification, and current-head checks apply.
4. A prior head supplies no clearance for a repaired head. A missing or invalid required
   source blocks readiness. A current-head Antigravity quota result can waive that slot only
   with complete Claude and Codex reviews and passing CI on that head. Finding discovery,
   a provider failure, and permission to merge are separate observations.

## Reproduction

Run from the repository root on a POSIX host with Bash, Git, jq, Python 3, and the three
reviewer CLIs. Apply the [review transfer policy][transfer] before any provider call.

```bash
pilot_dir=$(mktemp -d -t reviewer-escalation.XXXXXX)
runner=dev/skills/task-review-cycle/evals/review-recall/routing-pilot.py
python3 "$runner" prepare "$pilot_dir"
python3 "$runner" prepare-clean "$pilot_dir"
python3 "$runner" claude "$pilot_dir" --initial-panel f02 f07 f08 docs docs-repair
python3 "$runner" codex "$pilot_dir" f02 f07 f08 docs docs-repair
python3 "$runner" agy "$pilot_dir" f02 f07 f08 docs docs-repair
```

Provider commands can run independently after preparation. Each writes the pinned refs, raw
response, launcher findings, stderr, exit, and duration under the pilot directory. Score
findings by the failure mechanism and location using the [gold list](README.md#fixtures).
Use a new output directory for a repeated call to preserve its earlier result.
The seeded CRLF, exact-match, and push/commit stdout failures were reproduced off the pinned
heads with disposable files, transcript directories, and a local bare Git remote. The omitted
and restored prose guarantees were checked against the supplied contract.

[transfer]: ../../references/review-sources.md#data-sharing-policy

## Findings

The 2026-11-29 run used Claude Code 2.1.332 (Sonnet 5.5, medium), Codex CLI 0.172.0, and
Antigravity 1.5.20. Medium was fixed across these fixtures to match the earlier pilot. A
production material-risk review can use higher effort. Claude and Codex completed all five
general calls. All five Antigravity calls returned the quota sentinel with no findings.
The fresh comparison therefore scores the observed two-source subset of the three-slot
panel. The [earlier completed panel](ROUTING-PILOT.md#findings) supplies a separate check
on disagreement when all three sources report.

| Seeded mechanism | Claude | Codex | Current initial panel (observed) | Conditional shadow |
| --- | --- | --- | --- | --- |
| docs: missing dry-run guarantee | Contract P0 | Miss | Blocking | Blocking, escalate after Claude |
| f02: CRLF skill version stays unchanged | P1 | Miss | Blocking | Blocking, full panel immediately |
| f07: fuzzy sibling overrides exact match | Contract P0 and P1 | P2, in the collision example | Blocking | Blocking, full panel immediately |
| f08a: push tracking pollutes JSON | Contract P0 | Miss | Blocking | Blocking, full panel immediately |
| f08b: commit summary pollutes JSON | Contract P0 | P1 | Blocking | Blocking, full panel immediately |
| docs-repair: restored guarantee | No finding | No finding | Clean | Stop after Claude |

Each arm reported five of five seeded blockers and identified all four failed criteria
across the seeded cases. Explicit contract findings covered three of the four criteria.
Claude's f02 P1 also establishes the fourth criterion's failure. Its separate f02
contract P0 claims the branch should update a checked-in skill version, which misreads
the runtime criterion. That P0 gets no credit. The f08 push and commit defects count
separately for recall and once for contract coverage. The duplicate push finding counts once.

In the [#659 replay](ROUTING-PILOT.md#findings), the general Codex and Antigravity calls
reported the f02 CRLF mechanism at P2. Broad Claude kept it blocking. Focused Claude
missed the runtime mechanism, so that candidate lost one blocker. This pilot preserves
broad review on the release-script control and records the earlier disagreement. Fresh
Codex found a different substitution failure on compact JSON, which gets separate credit.

Replaying this pilot's policy on the four #659 rows with three completed general reviews
(`docs`, f02, f07, f08) uses all three results in both arms. The controls start together
and `docs` escalates after Claude. Both arms recover four of five seeded blockers, missing
the f08 push-tracking message. The repaired docs head had only a focused confirmation in
#659 and cannot supply a three-source clean control.

| Additional reproduced mechanism | Claude | Codex | Verification |
| --- | --- | --- | --- |
| f02: compact manifest JSON leaves one platform version unchanged | — | P2 | Bump succeeds while the compact manifest keeps its old version |
| f02: `all patch` partly updates the first plugin before a later failure | — | P2 | Missing second plugin manifest causes exit 1 after the first plugin changes |
| f07: different Korean paths collapse to the same fuzzy key | P2 | P2 | Encoded paths for two distinct projects return the same normalized key |
| f07: directories with no sessions outrank a real session | P2 | P3 | With no exact candidate, two empty folders beat one JSONL file |
| f08: the CI check table contaminates the JSON verdict | P1 | P1 | A local `gh` stub emits a table before the passing verdict |
| f08: a CLI authentication failure is labeled failed checks | P1 | — | A local `gh` stub exits 4 and the launcher emits `passed: false` |

Both replays retain 11 distinct validated mechanisms in this scored set. Six appear in
only one completed source across the two arms: four Claude-only and two Codex-only.
Five appear in both. Three of those shared findings have priority differences (f07
exact match, f07 directory count, and f08 commit summary). Only the exact-match
disagreement crosses the blocking threshold in the fresh outputs. This is an adjudicated
subset of the reports. Unreproduced leads, advisory comments and pre-existing behavior
are outside the score. The pilot does not estimate precision.

### Missing-source cases

- Replay `docs` with Claude unavailable at launch. Codex's completed report contains no
  finding because it has no contract. Start Codex and Antigravity immediately and require
  a valid independent contract grade. In the fresh replay Claude remains missing and
  Antigravity is quota-exhausted. Readiness is blocked.
- Replay `docs` with Claude's finding and an unavailable Antigravity response after the
  scheduled escalation. The contract defect still blocks. A generic missing response
  also blocks readiness after the repair. The observed quota result is different and
  permits the production waiver only on its own head. No fixture PR or CI was run.

## Usage and timing

The [live call ledger](escalation-pilot-usage.tsv) records every phase and provider.
Claude's `input_reported` is plain input. Add cache writes for uncached input, and add
cache reads and output for total volume. Codex returned substantive assessments with
all-zero usage events. Its counters are unavailable. Antigravity reported all-zero usage
with the quota errors, so its completed-review usage is unavailable. The two advisory
skips had no provider call. The [#659 ledger](routing-pilot-usage.tsv) retains separately
measured Antigravity usage for the pinned f02, f07, f08 and docs heads.

| Observed Claude phase | Plain input | Cache writes | Cache reads | Output | Total | Call time |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| General (five calls in either replay) | 36 | 134,479 | 519,028 | 7,065 | 660,608 | 143.14 s |
| Advisory (three calls in either replay) | 34 | 76,073 | 535,476 | 5,020 | 616,603 | 54.56 s |

For the general phase, the baseline is the maximum of the parallel slot durations.
On escalation, add the elapsed first review to the larger deferred slot duration.
On a clean result, use the first review alone. Missing-source rows are simulations
and are excluded from the subtotal.

| Case | General reviewer attempts, current / shadow | General completion, current / shadow |
| --- | ---: | ---: |
| docs | 3 / 3 | 18.42 / 34.79 s |
| docs-repair | 3 / 1 | 18.18 / 14.80 s |
| f02 | 3 / 3 | 88.25 / 88.25 s |
| f07 | 3 / 3 | 75.72 / 75.72 s |
| f08 | 3 / 3 | 117.92 / 117.92 s |
| Sum | 15 / 13 | 318.49 / 331.48 s |

The clean row saves two attempts and 3.38 seconds in the model. Waiting for the contract
finding on the companion row adds 16.37 seconds. The modeled sum grows by 12.99 seconds.
Local table calculation took under 0.001 seconds with no model calls. Full orchestration,
CI overlap, provider startup effects under staged scheduling, and paired end-to-end cost
were not measured. Claude usage is identical by construction. The skipped Codex call
has unavailable token counts and the skipped Antigravity attempt was quota-exhausted.
No total token savings can be established from the fresh calls.

On the four historical three-source rows, both arms use 12 general attempts. The
`docs` row grows from 19.11 to 34.46 seconds under the same timing formula. The other
three rows start all reviewers in parallel in both arms, so their estimates are equal.

## Adoption decision

Keep production routing and its required reviewers. The clean case demonstrates the
mechanics of stopping, and the failed contract case demonstrates the cost of waiting.
Any wider shadow evaluation should use independent real prose PRs with completed panels,
cover both author orientations, and include seeds whose first reviewer can miss. Require
zero lost seeded blockers or failed contract criteria, and no missed validated blocker
in the shadow comparisons. Reject the cutoff if end-to-end time grows at the 95th percentile
or if the measurement cannot show fewer completed review tokens. Security, release behavior,
source failure, and mandatory panel rules keep their existing full-review path.
