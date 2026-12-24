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
