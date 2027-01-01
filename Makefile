# Amnezia Tower — developer and deployment commands
SHELL := /usr/bin/env bash
POETRY ?= poetry
COMPOSE ?= docker compose
# Tower runs on the local Docker Engine socket; override with DOCKER_CONTEXT=desktop-linux if needed.
DOCKER_CONTEXT ?= default
export DOCKER_CONTEXT
CONTAINER ?= amnezia-vpn-dashboard
DB_BACKEND ?= sqlite

.PHONY: help start start-sqlite start-postgres up tower stop down reset nuke reset-all wipe restart build rebuild \
        dev dev-sqlite dev-postgres watch \
        logs logs-backend logs-postgres ps health shell db-shell \
        frontend-install frontend-build frontend-dev typecheck \
        poetry-install poetry-lock migrate migration-new backend backend-dev test \
        compose-config deploy clean

help: ## Show available commands
	@awk 'BEGIN {FS = ":.*## "} /^[a-zA-Z0-9_.-]+:.*## / {printf "  \033[36m%-18s\033[0m %s\n", $$1, $$2}' $(MAKEFILE_LIST)

start: ## Build frontend/backend image and start the tower with Docker Compose (SQLite by default)
	$(COMPOSE) up -d --build

start-sqlite: ## Start the tower with the SQLite backend (DASHBOARD_DB_BACKEND=sqlite)
	DASHBOARD_DB_BACKEND=sqlite $(COMPOSE) up -d --build

start-postgres: ## Start the tower with the PostgreSQL backend (DASHBOARD_DB_BACKEND=postgres)
	DASHBOARD_DB_BACKEND=postgres $(COMPOSE) up -d --build

up: start ## Alias for start
tower: start ## Alias for start

dev: ## Run Docker Compose dev watch mode (SQLite by default; reloads on file changes)
	DASHBOARD_DB_BACKEND=$(DB_BACKEND) $(COMPOSE) watch

dev-sqlite: ## Dev watch mode with the SQLite backend
	DASHBOARD_DB_BACKEND=sqlite $(COMPOSE) watch

dev-postgres: ## Dev watch mode with the PostgreSQL backend
	DASHBOARD_DB_BACKEND=postgres $(COMPOSE) watch

watch: dev ## Alias for dev

build: ## Build the tower Docker image (includes the Vue frontend)
	$(COMPOSE) build

rebuild: ## Rebuild the image and recreate containers
	$(COMPOSE) up -d --build --force-recreate

stop: ## Stop the tower and PostgreSQL containers (keeps data volumes)
	$(COMPOSE) down

down: stop ## Alias for stop

reset: ## Stop containers and delete ALL tower data volumes (SQLite DB, Postgres, logs = fresh)
	$(COMPOSE) down -v --remove-orphans

nuke: ## Full reset: remove tower containers, images, DB/volume data and local runtime files (keeps .env/clients.json)
	-$(COMPOSE) down -v --remove-orphans --rmi local
	-docker rm -f $(CONTAINER) amnezia-vpn-dashboard-postgres
	-docker volume ls -q --filter label=com.docker.compose.project=$${COMPOSE_PROJECT_NAME:-$$(basename "$$PWD")} | xargs -r docker volume rm -f
	-docker volume rm -f vpn-dashboard_vpn-dashboard-data vpn-dashboard_vpn-dashboard-postgres vpn-dashboard-data vpn-dashboard-postgres
	rm -rf data logs
	find . -maxdepth 2 -type f \( -name '*.db' -o -name '*.db-wal' -o -name '*.db-shm' -o -name '*.sqlite' -o -name '*.sqlite3' \) -delete
	@echo "Tower fully reset (containers, volumes, local runtime files and image removed)."
	@echo "Start a fresh tower with: make start  (or make start-postgres)"

reset-all: nuke ## Alias for nuke
wipe: nuke ## Alias for nuke

restart: ## Restart the tower containers
	$(COMPOSE) restart

logs: ## Follow tower container logs
	$(COMPOSE) logs -f vpn-dashboard

logs-backend: ## Tail the backend log file inside the tower container
	$(COMPOSE) exec vpn-dashboard tail -f /data/logs/amnezia-tower.log

logs-postgres: ## Follow PostgreSQL container logs
	$(COMPOSE) logs -f postgres

ps: ## Show container status
	$(COMPOSE) ps

health: ## Check the tower health endpoint
	curl -fsS http://127.0.0.1:8080/healthz && echo

shell: ## Open a shell inside the running tower container
	$(COMPOSE) exec vpn-dashboard sh

db-shell: ## Open psql in the PostgreSQL container
	$(COMPOSE) exec postgres sh -c 'psql -U "$$POSTGRES_USER" -d "$$POSTGRES_DB"'

compose-config: ## Validate and print the resolved Docker Compose config
	$(COMPOSE) config

poetry-install: ## Install Python dependencies into the Poetry virtualenv
	$(POETRY) install

poetry-lock: ## Refresh poetry.lock after pyproject.toml changes
	$(POETRY) lock

migrate: ## Apply Alembic migrations using current environment settings
	$(POETRY) run alembic upgrade head

migration-new: ## Generate an Alembic autogenerate migration: make migration-new m="add table"
	@test -n "$(m)" || (echo 'Usage: make migration-new m="description"'; exit 2)
	$(POETRY) run alembic revision --autogenerate -m "$(m)"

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

clean: ## Stop containers and remove orphan containers (keeps data volumes)
	$(COMPOSE) down --remove-orphans
