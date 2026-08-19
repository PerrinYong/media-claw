# Keyword search and qualification

## Workflow

Search is a discovery step. It opens the platform's real website in an isolated
local browser profile, reads visible result cards, applies explicit thresholds,
and writes auditable JSON and CSV reports. It does not call private signing APIs
or third-party parsing sites.

For existing authenticated sessions, browser-side diagnostics, and optional
Agent interaction tools, also read
[browser-automation.md](browser-automation.md).
For resumable acquisition of many matched image posts and its acceptance
criteria, read [batch-collection.md](batch-collection.md).

For Xiaohongshu image posts:

```powershell
python scripts/media_claw.py search "七夕礼物" "抽象礼物" "礼物选择" `
  --platform xiaohongshu --content-type images `
  --min-views 300 --min-likes 20 `
  --output-dir <project>/search
```

The first run opens a dedicated browser profile under
`~/.media-claw/browser/xiaohongshu`. Complete login in that window if requested.
The profile may contain an authorized session and must never be committed,
shared, or placed in a project output directory. Use `--headless` only after
that profile has a valid session. Windows defaults to installed Microsoft Edge.
On systems without Chrome or Edge, install Playwright Chromium once with
`python -m playwright install chromium` and use `--browser-channel chromium`.

To reuse an already authorized Chrome/Edge debugging instance instead of opening
the isolated profile, start the browser with a dedicated persistent profile and
connect over CDP:

```powershell
& "C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe" `
  --remote-debugging-port=9222 `
  --user-data-dir="$HOME\.media-claw\browser\xiaohongshu-cdp"

python scripts/media_claw.py search "七夕礼物" `
  --cdp-url http://127.0.0.1:9222 --output-dir <project>/search
```

The search command creates and closes only its own tab. It neither closes the
external browser nor reads or exports browser cookies. While the page performs
its normal search, the command listens to the page-generated read-only JSON
responses and merges them with visible DOM cards. This is more reliable and
often richer than per-card clicking, while still avoiding direct calls to
private signing APIs.

Each run writes timestamped `search-results-*.json` and
`search-results-*.csv` files. Search reports include every collected result,
threshold decisions, rejection reasons, metric availability, deduplicated
keywords, per-keyword execution status, and the final matched count. A blocking
failure marks remaining keywords `not_attempted` instead of implying they ran.
Use each matched canonical URL with the
normal `inspect`, `download`, or `capture` command. Reports intentionally omit
short-lived `xsec_token` values and other URL tracking parameters.

## Metric semantics

- A number from a dedicated visible metric element is parsed exactly, including
  `千`, `万`, `亿`, `k`, `m`, and `b` units. Numbers appearing only in titles or
  descriptions are never inferred as views.
- A metric absent from the rendered result card is `null`, never zero.
- Xiaohongshu commonly exposes likes on public result cards but may not expose
  views for image posts. With the default `--missing-metric-policy reject`, a
  result cannot satisfy a positive threshold for an unavailable metric.
- `--missing-metric-policy ignore` intentionally filters only on available
  metrics. Use it only when the user accepts weaker qualification, and disclose
  that decision in the final report.
- Counts are point-in-time observations and can change after collection.
- Report rows include `data_sources` (`page_json`, `dom`, or both) so data
  provenance can be audited. Short-lived tokens from page JSON are discarded.
- The collector attempts the platform content-type filter first. If a page
  redraw prevents its active state from being confirmed but JSON/DOM records
  still identify content type, it filters locally and records a keyword warning.

## Quality and failure checks

1. Confirm `SEARCH_STATUS=complete`; authentication or layout failures use exit
   code 3 and still produce a diagnostic report.
2. Check `metric_availability` before interpreting `matched_results`.
3. Inspect several report URLs in the browser to confirm title, author, content
   type, and visible count alignment.
4. In headed mode, ordinary login and CAPTCHA/browser verification may pause for
   the user to complete them manually within `--login-timeout`; this is not an
   automated bypass. Headless verification, timeouts, IP risk-control, and
   platform error pages are stopping conditions. `risk_control` reports include
   the platform error code and message when available.
5. Keep the raw report even when no result matches; zero matches can be the
   correct result of strict thresholds or unavailable required metrics.
6. If `missing_metric_policy=ignore`, describe a match as satisfying all
   available required metrics; never imply that an unavailable metric passed.
