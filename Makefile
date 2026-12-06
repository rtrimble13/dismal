# Developer shortcuts. Requires `uv` (https://docs.astral.sh/uv/).
.PHONY: help venv install lint format typecheck test check build clean version version-check bump

PY ?= 3.12

help: ## Show this help
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-14s\033[0m %s\n", $$1, $$2}'

venv: ## Create a virtualenv in .venv
	uv venv --python $(PY)

install: venv ## Install the package (editable) with dev dependencies
	uv pip install -e ".[dev]"

lint: ## Ruff lint + format check
	uv run ruff check src tests scripts
	uv run ruff format --check src tests scripts

format: ## Auto-format and fix lint
	uv run ruff format src tests scripts
	uv run ruff check --fix src tests scripts

typecheck: ## Mypy
	uv run mypy

test: ## Pytest with coverage
	uv run pytest --cov --cov-report=term-missing

check: lint typecheck test version-check ## Everything CI runs

build: ## Build sdist + wheel into dist/
	uv build

clean: ## Remove build artifacts and caches
	rm -rf dist build .pytest_cache .mypy_cache .ruff_cache coverage.xml .coverage
	find . -name __pycache__ -type d -prune -exec rm -rf {} +

BASE ?= origin/main
version: ## This branch's version and main's
	@python3 scripts/bump_version.py

version-check: ## The version gate CI runs on a pull request (BASE=origin/main)
	python3 scripts/check_version.py --base $(BASE)

bump: ## Set this branch's version from main's: make bump BUMP=patch|minor|major|X.Y.Z [DRY_RUN=1]
	$(if $(BUMP),,$(error Usage: make bump BUMP=patch|minor|major|X.Y.Z [DRY_RUN=1]))
	python3 scripts/bump_version.py $(BUMP) $(if $(DRY_RUN),--dry-run,)
