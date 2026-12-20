# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Nicco Kunzmann
PY   ?= .venv/bin/python
RUFF  = uvx ruff@0.17.8
AUDIT ?= ../gcode-audit

APP_ID   := io.github.niccokunzmann.FilamentCalibrationWizard
MANIFEST := packaging/flatpak/$(APP_ID).yml
BUILDER  ?= flatpak run --user org.flatpak.Builder

VERSION ?= $(shell sed -n 's/^version = "\(.*\)"/\1/p' pyproject.toml)
.PHONY: flatpak-deps flatpak flatpak-build flatpak-install flatpak-bundle flatpak-run flatpak-test flatpak-sign site open dev-open test-all
.PHONY: guides licenses estimates screenshots
.PHONY: help setup run test format lint reuse check build clean
help:
	@echo "make setup        venv (filament-calibrator, gcode-audit from $(AUDIT), FastAPI) + git hooks"
	@echo "make run          start the app on http://127.0.0.1:8000 (needs PrusaSlicer for test prints)"
	@echo "make open         open the installed Flatpak app, with USB printer access (dialout) even before a new login"
	@echo "make test         unit and API tests (no slicer needed)"
	@echo "make flatpak      all tests and the Flatpak build side by side; installs it only when both pass (make flatpak-deps first after dependency changes)"
	@echo "make dev-open     the installed Flatpak with the Python code from src/ (and $(AUDIT)/src): try a Python change without a build"
	@echo "make flatpak-bundle  filament-calibration-wizard.flatpak (single-file installer)"
	@echo "make site         the GitHub Pages site (Flatpak repository + install page) in site/"
	@echo "make flatpak-sign sign repo/ with the key shared with child-time-keeper (GPG_PRIVATE_KEY=...)"
	@echo "make flatpak-test generate test prints (PrusaSlicer + safety check) and open the window inside the installed Flatpak"
	@echo "make guides       the measuring pictures (static/guides/*.jpg): models, Blender render, numbers (BLENDER=..., STEPS=a,b for some)"
	@echo "make screenshots  the app's screenshots (website + metainfo) from the installed Flatpak (make flatpak first)"
	@echo "make estimates    print time and filament of every test at the suggested settings (in the installed Flatpak: make flatpak first)"
	@echo "make check        format check, lint, REUSE, secrets, tests (run before every commit)"
	@echo "make licenses     the Licenses tab (REUSE + pip-licenses)"
	@echo "make build        wheel + sdist in dist/"
setup:
	uv venv -q --allow-existing --python 3.12 .venv
	VIRTUAL_ENV=.venv uv pip install -q -e $(AUDIT) -e . pytest httpx
	git config --unset core.hooksPath || true
	uvx pre-commit install
run:
	FCW_DATA=data $(PY) -m fcwizard.app
test:
	$(PY) -m pytest -q tests/test_steps.py tests/test_api.py
test-all:
	$(PY) -m pytest -q tests/
format:
	$(RUFF) check -q --select I --fix .
	$(RUFF) format -q .
lint:
	$(RUFF) format --check -q .
	$(RUFF) check -q .
reuse:
	reuse lint -q
check: test
	uvx pre-commit run --all-files
BLENDER ?= blender
guides:
	STEPS=$(STEPS) $(PY) -I tools/guides/models.py build/guides
	$(BLENDER) --background --python-exit-code 1 --python $(CURDIR)/tools/guides/render.py -- $(CURDIR)/build/guides
	$(PY) -I tools/guides/compose.py build/guides src/fcwizard/static/guides
estimates:  # all test prints, or only STEPS=a,b (merged into the existing file)
	mkdir -p build
	flatpak run --env=FCW_EST_STEPS=$(STEPS) --command=python3 $(APP_ID) -I - < tools/estimates.py > build/estimates.json
	python3 -I -c "import json, sys; new = json.load(open(sys.argv[1])); old = json.load(open(sys.argv[2])) if sys.argv[3] else {}; [old.setdefault(p, {}).update(s) for p, s in new.items()]; json.dump(old, open(sys.argv[1], 'w'), indent=1, sort_keys=True); open(sys.argv[1], 'a').write(chr(10))" build/estimates.json src/fcwizard/estimates.json "$(STEPS)"
	mv build/estimates.json src/fcwizard/estimates.json
