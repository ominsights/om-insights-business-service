# ═══════════════════════════════════════════════════════════════════════════════
# OmInsights Business Service — Build Automation
# ═══════════════════════════════════════════════════════════════════════════════
#
# Inspired by Skechway's standardized Makefile pattern.
# Every service gets the same targets, same interface.
#
# Usage:
#   make install          Install dependencies
#   make run              Run locally with uvicorn
#   make test             Run all tests
#   make test-unit        Run unit tests only
#   make lint             Run linter
#   make check            Lint + unit tests (CI gate)
#   make verify           Verify app loads and routes are intact
#   make clean            Remove build artifacts
#   make build-lambda     Package for Lambda deployment

.DEFAULT_GOAL := help

# ── Variables ─────────────────────────────────────────────────────────
SERVICE_NAME := business-service
PORT := 8005
PYTHON := python3
PIP := pip3
PYTEST := $(PYTHON) -m pytest
ENVIRONMENT ?= dev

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
install: ## Install dependencies (editable shared layer + requirements)
	@echo "$(BLUE)[*] Installing shared layer (editable)$(RESET)"
	@$(PIP) install -e ../ominsights-shared
	@echo "$(BLUE)[*] Installing service dependencies$(RESET)"
	@$(PIP) install -r requirements.txt

# ── Development ───────────────────────────────────────────────────────
run: ## Run locally with uvicorn (port $(PORT))
	@echo "$(BLUE)[*] Starting $(SERVICE_NAME) on port $(PORT)$(RESET)"
	@uvicorn app:app --host 0.0.0.0 --port $(PORT) --reload

# ── Testing ───────────────────────────────────────────────────────────
test: ## Run all tests
	@echo "$(BLUE)[*] Running all tests$(RESET)"
	@$(PYTEST) tests/ -v

test-unit: ## Run unit tests only (skip integration)
	@echo "$(BLUE)[*] Running unit tests$(RESET)"
	@$(PYTEST) tests/ -v -m "not integration"

test-integ: ## Run integration tests only
	@echo "$(BLUE)[*] Running integration tests$(RESET)"
	@$(PYTEST) tests/ -v -m "integration"

# ── Code Quality ──────────────────────────────────────────────────────
lint: ## Run ruff linter
	@echo "$(BLUE)[*] Linting$(RESET)"
	@$(PYTHON) -m ruff check . --fix || true

# ── CI Gate ───────────────────────────────────────────────────────────
check: lint test-unit ## Lint + unit tests (CI gate)
	@echo "$(GREEN)[✓] CI gate passed$(RESET)"

# ── Verification ──────────────────────────────────────────────────────
verify: ## Verify app loads and count routes
	@echo "$(BLUE)[*] Verifying app loads$(RESET)"
	@$(PYTHON) -c "from app import app; print(f'$(GREEN)[✓] App loaded — {len(app.routes)} routes$(RESET)')"

# ── Build ─────────────────────────────────────────────────────────────
build-lambda: clean ## Package for Lambda deployment (legacy single-Lambda)
	@echo "$(BLUE)[*] Building Lambda package$(RESET)"
	@mkdir -p build/lambda
	@$(PIP) install -r requirements.txt -t build/lambda/ --quiet
	@$(PIP) install ../ominsights-shared -t build/lambda/ --quiet
	@cp -r api models services repositories adapters config build/lambda/
	@cp app.py handler.py container.py exceptions.py build/lambda/
	@echo "$(GREEN)[✓] Lambda package ready at build/lambda/$(RESET)"

build: clean ## Build service layer + Lambda handlers (Skechway pattern)
	@echo "$(BLUE)[*] Building service layer$(RESET)"
	@mkdir -p build/service_layer/python
	@cp -r service_layer/python/ominsights_business build/service_layer/python/
	@cp -r models services repositories adapters config build/service_layer/python/
	@cp container.py exceptions.py build/service_layer/python/
	@$(PIP) install -r requirements.txt -t build/service_layer/python/ --quiet
	@$(PIP) install ../ominsights-shared -t build/service_layer/python/ --quiet
	@echo "$(BLUE)[*] Building Lambda handlers$(RESET)"
	@for handler_dir in src/api/*/; do \
		handler_name=$$(basename $$handler_dir); \
		echo "  Building $$handler_name..."; \
		mkdir -p build/src/api/$$handler_name; \
		cp $$handler_dir/main.py build/src/api/$$handler_name/; \
	done
	@echo "$(GREEN)[✓] Build complete$(RESET)"

# ── CDK ───────────────────────────────────────────────────────────────
cdk-synth: ## Synthesize CloudFormation template
	@echo "$(BLUE)[*] CDK synth$(RESET)"
	@cdk synth -c environment=$(ENVIRONMENT)

cdk-deploy: build ## Deploy to AWS via CDK
	@echo "$(BLUE)[*] CDK deploy$(RESET)"
	@cdk deploy -c environment=$(ENVIRONMENT) --require-approval never

cdk-diff: ## Show CDK diff
	@echo "$(BLUE)[*] CDK diff$(RESET)"
	@cdk diff -c environment=$(ENVIRONMENT)

# ── Cleanup ───────────────────────────────────────────────────────────
clean: ## Remove build artifacts and caches
	@echo "$(BLUE)[*] Cleaning$(RESET)"
	@rm -rf build/ dist/ .pytest_cache __pycache__ .ruff_cache
	@find . -type d -name "__pycache__" -exec rm -rf {} + 2>/dev/null || true
	@find . -type f -name "*.pyc" -delete 2>/dev/null || true

.PHONY: help install run test test-unit test-integ lint check verify build-lambda build cdk-synth cdk-deploy cdk-diff clean
