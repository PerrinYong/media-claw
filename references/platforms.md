# Platform routing

## Shared policy

Use the current yt-dlp release first. It supplies maintained extractors and normalizes metadata across platforms. Do not reproduce browser signatures or call scraped download sites. If extraction breaks after a platform change, update yt-dlp once, retry once, and then report the failure.

## Bilibili

- Accept BV/AV URLs, `b23.tv` short links, multi-P videos, playlists, collections, and public audio.
- Default to `--single`; honor a selected `?p=N` page.
- Bilibili usually exposes DASH video and audio separately. Require FFmpeg and verify the merged file has both tracks.
- Anonymous quality can be lower than the user's authorized account quality. Use browser cookies only when the user authorizes access and the content is within their entitlement.
- Do not claim that cookies permit bypassing membership or paid access.

## YouTube

- Support ordinary videos, Shorts, public playlists, channels, and public subtitle tracks through yt-dlp.
- Prefer platform subtitles when requested; use speech transcription when subtitles are missing or the user asks for a fresh transcript.
- A supported JavaScript runtime is required as YouTube changes. The script automatically enables Node when it is on `PATH`; install Node or Deno when neither is available. yt-dlp may also request its official EJS remote component for complete format coverage; after reviewing that requirement, opt in with `--youtube-ejs`. It is disabled by default so acquisition does not silently download executable components.
- Do not download DRM-protected rentals, purchases, members-only media without entitlement, or private videos without authorized access.

## Xiaohongshu

- Video notes continue to use yt-dlp's `XiaoHongShu` extractor.
- Image/text notes use the local Xiaohongshu adapter. It reads the public page's
  embedded note metadata and downloads each `urlDefault` or `WB_DFT` source
  image instead of screenshotting or saving a watermarked preview rendition.
- Use `--kind images` to save numbered images plus `description.txt` and
  normalized `note.json` metadata. Source formats are preserved; the adapter
  does not recompress or modify image pixels.
- Canonical `xiaohongshu.com` note URLs and `xhslink.com` share links are
  accepted. Redirected canonical URLs retain required public query tokens.
- Only HTTPS assets on `xhscdn.com` are accepted. The adapter does not use
  third-party parsing services, private signing APIs, or watermark inpainting.
- Login prompts, risk-control pages, deleted notes, and private notes are stopping conditions. Do not reverse-engineer signing or anti-bot endpoints.
- A note opened from search may require the same authorized browser context and
  a short-lived card URL. Keep that URL in memory only. If the browser exposes
  the public note state after manual verification, use
  `download_image_post_from_browser_page` to project only the required public
  fields and reuse the normal source-image checks
  without exporting browser cookies. Persist only the token-free canonical URL.

## Other platforms

Run `inspect`. If yt-dlp selects a real extractor and returns metadata, use the generic video workflow. If it falls back to a generic webpage or returns no supported media, stop and report the limitation rather than adding an unreviewed scraper during the acquisition task.

## Authentication

Prefer `--cookies-from-browser edge|chrome|firefox` over exported cookies. Close or unlock the browser profile if the cookie database cannot be read. If a cookie file is explicitly supplied, keep it outside tracked files and pass it with `--cookies-file`; never print its content.
