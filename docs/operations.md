# Operations

## The tray

The sparkle icon's colour shows the state of everything at a glance:

![The tray icon in grey, amber, green, orange and red, for stopped, starting, running, degraded and crashed](images/tray-states.png)

| Colour | State | Meaning |
|---|---|---|
| Grey | stopped | Nothing is running |
| Amber | starting | The gateway is checking its servers |
| Green | running | Everything enabled is up |
| Orange | degraded | The gateway is up, but a server failed or the tunnel is down |
| Red | crashed | The gateway exited unexpectedly. `claudeplay.log` says why. It does not restart by itself; choose **Start** |

| Menu item | What it does |
|---|---|
| **Start / Stop / Restart** | Controls the gateway and tunnel together. **Stop** takes the connector offline immediately, and the tray stays open |
| **Servers** | Turns a server on or off. Saves to `config.yaml` (only that value changes) and restarts the gateway |
| **Copy connector URL** | Copies the address to give Claude |
| **Open config folder** | Opens `~/.claudeplay`, with `config.yaml` and `toolkit.yaml` |
| **Open logs folder** | Opens `%LOCALAPPDATA%\claudeplay\logs` |
| **Show instructions** | Shows the server instructions the running gateway gives Claude, in a read-only window you can select and copy from. Each server's part arrives once it has started, so the title says when some are still starting. Nothing is saved to disk |
| **Quit** | Stops everything and closes the tray |

If the tunnel dies, the tray retries every 15 seconds and shows orange until it's back.

## Commands

Run these as `claudeplay <command>`.

| Command | What it does |
|---|---|
| `tray` | Runs the tray app, which starts the gateway. `--no-start` leaves it stopped |
| `serve` | Runs only the gateway, in the foreground, with no tunnel. `--console` also logs to the terminal, `--raw` exposes every backend tool |
| `status` | Shows the gateway's last status report |
| `check` | Validates `config.yaml` and `toolkit.yaml`, shows the config with secrets masked, counts the tools listed for each server, and lists what would stop it from working: unfinished sign-in settings, a program that isn't there, missing tunnel credentials. Exits with 1 if it finds any |
| `install` / `uninstall` | Adds or removes the shortcut that starts the tray at logon |
| `genkey` | Prints a random signing key |

`--config <path>` goes before the command and points at a `config.yaml`, as in `claudeplay --config test.yaml serve`. `toolkit.yaml` is always read from the same folder as the config.

## Applying changes

