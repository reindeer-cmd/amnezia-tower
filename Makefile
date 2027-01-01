# Amnezia Tower — developer and deployment commands
SHELL := /usr/bin/env bash
POETRY ?= poetry
COMPOSE ?= docker compose
# Tower runs on the local Docker Engine socket; override with DOCKER_CONTEXT=desktop-linux if needed.
DOCKER_CONTEXT ?= default
export DOCKER_CONTEXT
CONTAINER ?= amnezia-vpn-dashboard

.PHONY: help start up tower stop down reset restart build rebuild logs logs-backend ps health shell \
        frontend-install frontend-build frontend-dev typecheck \
        poetry-install poetry-lock backend backend-dev test compose-config deploy clean

help: ## Show available commands
	@awk 'BEGIN {FS = ":.*## "} /^[a-zA-Z0-9_.-]+:.*## / {printf "  \033[36m%-18s\033[0m %s\n", $$1, $$2}' $(MAKEFILE_LIST)

start: ## Build frontend/backend image and start the tower with Docker Compose
	$(COMPOSE) up -d --build

up: start ## Alias for start
tower: start ## Alias for start

build: ## Build the tower Docker image (includes the Vue frontend)
	$(COMPOSE) build

rebuild: ## Rebuild the image and recreate containers
	$(COMPOSE) up -d --build --force-recreate

stop: ## Stop the tower containers
	$(COMPOSE) down

down: stop ## Alias for stop

reset: ## Stop tower and delete its Docker data volume (fresh database/logs)
	$(COMPOSE) down -v --remove-orphans

restart: ## Restart the tower containers
	$(COMPOSE) restart

logs: ## Follow container logs
	$(COMPOSE) logs -f vpn-dashboard

logs-backend: ## Tail the backend log file inside the container
	$(COMPOSE) exec vpn-dashboard tail -f /data/logs/amnezia-tower.log

ps: ## Show container status
	$(COMPOSE) ps

health: ## Check the tower health endpoint
	curl -fsS http://127.0.0.1:8080/healthz && echo

shell: ## Open a shell inside the running tower container
	$(COMPOSE) exec vpn-dashboard sh

compose-config: ## Validate and print the resolved Docker Compose config
	$(COMPOSE) config

poetry-install: ## Install Python dependencies into the Poetry virtualenv
	$(POETRY) install

poetry-lock: ## Refresh poetry.lock after pyproject.toml changes
	$(POETRY) lock

frontend-install: ## Install frontend dependencies locally (Node.js/npm required)
	cd frontend && npm install --no-audit --no-fund

frontend-build: ## Build the Vue frontend into ../static
	cd frontend && npm run build

frontend-dev: ## Run the Vite dev server (proxies /api to the local backend)
	cd frontend && npm run dev

typecheck: ## Type-check the Vue/TypeScript frontend
	cd frontend && npm run typecheck

backend: ## Run the FastAPI backend locally through Poetry
	$(POETRY) run python -m backend.main

backend-dev: ## Run the FastAPI backend locally through Poetry with autoreload
	$(POETRY) run uvicorn backend.api.app:create_app --factory --reload --host $${DASHBOARD_HOST:-127.0.0.1} --port $${DASHBOARD_PORT:-8080}

test: ## Run backend tests through Poetry
	$(POETRY) run pytest

deploy: start ## Deploy the tower via Docker Compose

clean: ## Stop containers (keeps the named data volume)
	$(COMPOSE) down --remove-orphans
