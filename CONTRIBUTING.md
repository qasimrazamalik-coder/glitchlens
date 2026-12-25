# Contributing

Thank you for helping. Reports of missed mistakes and false alarms are the most useful contribution; there is an issue form for them.

## Set up

You need [uv](https://docs.astral.sh/uv/).

```
git clone https://github.com/qasimrazamalik-coder/glitchlens
cd glitchlens
uv sync --all-extras
uv run pytest
uv run ruff check .
uv run mypy
```

Tests make their own small videos, so nothing is downloaded.

## Where things are

| File in `src/glitchlens` | Job |
|---|---|
| `media.py` | reads a video once and keeps small measurements per frame |
| `rhythm.py` | cuts, repeats and the beat |
| `detect.py` | turns measurements into possible mistakes |
| `judge.py` | gives each one a probability, a verdict and reasons |
| `look.py` | draws the picture strips for unsure cases |
| `fix.py`, `sound.py` | write the repaired file |
| `verify.py` | compares both files |
| `site.py`, `probe.js` | opens and measures the pages of a website |
| `app.py` | reads and records a desktop window |
| `findings.py` | findings of both, as text, and compared with an earlier check |
| `core.py`, `cli.py`, `server.py`, `report.py` | one interface, a command line, an MCP server, and the wording |

## Rules

- A change to detection needs a number. Run `python benchmarks/evaluate.py dev` before and after, and put both in the pull request. The steps are in [benchmarks/README.md](benchmarks/README.md).
- Never tune on the test set, and never edit its files or hashes.
- A new check needs a test with a mistake that it finds and an intentional edit that it leaves alone.
- `fix` must refuse rather than guess, and must never write over the original.
- Only add footage whose licence you can link to. Video files do not belong in the repository.
