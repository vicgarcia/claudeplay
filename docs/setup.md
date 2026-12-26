# Setup

This goes from nothing to a connector you can use from your phone. Allow an hour or so, plus however long your DNS change takes. To see claudeplay work first, without a domain or accounts, do the [quick start](quickstart.md), then come back: steps 1 and 2 will be done.

**You need:**

- Windows 11 with Smart App Control turned off (Windows Security, App & browser control). It blocks the unsigned programs uv installs, and has no way to allow just these
- [uv](https://docs.astral.sh/uv/), and [Git](https://git-scm.com/downloads/win), which uv uses to install from GitHub
- a domain you can move to Cloudflare (the free plan is enough)
- a GitHub account
- a Claude plan that allows custom connectors

Do the steps in order, because the hostname you pick in step 3 is used in steps 4 and 5.

## 1. Install claudeplay and the backends

Install claudeplay as a uv tool, from GitHub. This installs the latest `main`; to stay on one release, add its tag, as in `claudeplay@<tag>`:

```powershell
uv tool install git+https://github.com/vicgarcia/claudeplay
```

If `claudeplay` isn't found afterwards, run `uv tool update-shell` and open a new terminal.

Then install whichever MCP servers you want to use, in whatever way they're distributed. The author's, for example:

```powershell
uv tool install git+https://github.com/vicgarcia/obsidian-mcp
uv tool install git+https://github.com/vicgarcia/pinboard-mcp
```

Each puts its command in `~/.local/bin`: `claudeplay.exe`, `claudeplay-tray.exe`, `obsidian-mcp.exe` and so on. `config.yaml` runs the servers by those paths. A server that runs through `uvx`, such as the example's mcp-server-time, needs no install, and the config can pin its version. [Upgrading](operations.md#upgrading) covers updates.

Then install cloudflared:

```powershell
winget install --id Cloudflare.cloudflared --exact
```

Windows shows an admin prompt for this, which can hide behind other windows. If the install seems stuck, look for it on the taskbar. Open a new terminal afterwards so `cloudflared` is on your PATH.

## 2. Create the two files

Make the folder `~/.claudeplay` (`CLAUDEPLAY_HOME` changes it) and copy in two files from the repo:

- [config.example.yaml](../config.example.yaml) as `config.yaml`: settings, sign-in, the tunnel, and how to start each server. As it stands it runs one small server on this machine only, with no sign-in; the steps below fill in the rest. It holds secrets once filled in.
- [toolkit.example.yaml](../toolkit.example.yaml) as `toolkit.yaml`: which of your servers' tools Claude sees ([how to write it](toolkit.md)). It holds no secrets, but ids in it are specific to your account.

[examples/personal](../examples/personal) has the author's versions of both, for a notes vault, bookmarks and a shell, and a `guides` folder of [guides](guides.md), which tell Claude how you want particular tasks done.

These stay outside the repo. Don't commit or paste `config.yaml`. To check both files at any time, with secrets masked and anything missing listed at the end:

```powershell
claudeplay check
```

## 3. Move your domain to Cloudflare and pick a hostname

1. In the Cloudflare dashboard, choose **Add a domain**, enter your domain and pick the Free plan.
2. Review the DNS records it imports. Keep any you still use, such as mail. Moving a domain with records you need but Cloudflare missed will break them.
3. Cloudflare shows two nameservers. Set them at your registrar. On Namecheap, that's **Domain List → Manage → Nameservers → Custom DNS**, and you must click the green checkmark to save.
4. Wait for Cloudflare to mark the domain **Active**, which can take from minutes to hours.

An empty record list is fine. Cloudflare warns about it, but activation depends only on the nameservers.

Pick a hard-to-guess hostname, which keeps scanners away from your login page:

```powershell
'cp-' + (New-Guid).ToString('N').Substring(0, 12)
```

Your hostname is that label under your domain, such as `cp-1a2b3c4d5e6f.example.net`. This guide calls it `<hostname>`.

## 4. Create the GitHub OAuth App

Go to [github.com/settings/applications/new](https://github.com/settings/applications/new):

| Field | Value |
|---|---|
| Application name | `claudeplay` |
| Homepage URL | `https://<hostname>` |
| Authorization callback URL | `https://<hostname>/auth/callback` |
| Enable Device Flow | off |
| Expire user tokens | off |

Register it and generate a client secret. GitHub shows the secret only once.

Find your numeric user id at `https://api.github.com/users/<your-login>`, in the `id` field. The allow-list matches this number, not your login name.

In `config.yaml`, delete the `insecure_no_auth` line and uncomment the `auth` section. Fill it in, pasting the secret straight into the file:

```yaml
auth:
  client_id: '<client id>'
  client_secret: '<client secret>'
  allowed_user_ids: [<your numeric id>]
```

Leave out `jwt_signing_key`. It's generated and saved on the first run.

## 5. Create the tunnel

```powershell
cloudflared tunnel login
cloudflared tunnel create claudeplay
cloudflared tunnel route dns claudeplay <hostname>
```

`login` opens a browser, where you pick your domain. These commands save a certificate and the tunnel's credentials in `~/.cloudflared`. Copy the tunnel's credentials file, `<tunnel-id>.json`, into `~/.claudeplay/cloudflared`. That's the only file claudeplay needs: it runs the tunnel by its id, which doesn't use the certificate. The certificate (`cert.pem`) is needed only for admin commands such as `tunnel create`, so keep it where it is, or copy it too if you want everything in one place.

Set these in `config.yaml`:

```yaml
gateway:
  public_base_url: https://<hostname>

tunnel:
  name: claudeplay
```

Make sure `insecure_no_auth` is not set. The gateway refuses to run without sign-in while a tunnel is enabled.

## 6. Configure your servers

Under `servers:` in `config.yaml`, give each server its `command`, `args` and `env`, and set `enabled: true` on the ones you want. Then, in `toolkit.yaml`, say which of their tools Claude should see (`expose_all: true`, or a list). A server with nothing listed in `toolkit.yaml` exposes nothing.

For the servers in the [personal example](../examples/personal):

| Server | What it needs |
|---|---|
| obsidian | `--vault` path in `args`. "Today" follows the laptop's time zone. Set `TZ` only to override that |
| pinboard | `PINBOARD_TOKEN`, from pinboard.in → Settings → Password, as `username:TOKEN`. It checks the token at startup and exits if it's wrong |
| windows | the path to `uvx.exe`. Keep `ANONYMIZED_TELEMETRY: 'false'`, because telemetry is on otherwise |

Each server's `env` values go only to that server's process, and nothing secret appears on a command line.

> **Before enabling windows:** it gives whoever signs in a shell and full file access on the laptop. Read [Security](security.md) first.

## 7. Start it

```powershell
claudeplay check
claudeplay install
```

`check` should end with `no problems found`. `install` adds a shortcut that starts the tray at logon. To start it now, double-click `claudeplay` in your Startup folder (`shell:startup` in the Run dialog). A sparkle icon appears in the system tray, and it turns green once everything is up.

Check it:

```powershell
claudeplay status
curl.exe -i -X POST https://<hostname>/mcp
```

The status should list your servers as `ok`. The `curl` should return **401 Unauthorized**, which means the tunnel works and sign-in is being enforced. The first start of windows can report a timeout while `uvx` downloads its packages. If so, choose **Restart** in the tray.

## 8. Connect Claude

1. In claude.ai, go to **Settings → Connectors → Add custom connector**.
2. Enter `https://<hostname>/mcp`. **Copy connector URL** in the tray gives you this.
3. Click **Connect** and sign in with GitHub.
4. On your phone, open the Claude app and ask "what's today's date?". The answer should come from a claudeplay tool.

Connectors are tied to your account, so it should also appear in the iPhone app and Claude Desktop.
