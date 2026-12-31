# Changelog

All notable changes to Morph. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses [Semantic Versioning](https://semver.org/).

## [1.0.1] - 2026-12-31

### Fixed
- One-off errors no longer leave tracks out of a playlist. Before, any network or YouTube error was tried once and reported as "not found".
- Error messages now say what really happened: no results, refused by YouTube, connection problem, video unavailable…
- A download started right after pressing Cancel is no longer canceled too.

### Added
- Automatic retries with growing waits, a second round for whatever is left, and the next best result when a video is unavailable.
- If something still fails, Morph shows the tracks, the reasons and the full log, and offers to try only those again.
- **Retry** and **Resume** buttons on each download. Resuming a canceled playlist skips what is already done.
- Warning when a track was downloaded but its length or title suggest another version, and when a playlist may have been read only in part.
- Logs of the last 30 downloads are kept on your computer.

### Changed
- Playlist tracks are saved to the destination folder only once they are complete.
- Partial results are shown in amber instead of green.
- Updated yt-dlp, FFmpeg and Deno.

## [1.0.0] - 2026-10-25

First public release.

### Convert
- Audio (MP3, M4A, FLAC, WAV, OGG, OPUS) and video (MP4, MKV, WEBM, MOV, GIF) conversion, several files in parallel.
- Instant lossless remux when the codecs allow it, with automatic re-encoding as a fallback.
- Three quality levels per format, with the exact encoder setting shown.

### Download
- Downloads from YouTube and 1000+ sites through yt-dlp: MP3 with cover art and tags, M4A or MP4 video, playlists included.

### Integration
- "Analyze" button that opens any result in Oído.

### Interface
- English, Spanish and Russian, switchable from the header.

### Distribution
- Windows installer that needs no admin rights, portable ZIP, with FFmpeg, yt-dlp and Deno bundled.
