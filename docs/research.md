# Research notes
Facts taken from official documentation and original sources, not from memory.
**Every entry was checked 2026-12-25** unless it says otherwise. "Not verified" means the source could not be read or does not say.
Snippets marked *derived* were composed from the documented rules; the rest follow the source's own examples.

## 1. Claude Code plugins
Sources: [manifest reference](https://code.claude.com/docs/en/plugins-reference), [components](https://code.claude.com/docs/en/plugins/components), [CLI reference](https://code.claude.com/docs/en/plugins/cli-reference), [MCP](https://code.claude.com/docs/en/mcp). Checked 2026-12-25.

- The manifest is `.claude-plugin/plugin.json`. It is optional. When present, `name` is the only required field. Only manifests go in `.claude-plugin/`; every other file goes at the plugin root.
- Useful optional fields: `$schema`, `displayName`, `version`, `description`, `author` (object, `name` required), `homepage`, `repository` (string), `license` (SPDX), `keywords`, `skills`, `mcpServers`, `userConfig`, `engines`, `network`, `icon`, `documentationUrl`, `supportUrl`, `privacyPolicyUrl`.
- `engines` needs v2.1.323 or later, and v2.0.15 to v2.1.75 reject a manifest that has it. `network` needs v2.1.328 or later and is informational: it does not allow or block a host.
- Unknown top-level fields are stripped with a validation warning. Unknown keys inside `userConfig`, `channels`, `lspServers` or `monitors` entries are errors.
- `name`: kebab-case. The validator rejects names that start with `claude-`, `anthropic-`, `anthropics-` or `cc-plugin-`. It warns when `claude` or `anthropic` appears as a whole word elsewhere, such as `mcp-for-claude`.
- Default locations: `skills/<name>/SKILL.md`, `.mcp.json`, `commands/`, `agents/`, `hooks/hooks.json`. These load without being listed in the manifest.
- `skills` in the manifest adds to the default `skills/` scan. `mcpServers` merges with `.mcp.json`; a later server with the same name wins. Component paths start with `./` and cannot leave the plugin root.
- Plugin skills are invoked as `/plugin-name:skill-name`.
- A `CLAUDE.md` at the plugin root is not loaded as context, and the validator warns about it.

Path variables:

| Variable | Meaning |
| - | - |
| `${CLAUDE_PLUGIN_ROOT}` | Absolute path of the installed version. Changes on every update, so do not store state there |
| `${CLAUDE_PLUGIN_DATA}` | `~/.claude/plugins/data/<id>/`. Kept across updates; deleted by default when the last installation is uninstalled |
| `${CLAUDE_PROJECT_DIR}` | Project root |

- For stdio MCP servers these resolve in `command`, `args` and `env`, and are exported to the server process.
- They are not in the environment of commands that Claude runs through the Bash tool. In a skill, write `${CLAUDE_PLUGIN_ROOT}` in the Markdown body and Claude Code substitutes it.
- Claude Code installs a plugin's npm or Bun dependencies when a lockfile is present. The docs describe no equivalent for Python.

**`bin/`**: files are put on the Bash tool's `PATH`, after the user's own entries, while the plugin is enabled. claude.ai and Cowork do not install a plugin that has a top-level `bin/` directory.

Minimal `plugin.json`:
```json
{
  "name": "glitchlens", "displayName": "GlitchLens", "version": "0.1.0",
  "description": "Find, explain, repair and verify technical mistakes in video.",
  "author": { "name": "Example Author" },
  "repository": "https://github.com/OWNER/glitchlens", "license": "MIT",
  "keywords": ["video", "quality-control", "mcp"]
}
```

Validation:

- `claude plugin validate <path> [--strict] [--json] [--profile directory]`. `--strict` turns warnings into failures.
- When a directory has both `marketplace.json` and `plugin.json`, both are validated (v2.1.289 or later). MCP entries are checked too (v2.1.281 or later).
- `--profile directory` also fails on problems that Anthropic's plugin directory refuses (v2.1.305 or later).
- **Tested here** on Claude Code 2.1.341: the `plugin.json` above, the `marketplace.json` in section 2, the `.mcp.json` in section 5 (option B) and a small `SKILL.md` passed `claude plugin validate --strict` with exit code 0. The directory checks also reported a missing README (at least 40 words) and a missing icon (square PNG, 512 to 2048 px, under 2 MB, at `.claude-plugin/icon.png` or named by `icon`). This was validation only; no server was started.

## 2. Marketplaces
Sources: [marketplace reference](https://code.claude.com/docs/en/plugins/marketplace-reference), [create](https://code.claude.com/docs/en/plugin-marketplaces), [host](https://code.claude.com/docs/en/plugins/host-marketplace), [install](https://code.claude.com/docs/en/plugins/install), [loading and versions](https://code.claude.com/docs/en/plugins/loading). Checked 2026-12-25.

- File: `.claude-plugin/marketplace.json`. Required: `name`, `owner` (with `name`), `plugins`. Each entry requires `name` and `source`. A missing `description` gives a warning.
- Relative sources resolve from the marketplace root, which is the directory that contains `.claude-plugin/`. They start with `./` and must not contain `..`.
- `"source": "./"` is documented for a plugin at the marketplace root, so one repository can be both.
- Relative sources work when the marketplace is added from GitHub, git or a local directory. They do not work when it is added by a direct URL to `marketplace.json`.
- Keep the entry `name` equal to the `name` in `plugin.json`.

```json
{
  "name": "glitchlens",
  "description": "GlitchLens plugin marketplace",
  "owner": { "name": "Example Author" },
  "plugins": [
    { "name": "glitchlens", "source": "./", "description": "Find, explain, repair and verify technical mistakes in video." }
  ]
}
```

Install, inside a session:
```text
/plugin marketplace add OWNER/glitchlens
/plugin install glitchlens@glitchlens
/reload-plugins
```

Install, from a shell without a session:
```bash
claude plugin marketplace add OWNER/glitchlens
claude plugin install glitchlens@glitchlens
claude plugin list
```

- One-line shell form (v2.1.292 or later): `claude plugin install glitchlens --marketplace OWNER/glitchlens`. The same form works in a session as `/plugin install ...` (v2.1.275 or later).
- `/plugin install OWNER/glitchlens` installs straight from a repository (v2.1.337 or later, terminal session).
- Pin a marketplace to a branch or tag with `OWNER/glitchlens#v0.1.0`. Default install scope is user; `--scope project` or `--scope local` changes it.
- `/plugin` does not run under `claude -p`. Use the shell commands there.

Reserved marketplace names include `claude-code-marketplace`, `claude-code-plugins`, `claude-plugins-official`, `anthropic-marketplace`, `anthropic-plugins`, `agent-skills`, `anthropic-agent-skills`, `claude-community`, `claude-plugins-community`, `healthcare`, `inline`, `builtin`, `skills-dir`, `synced`, anything starting with `claudeai-`, and names that imitate an official marketplace. `glitchlens` is not on the list.

Version resolution order:

1. `version` in `plugin.json`.
2. `version` in the marketplace entry. Setting it in both places gives a warning.
3. For a relative path in a git-hosted marketplace: the commit SHA of the installed directory.

Consequences: a fixed `version` keeps users on their cached copy until the string changes, however many commits are pushed. Background auto-update is off by default for third-party marketplaces, and `marketplace.json` cannot turn it on. Users update with `claude plugin update glitchlens@glitchlens`.

## 3. Agent Skills
Sources: [agentskills.io specification](https://agentskills.io/specification), [Claude Code skills](https://code.claude.com/docs/en/skills). Checked 2026-12-25.

| Field | Open standard |
| - | - |
| `name` | Required. 1 to 64 characters: `a-z`, `0-9`, `-`. No leading, trailing or double hyphen. Must match the parent directory |
| `description` | Required. 1 to 1024 characters. Say what it does and when to use it |
| `license` | Optional |
| `compatibility` | Optional. Up to 500 characters |
| `metadata` | Optional map of string to string |
| `allowed-tools` | Optional, experimental. Space-separated string |

- Optional folders: `scripts/`, `references/`, `assets/`.
- Claude Code also accepts `when_to_use`, `argument-hint`, `arguments`, `disable-model-invocation`, `user-invocable`, `disallowed-tools`, `model`, `effort`, `context`, `agent`, `background`, `hooks`, `paths` and `shell`. For a portable skill, use only the fields in the table.
- Claude Code truncates `description` plus `when_to_use` at 1,536 characters in its listing. The portable limit is still 1,024.
- `${CLAUDE_SKILL_DIR}` resolves to the skill's own folder in Claude Code. It is not part of the open standard.

```markdown
---
name: glitchlens
description: Find technical mistakes in a video. Use when the user asks to check a video for black frames, freezes, flicker or audio dropouts.
license: MIT
compatibility: Requires Python 3.12 or later and uv
---
```

## 4. MCP Python SDK and specification
Sources: [PyPI mcp](https://pypi.org/project/mcp/), [SDK docs](https://py.sdk.modelcontextprotocol.io/), [what's new in v2](https://py.sdk.modelcontextprotocol.io/whats-new/), [tools](https://py.sdk.modelcontextprotocol.io/servers/tools/), [media](https://py.sdk.modelcontextprotocol.io/servers/media/), [structured output](https://py.sdk.modelcontextprotocol.io/servers/structured-output/), [running](https://py.sdk.modelcontextprotocol.io/run/), [specification changelog](https://modelcontextprotocol.io/specification/latest/changelog). Checked 2026-12-25.

- Current stable: **`mcp` 2.4.1** (2026-12-23), MIT, Python 3.11 or later.
- **`FastMCP` is now `MCPServer`.** `from mcp.server.fastmcp import FastMCP` was removed, not deprecated. Use `from mcp.server import MCPServer`.
- v1.x is a maintenance line that gets critical fixes only. Stay on it with `mcp>=1.28,<2`.
- The separate PyPI package `fastmcp` (4.2.11, Apache-2.0) is a different project.
- Python attributes are snake_case in v2: `read_only_hint`, `structured_content`, `is_error`.
- A plain `def` tool runs in a worker thread, so CPU work does not block the event loop. Shared state and libraries must tolerate that.
- Only the message of a `ToolError` reaches the model. Any other exception reads `Error executing tool <name>`, with the traceback in the server log.
- Transport options go to `run()`, not to the constructor. `run()` with no argument uses stdio.

```python
from typing import Annotated
from mcp.server import MCPServer
from mcp.server.mcpserver import Image
from mcp.types import ToolAnnotations
from pydantic import BaseModel, Field

mcp = MCPServer("glitchlens", instructions="Call scan first, then look.")
READ_ONLY = ToolAnnotations(read_only_hint=True, open_world_hint=False)

class ScanResult(BaseModel):
    path: str
    problems: int

@mcp.tool(annotations=READ_ONLY)
def scan(path: Annotated[str, Field(description="Video file to check.")]) -> ScanResult:
    """Find technical mistakes in a video."""
    return ScanResult(path=path, problems=0)

@mcp.tool(annotations=READ_ONLY)
def look(path: str) -> list[str | Image]:
    """Show frames as an image with a text caption."""
    return ["Frames 10 to 12", Image(data=b"...", format="png")]

if __name__ == "__main__":
    mcp.run()
```

*Derived; not executed.* Test the mixed `list[str | Image]` annotation: the docs say lists and unions of media are left out of schema detection, but show no `str | Image` example.

- **Structured output:** a typed return (Pydantic model, dataclass, `TypedDict`, `dict[str, X]`, `list[str]`) produces an output schema, `structured_content` and text. Content blocks and `Image` produce no schema. `structured_output=False` opts out.
- **Images:** `Image` takes exactly one of `path=` or `data=`. Pass `format=` with `data=`; without it the type defaults to `image/png`.
- **Annotations** are hints, not security: `read_only_hint`, `destructive_hint`, `idempotent_hint`, `open_world_hint`. The middle two have meaning only for tools that write.
- **stdio:** stdout is the protocol channel. While serving, v2 sends flushed stdout output to stderr. Output printed before serving starts, or left buffered until exit, can still corrupt the stream. Log to stderr.

**Current specification revision: 2026-07-28** (previous: 2025-11-25). Main changes:

- The `initialize` handshake and protocol sessions are gone. Each request carries its version and capabilities, and servers must implement `server/discover`.
- Roots, Sampling and Logging are deprecated. Pass paths as tool arguments and log to stderr.
- Every result carries `resultType`. `tools/list` should have a deterministic order.
- Claude Code v2.1.323 or later speaks 2026-07-28 and falls back to the older handshake. SDK v2 serves both.

## 5. Running a Python server from a plugin
Sources: [uv tools guide](https://docs.astral.sh/uv/guides/tools/), [uv environment variables](https://docs.astral.sh/uv/reference/environment/), [Claude Code MCP](https://code.claude.com/docs/en/mcp), [environment variables](https://code.claude.com/docs/en/env-vars), [errors](https://code.claude.com/docs/en/errors). Checked 2026-12-25. Latest uv on PyPI: 0.14.0 (2026-12-17). Flags in option B were confirmed with `uv run --help` on 0.13.0.

Both options require `uv` on the user's `PATH`. Neither the plugin system nor Claude Code installs it.

Option A, any MCP client (*derived*):
```json
{
  "mcpServers": {
    "glitchlens": { "command": "uvx", "args": ["--from", "git+https://github.com/OWNER/glitchlens@v0.1.0", "glitchlens-mcp"] }
  }
}
```

Option B, inside the plugin (*derived*; passed `claude plugin validate`). It runs the installed plugin's own code, so skill and server versions always match, and keeps the environment across updates:
```json
{
  "mcpServers": {
    "glitchlens": {
      "command": "uv",
      "args": ["run", "--project", "${CLAUDE_PLUGIN_ROOT}", "--locked", "--no-dev", "glitchlens-mcp"],
      "env": { "UV_PROJECT_ENVIRONMENT": "${CLAUDE_PLUGIN_DATA}/venv" }
    }
  }
}
```

`--locked` needs a committed `uv.lock`. `--project` does not change the working directory; `--directory` does.

| Setting | Default | Notes |
| - | - | - |
| `MCP_TIMEOUT` | 30000 ms | Server startup. Example: `MCP_TIMEOUT=120000 claude` |
| `MCP_TOOL_TIMEOUT` | 100000000 ms (about 28 h) | One tool call |
| `CLAUDE_CODE_MCP_TOOL_IDLE_TIMEOUT` | 30 min on stdio | No response and no progress |
| `timeout` in the server entry | none | Tool calls, minimum 1000 ms. The docs do not describe it as a startup limit |
| `MAX_MCP_OUTPUT_TOKENS` | 25000 | Tool output. **Results with images always stay under this limit** |

- **First-start risk:** a stdio server's first connection is not retried automatically. After a plugin stdio server fails, new sessions skip the connection for 15 minutes ("Skipping connection (recent failure cached ...)"). In an interactive session, choose **Reconnect** in `/mcp`.
- If downloading dependencies takes more than 30 seconds, the first start fails. Document a warm-up command or `MCP_TIMEOUT`, and keep heavy models out of the base install.
- Text results over 50,000 characters are saved to a file unless the tool sets `_meta["anthropic/maxResultSizeChars"]` (ceiling 500,000).

## 6. Claude vision limits
Source: [Vision](https://platform.claude.com/docs/en/build-with-claude/vision). Checked 2026-12-25.

- **Token cost:** `ceil(width / 28) * ceil(height / 28)` visual tokens, after any downscaling.

| Tier | Models | Max long edge | Max visual tokens |
| - | - | - | - |
| High resolution | Claude 4.7 and later | 2,576 px | 4,784 |
| Standard | All others | 1,568 px | 1,568 |

- **Example:** a 1920x1080 frame costs 1,560 tokens on the standard tier (resized to 1456x819) and 2,691 on the high-resolution tier.
- **Images per request:** 600 on the API, or 100 for models with a 200k context window. claude.ai allows 20 per message.
- **Size:** 8000x8000 px and 10 MB base64 per image on the Claude API (5 MB on Amazon Bedrock). Whole request: 128 MB on the Claude API.
- **More than 20 images in one request:** a stricter per-image limit applies, and images over it are rejected. Staying at or under **3,000 px** per side is safe on all platforms. Images from earlier turns and inside `tool_result` count.
- **Formats:** JPEG, PNG, GIF, WebP. Only the first frame of an animation is used. Accuracy drops for images under 200 px.

A 1456x819 contact sheet fits both tiers without resizing and costs 1,560 tokens.

## 7. Other MCP clients
| Client | MCP configuration | Agent Skills | Project skill folder |
| - | - | - | - |
| Codex CLI | `~/.codex/config.toml` or `.codex/config.toml` (trusted projects) | Yes | `.agents/skills/` |
| Gemini CLI | `~/.gemini/settings.json` or `.gemini/settings.json` | Yes | `.gemini/skills/` or `.agents/skills/` |
| Antigravity CLI | `~/.gemini/config/mcp_config.json` or `.agents/mcp_config.json` | Yes | `.agents/skills/` |
| Cursor (docs now say Grok Build) | `.cursor/mcp.json` or `~/.cursor/mcp.json` | Yes | `.agents/skills/` or `.cursor/skills/` |
| VS Code (Copilot) | `.mcp.json` at the workspace root or `~/.copilot/mcp-config.json` | Yes | `.github/skills/` |

These were read in documentation, not tested with GlitchLens.

**Codex** ([MCP](https://developers.openai.com/codex/mcp), [skills](https://developers.openai.com/codex/skills)). Startup limit defaults to **10 s** and tool limit to **60 s**, so raise both. From 0.176.0 the CLI omits skill descriptions from the initial list by default, so the skill `name` must be meaningful on its own.

```toml
[mcp_servers.glitchlens]
command = "uvx"
args = ["--from", "git+https://github.com/OWNER/glitchlens@v0.1.0", "glitchlens-mcp"]
startup_timeout_sec = 120
tool_timeout_sec = 600
```

CLI form: `codex mcp add glitchlens -- uvx --from git+https://github.com/OWNER/glitchlens@v0.1.0 glitchlens-mcp`

**Gemini CLI** ([README](https://github.com/google-gemini/gemini-cli), [MCP](https://github.com/google-gemini/gemini-cli/blob/main/docs/tools/mcp-server.md), [skills](https://github.com/google-gemini/gemini-cli/blob/main/docs/cli/skills.md)). Uses the `mcpServers` object from section 5, option A, plus optional `timeout` in ms. Since 2026-06-18, free individual and Google AI Pro/Ultra access has moved to **Antigravity CLI** (`agy`). Gemini CLI remains for Gemini Code Assist Standard/Enterprise and legacy paid API keys.

**Antigravity CLI** ([migration guide](https://antigravity.google/docs/cli/gcli-migration)). A separate `mcp_config.json` with an `mcpServers` object.

**Cursor** ([MCP](https://docs.grok.com/build/agents-window/mcp), [skills](https://docs.grok.com/build/agents-window/skills)). `cursor.com/docs` now redirects to `docs.grok.com/build`, where the product is called Grok Build. It uses the option A object in `mcp.json`. It also reads `.claude/skills/` and `.codex/skills/`. The Terminal UI uses `~/.grok/config.toml` and also reads `.cursor/mcp.json` and `.mcp.json`.

**VS Code** ([configuration reference, approved 2026-12-15](https://github.com/microsoft/vscode-docs/blob/main/docs/agents/reference/mcp-configuration.md), [skills reference](https://github.com/microsoft/vscode-docs/blob/main/docs/agents/reference/agent-skills-reference.md)). `.vscode/mcp.json` with a `servers` key belongs to the **deprecated** Local harness. New Copilot setups use the option A object, with `"type": "stdio"` and `"tools": ["*"]` added to the server entry.

## 8. Model licences
Checked 2026-12-25 in each repository and model card. This is a reading of the published terms, not legal advice.

| Model | Code | Weights | Optional download for an MIT project |
| - | - | - | - |
| [Beat This!](https://github.com/CPJKU/beat_this) | MIT | MIT, stated in the README | **Yes.** The README notes that some training audio is copyrighted and leaves that assessment to the user |
| [EfficientAT](https://github.com/fschmid56/EfficientAT) | MIT | Published in the MIT repository's releases; no separate statement found | **Yes, with a note** that the weight licence is implied, not explicit |
| [Whisper](https://github.com/openai/whisper) | MIT | MIT in the README; the [large-v3 card](https://huggingface.co/openai/whisper-large-v3) says Apache-2.0 | **Yes** |
| [faster-whisper](https://github.com/SYSTRAN/faster-whisper) 1.2.1 | MIT | MIT on the [small](https://huggingface.co/Systran/faster-whisper-small) and [large-v3](https://huggingface.co/Systran/faster-whisper-large-v3) cards | **Yes** |
| [SEA-RAFT](https://github.com/princeton-vl/SEA-RAFT) | BSD-3-Clause | BSD-3-Clause on the [Spring-M card](https://huggingface.co/MemorySlices/Tartan-C-T-TSKH-spring540x960-M) that the README uses; Google Drive files not verified | **Yes**, from that card |
| [CoTracker3](https://github.com/facebookresearch/co-tracker) | Mostly CC-BY-NC 4.0 | [CC-BY-NC 4.0](https://huggingface.co/facebook/cotracker3) | **No.** Non-commercial terms conflict with what MIT users expect |
| [TAPIR / BootsTAPIR](https://github.com/google-deepmind/tapnet) | Apache-2.0 | Apache-2.0, stated in the README | **Yes.** Use this instead of CoTracker3 |
| [Practical-RIFE](https://github.com/hzwer/Practical-RIFE) | MIT | MIT: "under the same MIT license as this project" | **Yes** |
| [RIFE (ECCV 2022)](https://github.com/hzwer/ECCV2022-RIFE) | MIT | No separate statement found | Prefer Practical-RIFE |

## 9. Media libraries
Sources: [PyPI av](https://pypi.org/project/av/), [PyAV](https://github.com/PyAV-Org/PyAV), [pyav-ffmpeg](https://github.com/PyAV-Org/pyav-ffmpeg), [PyAV issue 2270](https://github.com/PyAV-Org/PyAV/issues/2270), [opencv-python](https://github.com/opencv/opencv-python), [imageio-ffmpeg sources](https://github.com/imageio/imageio-ffmpeg/blob/main/tools/ffmpeg-sources.json). Checked 2026-12-25.

| Package | Version | Python | Package licence | Bundled FFmpeg |
| - | - | - | - | - |
| `av` | 19.1.0 (2026-12-12) | **3.12+** | BSD-3-Clause | FFmpeg 9.1 with **x264 and x265** |
| `opencv-python-headless` | 5.1.0.95 (2026-11-17) | 3.6+ (wheels are cp37-abi3) | Scripts MIT, OpenCV Apache-2.0 | LGPL-2.1 |
| `imageio-ffmpeg` | 0.8.2 (2026-11-27) | 3.10+ | BSD-2-Clause | Separate executable. Linux and Windows 64-bit files come from builds named **`gpl`** |

- **PyAV wheels:** Windows x64 and arm64, macOS 11+ Intel and 14+ arm64, Linux x86_64 and aarch64 (manylinux 2.28, musl 1.2), armv7l.
- **PyAV licence:** BSD covers the source only. The maintainer describes the binary wheels as "'LGPLv2.1 or later + Commercial exceptions' OR 'GPLv2 or later'". Name this in third-party notices.
- **Python 3.11:** PyAV's changelog lists 3.11 support as returning in 19.2.0, which is unreleased. Until then, `av>=19` means `requires-python = ">=3.12"`. An older `av` for 3.11 was not evaluated.
- **OpenCV wheels:** Windows x86, x64 and arm64, macOS 15+ Intel and arm64, Linux x86_64 and aarch64. **macOS 14 and older get no 5.1 wheel.** Third-party licences are in `LICENSE-3RD-PARTY.txt`.
- **imageio-ffmpeg wheels:** Windows x86, x64 and arm64, macOS Intel and arm64, Linux x86_64 and aarch64. FFmpeg versions differ by platform (9.0 to 9.0.2; 4.2.2 on 32-bit Windows). The project recommends PyAV for most uses.
- An MIT project can depend on these packages. Redistributing their binaries, for example in a bundled installer, brings the FFmpeg, x264 and x265 terms with it.

## 10. GitHub Pages through Actions
Sources: the releases page of each action, [Pages REST API](https://docs.github.com/en/rest/pages/pages), [setup-uv releases](https://github.com/astral-sh/setup-uv/releases), [uv GitHub guide](https://docs.astral.sh/uv/guides/integration/github/). Checked 2026-12-25.

| Action | Latest | Use |
| - | - | - |
| `actions/checkout` | v7.0.1 | `@v7` |
| `actions/configure-pages` | v6.0.0 | `@v6` |
| `actions/upload-pages-artifact` | v5.0.1 | `@v5` |
| `actions/deploy-pages` | v5.0.1 | `@v5` |
| `actions/setup-python` | v7.1.0 | `@v7` |
| `astral-sh/setup-uv` | v10.4.2 | **Full version or commit SHA only** |

- **`setup-uv` has published no major or minor tags since v8**, so `@v10` does not resolve. Use `astral-sh/setup-uv@36300bab3f61b84e19f32b6bd26b7897f3c7e951 # v10.4.2`.
- From v10, automatic caching is off for `pull_request_target`, `workflow_run` and `release` events.
- The READMEs of the Pages actions and the starter workflow still show older versions.

```yaml
name: Pages
on: { push: { branches: [main] }, workflow_dispatch: {} }
permissions: { contents: read, pages: write, id-token: write }
concurrency: { group: pages, cancel-in-progress: false }
jobs:
  deploy:
    runs-on: ubuntu-latest
    environment: { name: github-pages, url: "${{ steps.deployment.outputs.page_url }}" }
    steps:
      - uses: actions/checkout@v7
      - uses: actions/configure-pages@v6
      - uses: actions/upload-pages-artifact@v5
        with: { path: site }
      - id: deployment
        uses: actions/deploy-pages@v5
```

Enable Pages once, before the first deployment. Creating returns 201, or 409 on a conflict; use `PUT` to change an existing site.

```bash
gh api --method POST repos/OWNER/glitchlens/pages -f build_type=workflow
```

## 11. Prior art
Checked 2026-12-25. FFmpeg defaults are from the [filter documentation](https://ffmpeg.org/ffmpeg-filters.html).

| Tool or paper | One fact |
| - | - |
| [`blackdetect`](https://ffmpeg.org/ffmpeg-filters.html#blackdetect_002c-blackdetect_005fvulkan) | Default minimum is **2.0 s**, with 98% black pixels, so one black frame is not logged by default |
| [`freezedetect`](https://ffmpeg.org/ffmpeg-filters.html#freezedetect) | Mean absolute frame difference against a noise floor; defaults -60 dB and **2 s** |
| [`silencedetect`](https://ffmpeg.org/ffmpeg-filters.html#silencedetect) | Defaults -60 dB and **2 s**, so short dropouts need other settings |
| [`scdet`](https://ffmpeg.org/ffmpeg-filters.html#scdet) | Scene-change score; default threshold 10, suggested range 8 to 14 |
| [`deflicker`](https://ffmpeg.org/ffmpeg-filters.html#deflicker) | Smooths frame luminance over a moving window, 5 frames by default. It is a repair filter |
| [`photosensitivity`](https://ffmpeg.org/ffmpeg-filters.html#photosensitivity) | Reduces flashes over a 30-frame window. The docs do not present it as a compliance test |
| [QCTools](https://github.com/bavc/qctools) | Open-source analysis and filtering of digitised video for archivists; made for people reading graphs |
| [PySceneDetect](https://github.com/Breakthrough/PySceneDetect) | BSD-3-Clause cut detection and analysis; `scenedetect` 0.7.4 |
| [TransNet V2](https://arxiv.org/abs/2008.04838) | Neural shot-transition detector; [code](https://github.com/soCzech/TransNetV2) is MIT |
| [BrokenVideos](https://arxiv.org/abs/2506.20103) (2025) | 3,254 AI-generated videos with pixel-level masks of visual corruption |
| [Artifact-Bench](https://arxiv.org/abs/2605.18984) (2026) | Tests 19 multimodal models on AI-video artifacts; many are near or below random in challenging settings |

Papers for the models in section 8: [Beat This!](https://arxiv.org/abs/2407.21658), [EfficientAT](https://arxiv.org/abs/2211.04772), [Whisper](https://arxiv.org/abs/2212.04356), [SEA-RAFT](https://arxiv.org/abs/2405.14793), [CoTracker3](https://arxiv.org/abs/2410.11831), [TAPIR](https://arxiv.org/abs/2306.08637), [BootsTAP](https://arxiv.org/abs/2402.00847), [RIFE](https://arxiv.org/abs/2011.06294).

### Tools that let an agent watch a video
Checked 2026-12-25. "Not documented" means that the page read does not mention it, not that the tool cannot do it.

| Tool | What its page says | Defect detection |
| - | - | - |
| [claude-real-video](https://github.com/HUANGCHIHHUNGLeo/claude-real-video) 2.1.0, MIT | Samples frames by "scene-change detection + density floor" (at least one frame a second by default), drops near-duplicates, transcribes locally, has an MCP server | Not documented |
| [watch-video](https://github.com/marwanm7moud/watch-video) 0.3.0, MIT | A timestamped transcript plus scene-selected keyframes, through an MCP server and a skill | Not documented |
| [Telestream Vidchecker](https://www.telestream.net/vidchecker/overview.htm), commercial | Automatic checks including dropouts and black frames, with "automatic audio and video correction, as an additional option" | Yes; judging intent and MCP are not documented on that page |

Sampling and dropping near-duplicates can miss a fault that lasts one frame and can hide a freeze (*derived*).

QCTools: version 1.4.1 is listed by [MediaArea](https://mediaarea.net/QCTools).

### Photosensitive flashing
**WCAG 2.2, criterion 2.3.1, Level A** ([specification](https://www.w3.org/TR/WCAG22/#three-flashes-or-below-threshold)). Content passes if it flashes no more than three times in any one-second period, or stays below the general and red flash thresholds.

- **General flash:** a pair of opposing changes in relative luminance of 10% or more of the maximum, where the darker image is below 0.80.
- **Red flash:** a pair of opposing transitions involving a saturated red. Working definition: one state has R/(R+G+B) of at least 0.8, and the states differ by more than 0.2 in the CIE 1976 UCS chromaticity diagram.
- **Area:** concurrent flashes covering no more than 25% of any 10-degree visual field pass. For general web content, a 341x256 px rectangle at 1024x768 is a good estimate of that field.
- **Exception:** fine balanced patterns, such as white noise or a checkerboard with squares under 0.1 degree.
- A flash is **two** opposing transitions, so three flashes are six transitions.

**ITU-R BT.1702** ([recommendation page](https://www.itu.int/rec/R-REC-BT.1702/en)). The latest edition found is BT.1702-3 (November 2023).

- The ITU site refused automated access, so the text was not read directly. The points below come from search-result extracts of older editions.
- A flash is a pair of opposing luminance changes, and saturated-red transitions are treated separately (BT.1702-2). The 2005 edition flags more than three flashes in one second when they cover more than a quarter of the screen.
- **Not verified:** the exact cd/m² limits and anything specific to BT.1702-3. Do not claim BT.1702 compliance from these notes.
