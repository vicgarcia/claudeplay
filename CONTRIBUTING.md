# Contributing

Bug reports and pull requests are welcome. For anything larger than a fix, open an issue first, so we can agree on the approach.

## Reporting a bug

Say what you did, what you expected and what happened, and include your Windows version and the output of `claudeplay status`. The relevant lines of `claudeplay.log` or `tray.log` help too.

Read anything before you post it. `claudeplay check` masks secrets it can recognize, but shows your hostname, paths and GitHub id. **Never post `audit.log`, `config.yaml` or anything from `~/.claudeplay`**: they hold private data and credentials.

If you've found a way past the sign-in or the allow-list, don't open a public issue. Email the address in [pyproject.toml](pyproject.toml).

## Working on the code

You need Windows, [uv](https://docs.astral.sh/uv/) and Git.

```powershell
git clone https://github.com/vicgarcia/claudeplay
cd claudeplay
uv run --extra test python -m pytest                # about a minute and a half: many tests start real gateways
uv run python -m claudeplay --config test/config.yaml serve --console
```

[Testing without the public endpoint](docs/operations.md#testing-without-the-public-endpoint) has a `test/config.yaml` to use. To run the tray from your checkout, use `uv tool install --force --editable .`. Code changes then need only a restart, and dependency changes need that command again.

[Architecture](docs/architecture.md) explains how the parts fit together, and [CLAUDE.md](CLAUDE.md) lists the pitfalls that have already cost someone an afternoon.

- **No knowledge of any particular server.** Anything specific to one belongs in `toolkit.yaml` or in that server's own repo.
- **Never log** results, tokens or config values. Tool arguments go only in `audit.log`.
- **Update the docs** in the same pull request as the behaviour, and add a line to [CHANGELOG.md](CHANGELOG.md).
- **Style:** single quotes, type hints, lowercase comments and log messages, `''' docstrings '''`, and single-line lowercase commit messages.
