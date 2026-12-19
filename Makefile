# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Nicco Kunzmann
PY   ?= .venv/bin/python
RUFF  = uvx ruff@0.15
AUDIT ?= ../gcode-audit

.PHONY: help setup run test test-print docker docker-test up down logs format lint reuse check build clean
help:
	@echo "make setup        venv (filament-calibrator, gcode-audit from $(AUDIT), FastAPI) + git hooks"
	@echo "make run          start the app on http://127.0.0.1:8000 (needs PrusaSlicer for test prints)"
	@echo "make test         unit and API tests (no slicer needed)"
	@echo "make docker-test  build the image and run all tests in it, every test print through PrusaSlicer"
	@echo "make up / down    docker compose up -d --build / down;  make logs"
	@echo "make check        format check, lint, REUSE, secrets, tests (run before every commit)"
	@echo "make build        wheel + sdist in dist/"
setup:
	uv venv -q --allow-existing --python 3.12 .venv
	VIRTUAL_ENV=.venv uv pip install -q -e $(AUDIT) -e . pytest httpx
	git config core.hooksPath .githooks
	chmod +x .githooks/pre-commit tools/*.py tools/*.sh
run:
	FCW_DATA=data $(PY) -m fcwizard.app
test:
	$(PY) -m pytest -q tests/test_steps.py tests/test_api.py
docker:
	docker build --build-context gcode-audit=$(AUDIT) --target app -t filament-calibration-wizard .
docker-test:
	docker build -q --build-context gcode-audit=$(AUDIT) --target test -t filament-calibration-wizard:test .
	docker run --rm filament-calibration-wizard:test
up:
	docker compose up -d --build
down:
	docker compose down
logs:
	docker compose logs -f --tail 100
format:
	$(RUFF) check -q --select I --fix .
	$(RUFF) format -q .
lint:
	$(RUFF) format --check -q .
	$(RUFF) check -q .
reuse:
	reuse lint -q
check: lint reuse test
build:
	rm -rf dist && uv build -q
clean:
	rm -rf dist build .pytest_cache .ruff_cache
