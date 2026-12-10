# Contributing

The codebase is kept small so a security reviewer can read all of it. Changes that add features,
dependencies or config options need a reason; see the invariants in [CLAUDE.md](CLAUDE.md).

## Before a larger change

Open an issue first and describe what you want to change. Small fixes (typos, a failing test, a doc
error) can go straight to a pull request.

## Set up and check

You need [uv](https://docs.astral.sh/uv/). Run these in `app/`:

```sh
uv sync
uv run pytest                               # offline unit tests
uv run ruff check . && uv run ruff format --check . && uv run pyright
```

`uv run pytest -m slow` adds the real-model smoke test and needs the models
(`uv run python -m transcribe_offline.setup`, about 3 GB). CI runs the same checks plus bandit, zizmor
and pip-audit. Commit messages follow [Conventional Commits](https://www.conventionalcommits.org/).

Security problems: see [SECURITY.md](SECURITY.md) rather than opening a public issue with details.
