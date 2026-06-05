# ═══════════════════════════════════════════════════════════════════════════════
# OmInsights Business Service — Build Automation
# ═══════════════════════════════════════════════════════════════════════════════
#
# Two entry points:
#   LOCAL:  make run       → FastAPI on port 8005 (development + testing)
#   PROD:   make cdk-deploy → Mangum Lambda via CDK (production)
#
# Usage:
#   make install          Install dependencies
#   make run              Run locally with uvicorn
#   make test             Run unit tests
#   make test-unit        Run unit tests only
#   make test-coverage    Run unit tests with line + branch coverage gate
#   make test-hygiene     Check test tree naming/size/empty-dir hygiene
#   make lint             Run linter
#   make check            Lint + unit tests + test hygiene (CI gate)
#   make verify           Verify app loads and routes are intact
#   make build            Build Mangum Lambda artifact
#   make cdk-deploy       Deploy to AWS via CDK
#   make clean            Remove build artifacts

.DEFAULT_GOAL := help

# ── Variables ─────────────────────────────────────────────────────────
SERVICE_NAME := business-service
PORT := 8005
VENV_DIR ?= .venv
PYTHON ?= $(if $(wildcard $(VENV_DIR)/bin/python),$(VENV_DIR)/bin/python,python3)
PIP ?= $(PYTHON) -m pip
PYTEST := $(PYTHON) -m pytest
UVICORN ?= $(if $(wildcard $(VENV_DIR)/bin/uvicorn),$(VENV_DIR)/bin/uvicorn,$(PYTHON) -m uvicorn)
ENVIRONMENT ?= dev
SYNTH_FRONTEND_URL ?= http://localhost:4200
AWS_REGION ?= ap-south-1
CODEARTIFACT_DOMAIN ?= ominsights
CODEARTIFACT_REPOSITORY ?= ominsights-python
CODEARTIFACT_DOMAIN_OWNER ?= 119623945317
LOAD_ENV := set -a; if [ -f ../.env.local ]; then source ../.env.local; elif [ -f .env ]; then source .env; fi; set +a
COVERAGE_DIR ?= .coverage-reports
COVERAGE_JSON ?= $(COVERAGE_DIR)/coverage.json
COVERAGE_SOURCES := app_bootstrap api services repositories adapters models contracts config security lambda_handlers
COVERAGE_ARGS := $(foreach source,$(COVERAGE_SOURCES),--cov=$(source))

