# Every run on the frozen test set

The split by creator was fixed before any measurement, and the test clips were hashed (`test_hashes.json`) before they were first scanned. Detector thresholds were adjusted on development clips while the test clips were still being written to disk (DECISIONS.md, item 6). No test clip was watched, and no threshold was chosen on one. Each run is recorded here, good or bad.

Targets, set before the first run: recall 95% or more on visible and audible mistakes, precision 90% or more including music videos, 80% or more of repairable mistakes fixed.

## 2026-12-25 - First score, at commit 812710d

```text
== everything the detectors raise (before judgement)
recall 96.1% [92.1%, 98.7%] (342/356)  precision 31.1% [22.8%, 41.2%] (758 false)  hidden caught 20/68
  by type: black 45/46, clip 41/41, dropout 81/83, flicker 45/45, freeze 32/34, glitch 98/107
  false alarms: {'freeze': {'natural': 59, 'style': 55}, 'glitch': {'natural': 109, 'style': 120}, 'flicker': {'natural': 80, 'style': 80}, 'dropout': {'style': 30, 'natural': 49}, 'black': {'style': 32}, 'clip': {'style': 128, 'natural': 16}}
== verdict: mistake
recall 89.3% [83.9%, 94.3%] (318/356)  precision 92.4% [89.5%, 95.4%] (26 false)  hidden caught 13/68
  by type: black 42/46, clip 35/41, dropout 79/83, flicker 42/45, freeze 25/34, glitch 95/107
  false alarms: {'glitch': {'natural': 8, 'style': 3}, 'freeze': {'natural': 3, 'style': 6}, 'dropout': {'style': 6}}
  abstract   recall 81.0% (47/58) precision 97.9% (1 false)
  action     recall 94.1% (32/34) precision 91.4% (3 false)
  animation  recall 90.2% (37/41) precision 86.0% (6 false)
  film       recall 89.7% (26/29) precision 96.3% (1 false)
  live       recall 100.0% (32/32) precision 94.1% (2 false)
  music      recall 89.8% (88/98) precision 91.7% (8 false)
  nature     recall 60.0% (9/15) precision 81.8% (2 false)
  screen     recall 95.7% (22/23) precision 88.0% (3 false)
  talk       recall 96.2% (25/26) precision 100.0% (0 false)
== verdict: mistake or unsure
recall 93.5% [88.8%, 97.0%] (333/356)  precision 83.7% [76.2%, 89.3%] (65 false)  hidden caught 17/68
unsure: 58 of 1121
seconds of video per second of work, one worker: 8.6
```

## 2026-12-25 - Repairs, end to end, same version (`repair.py test`)

Scan, fix and verify with GlitchLens's own verdicts. Its 26 false alarms were "repaired" too; the check that nothing else changed does not count those.

```text
planted 356: fixed 302 (84.8%), failed 11 (3.1%), refused 5 (1.4%), missed 38 (10.7%)
of the 318 that were found and judged mistakes, fixed 95.0%
files that pass as a whole: 50 of 50
  black    {'fixed': 42, 'missed': 4}
  clip     {'fixed': 35, 'missed': 6}
  dropout  {'fixed': 72, 'missed': 4, 'failed': 7}
  flicker  {'fixed': 39, 'failed': 3, 'missed': 3}
  freeze   {'missed': 9, 'fixed': 19, 'refused': 5, 'failed': 1}
  glitch   {'fixed': 95, 'missed': 12}
```

## 2026-12-25 - Repairs again with the released code, at commit a45eb7d (`repair.py test`)

Three independent reviews changed `fix` and `verify` after the first run; `detect` and `judge` are the same, and the same 318 mistakes were found. No change was chosen on a test clip. This is the result shown in the README. `verify` is stricter than in the first run.

