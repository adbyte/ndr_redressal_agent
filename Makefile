# Dellivery NDR Recovery — developer and CI commands.
ifeq ($(OS),Windows_NT)
VENV_PY := $(CURDIR)/.venv/Scripts/python.exe
else
VENV_PY := $(CURDIR)/.venv/bin/python
endif
# Prefer the repository virtualenv when present; override with e.g.
#   make test PYTHON=/path/to/python
PYTHON ?= $(if $(wildcard $(VENV_PY)),$(VENV_PY),python)
NPM ?= npm

.PHONY: help install migrate backend-dev worker frontend-dev dev test test-backend test-frontend \
	lint lint-backend lint-frontend typecheck build eval smoke-live ci

help:
	@echo "Targets: install migrate backend-dev worker frontend-dev test lint typecheck build eval smoke-live ci"

install:
	$(PYTHON) -m pip install -r backend/requirements-dev.txt
	cd frontend && $(NPM) ci

migrate:
	cd backend && $(PYTHON) -m scripts.migrate_db

backend-dev:
	cd backend && $(PYTHON) -m uvicorn app.main:app --reload --port 8000

worker:
	cd backend && $(PYTHON) -m app.worker

frontend-dev:
	cd frontend && $(NPM) run dev

dev:
	@echo "Run 'make backend-dev' and 'make frontend-dev' in separate terminals."

test: test-backend test-frontend

test-backend:
	cd backend && $(PYTHON) -m pytest -q

test-frontend:
	cd frontend && $(NPM) run test

lint: lint-backend lint-frontend

lint-backend:
	cd backend && $(PYTHON) -m ruff check .
	cd backend && $(PYTHON) -m ruff format --check .
	cd backend && $(PYTHON) -m mypy app scripts

lint-frontend:
	cd frontend && $(NPM) run lint
	cd frontend && $(NPM) run typecheck

typecheck:
	cd backend && $(PYTHON) -m mypy app scripts
	cd frontend && $(NPM) run typecheck

build:
	cd frontend && $(NPM) run build

eval:
	cd backend && $(PYTHON) -m scripts.evaluate_samples --output ../data/eval_report.json --manifest-output ../data/split_manifest.json

# Explicitly-triggered live sandbox smoke test. Performs real sandbox writes;
# requires TMS_API_KEY/APP_ENCRYPTION_KEY/OPS_API_TOKEN and is never run in CI.
smoke-live:
	cd backend && $(PYTHON) -m scripts.smoke_live --confirm-live

ci: lint test build
