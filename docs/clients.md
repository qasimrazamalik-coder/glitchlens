# Use GlitchLens in your AI tool

GlitchLens is a local MCP server that speaks over standard input and output, plus skills that tell an agent how to use it. The server command is the same everywhere:

```shell
uvx --from "glitchlens[web,apps] @ git+https://github.com/qasimrazamalik-coder/glitchlens@v0.2.1" glitchlens mcp
```

Leave out `[web,apps]` if you only check videos; the download is then smaller. Website checks use Chrome or Edge if one is installed. To find short flashes, Playwright needs its own small copy of FFmpeg. If a browser or that copy is missing, the answer names the exact command that installs it.

| Tool | How | Tested? |
|---|---|---|
| Claude Code | the plugin: `claude plugin install glitchlens --marketplace qasimrazamalik-coder/glitchlens` | The plugin passes `claude plugin validate`; the server was driven by an MCP client |
| Claude Desktop | JSON below, in `claude_desktop_config.json` | No |
| Codex (OpenAI) | TOML below, in `~/.codex/config.toml` | No |
| Gemini CLI | JSON below, in `~/.gemini/settings.json` | No |
| Cursor | JSON below, in `.cursor/mcp.json` | No |
| ChatGPT in a browser | not possible: it reaches only servers on the internet, and GlitchLens runs on your computer on purpose. Use Codex | |
| Any agent with a shell | `glitchlens scan`, `site` and `app` | Yes |

JSON:

```json
{
  "mcpServers": {
    "glitchlens": {
      "command": "uvx",
      "args": ["--from", "glitchlens[web,apps] @ git+https://github.com/qasimrazamalik-coder/glitchlens@v0.2.1", "glitchlens", "mcp"]
    }
  }
}
```

Codex:

```toml
[mcp_servers.glitchlens]
command = "uvx"
args = ["--from", "glitchlens[web,apps] @ git+https://github.com/qasimrazamalik-coder/glitchlens@v0.2.1", "glitchlens", "mcp"]
startup_timeout_sec = 120
tool_timeout_sec = 600
```

## Skills

[`skills/check-video`](../skills/check-video/SKILL.md) and [`skills/check-screen`](../skills/check-screen/SKILL.md) follow the [Agent Skills](https://agentskills.io) format. The Claude Code plugin brings them along, with three helper agents. For another tool, copy the folders into its skill folder.

## SeaDive

[SeaDive](https://github.com/qasimrazamalik-coder/seadive) is a separate program that can press things in desktop apps. If `seadive` is on the path, `check_app` can use it for simple steps such as `click Settings`. GlitchLens starts it in its `balanced` mode, in which SeaDive asks you before risky actions, and as a dry run unless `drive` is set. This link was tested with a stand-in for SeaDive, not yet with the real program.
