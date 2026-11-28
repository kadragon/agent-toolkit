# Antigravity regression-test advisory

## Launch

On the panel route, `AGY_TEST_GAPS=1` explicitly opts into the pilot. Check *Data-sharing
policy* in `review-sources.md` for this pass, including the diff and existing tests. A policy
exclusion skips even the quota probe. With permission, launch this as its own background task
alongside the general panel. Use the archived `contract_path` from `cycle_state.py inspect` and
the exact base and head selected for the initial review.

```bash
SKILL_DIR="<absolute parent of the loaded task-review-cycle SKILL.md>"
CONTRACT_PATH="<archived contract_path from inspect>"
BASE_SHA="<full comparison base SHA>"
HEAD_SHA="<full candidate SHA>"
python3 "$SKILL_DIR/scripts/agy-test-gaps.py" launch --agy-allowed \
  --contract "$CONTRACT_PATH" --base "$BASE_SHA" --head "$HEAD_SHA"
```

The helper reserves one attempt in the active cycle archive before probing the Claude/GPT
pool. It requires positive reported weekly and five-hour capacity and ignores Gemini capacity.
The explicit model is `claude-sonnet-5-5-medium`, with paid credits disabled for the run.
A skip or failure consumes the attempt.
The JSON record lives in the common Git directory under `agy-test-gaps/` and survives archive
retirement. Its base, head, and model identify the raw candidates. On resume, collect the
existing attempt without spending another. An approved contract replacement starts a fresh
attempt and keeps the earlier run in the pilot ledger.

## Collect and adjudicate

At Step 3 and at the late-reclaim checkpoints, run the following even if the general
Antigravity review already completed. Read available results immediately. Pending, skipped,
stale, failed, and empty results leave the blocking verdict and all source outcomes untouched.
Never wait on this pass.

```bash
SKILL_DIR="<absolute parent of the loaded task-review-cycle SKILL.md>"
CONTRACT_PATH="<archived contract_path from inspect>"
python3 "$SKILL_DIR/scripts/agy-test-gaps.py" collect --contract "$CONTRACT_PATH"
```

For each candidate, check the cited behavior and existing coverage against the pinned diff.
Deduplicate by behavior, input or state, and expected result against the panel findings and
this cycle's prior dispositions. Reuse an existing finding's ID in the duplicate reason.
Mark a distinct, verified gap `actionable`. Mark it `adopted` once an in-scope test has been
added, the targeted command fails without the behavior fix, and the same command passes with
it. Build that evidence before committing the test so the current head still identifies the
review. Count at most one adopted test per distinct covered gap. Mark weak or out-of-scope
candidates `dismissed` and give the reason. Apply the existing final verification rules to
any test edits.

Pass one JSON row per candidate in the order returned, with `reason` for a duplicate,
dismissed, or unadopted actionable gap, or `test`, `fails_without_fix`, and `passes_with_fix`
for an adopted gap. Include the baseline and fixed revision or tree, targeted command, exit
and evidence locations. The helper replaces the disposition list on the same head, so
reclaim or resume can update it without adding to the counts.

```bash
SKILL_DIR="<absolute parent of the loaded task-review-cycle SKILL.md>"
CONTRACT_PATH="<archived contract_path from inspect>"
DISPOSITIONS="<local JSON file with the candidate dispositions>"
python3 "$SKILL_DIR/scripts/agy-test-gaps.py" record --contract "$CONTRACT_PATH" < "$DISPOSITIONS"
python3 "$SKILL_DIR/scripts/agy-test-gaps.py" report
```

Report the sample size, new actionable gaps and adopted tests for the first five eligible
reviews in this repository's common Git directory. Failed eligible attempts remain in the
denominator. An overdue pending run is reported as interrupted. A stale result is reported
without counting its candidates. Leave the pilot opt-in until the five eligible reviews
have been assessed.