```text
planted 356: fixed 310 (87.1%), failed 3 (0.8%), refused 5 (1.4%), missed 38 (10.7%)
of the 318 that were found and judged mistakes, fixed 97.5%
files that pass as a whole: 50 of 50
  black    {'fixed': 42, 'missed': 4}
  clip     {'fixed': 35, 'missed': 6}
  dropout  {'fixed': 79, 'missed': 4}
  flicker  {'fixed': 39, 'failed': 3, 'missed': 3}
  freeze   {'missed': 9, 'fixed': 20, 'refused': 5}
  glitch   {'fixed': 95, 'missed': 12}
```

## 2026-12-25 - The prototype, for comparison (`baseline.py test`)

```text
recall 85.7% [82.3%, 89.4%] (305/356)  precision 33.6% [26.5%, 42.5%] (603 false)  hidden caught 7/68
  by type: black 23/46, clip 41/41, dropout 76/83, flicker 44/45, freeze 33/34, glitch 88/107
  false alarms: {'glitch': {'natural': 32, 'style': 106}, 'freeze': {'natural': 18, 'style': 41}, 'black': {'style': 86}, 'flicker': {'style': 34, 'natural': 45}, 'dropout': {'style': 28, 'natural': 34}, 'clip': {'style': 126, 'natural': 53}}
  abstract   recall 82.8% (48/58) precision 29.3% (116 false)
  action     recall 88.2% (30/34) precision 54.5% (25 false)
  animation  recall 87.8% (36/41) precision 41.9% (50 false)
  film       recall 86.2% (25/29) precision 58.1% (18 false)
  live       recall 78.1% (25/32) precision 38.5% (40 false)
  music      recall 86.7% (85/98) precision 27.2% (227 false)
  nature     recall 73.3% (11/15) precision 21.6% (40 false)
  screen     recall 95.7% (22/23) precision 27.8% (57 false)
  talk       recall 88.5% (23/26) precision 43.4% (30 false)
```

## 2026-12-25 - Claude Code with and without GlitchLens on three test clips (`compare.py`)

After the first score. Nothing was tuned on it. The `look` pictures were improved afterwards (frames before, during and after now always fit).

```text
with     dlwright_72e9_2.mp4    found 6 of 8, 1 false, 35 s, 2 tool calls, 175573 tokens
with     kde_5443_2.mp4         found 6 of 6, 0 false, 31 s, 2 tool calls, 175638 tokens
with     fcr_bd25_2.mp4         found 5 of 6, 0 false, 84 s, 7 tool calls, 179867 tokens
without  dlwright_72e9_2.mp4    found 7 of 8, 3 false, 107 s, 11 tool calls, 219687 tokens
without  kde_5443_2.mp4         found 6 of 6, 4 false, 99 s, 7 tool calls, 207315 tokens
without  fcr_bd25_2.mp4         found 6 of 6, 2 false, 155 s, 12 tool calls, 216288 tokens
with     total: found 17 of 20, 1 false, 150 s, 11 tool calls, 531078 tokens
without  total: found 19 of 20, 9 false, 361 s, 30 tool calls, 643290 tokens
```

## 2026-12-25 - The code of the v0.1.0 release: loud blasts are now found, RGB repair and memory measurement changed. Nothing was tuned on test clips.

