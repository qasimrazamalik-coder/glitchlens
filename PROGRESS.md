# Progress

Last update: 25 December 2026.

## Done
- Research, licensed footage, creator split, frozen test set (25 sources, 100 clips, hashes stored).
- Engine: scan, detect, judge (trained, calibrated), look, fix, verify. Command line, MCP server, Claude Code plugin, skill.
- The frozen test set was scored once: recall 89.3% (target 95%, missed), precision 92.4% (target 90%, met). Every run is in benchmarks/TEST_LOG.md.
- Claude Code compared with and without GlitchLens: six runs of the ten allowed.
- README, website, citation file, notices, documents.
- First independent review: 1 critical, 8 major and 14 minor findings. All critical and major ones are fixed, with tests.

## Next
1. Second independent review: fix every critical and major finding.
2. Repeat the repair benchmark with the final code, because repairs changed after the first score. Detection did not change.
3. The checks before publishing, publish, confirm CI, release and website, install from the public address, final report.
