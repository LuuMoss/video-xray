# Security Policy

## Supported versions

| Version | Supported |
| ------- | --------- |
| Latest release on GitHub Releases | yes |
| Older releases | best effort |

## What this plugin touches

* It runs **locally**: analysis happens on your own machine (local GGUF
  engines) or against an API endpoint **you** configure.
* It spawns local worker processes for the R2T2 / Whisper engines and passes a
  minimal, sanitized environment to them (no token passthrough).
* Model downloads go to GitHub Releases and Hugging Face mirrors over HTTPS,
  and every downloaded package is verified against a pinned SHA-256 before it
  is unpacked.

## Reporting a vulnerability

Please report security issues **privately**, not in a public issue:

* Use [private vulnerability reporting](https://github.com/LuuMoss/video-xray/security/advisories/new)
  on GitHub (recommended), or
* open a Discussion titled "security (private contact)" and a maintainer will
  move the conversation to a private channel.

Please do not post secrets (API keys, tokens, model paths containing personal
data) in public issues — the bug-report form asks for log excerpts, and logs
may contain local file paths.

We aim to acknowledge private reports within a week and will publish a GitHub
Security Advisory for confirmed issues affecting released versions.
