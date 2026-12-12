.DEFAULT_GOAL := help
.PHONY: help install run test lint typing format

ARGS ?=

STUBBED_MODULES = \
	pyload.core.api \
	pyload.core.config.parser \
	pyload.core.threads.database_thread \
	pyload.core.utils.format \
	pyload.core.utils.fs \
	pyload.core.utils.misc \
	pyload.core.utils.old.packagetools \
	pyload.core.utils.web.check \
	pyload.core.utils.web.parse

help:
	@echo "make install          install pyLoadarr with all extras and dev tools"
	@echo "make run              start pyLoadarr in debug mode"
	@echo "make run ARGS=...     pass extra options, e.g. ARGS='--userdir .dev'"
	@echo "make test             run the test suite"
	@echo "make lint             check code and formatting with ruff, as CI does"
	@echo "make typing           check types with mypy and the core stubs with stubtest"
	@echo "make format           reformat the fork's own files with ruff"

install:
	uv sync --all-extras

run:
	uv run --all-extras pyloadarr --debug $(ARGS)

test:
	uv run --all-extras pytest $(ARGS)

lint:
	uv run --all-extras ruff check
	uv run --all-extras ruff format --check

typing:
	uv run --all-extras mypy
	uv run --all-extras python -m mypy.stubtest --mypy-config-file pyproject.toml $(STUBBED_MODULES)

format:
	uv run --all-extras ruff format
