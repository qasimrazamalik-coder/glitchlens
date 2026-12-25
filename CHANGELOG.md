# Changelog

This project follows [Semantic Versioning](https://semver.org/). Dates are UTC.

## Unreleased

- A second check no longer presents a short flash or sound fault as surely gone after one recording. It asks for two more checks, because a busy computer can miss it.

## 0.2.0 - 2026-12-25

- `site` and `check_site`: check a website on a desktop and a phone screen. Finds broken links and files, script errors, layout faults, missing names, dead buttons on local sites, and flashes too short for a screenshot.
- `app` and `check_app`: check one window of a Windows program, its picture and the computer's sound. SeaDive can do simple steps in it.
- A second check says what is gone, still there and new.
- A `check-screen` skill and three helper agents: explorer, sceptic and prover.
- The video part is unchanged.

## 0.1.0 - 2026-12-25

First public beta.

- `scan`, `look`, `fix` and `verify` as command line, local MCP server and Claude Code plugin, with the `check-video` skill.
- Six types: black frames, wrong or damaged frames, freezes, flicker, sound dropouts, clipped sound.
- An intent judge that answers `mistake`, `style` or `unsure` with a calibrated probability and reasons.
- `verify` compares both files side by side: colour, detail, frame times, tracks, sound and sync.
- A benchmark of openly licensed footage with a frozen test set, and its results in the README.
