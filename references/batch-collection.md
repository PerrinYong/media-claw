# Xiaohongshu batch collection

Use this workflow when the user explicitly requests a series of authorized
Xiaohongshu image posts rather than one selected post. Search and acquisition
are separate phases: the search report fixes the scope and threshold semantics;
the batch downloader turns matched note IDs into verified local outputs.

## Successful workflow

1. Attach to a dedicated, user-authorized Chrome or Edge profile over local
   CDP. Keep authentication inside the browser.
2. Search all requested keywords and write an auditable report. Use
   `missing_metric_policy=ignore` only when the user says unavailable metrics
   must not restrict results.
3. Inspect report status, keyword coverage, metric availability, duplicate IDs,
   and matched count before downloading.
4. Pass that report to `batch-download`. Use `--target-count` when the user has
   given a sufficient sample size; omit it to attempt every matched result.
5. If the browser requests verification, let the user complete it manually.
   Resume the same command afterward; verified existing outputs are skipped.
6. Run `verify-outputs` on the final output directory and include progress and
   event logs in the audit.

Example:

```powershell
python scripts/media_claw.py search "七夕礼物" "抽象礼物" "礼物选择" `
  --platform xiaohongshu --content-type images `
  --min-views 300 --min-likes 20 --missing-metric-policy ignore `
  --max-results 50 --scrolls 12 --login-timeout 300 `
  --cdp-url http://127.0.0.1:9222 --output-dir <project>/search

python scripts/media_claw.py batch-download `
  --report <SEARCH_RESULTS-json-path> `
  --output-dir <project>/outputs `
  --progress <project>/docs/batch-progress.json `
  --events <project>/docs/batch-events.jsonl `
  --target-count 100 --cdp-url http://127.0.0.1:9222

python scripts/media_claw.py verify-outputs `
  --output-dir <project>/outputs `
  --audit-json <project>/docs/batch-progress.json `
  --audit-json <project>/docs/batch-events.jsonl `
  --report <project>/docs/output-verification.json
```

New runs sanitize diagnostic errors before writing them. If an older audit log
fails because it contains a signed URL or credential-like field, review the
finding and rerun verification with the explicit `--sanitize-audit` option. It
atomically redacts values in the supplied JSON/JSONL logs, then verifies them
again; it does not modify downloaded post metadata.

The search command writes timestamped JSON and CSV reports. Feed the JSON path
printed as `SEARCH_RESULTS` directly to `batch-download`; it ignores rows where
`matched` is explicitly false. If a separate qualified-only report is desired,
preserve the original report as the audit source.

## Discovery and recovery model

The downloader never accepts a title match as identity. Every attempt locates
and opens an anchor containing the expected note ID, then checks the opened
detail page ID again before saving anything.

It uses three increasingly narrow discovery phases:

1. Reuse each original matched keyword and scan its virtualized result window.
2. Search the exact title for remaining notes.
3. Search cleaned author plus original keyword, then title prefix plus author.

This order keeps common-case browsing efficient while recovering notes that
have moved out of the original dynamic result window. A note that still cannot
be found is recorded as `not_visible`; it is not treated as a download failure
and must not be replaced with a similar-looking post.

Search cards are virtualized. Before each click, the downloader scrolls again
and reacquires the anchor instead of retaining stale DOM handles. A detail may
open in a new tab or in an in-page modal; only the task-created tab or modal is
closed. The external browser and unrelated tabs remain untouched.

## Resume and stopping behavior

Progress is replaced atomically after every item. An output counts as an
existing success only when `note.json` is parseable and every listed image file
exists and is non-empty. Broken or partial directories are retried rather than
silently skipped.

Exit behavior:

- `0`: requested success target reached;
- `2`: the run finished below its requested target;
- `3`: authentication, manual verification timeout, or platform risk-control
  stopped the run;
- `130`: user interrupted the run; progress was saved.

On exit `3`, do not automate or bypass the challenge. Complete ordinary browser
verification manually if offered, then rerun the identical command. On IP
risk-control, stop and retry later from a normal trusted network. Use
`--target-count` as a real stop condition to avoid unnecessary repeated
searches after the requested sample size is satisfied.

## What the real scenario established

The validated gift-search scenario exposed several reusable facts:

- Xiaohongshu currently requires the trailing slash on `/search_result/` in
  this browser flow.
- Current image filtering may use `#image`; retain `#note` compatibility.
- Page redraw can clear the visible active-filter state even though page JSON
  and DOM cards still identify image posts. Local type filtering is acceptable
  when recorded as a warning.
- Structured page JSON is more reliable than rendered card text for title and
  author; the DOM remains useful as an independent provenance check.
- Public search cards may expose likes but no views. Missing views stay `null`
  and are never inferred from other numbers.
- Short-lived card URLs are needed only inside the authorized page. Persist the
  token-free canonical note URL, not the access URL.
- Detail runtime state may contain circular Vue objects. Project only note ID,
  title, description, author, tags, image URLs, and dimensions.
- Source image URLs supplied as HTTP are upgraded only for verified
  `xhscdn.com` hosts; the downloader never broadens the accepted host set.

## Acceptance checklist

Report both discovery scope and acquired scope:

- requested keywords, thresholds, and missing-metric policy;
- total unique candidates and matched candidates;
- successful, failed, not-visible, and pending counts;
- unique note IDs, downloaded image count, and total bytes;
- whether all images are non-empty and metadata counts agree;
- canonical URL cleanliness and HTTPS `xhscdn.com` source enforcement;
- sensitive-field audit result for metadata, progress, and event logs;
- whether a dedicated authorized browser and manual verification were used.

Do not describe an unknown metric as passing its threshold. Say that every
available required metric passed and identify which metric was unavailable.
