.PHONY: help setup dev down test lint fmt typecheck e2e clean compose-build verify-attribution

PYTHON := uv run python

help: ## Show this help
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | sort | awk 'BEGIN {FS = ":.*?## "}; {printf "  %-22s %s\n", $$1, $$2}'

setup: ## Install workspace + dev dependencies + pre-commit hooks
	uv sync --all-packages
	uv run pre-commit install

dev: ## Bring up the full local stack (7 services + postgres)
	docker compose up --build -d
	docker compose ps

down: ## Tear down the local stack
	docker compose down

compose-build: ## Build all docker images without starting
	docker compose build

test: ## Run all unit tests
	uv run pytest

lint: ## Lint with ruff
	uv run ruff check .

fmt: ## Auto-format with ruff
	uv run ruff format .
	uv run ruff check --fix .

typecheck: ## Type-check core (expand per phase)
	uv run mypy packages/core/sharkhouse_core

verify-attribution: ## Local copy of CI commit checks
	./scripts/scan_internals.sh && echo "commit checks: PASS"

e2e: ## Phase 1+: full debate via CLI against running stack
	@echo "Phase 1 not yet implemented; e2e target reserved."

clean: ## Remove caches and build artifacts (keeps .venv and .env)
	rm -rf .pytest_cache .mypy_cache .ruff_cache .coverage htmlcov
	find . -type d -name __pycache__ -prune -exec rm -rf {} +
