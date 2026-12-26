# Changelog

## Unreleased

The first release will be 0.1.0.

- A tray app that runs local stdio MCP servers behind one endpoint, with a Cloudflare Tunnel and GitHub sign-in limited to an allow-list.
- `toolkit.yaml` picks which tools Claude sees, and can rename, describe and adjust them.
- Guides: markdown instructions Claude reads when a task needs them.
- Background tasks for tools that outlast Claude's time limit.
- An audit log of every request, with the caller and the tool arguments.
- `claudeplay check` finds missing programs, unfinished sign-in and missing tunnel credentials.
