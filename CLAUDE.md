# CLAUDE.md

Guidance for working in this repository. facet-merge follows the code rules and the tools of
[Facet](https://github.com/ncoevoet/facet); what differs is listed at the end.

## Rules

- **Originals are only ever read.** Programs work on copies in a work folder. A merged photo never replaces a file.
- **All work on photos stays outside Facet.** Facet is a gallery: it only says which sets exist.
- **No backward-compatibility fallbacks.** When renaming or restructuring settings, functions or APIs, update all
  references and remove the old name completely. No aliases, no shims.
- **No custom CSS classes in Angular components.** Use Tailwind utilities in templates and the `host` property for the
  component itself. The only global styles are the theme and the icon font in `client/src/styles.scss`.
- **Use pipes instead of method calls in Angular templates**, or a `computed` signal.
- **Icon buttons go through `app-icon-button`**, which gives each one a tooltip and an accessible name.
- **A behaviour change updates its own documentation, in the same change.**
- **Commit messages** follow `type(scope): imperative subject`, with a body that says why and what was the case before.
  No AI attribution trailers or session links (`.githooks/commit-msg` and CI refuse them).

## What will bite you

- **File names from Facet never reach the command line of another program.** Frames are copied under plain names
  (`0001.cr3`) into the work folder, and the programs only see those.
- **Facet's paths are not this computer's paths.** They may come from Windows, a NAS or a container. Only `places.py`
  translates them, through `[folders]` in the settings.
- **A set is identified by its kind and its lead frame, never by Facet's group number**, which changes with each detection.
- **Facet allows 120 calls a minute** to an add-on. `facet.py` waits when it says so.
- **The page listens on 127.0.0.1 and ::1 only**, checks the `Host` header and needs the key that is made at each start.
- **Hugin's points between two unrelated frames are chance.** `merge.py` drops joins with too few of them before it
  optimises, or a panorama is bent or tipped over.
- **Hugin can only level frames that turn to the side.** Frames above each other come out tipped over at random, so
  `merge.py` measures the turn and aligns those without levelling. Neither the size nor the angle of the result tells
  the two apart: a panorama of a ceiling rightly looks far up.
- **Each frame of a set is developed with the same edit**, without the steps that belong to one photo.
- **Linux, Windows and macOS are all supported.** CI runs the tests on the three. Hugin is only installed on Linux there;
  tests that need it are skipped elsewhere.

## Commands

```bash
uv sync
uv run pytest                # NEED_HUGIN=1 makes a missing Hugin an error instead of a skip
uv run ruff check .
uv run mypy
cd client
npm ci
npm test
npm run lint
npm run check:icons          # icon buttons have a name, icon names exist in the font
npm run typecheck            # the two leaf projects; the root tsconfig.json compiles nothing
npm run gen:api              # after a change of the server's answers: writes src/app/core/api/schema.d.ts
npm run cpd                  # copy-pasted code; CI refuses new clones in a pull request
npm run build                # into src/facet_merge/web
```

## Differences from Facet

- uv and Python 3.12+ instead of pip, a `venv` folder and Python 3.10.
- Every text of the page and of the server's messages is in `src/facet_merge/translations/<language>.json`, in all nine
  languages of Facet (`texts.py`, `core/i18n.ts`). The server's messages are `Text(key, …)`: `str(error)`, an f-string or
  `join` around one loses its translation. Commands stay in English.
- Components are OnPush, and the TypeScript settings are stricter (`noUncheckedIndexedAccess`, `noUnusedLocals`,
  `noUnusedParameters`).
- Actions in the workflows are pinned to a commit.
- There are no browser flows (Playwright) and no release script yet.
- The server's one FastAPI dependency reads the language, and no test patches it. Facet's check for patched ones is left out.
