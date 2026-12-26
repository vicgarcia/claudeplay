# claudeplay

Use the MCP servers on your Windows PC from Claude on your phone.

claudeplay is a system-tray app. Point it at any local stdio MCP servers (notes, tasks, bookmarks, files, a shell) and they appear in Claude as one custom connector, behind GitHub sign-in and a Cloudflare Tunnel.

![How claudeplay fits together: Claude on your phone goes through claude.ai and Cloudflare, down a tunnel to the gateway on your Windows PC, which checks your GitHub sign-in and calls your local MCP servers over stdio; the tray app starts and watches the gateway and the tunnel](docs/images/architecture.png)

With a notes server connected, for example, you can be out for a walk and say:

> **You:** What did I decide about the garden project last week?
>
> **Claude:** *(searches your journal on the PC at home)* On Thursday you settled on raised beds along the south fence, and noted that you still need to price the timber.
>
> **You:** Add a note that I found a supplier.

The tray icon shows the state of everything at a glance:

![The tray icon in grey, amber, green, orange and red, for stopped, starting, running, degraded and crashed](docs/images/tray-states.png)

> [!WARNING]
> This puts whatever you expose on the public internet, behind a login. If you expose a shell or file tools, anyone who gets into your GitHub account can run commands on your PC. Read [Security](docs/security.md) before you connect a tunnel, and use two-factor authentication on GitHub.

## Is it for you?

It fits if you run MCP servers on a Windows 11 PC that stays on, you want them in Claude's phone, web and desktop apps, and you have a domain you can put on Cloudflare (the free plan is enough). It's built for one person's own data.

It doesn't fit if you need several users, macOS or Linux, or tools that drive the screen. Smart App Control has to be off, because it blocks the unsigned programs uv installs. [Overview](docs/overview.md) has the full list of limits.

## Get started

- **[Quick start](docs/quickstart.md)**: a gateway with one small server, on your own machine only. A few minutes, with no accounts or domain.
- **[Setup](docs/setup.md)**: the full thing, from your phone. An hour or so, plus the wait for DNS.

## What you configure

Everything is in `~/.claudeplay`:

- **`config.yaml`**: how the gateway runs, who may sign in, which tunnel to use, and how to start each MCP server, with its secrets.
- **`toolkit.yaml`**: which of each server's tools Claude sees. A tool passes through exactly as its server describes it, and tools you don't expose can't be called.
- **`guides/`**, optional: markdown files saying how you want particular tasks done, which Claude reads only when a task needs one.

[examples/personal](examples/personal) is the author's own setup.

## Documentation

[Quick start](docs/quickstart.md) · [Setup](docs/setup.md) · [Operations](docs/operations.md) · [Toolkit](docs/toolkit.md) · [Guides](docs/guides.md) · [Security](docs/security.md) · [Architecture](docs/architecture.md) · [Contributing](CONTRIBUTING.md) · [Changelog](CHANGELOG.md)

claudeplay is an independent project, not made or endorsed by Anthropic.