| You changed | Do this |
|---|---|
| A server's `args` or `env`, or `auth` | **Restart** in the tray |
| `toolkit.yaml` | **Restart** in the tray, then reconnect the connector or start a new chat, so Claude re-reads the tool list |
| Added, removed or renamed a guide, or changed a guide's description | **Restart** in the tray, then start a new chat. A guide's text alone needs nothing: it's read on every call |
| `tunnel`, `port`, or added a new server under `servers:` | **Quit** and start the tray again, because it reads these when it launches |
| claudeplay itself | [Upgrade](#upgrading) |

## Upgrading

Choose **Quit** in the tray first, because Windows can't replace a program that's running. Then:

```powershell
uv tool upgrade claudeplay
claudeplay check
```

Start the tray again from your Startup folder. The [changelog](../CHANGELOG.md) says what changed.

`upgrade` follows whatever you installed. If you installed a tag, it stays on that tag, so install the new one instead: `uv tool install --force git+https://github.com/vicgarcia/claudeplay@<tag>`. `uv tool upgrade --all` also upgrades the servers you installed with uv. If one renamed a tool that `toolkit.yaml` lists, it shows as failed, with the tool named.

## Files

Configuration and credentials are in `~/.claudeplay`, and `CLAUDEPLAY_HOME` overrides that location. Logs are kept apart, in `%LOCALAPPDATA%\claudeplay\logs`, and `CLAUDEPLAY_LOGS` overrides that.

| Path | Contents |
|---|---|
| `~/.claudeplay/config.yaml` | Settings and secrets |
| `~/.claudeplay/toolkit.yaml` | Which tools Claude sees, and the text added to them |
| `~/.claudeplay/guides/` | Guides, one markdown file each, read by Claude on demand ([how](guides.md)) |
| `~/.claudeplay/status.json` | The gateway's current state, read by the tray |
| `~/.claudeplay/oauth/` | Encrypted client registrations and tokens |
| `~/.claudeplay/cloudflared/` | The tunnel's credentials file, `<tunnel-id>.json` (and `cert.pem` if you copied it) |
| `logs\claudeplay.log` | Gateway log, including why it couldn't start. Rotated at 1 MB with 5 kept |
| `logs\tray.log` | Tray log: starting and stopping the gateway and tunnel. Rotated the same way |
| `logs\audit.log` | One JSON line per HTTP request and MCP message: who, from where, and the arguments. Rotated at 10 MB with 10 kept |
| `logs\cloudflared.log` | Tunnel log, including its errors. Moved to `.log.1` at tunnel start once over 500 KB |

Windows can't rotate a log that another program has open, so a log held open grows past its limit until it's released. No lines are lost.

`claudeplay.log` has one line per tool call, with its name, duration and outcome. `audit.log` has the details: see [the audit log](#the-audit-log). A call that becomes a [background task](toolkit.md#long-running-tools) answers at once, so it's logged twice: `tool=<name>` with a few milliseconds when the task is created, then `task tool=<name>` with the run's real duration and outcome (`ok`, `error` or `cancelled`) when it ends.

## The audit log

`logs\audit.log` has one JSON object per line, so you can search it with PowerShell's `ConvertFrom-Json` or `jq`. Each line has `ts` (UTC) and `event`:

| `event` | Written for | Main fields |
|---|---|---|
| `http` | Every HTTP request, including ones refused for a bad host or a missing token | `method`, `path` (never the query string), `status`, `ms` |
| `mcp` | Every MCP message: `initialize`, `tools/list`, `tools/call`, task polls and notifications | `method`, `tool` and `arguments` for a tool call, `params` for the rest, `client`, `result` (`ok` or `error`), `ms` |
| `auth` | A signed-in GitHub account that isn't on the allow-list | `result`, `reason` |
| `task` | The end of a background task's run | `tool`, `result`, `ms` |

Every line also says where the request came from, when that's known:

| Field | Meaning |
|---|---|
| `ip` | The caller's address. Through the tunnel it's Cloudflare's `CF-Connecting-IP`. A request made straight to the port has `via: direct` and the connecting address |
| `country`, `ray` | Cloudflare's country code and request id. Give the ray id to Cloudflare support, or look it up in the dashboard |
| `user`, `login` | The GitHub numeric id and login of the token, for requests that are signed in |
| `session`, `host`, `ua` | The MCP session id, the Host header, and the user agent |

Arguments are logged as sent, except that values under keys such as `token`, `password`, `accessToken` or `private_key` are replaced by `[redacted]`, and strings over 4096 characters are cut short. Results, response bodies, HTTP bodies, query strings and tokens are never logged.

### Looking for access that isn't yours

Claude's tool calls come from Anthropic's servers, so their `ip` is Anthropic's, not yours, and their `user` is your GitHub id. Things worth a look:

```powershell
$log = Get-Content "$env:LOCALAPPDATA\claudeplay\logs\audit.log" | ConvertFrom-Json
# refused requests, by address
$log | Where-Object { $_.event -eq 'http' -and $_.status -ge 400 } | Group-Object ip | Sort-Object Count -Descending
# every account that tried to sign in but isn't allowed
$log | Where-Object event -eq 'auth'
# every tool call, with who and where
$log | Where-Object tool | Select-Object ts, ip, login, tool, result
```

A few 401s from Anthropic's addresses are normal: Claude connects without a token first, to find the sign-in page. Probes for paths such as `/.env` or `/wp-login.php` are scanners. They're harmless, but they mean your hostname has been found.

## Replacing a secret

| Secret | Where to change it | Then |
|---|---|---|
| GitHub client secret | Generate a new one on the OAuth App's page, put it in `config.yaml`, and delete the old one | **Restart** |
| Pinboard token | Reset at pinboard.in → Settings → Password, and put it in `config.yaml` | **Restart** |
| `jwt_signing_key` | Remove the line from `config.yaml`; a new one is generated | **Restart**, then sign in to the connector again |

## Troubleshooting

### Claude says the connector is unavailable

Work from the laptop outward:

1. Is the laptop awake and the icon green? `claudeplay status` shows why if it isn't.
2. Does `curl.exe -i -X POST https://<hostname>/mcp` return 401?

| Result | Meaning |
|---|---|
| 401 | The laptop side is fine. Reconnect the connector in claude.ai |
| 530 or 1033 | Cloudflare can't reach the tunnel. Check `logs\cloudflared.log`. A few of these right after a start are normal |
| 502 | The tunnel is up but the gateway isn't. Check `logs\claudeplay.log` |
| 421 | The Host header isn't allowed. `public_base_url` doesn't match the hostname you're using |

### A server shows `failed to start`

Run `claudeplay check`, then look in `logs\claudeplay.log`. The error shows only the exception type, because messages can contain command lines.

- **TimeoutError:** the server took more than 120 seconds to start, usually while `uvx` downloads packages on its first run. Until then it shows as `starting`. **Restart** should fix it.
- **Exposed no tools:** it started and then failed. Run its command by hand to see the error. For pinboard, this usually means a bad token.
- **`toolkit.yaml: ...` naming a tool or argument:** the server started, but `toolkit.yaml` lists a tool it doesn't have, an argument a tool doesn't take, or an unlisted tool under a name already used. It usually means the server was upgraded and renamed something. Fix the name in `toolkit.yaml` and restart.

### Sign-in fails or I'm locked out

- **GitHub reports a redirect error:** the OAuth App's callback must be exactly `https://<hostname>/auth/callback`.
- **Sign-in works, then every request returns 401:** look for `rejected github user id` in the log, or an `auth` line in `audit.log`. Your account's numeric id isn't in `allowed_user_ids`.
- **Sign-in stopped working after a config change:** changing `jwt_signing_key` logs out every client, so connect again.

### The `claudeplay` or `claudeplay-tray` command silently does nothing

Smart App Control is probably back on. It blocks the unsigned programs uv installs, so claudeplay needs it off ([setup](setup.md)). To confirm, check the `Microsoft-Windows-CodeIntegrity/Operational` event log.

### Port 8765 is already in use

The tray names the process holding the port. It's often an earlier `claudeplay serve`. Stop that process, or change `port` in `config.yaml`.

### A tool doesn't appear in Claude

Check that its server is `ok` in `claudeplay status`, that `toolkit.yaml` lists it or sets `expose_all` for its server ([how](toolkit.md)), and that you've reconnected since the change. The tool counts in `status` are what the backend offers, not what Claude sees.

### Claude doesn't use a guide

Run `claudeplay check` to see whether the guide is `ok` or skipped, and why. If it's `ok`, restart and start a new chat, then reword its description with the words you used. [Guides](guides.md#troubleshooting) has more.

### A laptop file tool can't find a path

With the personal example's windows-mcp file tool (`pc_files`), use absolute paths. Relative ones resolve from the Desktop folder, not your home folder.

## Testing without the public endpoint

The live config has a tunnel, which rules out running without sign-in, so use a separate config file on another port:

```yaml
# test/config.yaml, with a toolkit.yaml next to it (expose_all: true for obsidian)
gateway:
  port: 8766
  insecure_no_auth: true

servers:
  obsidian:
    command: C:/Users/<you>/.local/bin/obsidian-mcp.exe
    args: [--vault, C:/path/to/vault]
```

```powershell
claudeplay --config test/config.yaml serve --console
npx @modelcontextprotocol/inspector --cli http://127.0.0.1:8766/mcp --transport http --method tools/list
```

Add `--raw` after `serve` to see every backend tool under its internal name, with no `toolkit.yaml` needed.

The inspector needs [Node.js](https://nodejs.org/). To run the tests, see [Contributing](../CONTRIBUTING.md).

## Removing claudeplay

Start with what's public, then clean up the laptop:

1. In claude.ai, go to **Settings → Connectors** and remove the connector.
2. Choose **Quit** in the tray.
3. Delete the tunnel: `cloudflared tunnel delete claudeplay`. Then delete its DNS record in the Cloudflare dashboard, which that command leaves behind.
4. Delete the OAuth App at [github.com/settings/developers](https://github.com/settings/developers).
5. Remove the logon shortcut and the program:

   ```powershell
   claudeplay uninstall
   uv tool uninstall claudeplay
   ```

6. Delete `~/.claudeplay`, which holds your settings and secrets, and `%LOCALAPPDATA%\claudeplay`, which holds the logs. Keep a copy of `toolkit.yaml` and `guides` if you might come back.

If you don't use them for anything else, also remove cloudflared (`winget uninstall --id Cloudflare.cloudflared`), its `~/.cloudflared` folder, and the MCP servers you installed. If you moved a domain to Cloudflare only for this, you can point its nameservers back at your registrar.
