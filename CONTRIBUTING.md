# Contributing to facet-merge

facet-merge is an add-on for [Facet](https://github.com/ncoevoet/facet): a Python program (FastAPI) with an Angular page.
It follows Facet's code rules and tools.

## Set up

You need [uv](https://docs.astral.sh/uv/) and [Node.js](https://nodejs.org/) 24.15 or later (24.x). Fork the repository, then:

```bash
git clone https://github.com/<you>/facet-merge
cd facet-merge/client
npm ci
npm run build                # into src/facet_merge/web
cd ..
uv run facet-merge serve
```

[CLAUDE.md](CLAUDE.md) holds the project rules and the traps. Coding assistants find it through [AGENTS.md](AGENTS.md).

| Folder | What it holds |
|---|---|
| `src/facet_merge/` | The program: Facet's answers (`facet.py`, `sets.py`), paths (`places.py`), merging (`develop.py`, `merge.py`, `ghosts.py`, `save.py`), queue (`work.py`), web server (`server.py`), commands (`cli.py`) |
| `client/` | The page: Angular with signals, Material and Tailwind |
| `tests/` | Tests of the program. They draw their own small photos, so no photo library is needed |

## Tests

- **A new test must fail when your fix is removed.** Check it: take the fix out, see the test fail, put it back.
- Tests that merge need Hugin, enblend, enfuse and ExifTool. They are skipped when a program is missing;
  `NEED_HUGIN=1` makes that an error.

## Before you open a pull request

Run what CI runs:

```bash
uv run pytest
uv run ruff check .
uv run mypy

cd client
npm test
npm run lint
npm run typecheck
npm run check:icons          # icon buttons have a name, icon names exist
npm run gen:api              # after a change of the server's answers; commit what it writes
npm run cpd                  # copy-pasted code; CI refuses new copies
npm run build
```

Optional: [pre-commit](https://pre-commit.com/) runs ruff and the check of the commit message with each commit:

```bash
uv tool install pre-commit
pre-commit install --hook-type pre-commit --hook-type commit-msg
```

## Pull requests

- Branch from `master`, and keep each pull request to one concern.
- Commit messages read `type(scope): imperative subject`. The body says why, and what was the case before.
- Update `README.md` when the behaviour changes, and add a line to `CHANGELOG.md` under `## [Unreleased]`.
- Leave **Allow edits by maintainers** on, and never force-push a branch that someone has reviewed.
- Work on photos belongs here, not in Facet. Which sets exist is decided in Facet, not here.
