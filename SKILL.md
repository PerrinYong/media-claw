---
name: media-claw
description: Collect authorized public media posts to local storage for research and analysis, including videos, image posts, metadata, subtitles, and speech transcripts from Bilibili, YouTube, Xiaohongshu, and other yt-dlp-compatible platforms. Use for media acquisition,素材搜集, offline archiving, or preparing media for content analysis; do not use to bypass paywalls, DRM, private access, or platform restrictions.
---

# Media Claw

Acquire public or user-authorized media with the local scripts in this skill. Keep original files, metadata, and derived transcripts together in a task-specific project directory. Never rely on third-party parsing sites or undocumented private download APIs.

## Route the task

1. Identify whether the request is video, image/text post, or both.
2. Run `scripts/media_claw.py inspect <url>` before a new platform, collection, login-dependent URL, or potentially large download.
3. Use `capture` for normal end-to-end acquisition. Use `download` when transcription is not needed and `transcribe_media.py` for local files already present.
4. Verify outputs before reporting completion.

Read only the reference relevant to the task:

- Read [references/platforms.md](references/platforms.md) for Bilibili, YouTube, Xiaohongshu, playlist, image-post, and authentication decisions.
- Read [references/transcription.md](references/transcription.md) when speech-to-text is requested.
- Read [references/output-and-verification.md](references/output-and-verification.md) when choosing output structure or validating deliverables.
- Read [references/search.md](references/search.md) for keyword discovery,
  threshold filtering, browser login, metric semantics, and search QA.
- Read [references/browser-automation.md](references/browser-automation.md) when a task needs an existing login session, browser-side diagnostics, console/network inspection, or repeated interactive verification.
- Read [references/batch-collection.md](references/batch-collection.md) when the user requests many Xiaohongshu image posts, resumable acquisition, recovery of missing search results, or batch acceptance evidence.

## Commands

Install runtime dependencies once with Python 3.11 or newer using `python -m pip install -r requirements.txt`. FFmpeg and ffprobe must also be available on `PATH`.

Inspect without downloading:

```powershell
python scripts/media_claw.py inspect <url>
```

Search Xiaohongshu by keyword and qualify visible image-post results:

```powershell
python scripts/media_claw.py search "七夕礼物" "抽象礼物" "礼物选择" `
  --platform xiaohongshu --content-type images `
  --min-views 300 --min-likes 20 --output-dir <project>/search
```

Search uses an isolated local browser profile and may require an interactive
login on first use. Treat unavailable metrics as unknown rather than zero; the
default rejects a result when a required metric is not publicly visible.
When an authorized Chrome/Edge debugging instance already exists, pass
`--cdp-url http://127.0.0.1:9222` to reuse its login state without reading or
exporting cookies. The collector observes page-generated search JSON and uses
the DOM only as a fallback.

When the user explicitly says unavailable metrics should not restrict results,
pass `--missing-metric-policy ignore` and disclose which metrics were unknown.

Download matched Xiaohongshu image posts from a completed search report. This
command resumes verified existing outputs and stops after the requested sample
size; omit `--target-count` to attempt every matched result:

```powershell
python scripts/media_claw.py batch-download `
  --report <SEARCH_RESULTS-json-path> `
  --output-dir <project>/outputs --target-count 100 `
  --cdp-url http://127.0.0.1:9222
```

Verify all normalized image-post outputs without network access:

```powershell
python scripts/media_claw.py verify-outputs --output-dir <project>/outputs `
  --audit-json <project>/docs/batch-progress.json `
  --audit-json <project>/docs/batch-events.jsonl
```

Download a single video with best video/audio merged to MP4:

```powershell
python scripts/media_claw.py download <url> --output-dir <project>/outputs --single
```

Capture a video and transcribe it locally:

```powershell
python scripts/media_claw.py capture <url> --output-dir <project>/outputs `
  --transcript-dir <project>/transcripts --single --transcribe
```

Capture a Xiaohongshu image/text post from its source image assets (without the
watermark shown by rendered previews):

```powershell
python scripts/media_claw.py download <url> --output-dir <project>/outputs `
  --kind images
```

Canonical `xiaohongshu.com` note URLs and `xhslink.com` share links are accepted.
The command creates one note directory containing numbered original-format
images, `description.txt`, and normalized `note.json` metadata. Use
`--cookies-from-browser edge|chrome|firefox` only when the public page requests
an authorized login.

## Essential constraints

- Download only public content or content the user owns or is authorized to save.
- Do not bypass DRM, paywalls, membership entitlements, geographic restrictions, deleted/private posts, or anti-bot controls.
- Try public access first. Use the user's authorized browser session only when needed and approved; never request or print credentials.
- When reusing an existing authorized browser, prefer a local CDP attachment, open a task-owned tab, and close only that tab. Do not export cookies merely to make automation easier.
- Store exported cookies only under an ignored secrets/config location and never commit them.
- Treat direct media URLs as temporary implementation details, not deliverables.
- Default to a single selected item. Download playlists, channels, multi-P collections, or author feeds only when explicitly requested.
- Keep generated files outside the skill directory. Prefer `workspace/projects/<project>/outputs` and `transcripts` when operating in a workspace repository.

## Completion evidence

Report local paths and the selected scope. For video/audio, report ffprobe codec, dimensions, duration, and audio presence. For image posts, report image count plus metadata/description files. For transcription, report formats, text length, detected language, and final subtitle timestamp. Disclose authentication, unavailable formats, skipped verification, and machine-transcription limitations.
