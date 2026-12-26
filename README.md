# GlitchLens

**GlitchLens lets AI agents find technical mistakes in a video, tell them from style choices, repair them, and prove the repair with numbers. New in 0.2: it also checks websites and Windows desktop apps.**

It is a Claude Code plugin, a local MCP server and a command line tool. It runs on your own computer, needs no graphics card and uploads nothing.

[Videos](#a-60-second-example) · [Websites](#can-it-check-a-website) · [Desktop apps](#can-it-check-a-desktop-app) · [Codex and other AI tools](docs/clients.md)

![Three film frames before and after. Before, the middle frame comes from another scene. After, it matches its neighbours.](docs/img/before-after.jpg)

*Real output of version 0.1.0. One stray frame, 42 milliseconds long, found and rebuilt. Frames: [The Daily Dweebs](https://studio.blender.org/films/dailydweebs/), © Blender Animation Studio, [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/), scaled down. The mistake was planted for this demo.*

## Install

Claude Code, in a terminal (needs [uv](https://docs.astral.sh/uv/)):

```shell
claude plugin install glitchlens --marketplace qasimrazamalik-coder/glitchlens
```

Then ask: *"Check final.mp4 for mistakes and fix them."* Or: *"Check my site on localhost:3000 and fix what is broken."* The first start downloads about 150 MB of Python packages. If the tools are not there yet, wait a minute and run `/mcp` to reconnect.

Command line, without installing anything:

```shell
uvx --from git+https://github.com/qasimrazamalik-coder/glitchlens@v0.2.1 glitchlens scan video.mp4
```

[Other agents](#how-do-i-use-it-from-codex-gemini-cli-cursor-or-another-mcp-client) are below.

## A 60 second example

This is a one-minute film with six planted mistakes and one deliberate white flash. [`benchmarks/demo.py`](benchmarks/demo.py) makes it.

```text
$ glitchlens scan dweebs_broken.mp4
dweebs_broken.mp4: 1:00.04 long, 1280x720, 24 fps, with sound
4 mistakes, 1 unsure, 4 style choices left alone
MISTAKES
#2 0:08.75 wrong or damaged frame, 1 frame, P(mistake) 0.97: the picture around it is calm; the stray picture is a copy from another moment of the video
#4 0:20.25 black frame, 1 frame, P(mistake) 0.98: the picture around it is calm
#6 0:31.04 flicker, 1.6 s, P(mistake) 1.00: brightness wavers a little on every frame, not in clear flashes; it happens once in this video
#9 0:46.33 clipped sound, 100 ms, P(mistake) 0.98: it stands 15 dB above the sound around it; the rest of the sound is not distorted
UNSURE (call look to decide)
#5 0:25.34 sound dropout, 110 ms, P(mistake) 0.24: for a mistake: it is too short to read as a choice
Next: fix repairs the mistakes into a new file; look shows the unsure ones.
```

It is unsure about the gap in the sound, so the agent calls `look` for that one, decides, and repairs:

```text
$ glitchlens fix dweebs_broken.mp4 -o dweebs_fixed.mp4 --ids 2,4,5,6,9
Wrote dweebs_fixed.mp4
REPAIRED (5)
#2 0:08.75 wrong or damaged frame: rebuilt from the frames around it
#4 0:20.25 black frame: rebuilt from the frames around it
#5 0:25.34 sound dropout: gap filled. the original sound is lost for good; the gap is filled with similar sound from nearby, so a syllable or word spoken here does not come back
#6 0:31.04 flicker: brightness evened out
#9 0:46.33 clipped sound: peaks restored. 34% of the samples were cut off and had to be estimated, so some roughness can remain
Next: verify compares the new file with the original.
```

```text
$ glitchlens verify dweebs_broken.mp4 dweebs_fixed.mp4 --ids 2,4,5,6,9
PASS: 5 of 5 repairs confirmed, 0 new problems
#2 0:08.75 wrong or damaged frame: pass, strongest jump 33 before, 3 after (0 to 255)
#4 0:20.25 black frame: pass, strongest jump 101 before, 2 after (0 to 255)
#5 0:25.34 sound dropout: pass, no longer detected
#6 0:31.04 flicker: pass, brightness wobble 13.5% before, 0.0% after
#9 0:46.33 clipped sound: pass, flat-topped samples 36% before, 1% after
Checked: length 60.04 s, same as before
Checked: picture outside the repairs unchanged (no small area differs by more than 2 of 255)
Checked: sound outside the repairs unchanged (within 0.2 dB)
Checked: picture and sound still in sync
```

One planted mistake is missing from the list: a seven-frame freeze at 0:14.50. It starts within 20 milliseconds of a beat, and GlitchLens took it for a style choice. `glitchlens scan FILE --all` shows such items, and `--ids` repairs them if you disagree.

This is what an agent sees when it calls `look`:

![Three strips. A stray frame between two normal ones, a freeze, and a gap in a loudness curve.](docs/img/look.jpg)

## How accurate is it?

GlitchLens 0.1.0 found 89.3% of the visible and audible mistakes on a frozen test set, and 92.4% of what it called a mistake was one (25 December 2026). The video part is unchanged since then. The recall target of 95% was missed, which is why this is a beta.

| Measure, on the frozen test set | Result | 95% interval | Target | Prototype |
|---|---|---|---|---|
| Mistakes found (recall) | **89.3%** (318 of 356) | 83.9 to 94.3 | 95%, **missed** | 85.7% |
| Alarms that were right (precision) | **92.4%** (26 false) | 89.5 to 95.4 | 90%, met | 33.6% |
| Precision on music videos only | **91.7%** (8 false) | | 90%, met | 27.2% |
| Planted mistakes fixed, scan to verify | **87.1%** (310 of 356) | | 80%, met | cannot repair |
| Of those it found, fixed | **97.5%** (310 of 318) | | | |
| Files where a repair added a new problem | **0 of 50** | | 0, met | |
| Tokens for a full check of a 60 s video, answers and pictures | **1,870** | | under 5,000, met | not measured |

Speed: scanning a 60 second 1280x720 film took 1.8 to 3.4 s (17 to 33 times faster than real time) in six runs on an Intel Core Ultra 7 255H without a graphics card; the repair took 10 to 27 s, and in the last three runs the check took 8 to 10 s. Peak memory for the whole check: 335 MB for that film, and more for larger pictures: 572 MB for 60 s of 1920x1080.

| Type | Found | False alarms | Precision |
|---|---|---|---|
| Black frame | 42 of 46 | 0 | 100% |
| Wrong or damaged frame | 95 of 107 | 11 | 89.6% |
| Freeze | 25 of 34 | 9 | 73.5% |
| Flicker | 42 of 45 | 0 | 100% |
| Sound dropout | 79 of 83 | 6 | 92.9% |
| Clipped sound | 35 of 41 | 0 | 100% |

| Genre | Found | Precision |
|---|---|---|
| Music | 88 of 98 | 91.7% |
| Abstract | 47 of 58 | 97.9% |
| Animation | 37 of 41 | 86.0% |
| Action | 32 of 34 | 91.4% |
| Live | 32 of 32 | 94.1% |
| Film | 26 of 29 | 96.3% |
| Talk | 25 of 26 | 100% |
| Screen recording | 22 of 23 | 88.0% |
| Nature | 9 of 15 | 81.8% |

It also raised 58 `unsure` cases for the agent to look at; they count as not found above. If an agent called all of them mistakes, recall would be 93.5% and precision 83.7%. Another 68 planted mistakes were too faint to see or hear by fixed rules, for example a frozen frame in a still shot; 13 of those were found.

The test set is 100 clips from 25 sources, split by creator before any measurement. No test clip was used for tuning, and their hashes were stored before the score. How it was made, and every run on it: [benchmarks/README.md](benchmarks/README.md) and [benchmarks/TEST_LOG.md](benchmarks/TEST_LOG.md).

### Does it help Claude?

It made Claude faster and stopped most false alarms, but it did not find more. Six fresh Claude Code subagents (Sonnet) checked the same three test clips with 20 visible mistakes, three with GlitchLens and three with only a shell, FFmpeg and Python:

| | Found | False alarms | Time | Tool calls |
|---|---|---|---|---|
| With GlitchLens | 17 of 20 | 1 | 150 s | 11 |
| Without | 19 of 20 | 9 | 361 s | 30 |

Most of the nine false alarms were deliberate edits. Six runs are too few for firm conclusions. The answers and the scoring script are in [benchmarks/compare.py](benchmarks/compare.py).

### What are the limits?

- **The mistakes were planted by a script** in openly licensed footage. Real faults are messier, so expect different numbers.
- **Freezes are the weakest type.** A stuck picture that lands on a beat or a cut looks the same as a deliberate hold.
- **Restless footage hides mistakes**: visual noise, particles, water, very fast editing.
- **A rebuilt frame is an estimate.** Fast or overlapping movement can look slightly smeared for that one frame.
- **A filled sound gap hides the hole.** A word that was spoken in it does not come back, and the tool says so.
- Not checked: spelling in captions, lip sync, sound drifting against the picture, judder, colour taste, story.
- Black, silence or freezes longer than about a second look like choices to it.
- When GlitchLens takes a style edit for a mistake and you run `fix` without choosing, that edit is "repaired" too. Read the list first.
- A problem in the very first or last frame, or at the very start or end of the sound, is not reported: there is nothing on the other side to compare it with.
- A picture repair cannot keep transparency, more than 10 bits of colour depth, attached cover pictures, attachments or the timecode track. `fix` says so when it happens.

## Can it check a website?

Yes. `glitchlens site URL`, or the `check_site` tool, opens the pages of one site on a desktop and a phone screen and lists:

- broken links, pictures, scripts and pages, and script errors
- pages that scroll sideways, have no phone layout, or jump while they load; text that overlaps or is cut off
- buttons, fields and pictures without a name for screen readers
- **flashes too short for a screenshot**: each page is recorded and the recording goes through the video scanner. On a computer under full load the recorder can miss one, so no finding is not proof
- on a site that runs on your own computer, with `--click`: buttons that do nothing or fail, on both screens

```shell
uvx --from "glitchlens[web] @ git+https://github.com/qasimrazamalik-coder/glitchlens@v0.2.1" glitchlens site localhost:3000 --click --json before.json
```

After a repair, run it again with `--before before.json`: it says what is gone, what is still there and what is new.

It is made to look, not to touch. Requests other than GET, HEAD and OPTIONS are stopped, it never signs in, it opens only pages of the site you name, and it follows `robots.txt` when it moves from page to page. A page's own scripts can still make GET requests, as in any browser. Links to other sites, colour contrast and pages behind a sign-in are not checked.

How well it does this: [the numbers for websites and apps](#how-accurate-is-it-for-websites-and-apps).

## Can it check a desktop app?

Yes, on Windows. `glitchlens app "WINDOW TITLE"`, or the `check_app` tool, reads the controls of one open window and records its picture, also when another window covers it, and the sound that the computer plays. It lists controls without a name, controls that overlap or stick out, error texts, a window that stops answering for a while, flashes, flicker and faults in the sound.

It can also use the app while it watches: `--step "click Settings" --step "scroll down 3"`. The pressing is done by [SeaDive](https://github.com/qasimrazamalik-coder/seadive), a separate open-source program, only as a practice run unless you add `--drive`. Many names that send, pay, delete, confirm or start something are refused. The practice run was tried with the real program, built from SeaDive 0.11.0 with local changes; real presses were tested with a stand-in only. The list is English and cannot be complete, so read what a button does before you allow `--drive`.

The recording holds the sound of the whole computer, music and calls included. It stays on your computer and is deleted after the check unless you ask to keep it.

## How accurate is it for websites and apps?

| On pages and windows it had never seen (26 December 2026) | Faults found | Sound ones left alone | Other doubtful findings |
|---|---|---|---|
| Web pages | **21 of 25** | 15 of 16 | 1 |
| Windows programs | **0 of 5** | 4 of 5 | 6 |

That first score was made just before 0.2.1 and led to repairs in it: hanging windows, error texts in fields, phone menus and more. With them, 0.2.1 finds 58 of 60 faults on all 90 pages and 12 of 14 in all 24 windows, and leaves 30 of 30 sound pages and 10 of 10 sound windows alone. **These second numbers are not a fair test**, because the misses had been studied by then; expect results between the two. The faults were planted by an AI agent, one in each page or window, and the numbers are small. A picture that freezes for a moment is never reported here, because a finished animation looks the same. Flashes are looked for on the desktop screen only. The log: [benchmarks/TEST_LOG.md](benchmarks/TEST_LOG.md).

## How does it work?

1. **Scan** decodes the video once and keeps a few numbers for each frame and each 5 milliseconds of sound.
2. **Detect** lists everything that could be a mistake, compared with this video's own normal.
3. **Judge** turns the context (beats, cuts, repetition, strength, sound) into a calibrated P(mistake) and a verdict: `mistake`, `style` or `unsure`, with reasons.
4. **Look** shows an agent only the unsure ones, inside a token budget.
5. **Fix** writes a new file. It never writes over the original and refuses guesswork.
6. **Verify** scans the new file: the problem is gone, nothing new appeared, the rest looks and sounds the same (small areas of colour, fine detail, frame times, each sound track by pitch range), and length and sync are kept.

More detail: [docs/how-it-works.md](docs/how-it-works.md). Choices and failed experiments: [DECISIONS.md](DECISIONS.md).

## How do I use it from Codex, Gemini CLI, Cursor or another MCP client?

Run it as a local stdio server. The command is the same everywhere; only the settings file differs.

```json
{
  "mcpServers": {
    "glitchlens": {
      "command": "uvx",
      "args": ["--from", "git+https://github.com/qasimrazamalik-coder/glitchlens@v0.2.1", "glitchlens", "mcp"]
    }
  }
}
```

Codex uses TOML in `~/.codex/config.toml`, and its default time limits are too short for video:

```toml
[mcp_servers.glitchlens]
command = "uvx"
args = ["--from", "git+https://github.com/qasimrazamalik-coder/glitchlens@v0.2.1", "glitchlens", "mcp"]
startup_timeout_sec = 120
tool_timeout_sec = 600
```

To check websites and apps too, and for Claude Desktop, see [docs/clients.md](docs/clients.md).

| Client | Settings file | Tested with GlitchLens? |
|---|---|---|
| Claude Code | the plugin above | Yes, installed as a plugin; its server was driven by an MCP client |
| Codex CLI | `~/.codex/config.toml` | No, from its documentation |
| Gemini CLI | `~/.gemini/settings.json` | No, from its documentation |
| Cursor | `.cursor/mcp.json` | No, from its documentation |

Agents that read [Agent Skills](https://agentskills.io) can also use [`skills/check-video`](skills/check-video/SKILL.md) and [`skills/check-screen`](skills/check-screen/SKILL.md): copy the folders into the client's skill folder.

## Questions

### How can Claude watch a video?

Claude cannot open a video file, so it needs a tool that turns the video into text and pictures. For the story, use a tool that gives it a transcript and key frames. For technical mistakes, use GlitchLens: it measures every frame and the sound, because a fault that lasts one frame can fall between sampled key frames.

### How do I find flicker in an AI-generated video?

Run `glitchlens scan video.mp4`. It lists each stretch where brightness goes up and down from frame to frame, and `glitchlens fix video.mp4` evens it out into a new file. It checks the brightness of the whole picture; textures that shimmer inside a steady picture are not covered.

### How do I remove one black or wrong frame without changing the length?

Run `glitchlens fix video.mp4`. The bad frame is replaced by one rebuilt from its neighbours, so length and sound sync stay the same, and `verify` checks both.

### Will it remove a strobe or freeze that I made on purpose?

It is built not to. `fix` repairs only what was judged a mistake, unless you choose other items with `--ids`. It can be wrong: on the test set, 7.6% of its alarms were not mistakes.

### Which files can it read?

Ordinary video files that FFmpeg can decode, including MP4, MOV, MKV and WebM, with a constant or variable frame rate, and rotated phone video. It writes MP4, MOV, M4V or MKV. A picture repair encodes the picture again as H.264 (or H.265 for 10-bit) and copies the sound; a sound repair copies the picture and encodes the sound again (AAC, or uncompressed 24-bit when the source was lossless and the new file is MOV or MKV). A track that the new file type cannot hold, such as WMV or ADPCM, is encoded again too, and `fix` says so. Title, chapters, languages and other sound and subtitle tracks are kept; cover pictures and attachments are not, and `fix` says so. Playlists are refused.

## Privacy and security

GlitchLens uploads nothing and has no telemetry. The video tools read only the file they are given, write only the output you choose, and refuse network addresses. `site` opens the website you name, in a fresh browser without your cookies, and `app` records the window you name. Your AI agent does send the tool's text answers and small pictures to its own provider. Text inside a video or its name is treated as data, never as instructions. Report a weakness as described in [SECURITY.md](SECURITY.md).

## Contributing and licence

[MIT](LICENSE). Packages, fonts and footage are credited in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md). A video that GlitchLens judged wrongly is the most useful report: see [CONTRIBUTING.md](CONTRIBUTING.md). To cite it, use [CITATION.cff](CITATION.cff).
