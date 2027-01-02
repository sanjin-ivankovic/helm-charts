# ============================================================================
# Helm Charts Makefile
# ============================================================================
#
# Manage Helm charts: lint, test and package. Publishing is CI's alone:
# publish:charts pushes and signs a bumped chart on main, so a
# chart never reaches Harbor unsigned.
#
# Usage:
#   make help              - List every target
#   make lint CHART=searxng - Lint single chart
#   make test CHART=searxng - Test single chart templates
#   make validate CHART=searxng - Lint + test single chart
#   make package CHART=searxng - Package single chart
#   make lint-all          - Lint all charts
#   make test-all          - Test all charts
#   make validate-all      - Lint + test all charts, check the chart standard
#   make test-scripts      - Run the .ci/scripts tests
#
# Version Management:
#   make version-bump CHART=searxng TYPE=patch  - Bump version (patch/minor/major)
#   make version-show CHART=searxng             - Show current version
#
# ============================================================================

# bash for pipefail (test, test-all), here-string and [[ =~ ]] (version-bump).
SHELL := /usr/bin/env bash

.PHONY: help setup lint test validate lint-all test-all \
	validate-all check-standard test-scripts new-chart package version-show version-bump login \
	list-charts clean changed-charts validate-changed
.DEFAULT_GOAL := help

# ============================================================================
# Configuration
# ============================================================================

CHARTS_DIR := charts
PACKAGES_DIR := .packages
# Registry for `make login` (pulls from Harbor).
REGISTRY_HOST ?= registry.example.com

# Chart selection (use CHART= variable or detect from git)
CHART ?=
CHARTS := $(sort $(shell find $(CHARTS_DIR) -maxdepth 1 -mindepth 1 -type d -exec basename {} \;))

# Kubernetes version of the schemas, read from the sibling ci-components
# checkout so local runs match ci-base; without one, the newest schemas.
KUBECONFORM_KUBERNETES_VERSION ?= $(or $(shell sed -n 's/^ARG KUBERNETES_VERSION=//p' ../ci-components/.ci/docker/Dockerfile 2>/dev/null),master)
export KUBECONFORM_KUBERNETES_VERSION
# Checks the manifests on stdin the way validate_chart.py does.
KUBECONFORM := kubeconform -strict -summary -kubernetes-version $(KUBECONFORM_KUBERNETES_VERSION) -

# new-chart target. DEST lets CI generate the scaffold outside charts/.
NEW_CHART := $(or $(DEST),$(CHARTS_DIR))/$(NAME)

# Version bump type (patch, minor, major)
TYPE ?= patch

