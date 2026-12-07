PY ?= .venv/bin/python
UV ?= uv

.PHONY: help install test check matrix clean smoke

help:
	@echo "install  create the venv and install julian editable"
	@echo "test     run the test suite (pytest)"
	@echo "matrix   run the use-case matrix (notes/use-cases.md)"
	@echo "check    test + the CLI surface smoke"
	@echo "smoke    print julian --version and julian --help from the venv"

install:
	$(UV) sync --all-groups

test:
	$(UV) run pytest

matrix:
	$(UV) run pytest -q tests/test_use_cases_matrix.py

smoke:
	$(UV) run julian --version
	$(UV) run julian --help

check: test smoke

clean:
	rm -rf .venv .pytest_cache dist build
	find . -name __pycache__ -type d -prune -exec rm -rf {} +
