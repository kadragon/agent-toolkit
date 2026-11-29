# GitHub Security API Patterns

Detailed API usage patterns for the three GitHub security alert types. Consult this when
customizing queries, debugging API responses, or handling edge cases.

Set `REPO_HOST`, `OWNER`, and `REPO` from the canonical repository URL resolved from `origin`.
Pass the host explicitly on every alert API call, including manual discovery.

## Dependabot — GraphQL

One GraphQL call fetches the current repo's open alerts (`OWNER`/`REPO` resolved from the `origin` remote). Pass both with `-f`, never `-F`: `-F` turns a repo named `2048` or `true` into a number or boolean and the `String!` check fails.

### Query Structure

```bash
gh api --hostname "${REPO_HOST}" graphql -f owner="${OWNER}" -f name="${REPO}" -f query='
query($owner: String!, $name: String!) {
  repository(owner: $owner, name: $name) {
    name
    url
    vulnerabilityAlerts(first: 100, states: OPEN) {
      totalCount
      nodes {
        number
        securityVulnerability {
          package { name ecosystem }
          severity
          advisory { summary ghsaId }
          firstPatchedVersion { identifier }
        }
      }
    }
  }
}'
```

### Key Fields

| Field | Purpose |
|-------|---------|
| `number` | Source alert number for reporting or filing |
| `severity` | CRITICAL, HIGH, MODERATE, LOW |
| `package.name` / `ecosystem` | Affected dependency and ecosystem (npm, pip, etc.) |
| `advisory.ghsaId` | Unique advisory identifier for linking |
| `firstPatchedVersion.identifier` | Target version to upgrade to; **null** = no fix yet |

### Pagination

The query reads the first 100 open alerts. If `totalCount` exceeds the returned node count,
report the list as truncated. GraphQL errors or a missing alert connection mean the result is
unreadable, including when the HTTP request succeeded.

### Common Issues

- **Empty `nodes` and zero `totalCount`**: No open alerts in a successful response.
- **`firstPatchedVersion` is null**: No fix available. Task item should use "Monitor" template.

## Cross-referencing Open PRs

Before writing a manual "Upgrade" task, check whether an open Dependabot PR already covers the alert's package. One call per scan, not per alert.

### Query Structure

```bash
gh search prs --author app/dependabot --state open --repo "${OWNER}/${REPO}" \
  --limit 100 --json number,title,url
```

### Response Fields

| Field | Purpose |
|-------|---------|
| `number` | PR number, used in the pointer item |
| `title` | Match against alert's package name (exact match on extracted package token) |
| `url` | PR URL, used in the pointer item |

### Matching Logic

Dependabot PR titles follow `bump <package> from X to Y` (Go/JS ecosystems) or `build(deps): bump <package> ...` (Actions/other configs) conventions. Extract the package token after `bump ` (up to ` from`) and compare it against the alert's `securityVulnerability.package.name` for an **exact match**, not a raw substring — a plain substring check false-matches e.g. `react` against a PR for `react-router`, or `flask` against `flask-cors`, causing a real alert to be silently skipped as already-covered. First exact match wins.

### Common Issues

- **Title format varies by ecosystem/config**: some configs prefix with `build(deps):` or `build(deps-dev):`, others don't. Strip the prefix before extracting the package token.
- **Substring false positives**: never match on raw substring — `<package>` vs `<package>-<suffix>` pairs (`aws-sdk`/`aws-sdk-mock`, `vue`/`vue-router`, `glob`/`glob-parent`) are common in the wild. Always compare the extracted package token exactly.
- **Closed/merged PRs must not match**: `--state open` already excludes these; do not drop the flag.
- **Result limit**: default `gh search prs` caps at 30 results; pass `--limit 100` so repos with many open Dependabot PRs aren't silently truncated.
- **Rate limits**: run once per scan, never per-alert — an N+1 pattern here burns REST quota fast.

## Code Scanning — REST

```bash
gh api --hostname "${REPO_HOST}" "repos/${OWNER}/${REPO}/code-scanning/alerts?state=open&per_page=100"
```

### Response Fields

| Field | Purpose |
|-------|---------|
| `number` | Source alert number for reporting or filing |
| `rule.id` | Rule identifier (e.g., `js/sql-injection`) |
| `rule.description` | Human-readable rule description |
| `rule.severity` | error, warning, note |
| `rule.security_severity_level` | Reported security severity when available |
| `most_recent_instance.location.path` | File path |
| `most_recent_instance.location.start_line` | Line number |
| `tool.name` | Scanner tool (CodeQL, etc.) |

### Severity Mapping

For GitHub queue priority, prefer the recognized `rule.security_severity_level` value
(`critical`, `high`, `medium`, or `low`). Normalize `medium` to MODERATE. For example, a rule
with `security_severity_level: critical` and `severity: warning` gets `p0`.
Use the diagnostic mapping below when the security severity is unavailable or unrecognized.
Reports and the legacy file queue use the existing diagnostic mapping.

CodeQL returns `rule.severity` as `error`, `warning`, or `note`.

| `rule.severity` | Severity | Notes |
|-----------------|-----------------|-------|
| `error` | CRITICAL | Code injection, auth bypass, or similar high-impact issues |
| `error` | HIGH | All other `error`-level rules not matching CRITICAL criteria |
| `warning` | MODERATE | |
| `note` | LOW | |

Use CRITICAL for `error`-severity rules whose `rule.id` or `rule.description` relates to injection, authentication, authorization, or remote code execution. Use HIGH for all other `error`-severity rules.

### Error Handling

| HTTP Status | Meaning | Action |
|-------------|---------|--------|
| 200 | Success | Process alerts |
| 403/404 with an explicit feature-disabled message | Code scanning is disabled | Record as "not enabled" |
| Other 403/404 | Access denied or resource not found | Record as unreadable |
| 503 | Service unavailable | Retry once after 5s |

### Empty vs Disabled

A successful empty array `[]` means there are no open alerts. A failed request can also leave
an empty placeholder file. Check the scan status before treating a count of zero as complete.

The bundled script reads one page of up to 100 alerts per REST endpoint and marks a full page
as potentially truncated. For manual scans, treat an unpaginated full page as truncated too.

## Secret Scanning — REST

```bash
gh api --hostname "${REPO_HOST}" "repos/${OWNER}/${REPO}/secret-scanning/alerts?state=open&per_page=100" \
  --jq '[.[] | del(.secret)]'
```

**Critical**: Always strip the `.secret` field with `del(.secret)` to prevent leaking credential values into context.

### Response Fields

| Field | Purpose |
|-------|---------|
| `number` | Source alert number for reporting or filing |
| `secret_type` | Type of secret (e.g., `github_personal_access_token`) |
| `secret_type_display_name` | Human-readable type name |
| `locations_url` | API URL to fetch where the secret was found |
| `state` | open, resolved |
| `resolution` | null, false_positive, revoked, used_in_tests, pattern_edited |

### Error Handling

| HTTP Status | Meaning | Action |
|-------------|---------|--------|
| 200 | Success | Process alerts (strip secrets) |
| 403/404 with an explicit feature-disabled message | Secret scanning is disabled | Record as "not enabled" |
| Other 403/404 | Access denied or resource not found | Record as unreadable |
