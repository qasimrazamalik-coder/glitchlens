# Benchmark

## Which clips are used?

Real footage from openly licensed videos, with planted mistakes and planted style edits. [sources.json](sources.json) gives the title, author, licence and link of every source. Each source gives four 20-second clips at 640 pixels wide: untouched, mistakes only, mistakes with style edits, and style edits only.

- Mistakes are placed at random times. Style edits follow the beat or a cut, as an editor would place them.
- A mistake counts as **visible** or audible when it passes fixed rules that look at the untouched footage, not at any detector. For example, a freeze in a still shot changes nothing, so it is invisible. Invisible ones are reported separately.
- Anything found where no mistake was planted counts as a false alarm, even if the original footage has a fault there.

The 51 sources are split by creator: 26 for development and 25 for the test. The test clips and labels were hashed in [test_hashes.json](test_hashes.json) before scoring. Every run on the test set is listed in [TEST_LOG.md](TEST_LOG.md).

## How do I repeat it?

```
uv sync --group train
uv run python benchmarks/fetch.py            # downloads the sources, about 1.7 GB
uv run python benchmarks/build.py make dev
uv run python benchmarks/build.py make test
uv run python benchmarks/evaluate.py dev
uv run python benchmarks/evaluate.py test "why"  # checks the hashes first
uv run python benchmarks/repair.py test
uv run python benchmarks/cost.py VIDEO          # tokens, time and memory
uv run python benchmarks/compare.py            # scores the stored answers of Claude Code
```

`demo.py` makes the video used in the README, and `pictures.py` its pictures. `build.py make extra` and `train.py` retrain the intent model. Video encoders differ between versions, so clips built on another computer can have other hashes; the evaluation then stops instead of scoring them as the frozen set.

## What about websites and apps?

`uv run --all-extras python benchmarks/screens.py test pages FOLDER` scores `check_site`, and `apps` scores `check_app` on Windows. The folder holds `pages/NAME/index.html`, `apps/NAME.ps1` or `.py`, and `labels.json`. The set behind the published numbers is not in this repository; its results are in [TEST_LOG.md](TEST_LOG.md).

## How do I add my own labels?

`uv run python benchmarks/label.py FOLDER` opens a page on your own computer. Press M for a mistake and S for a style choice. Answers are stored in `media/labels.jsonl`.

## What are the limits of this benchmark?

- Planted mistakes are cleaner than real ones, and the same rules planted them in development and test clips. Real footage can be harder.
- Style edits were planted by code. Editors have more ideas than this code.
- 25 sources are few. The intervals in the results come from resampling whole sources, so they show this.