```text
== everything the detectors raise (before judgement)
recall 96.1% [92.1%, 98.7%] (342/356)  precision 31.1% [22.8%, 41.2%] (758 false)  hidden caught 20/68
  by type: black 45/46, clip 41/41, dropout 81/83, flicker 45/45, freeze 32/34, glitch 98/107
  false alarms: {'freeze': {'natural': 59, 'style': 55}, 'glitch': {'natural': 109, 'style': 120}, 'flicker': {'natural': 80, 'style': 80}, 'dropout': {'style': 30, 'natural': 49}, 'black': {'style': 32}, 'clip': {'style': 128, 'natural': 16}}
== verdict: mistake
recall 89.3% [83.9%, 94.3%] (318/356)  precision 92.4% [89.5%, 95.4%] (26 false)  hidden caught 13/68
  by type: black 42/46, clip 35/41, dropout 79/83, flicker 42/45, freeze 25/34, glitch 95/107
  false alarms: {'glitch': {'natural': 8, 'style': 3}, 'freeze': {'natural': 3, 'style': 6}, 'dropout': {'style': 6}}
  abstract   recall 81.0% (47/58) precision 97.9% (1 false)
  action     recall 94.1% (32/34) precision 91.4% (3 false)
  animation  recall 90.2% (37/41) precision 86.0% (6 false)
  film       recall 89.7% (26/29) precision 96.3% (1 false)
  live       recall 100.0% (32/32) precision 94.1% (2 false)
  music      recall 89.8% (88/98) precision 91.7% (8 false)
  nature     recall 60.0% (9/15) precision 81.8% (2 false)
  screen     recall 95.7% (22/23) precision 88.0% (3 false)
  talk       recall 96.2% (25/26) precision 100.0% (0 false)
== verdict: mistake or unsure
recall 93.5% [88.8%, 97.0%] (333/356)  precision 83.7% [76.2%, 89.3%] (65 false)  hidden caught 17/68
unsure: 58 of 1121
seconds of video per second of work, one worker: 25.6
```

# Websites and Windows programs

90 pages and 24 windows, written by an AI agent that did not see the checker. At most one fault is planted in each. `screens.py` splits them by a hash of the name, fixed before the first score. All files were hashed before the first score and unchanged at it. The checker was improved on the dev half only until then.

## 2026-12-26 - First score of the unseen half, at commit be79dc0

```text
test pages: found 21 of 25; 15 of 16 clean have no finding; extra: 0 wrong, 1 unsure
  broken_file: 2 of 2
  broken_link: 2 of 2
  covered_control: 1 of 1
  cut_text: 3 of 4
  dead_button: 1 of 2
  flash: 2 of 3
  jumping_layout: 2 of 2
  no_name: 3 of 3
  overlapping_text: 1 of 2
  script_error: 3 of 3
  sideways_scroll: 1 of 1

test apps: found 0 of 5; 4 of 5 clean have no finding; extra: 0 wrong, 6 unsure
  error_text: 0 of 2
  freeze: 0 of 1
  not_answering: 0 of 2
```

## 2026-12-26 - Both halves, pages at commit fb9ecf1, windows at 29529cf. Not blind

The misses of the first score had been studied and repaired.

```text
dev pages: found 35 of 35; 14 of 14 clean have no finding; extra: 0 wrong, 0 unsure
  broken_file: 3 of 3
  broken_link: 3 of 3
  covered_control: 4 of 4
  cut_text: 1 of 1
  dead_button: 3 of 3
  flash: 2 of 2
  jumping_layout: 3 of 3
  no_name: 2 of 2
  no_picture_text: 5 of 5
  overlapping_text: 3 of 3
  script_error: 2 of 2
  sideways_scroll: 4 of 4

test pages: found 23 of 25; 16 of 16 clean have no finding; extra: 0 wrong, 0 unsure
  broken_file: 2 of 2
  broken_link: 2 of 2
  covered_control: 1 of 1
  cut_text: 3 of 4
  dead_button: 2 of 2
  flash: 2 of 3
  jumping_layout: 2 of 2
  no_name: 3 of 3
  overlapping_text: 2 of 2
  script_error: 3 of 3
  sideways_scroll: 1 of 1

dev apps: found 8 of 9; 5 of 5 clean have no finding; extra: 0 wrong, 0 unsure
  flash: 2 of 2
  freeze: 0 of 1
  no_name: 2 of 2
  outside_window: 2 of 2
  overlapping_controls: 2 of 2

test apps: found 4 of 5; 5 of 5 clean have no finding; extra: 0 wrong, 0 unsure
  error_text: 2 of 2
  freeze: 0 of 1
  not_answering: 2 of 2
```
