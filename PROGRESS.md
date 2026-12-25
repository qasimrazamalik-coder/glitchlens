# Progress

Last update: 25 December 2026.

## Done
- Research, licensed footage, creator split, frozen test set (25 sources, 100 clips, hashes stored). The test set has **not** been scored or looked at.
- Engine: scan, detect, judge (trained, calibrated), look, fix, verify. Command line, MCP server, plugin and marketplace files, skill, icon.
- Tests, lint, types, licence check, publishing check. CI and Pages workflows are written but have never run.
- Benchmark tools: evaluate, train, repair, cost, seed baseline, labelling page, demo video. Hardware decoding and motion vectors tried and left out (DECISIONS.md).
- Documents: how-it-works, quality table, contributing, security, notices, issue forms.

## Latest numbers (development footage only, not the frozen test)
- Detectors before judgement: recall 95.5% (338 of 354 visible mistakes).
- With the judge, held out by source: recall 87.9%, precision 93.4%. The thresholds were chosen on the same predictions, so expect a little less. Weakest: freeze 25 of 34, wrong frame 89 of 109.
- Repair, mistakes chosen by label: 294 of 354 fixed (83.1%); 47 of 50 files pass as a whole.
- Full check of the 60 s demo: 1,732 tokens, scan 3.9 s, peak memory 333 MB (one run, no look step).

## Next
1. Optional third tuning round: "new clip" in 3 files after sound is encoded again; clipped passages found wider than the damage; flicker left at about 1%.
2. Score the frozen set once: `python benchmarks/evaluate.py test "first score"`, `repair.py test`, `baseline.py test seed`. Log in benchmarks/TEST_LOG.md.
3. Claude Code with and without the plugin (at most 10 runs).
4. README (now a stub), CITATION.cff, changelog entry, screenshots from media/demo, website in site/ (only icon and fonts there; idea: an editor's contact sheet with the bad frame circled in red).
5. Independent QA rounds, then the pre-publish checks in PROMPT.md, publish, confirm CI, site and public install, final report.

## Known problems
- Drive C is nearly full because of the Windows page file, and memory runs out when many programs are open. Benchmark jobs can be repeated (`.cache/retry.sh`, `repair.py --resume`).
- `claude plugin validate --profile directory` fails until the README has at least 40 words.
- A freeze that lands on a beat is judged a style choice, as in the demo video.
- Nothing has been published; no GitHub repository exists yet.