# Colors
BLUE := \033[96m
GREEN := \033[92m
YELLOW := \033[93m
RED := \033[91m
RESET := \033[0m

# ── Help ──────────────────────────────────────────────────────────────
help: ## Show available commands
	@printf '$(GREEN)$(SERVICE_NAME) — Available commands:$(RESET)\n'
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | sort | \
		awk 'BEGIN {FS = ":.*?## "}; {printf "  $(BLUE)%-20s$(RESET) %s\n", $$1, $$2}'

# ── Setup ─────────────────────────────────────────────────────────────
bootstrap: ## Create repo-local Python 3.11+ virtualenv and install dependencies
	@echo "$(BLUE)[*] Bootstrapping $(SERVICE_NAME) virtualenv$(RESET)"
	@./scripts/bootstrap_env.sh

setup-codeartifact: ## Configure pip to install private packages from CodeArtifact
	@echo "$(BLUE)[*] Configuring pip for CodeArtifact$(RESET)"
	@aws codeartifact login --tool pip --domain $(CODEARTIFACT_DOMAIN) --domain-owner $(CODEARTIFACT_DOMAIN_OWNER) --repository $(CODEARTIFACT_REPOSITORY) --region $(AWS_REGION)

install: ## Install dependencies from pinned requirements
	@echo "$(BLUE)[*] Installing service dependencies$(RESET)"
	@$(PIP) install -r requirements.txt

install-dev: ## Install service + development/test dependencies
	@echo "$(BLUE)[*] Installing service development dependencies$(RESET)"
	@$(PIP) install -r requirements-dev.txt

install-local-shared: ## Override packaged shared layer with sibling editable checkout
	@echo "$(BLUE)[*] Installing local editable ominsights-shared override$(RESET)"
	@$(PIP) install -e ../ominsights-shared

# ── Development ───────────────────────────────────────────────────────
run: ## Run locally with uvicorn (port $(PORT))
	@echo "$(BLUE)[*] Starting $(SERVICE_NAME) on port $(PORT)$(RESET)"
	@bash -lc '$(LOAD_ENV); $(UVICORN) app:app --host 0.0.0.0 --port $(PORT) --reload'

# ── Testing ───────────────────────────────────────────────────────────
test: ## Run unit tests
	@echo "$(BLUE)[*] Running unit tests$(RESET)"
	@bash -lc 'export JWT_SECRET_KEY="$${JWT_SECRET_KEY:-replace-with-local-jwt-secret}"; export JWT_ALGORITHM="$${JWT_ALGORITHM:-HS256}"; $(PYTEST) tests/ -v -m "unit"'

test-unit: ## Run unit tests
	@echo "$(BLUE)[*] Running unit tests$(RESET)"
	@bash -lc 'export JWT_SECRET_KEY="$${JWT_SECRET_KEY:-replace-with-local-jwt-secret}"; export JWT_ALGORITHM="$${JWT_ALGORITHM:-HS256}"; $(PYTEST) tests/ -v -m "unit"'

test-coverage: ## Run unit tests with line and branch coverage
	@echo "$(BLUE)[*] Running unit tests with coverage$(RESET)"
	@mkdir -p $(COVERAGE_DIR)
	@bash -lc 'export JWT_SECRET_KEY="$${JWT_SECRET_KEY:-replace-with-local-jwt-secret}"; export JWT_ALGORITHM="$${JWT_ALGORITHM:-HS256}"; $(PYTEST) tests/ -q -m "unit" $(COVERAGE_ARGS) --cov-branch --cov-report=term-missing:skip-covered --cov-report=json:$(COVERAGE_JSON)'
	@$(PYTHON) scripts/check_coverage_thresholds.py $(COVERAGE_JSON)

test-hygiene: ## Check unit-test tree hygiene
	@echo "$(BLUE)[*] Checking test tree hygiene$(RESET)"
	@$(PYTHON) scripts/check_test_hygiene.py

# ── Code Quality ──────────────────────────────────────────────────────
lint: ## Run ruff linter
	@echo "$(BLUE)[*] Linting$(RESET)"
	@$(PYTHON) -m ruff check . --fix

# ── CI Gate ───────────────────────────────────────────────────────────
check: lint test-unit test-hygiene ## Lint + unit tests + test hygiene (CI gate)
	@echo "$(GREEN)[✓] CI gate passed$(RESET)"

# ── Verification ──────────────────────────────────────────────────────
verify: ## Verify app loads and count routes
	@echo "$(BLUE)[*] Verifying app loads$(RESET)"
	@bash -lc '$(LOAD_ENV); $(PYTHON) -c "from app import app; print(f'\''$(GREEN)[✓] App loaded — {len(app.routes)} routes$(RESET)'\'')"'

# ── Build ─────────────────────────────────────────────────────────────
build: clean ## Package the Mangum Lambda artifact for production deploys
	@echo "$(BLUE)[*] Packaging Mangum Lambda artifact$(RESET)"
	@./scripts/package_lambda.sh
	@echo "$(GREEN)[✓] Build complete$(RESET)"

release-check: test verify build cdk-synth ## Run the local pre-deploy release gate
	@echo "$(GREEN)[✓] Release gate passed$(RESET)"

# ── CDK ───────────────────────────────────────────────────────────────
cdk-synth: build ## Build artifact and synthesize CloudFormation template
	@echo "$(BLUE)[*] CDK synth$(RESET)"
	@cdk synth -c frontend_url=$(SYNTH_FRONTEND_URL)

cdk-deploy: build ## Deploy to AWS via CDK
	@echo "$(BLUE)[*] CDK deploy$(RESET)"
	@cdk deploy -c environment=$(ENVIRONMENT) --require-approval never

cdk-diff: build ## Build artifact and show CDK diff
	@echo "$(BLUE)[*] CDK diff$(RESET)"
	@cdk diff -c environment=$(ENVIRONMENT)

# ── Cleanup ───────────────────────────────────────────────────────────
clean: ## Remove build artifacts and caches
	@echo "$(BLUE)[*] Cleaning$(RESET)"
	@rm -rf build/ dist/ .pytest_cache __pycache__ .ruff_cache .coverage .coverage-reports htmlcov
	@find . -type d -name "__pycache__" -exec rm -rf {} + 2>/dev/null || true
	@find . -type f -name "*.pyc" -delete 2>/dev/null || true

.PHONY: help bootstrap setup-codeartifact install install-dev install-local-shared run test test-unit test-coverage test-hygiene lint check verify build cdk-synth cdk-deploy cdk-diff clean
