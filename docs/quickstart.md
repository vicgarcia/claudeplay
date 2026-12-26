# Quick start

This runs claudeplay on your own machine with one small server, so you can see it work before setting up a domain, sign-in and a tunnel. Nothing is reachable from outside the machine.

**You need** Windows 11 with Smart App Control turned off ([why](setup.md)), [uv](https://docs.astral.sh/uv/), and [Git](https://git-scm.com/downloads/win), which uv uses to install from GitHub.

## 1. Install

```powershell
uv tool install git+https://github.com/vicgarcia/claudeplay
```

If `claudeplay` isn't found afterwards, run `uv tool update-shell` and open a new terminal.

## 2. Copy the two example files

```powershell
$from = 'https://raw.githubusercontent.com/vicgarcia/claudeplay/main'
mkdir ~/.claudeplay
curl.exe -o "$HOME/.claudeplay/config.yaml" "$from/config.example.yaml"
curl.exe -o "$HOME/.claudeplay/toolkit.yaml" "$from/toolkit.example.yaml"
claudeplay check
```

`check` should end with `no problems found`. The examples run [mcp-server-time](https://github.com/modelcontextprotocol/servers/tree/main/src/time), which tells the time in any time zone and needs no setup.

## 3. Run it

```powershell
claudeplay serve --console
```

Wait for `server time ok, 2 tools`. The first run takes longer, while `uvx` downloads the server.

## 4. Connect something to it

claude.ai can't reach your machine yet, so use a client that runs on it.

**Claude Code**, in another terminal:

```powershell
claude mcp add --transport http claudeplay http://localhost:8765/mcp
```

Start `claude` and ask "what time is it in Tokyo?".

**Claude Desktop** can't reach localhost through Connectors, so it needs a bridge, which needs [Node.js](https://nodejs.org/). Add this to `claude_desktop_config.json` and restart it:

```json
{
  "mcpServers": {
    "claudeplay": {
      "command": "cmd",
      "args": ["/c", "npx", "-y", "mcp-remote", "http://localhost:8765/mcp"]
    }
  }
}
```

## Next

- **Add your own servers:** [Adding a server](toolkit.md#adding-a-server).
- **Use it from your phone:** [Setup](setup.md). It carries on from the files you have now.

Press Ctrl+C to stop the gateway. If you added it to Claude Code, `claude mcp remove claudeplay` takes it out again.
