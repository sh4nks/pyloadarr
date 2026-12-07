.DEFAULT_GOAL := help
.PHONY: help install run test lint format

ARGS ?=

help:
	@echo "make install          install pyLoadarr with all extras and dev tools"
	@echo "make run              start pyLoadarr in debug mode"
	@echo "make run ARGS=...     pass extra options, e.g. ARGS='--userdir .dev'"
	@echo "make test             run the test suite"
	@echo "make lint             check code and formatting with ruff, as CI does"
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

format:
	uv run --all-extras ruff format
