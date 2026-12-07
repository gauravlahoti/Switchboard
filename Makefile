# One entry point for every routine task. CI runs `make check`, so local and CI never differ.
.DEFAULT_GOAL := help
.PHONY: help setup hooks install serve format lint test check eval playground clean deploy-tour

SERVICE ?= switchboard
REGION ?= us-central1
PROJECT ?= gcp-experiments-490306

help: ## Show the commands
	@grep -E '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*## "} {printf "  make %-12s %s\n", $$1, $$2}'

setup: ## Install everything, exactly as locked in uv.lock
	uv sync --locked

install: setup ## Alias for setup

hooks: ## Install the git pre-commit hooks (run once)
	uv run pre-commit install

serve: ## Run the console on http://127.0.0.1:5180 (needs TYPESAFE_API_KEY and GCP auth)
	uv run uvicorn server:server --port 5180

format: ## Auto-fix formatting and simple lint issues
	uv run ruff format .
	uv run ruff check --fix .

lint: ## Lint and check formatting (no changes)
	uv run ruff check .
	uv run ruff format --check .

test: ## Offline unit tests (free, no API key)
	uv run python -m pytest tests/unit/ -v

check: lint test ## Everything CI runs

eval: ## Run the agent evals (spends model quota)
	uv run agents-cli eval run

playground: ## Open the agents-cli playground
	uv run agents-cli playground

clean: ## Remove caches
	rm -rf .pytest_cache .ruff_cache .coverage htmlcov

deploy-tour: ## Host the tour on Cloud Run (bump ?v= on static/tour assets first)
	gcloud run deploy $(SERVICE) --project $(PROJECT) --region $(REGION) --source . --quiet
