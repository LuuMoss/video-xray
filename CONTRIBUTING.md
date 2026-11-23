# Contributing to Video Analysis Workbench (video-xray)

Thanks for your interest! This is a desktop plugin for
[Hermes Agent](https://hermes-agent.nousresearch.com) that analyzes the audio
track of video/audio files (transcription + content analysis) inside the chat
composer.

## Where things live

| Path | What it is |
| ---- | ---------- |
| `plugin.yaml` | Plugin manifest (version, capabilities, settings schema) |
| `plugin.js` | Frontend half: composer widget + parameter/download dialogs |
| `engine/` | Backend half: job pipeline, ASR engines (R2T2 / Whisper / API), model downloads |
| `docs/` | Screenshots and user-facing docs |

## Dev environment

1. Install Hermes Desktop (Windows today; the plugin itself is plain Python +
   ESM JavaScript, no build step, no npm).
2. Copy this repository into `<HERMES_HOME>/plugins/video-xray/`
   (Windows: `%LOCALAPPDATA%\hermes\plugins\video-xray\`).
3. Restart the Hermes Desktop app (a full quit, not just a window reload —
   packaged builds do not hot-reload plugin frontends).
4. Open Settings -> Plugin management and **search the full name**
   `video-xray` — newly installed or disabled plugins do not appear in the
   default list. Toggle it on.

Backend-only changes (Python under `engine/`) need a gateway restart;
frontend changes (`plugin.js`) need a full app restart.

## Making changes

* Fork, create a branch, keep each PR focused.
* Bump `version:` in `plugin.yaml` and add a `CHANGELOG.md` entry.
* Test at least one real end-to-end analysis run with each affected engine
  (R2T2 local, Whisper local, API) before opening the PR.
* Logs land in `<HERMES_HOME>/plugin-data/video-xray/` — check them after
  every manual test run.
* If you touch anything that downloads files over the network, keep the
  SHA-256 pinning and host allowlist in `engine/downloads.py` intact.

## Reporting problems first

If something looks broken, open a
[bug report](https://github.com/LuuMoss/video-xray/issues/new?template=bug_report.yml)
with the plugin version, engine selection, and the tail of the log file —
that alone usually tells the whole story.

Questions about usage belong in
[Discussions -> Q&A](https://github.com/LuuMoss/video-xray/discussions/categories/q-a),
not in issues.
