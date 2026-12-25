# Third-party notices

GlitchLens is MIT licensed. This repository contains no third-party code and no third-party footage except the credited pictures listed below. Installing GlitchLens downloads these packages, which keep their own licences:

| Package | Licence of the package | Notes |
|---|---|---|
| [PyAV](https://github.com/PyAV-Org/PyAV) (`av`) | BSD-3-Clause | Its ready-made wheels include FFmpeg with x264 and x265. The maintainers describe those binaries as "LGPLv2.1 or later + commercial exceptions" or "GPLv2 or later". |
| [NumPy](https://numpy.org) | BSD-3-Clause | Wheels include OpenBLAS (BSD-3-Clause). |
| [OpenCV for Python](https://github.com/opencv/opencv-python) (`opencv-python-headless`) | Apache-2.0 (OpenCV), MIT (packaging) | Wheels include FFmpeg libraries under LGPL-2.1. GlitchLens does not use them to read video. |
| [MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk) (`mcp`) | MIT | Pulls in Pydantic, AnyIO, Starlette, Uvicorn and others, all under permissive licences. |
| [Playwright for Python](https://github.com/microsoft/playwright-python) (`playwright`) | Apache-2.0 | Only for websites. Its wheel includes Node.js (MIT and others). |
| [uiautomation](https://github.com/yinkaisheng/Python-UIAutomation-for-Windows) | Apache-2.0 | Only for desktop apps on Windows. |
| [SoundCard](https://github.com/bastibe/SoundCard) (`soundcard`) | BSD-3-Clause | Only for desktop apps on Windows. |

GlitchLens does not redistribute these binaries. If you bundle them into your own installer, the FFmpeg, x264 and x265 terms apply to that bundle.

The intent model in `src/glitchlens/model.json` was trained for this project with [scikit-learn](https://scikit-learn.org) (BSD-3-Clause) on measurements of openly licensed video. The sources, authors and licences are listed in [benchmarks/sources.json](benchmarks/sources.json). No picture or sound from them is stored in the model.

## Pictures and fonts

- Frames in `docs/img/` and `site/img/` are from *The Daily Dweebs*, © 2017 Blender Animation Studio, [studio.blender.org](https://studio.blender.org/films/dailydweebs/), licensed [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Changed: scaled down, mistakes planted and repaired, labels and curves added.
- The website uses [Familjen Grotesk](https://github.com/Familjen-Sthlm/Familjen-Grotesk) and [Barlow Condensed](https://github.com/jpt/barlow), both under the [SIL Open Font License 1.1](https://openfontlicense.org), reduced to Latin characters.
