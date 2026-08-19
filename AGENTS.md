# AGENTS.md

## Project purpose

Maintain `media-claw` as a portable Codex skill for authorized local media acquisition, metadata preservation, and offline transcription.

## Structure

- Keep agent routing and essential workflow in `SKILL.md`.
- Keep deterministic acquisition/transcription code in `scripts/`.
- Keep platform-specific and verification guidance in `references/`.
- Keep offline behavioral tests in `tests/`.
- Never place downloaded media, cookies, model caches, or task outputs in this repository.

## Engineering rules

- Prefer maintained public tooling and documented platform behavior over private endpoint reconstruction.
- Keep authentication optional and explicit. Never log cookie values or credentials.
- Add platform support through a narrow adapter or yt-dlp extractor path; do not let one platform's workaround weaken shared safety checks.
- For login-dependent browser flows, prefer attaching over CDP to a dedicated user-authorized browser profile. Observe page-generated responses or visible DOM state instead of copying, exporting, or printing cookies. Create and close only task-owned tabs when attached to an existing browser.
- Preserve existing commands when extending the CLI.
- Keep Windows-safe Unicode filenames and avoid overwriting by default.

## Verification

Before declaring changes complete, run:

```powershell
python -m py_compile scripts/media_claw.py scripts/media_search.py scripts/xiaohongshu.py scripts/xiaohongshu_batch.py scripts/verify_outputs.py scripts/transcribe_media.py
python -m unittest discover -s tests -v
python C:\Users\PerrinPC\.codex\skills\.system\skill-creator\scripts\quick_validate.py .
```

Use short media samples under an external ignored workspace for live extractor, FFmpeg, ffprobe, and transcription checks. Do not commit downloaded fixtures.
