# Dispatch quota inputs

## Claude quota snapshot

Each home repo's Claude status line runs its own local `quota.py --capture` with the
status-line JSON on stdin. Keep the status-line command pointed at that local script so
plugin updates and versioned cache paths do not affect it. Dispatch runs the bundled
`scripts/quota.py` to read the snapshot.

The default snapshot is `~/.claude/state/quota-claude.json`. If overriding it, set
`QUOTA_CLAUDE_CACHE` to the same path in the status-line and dispatch environments. For an
unknown Claude state, check that the status line has received a valid weekly quota window.

The JSON snapshot has weekly fields `used` (percentage from 0 to 100), `reset` and `observed`
(Unix seconds). An optional `five_hour` object has the same fields.

## Reset passes

Keep Claude pass expiries in `reset-passes.json` under `$CLAUDE_CONFIG_DIR` or `~/.claude`.
Write a JSON array of ISO-8601 strings with explicit offsets, such as
`["2026-12-01T09:00:00+09:00"]`. A malformed entry makes the whole file count as zero passes.
Remove redeemed passes. Codex keeps its cache in `$CODEX_HOME` or `~/.codex`. Refresh stale data before sizing a wave
with `quota.py --refresh-if-stale`. After redeeming a Codex pass, run
`python3 -I "<dispatch>/scripts/quota.py" --refresh-codex-reset-passes`. Read and report refresh
warnings before relying on stale data.

Use `bias` for the wave size and `effective_bias` for routing. Prefer redeeming passes listed
under `reset_passes_before_weekly_reset`. A lowered state from a reset pass does not replace
explicit approval for a critical raw state.
