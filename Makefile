PY ?= .venv/bin/python
UV ?= uv

.PHONY: help install test check clean smoke

help:
	@echo "install  create the venv and install julian editable"
	@echo "test     run the test suite (pytest)"
	@echo "check    test + the CLI surface smoke"
	@echo "smoke    print julian --version and julian --help from the venv"

install:
	$(UV) sync --all-groups

test:
	$(UV) run pytest

smoke:
	$(UV) run julian --version
	$(UV) run julian --help

check: test smoke

clean:
	rm -rf .venv .pytest_cache dist build
	find . -name __pycache__ -type d -prune -exec rm -rf {} +
