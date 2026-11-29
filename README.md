# claudeplay

A Windows system-tray app that lets the Claude iPhone app, including voice mode, use the MCP servers you run on your own laptop. Whatever stdio MCP servers you point it at (notes, tasks, bookmarks, files, a shell) appear to Claude as one custom connector, behind GitHub sign-in and a Cloudflare Tunnel.

```
Claude on your phone -> claude.ai -> Cloudflare -> tunnel -> gateway on 127.0.0.1 -> your local MCP servers
```

Everything is set in `~/.claudeplay`:

- **`config.yaml`**: how the gateway runs, who may sign in, which tunnel to use, and how to start each MCP server, with its secrets.
- **`toolkit.yaml`**: which of each server's tools Claude sees. A tool passes through exactly as its server describes it, and tools you don't expose can't be called. [toolkit.example.yaml](toolkit.example.yaml) is the author's setup.
- **`guides/`**, optional: markdown files saying how you want particular tasks done, which Claude reads only when a task needs one.

claudeplay adds two tools of its own: `get_current_timestamp`, and `read_guide` when there are guides. The laptop has to be on, awake and online.

The [documentation](docs/README.md) covers [setup](docs/setup.md), day-to-day [operations](docs/operations.md), writing the [toolkit](docs/toolkit.md) and [guides](docs/guides.md), the [architecture](docs/architecture.md) and [security](docs/security.md).

## Quick reference

```powershell
uv tool install git+https://github.com/vicgarcia/claudeplay   # install
uv tool upgrade claudeplay                # update to the latest main
claudeplay check                          # validate both files; config shown with secrets masked
claudeplay status                         # show what's running
claudeplay install                        # start the tray at logon
```

For development, in the repo:

```powershell
uv run --extra test python -m pytest      # run the tests
uv run python -m claudeplay serve --raw   # run a gateway from this checkout
```