build:
	rm -rf dist && uv build -q
clean:
	rm -rf dist build .pytest_cache .ruff_cache

# ------------------------------------------------------------------ Flatpak
flatpak-deps:
	uv lock
	uv run --no-project --with packaging python -I tools/gen_flatpak_deps.py

# The build (about 2 min, mostly ostree storing PrusaSlicer's and the Python packages' files) and the tests (about
# 1 min) run side by side; the app is installed only when both succeeded.
flatpak:
	$(MAKE) -j2 test-all flatpak-build
	$(MAKE) flatpak-install
flatpak-build:
	flatpak remote-add --user --if-not-exists flathub https://dl.flathub.org/repo/flathub.flatpakrepo
	$(BUILDER) --user --install-deps-from=flathub --force-clean --disable-rofiles-fuse --default-branch=stable \
		--repo=repo build-dir $(MANIFEST)
flatpak-install:
	flatpak --user install -y --noninteractive --reinstall $(CURDIR)/repo $(APP_ID)

flatpak-bundle:
	flatpak build-bundle --runtime-repo=https://dl.flathub.org/repo/flathub.flatpakrepo \
		repo filament-calibration-wizard.flatpak $(APP_ID) stable

flatpak-run:
	flatpak run $(APP_ID)

# The app with the printer's USB port: a user added to dialout only gets the group with a new login;
# until then a fresh login shell of the same user (sudo -u, passwordless in Qubes) or sg brings it in.
open:
	@if id -nG | grep -qw dialout || ! getent group dialout | grep -qw "$$(id -un)"; then \
		flatpak run $(APP_ID); \
	elif sudo -n true 2>/dev/null; then \
		sudo -E -u "$$(id -un)" flatpak run $(APP_ID); \
	else \
		sg dialout -c "flatpak run $(APP_ID)"; \
	fi

# Python-only changes without a build: the installed Flatpak (its Python packages, PrusaSlicer) runs the code
# from src/ and $(AUDIT)/src (read-only). A restart from the app keeps it. A full build is still needed for
# new dependencies and for the installed app itself.
DEV_RUN = flatpak run --filesystem=$(CURDIR)/src:ro --filesystem=$(abspath $(AUDIT))/src:ro \
	--env=PYTHONPATH=$(CURDIR)/src:$(abspath $(AUDIT))/src --env=FCW_DEV=1 $(APP_ID)
dev-open:
	@if id -nG | grep -qw dialout || ! getent group dialout | grep -qw "$$(id -un)"; then \
		$(DEV_RUN); \
	elif sudo -n true 2>/dev/null; then \
		sudo -E -u "$$(id -un)" $(DEV_RUN); \
	else \
		sg dialout -c "$(DEV_RUN)"; \
	fi

flatpak-test:
	sh tools/flatpak-test.sh $(APP_ID)

# The key shared with child-time-keeper (one Flatpak repository for both later).
GPG_PRIVATE_KEY ?= ../child-time-keeper/flatpak-repo-private.asc
flatpak-sign:
	sh tools/flatpak-sign.sh $(GPG_PRIVATE_KEY) packaging/flatpak/flatpak-repo.gpg repo $(APP_ID)

SHOTS_VENV = build/shots-venv
screenshots:
	test -x $(SHOTS_VENV)/bin/python || { uv venv -q --python 3.12 $(SHOTS_VENV) && VIRTUAL_ENV=$(SHOTS_VENV) uv pip install -q playwright && $(SHOTS_VENV)/bin/python -m playwright install firefox; }
	tools/screenshots.sh $(SHOTS_VENV)/bin/python website/static/screenshots
site: ## the website (Hugo 0.172.2) with the signed Flatpak repository in website/public
	python3 -I packaging/pages/prepare_site.py --repo repo --version "$(VERSION)" --gpg-public-key packaging/flatpak/flatpak-repo.gpg
	hugo --source website --minify

# The Licenses tab of the About page: REUSE + pip-licenses (runtime packages of uv.lock)
licenses:
	uv run --no-project --with pip-licenses==6.0.2 --python .venv/bin/python python -I tools/licenses.py
