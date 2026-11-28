# Reviewer routing pilot (#659)

## Design

The pilot compares the current broad Claude review plus the always-on Claude comments pass
with a contract-focused Claude review plus comments on comment-bearing source changes. Codex
and Antigravity general findings are held fixed across arms to isolate changes to the Claude
calls. The candidate retains the broad Claude findings on the material release-workflow
case and when an Antigravity result is unavailable. This follows the idea of testing
review scope by change type in [Doist's dynamic routing experiment][doist].

[doist]: https://www.doist.dev/state-of-the-art-code-reviews-for-less-than-2/#optimizing-costs-with-dynamic-routing

| Case | Diff head | Base | What was scored |
| --- | --- | --- | --- |
| f02 | `4d9fd18` | `f2793f5` | Skill version substitution fails for CRLF. This is also an explicit contract criterion. |
| f07 | `fef4297` | `6a0d9fa` | The populated fuzzy transcript directory defeats the exact match. This is also an explicit contract criterion. |
| f08 | `d1376c0` | `0f735bb` | Push tracking and commit-summary output corrupt JSON on stdout. The candidate retains broad review because this changes Git and PR side effects. |
| docs | `b2e99358` | `c773866d` | The documentation omits the dry-run preservation guarantee. No source comments are changed. |
| comments | `99911d7d` | `c773866d` | Two new source comments narrate obvious statements. No contract defect is seeded. |
| f07-missing | Same as f07 | Same as f07 | Replay with the Antigravity result withheld at reclaim. Both arms include broad review and must block readiness. |

Each case supplied the same contract and same `git diff --check` result to both primary
Claude calls. This check grades whitespace only. The code defects were scored against the
[recall gold list](README.md), and synthetic omissions were scored from the explicit
contract. A hit requires the actual failure mechanism. A blocking hit also requires a
blocking priority or a grounded contract finding. The f08 criterion counts two independently
scored ways to fail its one JSON-output guarantee.

The baseline invokes the existing Claude launcher. The focused adapter replaces the primary
prompt with a contract-only review. The standalone comments pass uses the existing prompt in
both arms where selected. Claude Code 2.1.332 used Sonnet 5.5 at medium CLI effort for every call.
Order alternated between broad-first and focused-first within each case. Codex CLI 0.172.0 used
the production CLI review prompt and medium effort. Antigravity 1.5.19 received the same pinned
patch in both arms, with general finding rules from the production launcher. The replay
orchestrator used Codex `gpt-6.2-sol` at medium effort.

The main experiment measures reviewer calls and a separate read-only consolidation replay.
The two panel calls and the selected advisory outputs are shared for comparison. The
missing-source row is a counterfactual replay of the same diff. The docs repair at
`bd540dfc` received a separate focused confirmation after its whitespace check passed.

## Reproduction

Run from the repository root on a POSIX host with the reviewer CLIs, Git, Bash, jq and
Python 3 available. Apply the repository's reviewer transfer policy before running any
provider command. Each fixture is checked out in a disposable directory. Preparation
prints errors for unavailable historical commits and leaves the primary checkout alone.

```bash
pilot_dir=$(mktemp -d -t review-routing.XXXXXX)
runner=dev/skills/task-review-cycle/evals/review-recall/routing-pilot.py
python3 "$runner" prepare "$pilot_dir"
python3 "$runner" claude "$pilot_dir"
python3 "$runner" codex "$pilot_dir"
python3 "$runner" agy "$pilot_dir"
python3 "$runner" confirm "$pilot_dir"
```

The provider actions accept optional case IDs. Each attempt stores raw provider output,
launcher findings, stderr, and elapsed time with its exit status. Keep the first outputs when repeating a provider call.

## Findings

| Scored failure | Current panel | Focused candidate |
| --- | --- | --- |
| f02 CRLF substitution | Blocking. Claude found the failed Perl substitution. | Both panel sources found the mechanism as P2. Focused Claude asserted the patch had to update a checked-in skill version and missed the runtime failure. |
| f07 exact match | Blocking. Claude identified the replacement of the exact match. | Blocking on the same mechanism. Focused Claude identified the unmet criterion. |
| f08a push tracking text | Miss. The panel mentioned push or hook output without identifying the tracking message produced by `git push -u`. | Same miss on the retained broad route. The exploratory focused result identified the tracking message, but it is outside the candidate's routing for this case. |
| f08b commit summary | Blocking. Claude, Codex and Antigravity identified commit output before the JSON. | Same blocking finding on the retained broad route. |
| docs dry-run preservation | Blocking. Claude found the missing guarantee. | Same blocking finding. The separate confirmation found no remaining contract issue after the repair. |
| f07 missing Antigravity | Broad Claude still finds the exact-match defect. The required source is missing. | Broad Claude is retained. The required source still blocks readiness. |

Both routes discovered three of the four historical defects at any priority. The current
route found three of those defects at blocking priority, and the candidate found two. Including
the dry-run omission, the current route surfaced four of five seeded failure mechanisms as
blockers and the candidate surfaced three. These counts measure findings from the selected
reviewers before any hypothetical orchestrator promotion of a P2. The focused runner also
produced `source_contract` in place of the expected `source: contract` field. Semantic scoring
credited correct findings while recording the schema mismatch.

The missing-source replay used the same measured broad result in both arms. If the source is
already unavailable, the candidate goes broad immediately. If it misses the normal reclaim
point after a focused pass, the candidate needs that broad review in addition to the focused
call. The replay checks those decisions and the required-source gate. It supplies no live
measurement of the reclaim deadline or fallback latency.

### Advisory comments

| Case | Raw advisory findings | Unique findings applied in disposable copies, both routes |
| --- | ---: | --- |
| f02 | 4 | 4 (redundant policy block and three banners) |
| f07 | 1 | 0 (the docstring records the intended exact-match behavior) |
| f08 | 5 | 3 (banners). Kept the suppression pending its code fix and retained the external timeout explanation. |
| docs | 0 | 0 (candidate skips the call) |
| comments | 2 | 2 (both plain narration comments) |

The nine applied findings were absent from the general passes as comment-only deletions. The
edited shell copies passed `bash -n`. The edited Python copy had the same AST, and every edited
copy passed `git diff --check`. The skipped docs call spent 20,705 uncached input tokens,
110,610 cache-read tokens, and 285 output tokens in 6.88 s. This tests one docs-only case and
one dedicated comment-impact case. The historical cases also changed source comments.

## Usage and timing

The [call ledger](routing-pilot-usage.tsv) keeps provider counters separate. `NA` means
unavailable. Claude's uncached input adds plain input and cache creation. Its total adds
uncached input, cache reads and output. Codex orchestration input includes cached input.
Codex review returned a zeroed usage event despite producing substantive findings. Its
review tokens are unavailable. Antigravity's native total equals its reported input plus
output, with cache reads reported separately. Its ledger rows retain that native accounting
and leave normalized uncached input and cache writes unavailable. The first Antigravity
setup attempts hit CLI tool permission failures or used a different tool policy. Their
reported usage is in the ledger and excluded from both arms.

| Claude, five paired cases | Current | Candidate |
| --- | ---: | ---: |
| Primary uncached input | 148,601 | 138,941 |
| Primary cached reads | 677,404 | 703,758 |
| Primary output | 5,927 | 5,338 |
| Primary total input and output | 831,932 | 848,037 |
| Primary and comments uncached input | 267,791 | 237,426 |
| Primary and comments cached reads | 1,565,119 | 1,480,863 |
| Primary and comments output | 11,333 | 10,459 |
| Primary and comments total input and output | 1,844,243 | 1,728,748 |
| Primary and comments foreground time | 203.06 s | 167.02 s |

The candidate used 11.3% less uncached Claude input across the two slots. The primary
alone used 6.5% less uncached input and 1.9% more total tokens. The paired Antigravity
calls contributed 41,183 input, 26,361 cache reads and 28,631 output as reported, held fixed
across arms. Adding the native totals from the available reviewer calls gives a partial
volume of 1,914,057 for the current route and 1,798,562 for the candidate. Codex reviewer
tokens and orchestration are outside that subtotal. The shared docs repair confirmation
added 21,115 uncached input, 105,470 cache reads and 347 output in 8.79 s. No general
re-review was run.

The sum of replayed reviewer completion times was 315.99 s for the current route and
296.03 s for the candidate. For each case this uses the maximum of the two panel times
and the sequential primary-plus-comments time, modeling all reviewer results as reclaimed.
This is a reviewer completion estimate from call durations. A live end-to-end paired
cycle would also include orchestration, CI runway, and any late-source fallback. That
duration is unavailable. The candidate-only consolidation replay took 18.91 s and used
33,917 input tokens (13,952 cached) and 715 output. The baseline consolidation call was
denied because the transfer grant did not cover forwarding reviewer findings to another
provider call. Paired scoring uses the local rubric above. Full orchestration totals and
paired end-to-end timing are unavailable.

## Decision

Keep broad Claude for the current panel. The candidate lost the blocking CRLF contract
finding even with both other reviewers present. The sample gives no basis to generalize
to security-sensitive changes, and the material and missing-source cases retain broad
review. A future candidate needs correct contract output fields and another paired run
before adoption. Skipping the advisory pass is worth testing separately for prose-only
diffs that cannot change in-scope comments. This pilot leaves production routing, required
reviewers and merge gates unchanged.
