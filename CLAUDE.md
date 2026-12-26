# claudeplay

Windows tray app exposing local stdio MCP servers as one claude.ai connector. [docs/](docs/README.md) describes how it works now; update it when behaviour changes, and keep real hostnames and ids out of it. Settled decisions (one gateway and endpoint, GitHub OAuth via FastMCP's proxy with a numeric-id allow-list, Cloudflare Tunnel on the user's own domain, runs at logon, uv tool, pystray, two YAML files in `~/.claudeplay` with logs in `%LOCALAPPDATA%\claudeplay\logs`, backend text passed through by default) are not up for re-litigation.

Two goals pull in the same direction: a claudeplay that anyone can run over their own MCP servers, and the author's own config and install. So the code holds no knowledge of any particular server: anything about obsidian, pinboard or windows lives in `toolkit.yaml` or in the backend's repo.

## Structure

```
src/claudeplay/
  config.py      config.yaml: pydantic validation (unknown keys are errors), in-place edits (ruamel.yaml round trip), masked describe, paths (home_dir, logs_dir)
  gateway.py     fastmcp gateway: one FastMCPProxy provider per server, probe + toolkit check, status board
  toolkit.py     toolkit.yaml: loader and validation, Entry, Catalog transform (passthrough by default), instructions assembly
  tasks.py       task: true tools: the in-memory tasks extension, the Background tool that runs them, the progress relay
  guides.py      the guides folder: markdown files with a yaml description block, and the read_guide tool
  clock.py       get_current_timestamp, the date and time on this machine
  auth.py        OAuthProxy fronting github, AllowListVerifier, encrypted token store
  supervisor.py  runs the gateway and the cloudflared tunnel as child processes; state from status.json
  tray.py        pystray menu and icon
  viewer.py      read-only tk text window, its own process (text over stdin), for Show instructions
  autostart.py   Startup-folder shortcut
  winutil.py     mutex, port owner, clipboard, kill-on-close job, the instructions pipe to the gateway
  audit.py       audit.log: a json line per http request (HttpLog, outermost asgi) and per mcp message (McpLog), with caller and source ip
  logs.py        rotating file logging: claudeplay.log and audit.log for the gateway, tray.log for the tray
  cli.py         argparse subcommands
tests/           pytest; tests/fake_*.py are stdio backends on tests/stdio_mcp.py, a stdlib-only mcp server that starts fast
config.example.yaml, toolkit.example.yaml    the starter setup, which must work as copied (docs/quickstart.md)
examples/personal/                           the author's setup, with guides (tests parse all of these)
```

## Commands

```bash
uv run --extra test python -m pytest     # about a minute and a half: tests spawn real gateways and backends
uv run python -m claudeplay check
```

Commit messages are single-line lowercase.

## The toolkit

Claude sees only what `toolkit.yaml` exposes, plus claudeplay's own tools, listed first: `read_guide`, only when `guides/` (next to `toolkit.yaml`) holds guides, its `name` an enum of the guides found at startup and its file reread on every call; and `get_current_timestamp`, always. The clock is claudeplay's because every server that deals with dates needs "now", and the toolkit shouldn't depend on one backend (obsidian's `get_todays_date`) offering it; its description stays short so it doesn't compete with a backend's own date tool when that backend's text names it. Both names are reserved (`toolkit.BUILTIN_NAMES`). A listed tool passes through as its backend defines it, server instructions included (read in the probe and set on the gateway after it, since they're unknown when it is built), and `toolkit.yaml` changes only what it sets: [docs/toolkit.md](docs/toolkit.md) has the fields and the order tools are listed in. To add a tool, list it; put real logic in the backend repo, not here, and don't rename tools of a backend whose own text names them. `claudeplay serve --raw` exposes every backend tool for debugging.

Both files are strict: unknown keys fail, and errors name the file and key path, never a value. The probe marks a server `failed` when `toolkit.yaml` names a tool or argument it doesn't have.

## Gotchas learned the hard way

