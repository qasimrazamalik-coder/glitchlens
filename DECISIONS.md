# Decisions

Choices made where the brief left room, newest last.

1. **Python with PyAV instead of the `ffmpeg` command.** One `pip` install brings the decoder, so users need no separate FFmpeg.
2. **Benchmark footage from Internet Archive, PeerTube, Blender and NASA-style open sources only.** Each source has a licence and link in `benchmarks/sources.json`. Uploads whose licence was clearly not the uploader's to give were rejected by hand. Sources whose authors disabled downloads, or whose host answers with a bot check, were dropped.
3. **Mistakes are planted, not collected.** Real mistakes rarely come with exact times. Planted ones do, but they are cleaner than real life, and this is stated beside every result.
4. **Any detection where nothing was planted counts as a false alarm**, even if the footage really has a fault there. This makes precision look slightly worse than it may be.
5. **Split by creator, not by clip**, so no artist appears on both sides.
6. **Order of freezing and tuning.** The split was fixed before any measurement. While the test clips were still being written to disk, detector thresholds were adjusted once on development clips only. The test clips had not been scanned, viewed or scored at that point. Their hashes are in `benchmarks/test_hashes.json`.
7. **"Visible" is decided by fixed rules on the untouched footage** in `benchmarks/build.py`, not by whether the detector finds it. Invisible ones are reported separately.
8. **Verdicts come from small gradient-boosted trees stored as JSON.** No model download, no scikit-learn at run time.
9. **`mcp` 2.x and Python 3.11 or later.** Current PyAV wheels need Python 3.12, so 3.11 installs an earlier PyAV.
10. **`fix` rewrites only the track that needs it.** A sound repair copies the picture packets unchanged, and the other way round.
11. **Hardware decoding and codec motion vectors were tried and left out** (25 December 2026, RTX 5060, FFmpeg 9.1). Frames per second including the small grey copy, for 1280x720 and 1920x1080 H.264: CPU 558 and 240; Windows D3D11VA 183 and 158; DXVA2 110 and 103; NVIDIA 321 and 576. Only NVIDIA at 1080p was faster, and it needs one brand of card. Motion vectors cost little to read, but FFmpeg exports them for only some codecs, so every check would need a second method anyway.
12. **Out of memory is one clear error**, whichever library hits it first.
13. **The demo is The Daily Dweebs** (Blender Animation Studio, CC BY 4.0), a development source with six mistakes and one white flash planted by `benchmarks/demo.py`.
14. **No optional models.** After two rounds of tuning on development data (more training footage, about 4 points of recall; features for restless footage, about 2 points), a third round tested whether better beat tracking could help. Removing every beat feature from the judge changed held-out recall from 87.4% to 88.0% and precision from 91.7% to 91.1%, so beats carry nothing the other features do not, and a better beat model has no room to help. Sound names, words and learned optical flow were not measured. None of them is included.
15. **Published as a v0.1 beta.** Recall on the frozen test set is below its target. The detectors raise 96.1% of the visible mistakes, but the judge must choose between some of them and style edits that measure the same.
16. **Claude Code was compared through its subagents.** The `claude` command on the build machine was not logged in, so separate headless runs were not possible. Six fresh subagents of one Claude Code session were used instead: three clips, with and without GlitchLens.
17. **Captions, sound-to-picture sync and smoothness checks are not in this version.** The brief put them after the first six types, and recall on those came first.
18. **Playlists are refused, not filtered.** The first independent review showed that an HLS or concat list could make FFmpeg open other local files or a network share. A fixed list of container formats is simpler to trust than checking every address inside a playlist.
19. **An unsure case that is still there is not a failed repair.** `verify` without ids can only guess what was repaired. If an unsure case is still found in the new file, nobody claimed to have repaired it. With `--ids` it is checked strictly.
20. **`verify` decodes both files a second time.** The scan keeps only tiny grey pictures and loudness, so lost colour, blur or swapped channels passed. The second review showed this. The extra pass makes the check about twice as long and found two wrong statements in the old one. Its limits were set on 50 repaired development clips: no small area moved by more than 5 of 255, and no fine detail was lost.
21. **A bad frame at a cut is replaced, not blended**, also when the cut was not detected: if the two sides differ far more than the video usually changes, and motion explains less than 60% of it, the neighbour is repeated. On 41 real cuts and 70 places inside a shot, this rule chose correctly for 85% and 96%.