# Colors for output. A real escape character: bash's echo prints \033 as is.
ESC := $(shell printf '\033')
COLOR_RESET := $(ESC)[0m
COLOR_BOLD := $(ESC)[1m
COLOR_GREEN := $(ESC)[32m
COLOR_YELLOW := $(ESC)[33m
COLOR_RED := $(ESC)[31m
COLOR_BLUE := $(ESC)[34m

# ============================================================================
# Helper Functions
# ============================================================================

define print_header
	@echo ""
	@echo "$(COLOR_BOLD)$(COLOR_BLUE)═══════════════════════════════════════════════════════════$(COLOR_RESET)"
	@echo "$(COLOR_BOLD)$(COLOR_BLUE)  $(1)$(COLOR_RESET)"
	@echo "$(COLOR_BOLD)$(COLOR_BLUE)═══════════════════════════════════════════════════════════$(COLOR_RESET)"
	@echo ""
endef

define print_success
	@echo "$(COLOR_GREEN)✓$(COLOR_RESET) $(1)"
endef

define check_chart_exists
	@if [ ! -d "$(CHARTS_DIR)/$(1)" ]; then \
		echo "$(COLOR_RED)Error: Chart '$(1)' not found in $(CHARTS_DIR)/$(COLOR_RESET)"; \
		echo "Available charts: $(CHARTS)"; \
		exit 1; \
	fi
endef

define get_chart_version
	grep "^version:" $(CHARTS_DIR)/$(1)/Chart.yaml | awk '{print $$2}' | tr -d '"'
endef

define get_chart_name
	grep "^name:" $(CHARTS_DIR)/$(1)/Chart.yaml | awk '{print $$2}' | tr -d '"'
endef

# ============================================================================
# Help Target
# ============================================================================

##@ General

help: ## Show this help message
	@echo "$(COLOR_BOLD)Helm Charts Makefile$(COLOR_RESET)"
	@echo ""
	@echo "$(COLOR_BOLD)Usage:$(COLOR_RESET)"
	@echo "  make <target> [CHART=<chart-name>] [TYPE=patch|minor|major]"
	@awk 'BEGIN {FS = ":.*?## "} \
		/^##@ / {printf "\n$(COLOR_BOLD)%s:$(COLOR_RESET)\n", substr($$0, 5)} \
		/^[a-zA-Z0-9_-]+:.*?## / {printf "  $(COLOR_BLUE)%-20s$(COLOR_RESET) %s\n", $$1, $$2}' $(MAKEFILE_LIST)
	@echo ""
	@echo "$(COLOR_BOLD)Examples:$(COLOR_RESET)"
	@echo "  make validate CHART=searxng          # Lint and test searxng chart"
	@echo "  make version-bump CHART=searxng TYPE=minor  # Bump minor version"
	@echo "  make validate-all                    # Validate all charts"
	@echo ""
	@echo "$(COLOR_BOLD)Available Charts:$(COLOR_RESET)"
	@echo "  $(CHARTS)"
	@echo ""

# ============================================================================
# Setup
# ============================================================================

setup: ## Install pre-commit hooks and development dependencies
	@echo "$(COLOR_GREEN)Installing pre-commit hooks...$(COLOR_RESET)"
	@pre-commit install
	@pre-commit install --hook-type commit-msg
	@echo "$(COLOR_GREEN)Done. Pre-commit hooks are now active.$(COLOR_RESET)"

# ============================================================================
# Validation Targets
# ============================================================================

##@ Single chart

lint: ## Lint chart (requires CHART=name)
	$(call print_header,Linting Chart: $(CHART))
	@if [ -z "$(CHART)" ]; then \
		echo "$(COLOR_RED)Error: CHART variable required$(COLOR_RESET)"; \
		echo "Usage: make lint CHART=<chart-name>"; \
		exit 1; \
	fi
	$(call check_chart_exists,$(CHART))
	@helm lint $(CHARTS_DIR)/$(CHART) --strict
	$(call print_success,Chart $(CHART) passed linting)

test: ## Test chart templates (requires CHART=name)
	$(call print_header,Testing Chart Templates: $(CHART))
	@if [ -z "$(CHART)" ]; then \
		echo "$(COLOR_RED)Error: CHART variable required$(COLOR_RESET)"; \
		echo "Usage: make test CHART=<chart-name>"; \
		exit 1; \
	fi
	$(call check_chart_exists,$(CHART))
	@echo "Rendering templates and checking them against the Kubernetes schemas..."
	@set -o pipefail; helm template test-release $(CHARTS_DIR)/$(CHART) | $(KUBECONFORM)
	$(call print_success,Chart $(CHART) templates are valid)

validate: lint test ## Lint and test chart (requires CHART=name)
	$(call print_success,Chart $(CHART) validation complete)

##@ All charts

lint-all: ## Lint all charts
	$(call print_header,Linting All Charts)
	@for chart in $(CHARTS); do \
		echo ""; \
		echo "$(COLOR_BOLD)Linting: $$chart$(COLOR_RESET)"; \
		helm lint $(CHARTS_DIR)/$$chart --strict || exit 1; \
	done
	$(call print_success,All charts passed linting)

test-all: ## Test all chart templates
	$(call print_header,Testing All Chart Templates)
	@set -o pipefail; for chart in $(CHARTS); do \
		echo ""; \
		echo "$(COLOR_BOLD)Testing: $$chart$(COLOR_RESET)"; \
		helm template test-release $(CHARTS_DIR)/$$chart | $(KUBECONFORM) || exit 1; \
	done
	$(call print_success,All chart templates are valid)

validate-all: lint-all test-all check-standard ## Lint, test and check the standard of all charts
	$(call print_success,All charts validation complete)

check-standard: ## Check every chart against docs/CHARTS.md
	@python3 .ci/scripts/check_chart_standard.py --charts-dir $(CHARTS_DIR)

test-scripts: ## Run the .ci/scripts tests (CI test:ci-scripts)
	@cd .ci/scripts && uv run -q --no-project --with pytest --with pytest-cov --with pyyaml --with requests pytest

new-chart: ## Create charts/NAME from the standard scaffold (requires NAME=name)
	@echo "$(NAME)" | grep -Eq '^[a-z0-9]([a-z0-9-]*[a-z0-9])?$$' || { echo "NAME must be lowercase letters, digits and dashes"; exit 1; }
	@test ! -e "$(NEW_CHART)" || { echo "$(NEW_CHART) already exists"; exit 1; }
	@mkdir -p "$(dir $(NEW_CHART))"
	@cp -R .ci/scaffold/chart "$(NEW_CHART)"
	@find "$(NEW_CHART)" -type f -exec sed -i.bak 's/chartname/$(NAME)/g' {} +
	@find "$(NEW_CHART)" -name '*.bak' -delete
	$(call print_success,Created $(NEW_CHART) - set the image and ports and probes and uid and README before the first release)

# ============================================================================
# Package Target
# ============================================================================

##@ Packages and versions

package: ## Package chart (requires CHART=name)
	$(call print_header,Packaging Chart: $(CHART))
	@if [ -z "$(CHART)" ]; then \
		echo "$(COLOR_RED)Error: CHART variable required$(COLOR_RESET)"; \
		echo "Usage: make package CHART=<chart-name>"; \
		exit 1; \
	fi
	$(call check_chart_exists,$(CHART))
	@mkdir -p $(PACKAGES_DIR)
	@helm package $(CHARTS_DIR)/$(CHART) -d $(PACKAGES_DIR)
	$(call print_success,Chart $(CHART) packaged successfully)

# ============================================================================
# Version Management
# ============================================================================

version-show: ## Show chart version (requires CHART=name)
	@if [ -z "$(CHART)" ]; then \
		echo "$(COLOR_RED)Error: CHART variable required$(COLOR_RESET)"; \
		echo "Usage: make version-show CHART=<chart-name>"; \
		exit 1; \
	fi
	$(call check_chart_exists,$(CHART))
	@VERSION=$$($(call get_chart_version,$(CHART))); \
	CHART_NAME=$$($(call get_chart_name,$(CHART))); \
	echo "Chart: $$CHART_NAME"; \
	echo "Version: $$VERSION"

version-bump: ## Bump chart version (requires CHART=name TYPE=patch|minor|major; YES=1 skips the question)
	$(call print_header,Bumping Chart Version: $(CHART))
	@if [ -z "$(CHART)" ]; then \
		echo "$(COLOR_RED)Error: CHART variable required$(COLOR_RESET)"; \
		echo "Usage: make version-bump CHART=<chart-name> TYPE=patch"; \
		exit 1; \
	fi
	$(call check_chart_exists,$(CHART))
	@CURRENT_VERSION=$$($(call get_chart_version,$(CHART))); \
	echo "Current version: $$CURRENT_VERSION"; \
	if ! [[ $$CURRENT_VERSION =~ ^[0-9]+\.[0-9]+\.[0-9]+$$ ]]; then \
		echo "$(COLOR_RED)Error: only X.Y.Z versions can be bumped; edit Chart.yaml by hand$(COLOR_RESET)"; \
		exit 1; \
	fi; \
	IFS='.' read -r major minor patch <<< "$$CURRENT_VERSION"; \
	case "$(TYPE)" in \
		major) NEW_VERSION="$$((major + 1)).0.0" ;; \
		minor) NEW_VERSION="$$major.$$((minor + 1)).0" ;; \
		patch) NEW_VERSION="$$major.$$minor.$$((patch + 1))" ;; \
		*) echo "$(COLOR_RED)Error: TYPE must be patch, minor, or major$(COLOR_RESET)"; exit 1 ;; \
	esac; \
	echo "New version: $$NEW_VERSION"; \
	echo ""; \
	if [ -n "$(YES)" ]; then REPLY=y; else read -p "Update Chart.yaml? [y/N] " -n 1 -r; echo; fi; \
	if [[ $$REPLY =~ ^[Yy]$$ ]]; then \
		sed -i.bak "s/^version: .*/version: $$NEW_VERSION/" $(CHARTS_DIR)/$(CHART)/Chart.yaml; \
		rm -f $(CHARTS_DIR)/$(CHART)/Chart.yaml.bak; \
		echo "$(COLOR_GREEN)✓$(COLOR_RESET) Version updated to $$NEW_VERSION"; \
		echo ""; \
		echo "$(COLOR_YELLOW)Next steps:$(COLOR_RESET)"; \
		echo "  1. Review changes: git diff $(CHARTS_DIR)/$(CHART)/Chart.yaml"; \
		echo "  2. Commit: git add $(CHARTS_DIR)/$(CHART)/Chart.yaml && git commit -m 'chore($(CHART)): release $$NEW_VERSION'"; \
		echo "  3. Merge to main: publish:charts publishes and signs it"; \
	else \
		echo "$(COLOR_YELLOW)Version bump cancelled$(COLOR_RESET)"; \
	fi

# ============================================================================
# Utility Targets
# ============================================================================

##@ Utility

login: ## Login to OCI registry
	$(call print_header,Login to OCI Registry)
	@echo "Registry: $(REGISTRY_HOST)"
	@echo "$(COLOR_YELLOW)Note: For Harbor, use a robot account or PAT with 'repository.pull' permission as the password.$(COLOR_RESET)"
	@helm registry login $(REGISTRY_HOST)
	$(call print_success,Logged in to $(REGISTRY_HOST))

list-charts: ## List all available charts
	@echo "$(COLOR_BOLD)Available Charts:$(COLOR_RESET)"
	@for chart in $(CHARTS); do \
		VERSION=$$($(call get_chart_version,$$chart)); \
		CHART_NAME=$$($(call get_chart_name,$$chart)); \
		printf "  $(COLOR_BLUE)%-20s$(COLOR_RESET) %-10s %s\n" "$$chart" "$$VERSION" "$$CHART_NAME"; \
	done

clean: ## Clean packaged charts
	$(call print_header,Cleaning Packages)
	@rm -rf $(PACKAGES_DIR)
	$(call print_success,Cleaned package directory)

# ============================================================================
# Git Integration (Optional)
# ============================================================================

##@ Changed charts

# The scripts validate:charts runs: committed changes, compared to origin/main.
changed-charts: ## List charts changed in git (compared to origin/main)
	@mkdir -p $(PACKAGES_DIR)
	@python3 .ci/scripts/detect_changes.py --output $(PACKAGES_DIR)/changed-charts.txt

validate-changed: changed-charts ## Lint, render and schema-check only the changed charts
	@python3 .ci/scripts/validate_chart.py --input-file $(PACKAGES_DIR)/changed-charts.txt