- **`mode='legacy'` is required** on every `ProxyClient`/`Client` that talks to a backend. fastmcp 4 defaults to a `server/discover` handshake that the mcp 1.x backends reject, and the proxy then lists zero tools silently. The front connection is the modern protocol, which tasks need.
- **Proxies refuse tasks** (every proxied tool is `forbidden`), so a `task: true` tool is the gateway's own `tasks.Background`, forwarding to the presented proxied tool. The task worker registers task tools at startup, before backends list theirs, which is why `Gateway.get_tasks` adds them rather than the transform. fastmcp's progress relay can't reach a task from the backend client's receive loop, so the client factory binds `tasks.progress_relay()` when it builds a client inside one.
- **A task past docket's redelivery timeout** (`tasks.REDELIVERY`) is run again unless the worker renews its lease; docket does, and `test_a_run_longer_than_the_redelivery_timeout_runs_once` fails (the backend runs several times) if an upgrade stops it. The tool-call middleware only sees the call that creates a task, so `Background.run` logs the run's end (`task tool=...`, and a `task` audit line).
- **Mount per server** with `add_provider(proxy, namespace=name)`. A multi-server `mcpServers` config only prefixes tools when there is more than one server. Tools are `<server>_<tool>` inside the gateway; the toolkit strips the prefix for Claude.
- The proxy **swallows backend startup errors** and lists nothing, so the probe treats zero tools as failed.
- **uv venv `python.exe` is a launcher**: the pid from `Popen` is not the interpreter's pid. The supervisor matches status files by `CLAUDEPLAY_RUN_ID`, not pid, and stops with `taskkill /T`.
- Python text-mode writes on Windows produce CRLF. The repo is LF; use the Write/Edit tools or `newline=''`.
- **Config edits** use ruamel.yaml in round-trip mode. It pins a trailing comment to its column, so `set_enabled` shifts the comment when the value's length changes, keeping a toggle byte-for-byte.
- **Quiet errors:** yaml syntax errors and pydantic errors are reported without the text or values (a duplicate-key message would quote both), and `check_backend` problems name tools and arguments only.
- **cloudflared runs by tunnel id** with `--credentials-file`, which needs no `cert.pem`; its output goes to `cloudflared.log` through our own file handle, rotated at tunnel start.
- `uvicorn.access` is disabled because it would log OAuth callback query strings; `audit.HttpLog` logs the path only, never a query string or an http body.
- **One process per log file.** Windows refuses to rename a file another process has open, and the standard rotating handler then drops every later line. The tray has its own `tray.log`, and `logs.RotatingLog` keeps writing to the full file until the rename works.
- **The tray discards the gateway's stderr**, so `cmd_serve` logs whatever stops it from starting. `config.check_sign_in` is the one place that decides whether the gateway may serve; serve, the tray and `check` all use it.
- **The audit log has tool arguments** (and every mcp message's params), so it can hold journal text and shell commands: values under secret-looking keys are redacted and long strings cut (`audit.scrub`). The caller's ip is `cf-connecting-ip`, trusted only from loopback. `HttpLog` is added in `Gateway.http_app` so it wraps fastmcp's host check and sign-in, and `McpLog` is the first fastmcp middleware so it sees calls the allow-list refuses.
- Never log results, tokens or env values, and no arguments outside `audit.log`. Error messages name the key, not its value. Don't print config files, the oauth store or the tunnel credentials.
- pystray inspects callback arity: no default-arg lambdas in menu items.
- **Instructions reach the tray over a pipe**, never a file: the supervisor passes only the write handle (`handle_list`, number in `CLAUDEPLAY_INSTRUCTIONS_HANDLE`), and the gateway pops the variable and makes the handle uninheritable before backends start, or a backend would hold the pipe open past the gateway. It survives the venv launcher (a test covers it). The gateway's endpoint can't serve them: it needs sign-in, and tunnel traffic is also from localhost.
- **Smart App Control must be off.** Everything uv installs (launchers, interpreters, `.pyd` extensions) is unsigned, so it runs only on reputation, which changes without warning; it has no per-app exceptions. Don't work around it with `python -c`/`pythonw -m` launches: run the installed `.exe` entry points. A silent failure to start shows in the `Microsoft-Windows-CodeIntegrity/Operational` event log.
- When patching files from shell scripts, backslash escapes get mangled by the tool layer; use the Edit/Write tools for anything with `\n` in it.

## Conventions

Same as obsidian-mcp: lowercase comments and log messages, `''' docstrings '''`, single quotes, type hints.
