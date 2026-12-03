.PHONY: build test lint

PYTHON ?= python

build:
	$(PYTHON) -m pip install --no-build-isolation --no-deps -e .

test:
	$(PYTHON) -m pytest -q

lint:
	$(PYTHON) -m compileall -q src tests
