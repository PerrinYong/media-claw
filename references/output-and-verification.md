# Output and verification

## Preferred project layout

```text
<project>/
  outputs/       downloaded videos, audio, images, descriptions, metadata
  transcripts/   TXT, SRT, VTT, TSV, JSON speech transcripts
  docs/          task-specific analysis or notes when requested
  scratch/       disposable samples and diagnostics
```

Use title plus platform ID in filenames to retain provenance and avoid common collisions. Preserve Unicode titles, trim excessively long names, use Windows-safe filenames, and avoid overwriting by default.

## Video/audio verification

Run ffprobe on every new media file. Confirm:

- container is readable;
- duration and size are non-zero;
- video dimensions and codec are present for video deliverables;
- an audio stream is present when speech or merged video is expected.

The downloader prints `OUTPUT=` and `FFPROBE=` records for verified new files.

For a lightweight end-to-end diagnostic, use `--sample-seconds 5 --max-height 360`. Keep that clip under a scratch/validation directory and do not present it as the requested full deliverable.

## Image-post verification

Count downloaded images and ensure files are non-empty. Preserve `.info.json` and `.description` when requested. Do not treat a cover image as proof that every gallery image was saved; use the all-thumbnails/image mode and report the final image count.

For normalized Xiaohongshu post directories, run `media_claw.py verify-outputs`.
It checks unique IDs, metadata/image-count agreement, non-empty files, positive
dimensions, token-free canonical URLs, HTTPS source CDN allowlisting, required
description files, and sensitive fields in optional progress/event JSON logs.

## Transcript verification

Require TXT, SRT, VTT, TSV, and JSON. Parse JSON, count segments, and compare the final subtitle timestamp with the media duration or final effective speech. State that the result is an unedited machine transcript unless it was manually reviewed.

## Failure artifacts

Keep task-specific diagnostics under the task project's scratch/docs directory, not in the skill root. Do not preserve signed direct URLs in reports because they expire and may contain session-related parameters.
