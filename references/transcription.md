# Local transcription

Use `scripts/transcribe_media.py` for local transcription. It uses faster-whisper so long media can run with CPU INT8 or GPU inference without uploading audio.

## Selection

- Default to model `small`, language `zh`, device `cpu`, compute type `int8`, and beam size 5 for Chinese material.
- Use a larger model only when the user values accuracy enough to accept the additional time and storage.
- Set the spoken language explicitly when known. Auto-detection is useful for discovery but can be unstable on short or mixed-language clips.
- Keep platform-provided subtitles as separate source artifacts; do not overwrite them with machine transcripts.

## Outputs

The script writes UTF-8 TXT, SRT, VTT, TSV, and JSON. JSON includes combined text, detected language, probability, and timestamped segments.

Machine transcription is not editorial correction. Disclose likely errors for proper nouns, mixed languages, specialist vocabulary, overlapping speakers, music, and poor audio. Preserve timestamped formats so a reviewer can correct the text.

## Long media

Inspect duration first. Long files can take substantial CPU time even with faster-whisper. Confirm that the process continues accumulating CPU time before treating quiet terminal output as a stall. A successful process exit is not sufficient: validate output count, non-empty TXT, parseable JSON, and the last SRT timestamp against the final effective speech.
