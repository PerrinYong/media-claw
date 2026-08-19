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

- Current yt-dlp includes the `XiaoHongShu` extractor for `xiaohongshu.com/explore/...` and `/discovery/item/...` URLs.
- Video notes expose video formats. Image/text notes expose images as thumbnail entries plus title, description, tags, and uploader ID.
- Use `--kind images` to skip video transfer, save all available images, and write description/JSON metadata.
- Share links may need to be resolved to a supported canonical URL. Preserve required public query tokens during inspection.
- Login prompts, risk-control pages, deleted notes, and private notes are stopping conditions. Do not reverse-engineer signing or anti-bot endpoints.

## Other platforms

Run `inspect`. If yt-dlp selects a real extractor and returns metadata, use the generic video workflow. If it falls back to a generic webpage or returns no supported media, stop and report the limitation rather than adding an unreviewed scraper during the acquisition task.

## Authentication

Prefer `--cookies-from-browser edge|chrome|firefox` over exported cookies. Close or unlock the browser profile if the cookie database cannot be read. If a cookie file is explicitly supplied, keep it outside tracked files and pass it with `--cookies-file`; never print its content.
