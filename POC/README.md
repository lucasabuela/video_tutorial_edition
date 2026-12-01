# POC

The editing workflow is described in `CLAUDE.md`.

## Installation

For macOS, Linux or Windows x64. Install uv, Node.js 22.20+ and
[pixi](https://pixi.sh), then open a new terminal (PowerShell on Windows):

```bash
# macOS / Linux
curl -fsSL https://pixi.sh/install.sh | sh

# Windows
winget install prefix-dev.pixi
```

The commands below are the same on all systems.

### FFmpeg and whisper.cpp

The `gpl` FFmpeg build includes `libx264`, which Kinocut needs. whisper.cpp runs OpenAI's Whisper model
locally (574 MB download).

```bash
pixi global install "ffmpeg=9.1.*=gpl*" whisper.cpp
uvx --from huggingface_hub hf download ggerganov/whisper.cpp ggml-large-v3-turbo-q5_0.bin --local-dir "$HOME/.cache/whisper.cpp"
```

### Kinocut MCP server

```bash
# Download Kinocut and check that it runs
pixi exec --spec "ffmpeg=9.1.*=gpl*" --spec uv uvx --from kinocut==2.2.0 kino doctor

# Claude Code
claude mcp add --scope user kinocut -- pixi exec --spec "ffmpeg=9.1.*=gpl*" --spec uv uvx --from kinocut==2.2.0 kino --mcp
```

For other agents, add a stdio MCP server in the agent's settings, using the command after `--`
(without the quotes).

### agent-video-editor skill

```bash
# Claude Code
npx skills add kmilo93sd/agent-video-editor --skill editing-videos --agent claude-code --global

# Agents that read ~/.agents/skills/
npx skills add kmilo93sd/agent-video-editor --skill editing-videos --agent universal --global
```

Restart your agent after installing.
