# Contributing guide

pyLoadarr is a fork of [pyLoad](https://github.com/pyload/pyload) with a new web interface.
[ROADMAP](ROADMAP.md) describes its scope and how it stays close to upstream; please read
its ground rules before you start.

## Where a change belongs

-   **Plugins** (`src/pyload/plugins`): send the change to
    [pyLoad](https://github.com/pyload/pyload). The plugin tree here is merged from there
    and has to keep merging cleanly, so it reaches pyLoadarr with the next merge.
-   **Core** (`src/pyload/core`): the same, unless the web interface needs the change. Such
    changes stay small.
-   **Web interface, packaging, Docker image, CI**: here.

## Set up

Install [uv](https://docs.astral.sh/uv/), then:

    uv sync --all-extras
    uv run pyloadarr -d

## Before you open a pull request

    uv run pytest
    uv run ruff check
    uv run ruff format --check
    make typing

-   Add or adapt a test in `tests/integration/test_nova_*.py` for a change to a page or a
    fragment, and in `tests/integration/test_nova_browser.py` for a change to a script.
-   The tests in `test_nova_browser.py` drive the installed Google Chrome through
    Playwright; nothing is downloaded. Without Chrome, leave them out with
    `uv run pytest --deselect tests/integration/test_nova_browser.py`.
-   Do not reformat files that come from upstream. `ruff format` only applies to files this
    fork added; `src/`, `tests/` and `bin/` are excluded from it on purpose.
-   The web interface in `src/pyload/webui/app` is fully annotated and checked with mypy
    in strict mode. Code that follows upstream gets no annotations: the core modules the
    web interface calls have a stub (`.pyi`) in `typings/` instead, and plugins have
    neither. `make typing` also compares those stubs with the code they describe.
-   The web interface is server-rendered Jinja with htmx and hand-written CSS. There is no
    Node toolchain, and new scripts are vendored into the theme.
-   If you change the API, regenerate its specification with
    `uv run pyloadarr --generate-api-spec` and commit the result.
