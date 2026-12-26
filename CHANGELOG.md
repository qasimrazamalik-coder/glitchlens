# Changelog

This project follows [Semantic Versioning](https://semver.org/). Dates are UTC.

## 0.2.1 - 2026-12-26

Websites:

- **Safety:** with `--click`, the button that was judged is the one that is pressed. Before, a button that appears under the pointer, such as "Delete" in a row, could take its place.
- Finds buttons that only a phone shows, buttons hidden behind something further down the page, text cut off by an outer box, and lines of one text on top of each other.
- A page is watched longer before it is judged, so faults that come late are found. Flashes while the page is still loading are not reported.
- A busy server (429, 503) is no longer called a broken page, file or link. Links that were not tried are not called gone.
- After a page that hangs, its browser process is ended too. Before, on Windows, it could keep a processor busy until the computer was restarted.
- Printing counts as a result of a button. A page that moves by itself no longer hides a dead button.

Windows programs:

- Notices a window that stops answering in the middle of a check, and no longer waits for it.
- Reads error texts in text fields, never in password fields.
- Controls scrolled out of a list, parts of a scroll bar and the title bar that Windows recolours are no longer reported.

Both:

- A short flash that would pass as style in a video is listed as `unsure`, because a page or a program has no editor.
- First accuracy figures, with their limits, in the README.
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
