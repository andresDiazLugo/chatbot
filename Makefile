# One command to run the whole stack locally (macOS and Linux).
# On Windows use scripts/dev.ps1 instead; both do the same. See README.md, "Run everything".

PNPM ?= pnpm
API_PORT ?= 8000
API_URL ?= http://localhost:$(API_PORT)

.PHONY: help dev db stop backend dashboard contracts

help:
	@echo "make dev        Start PostgreSQL and Mailpit, then the API and the dashboard (Ctrl+C stops both)"
	@echo "make db         Start only PostgreSQL and Mailpit"
	@echo "make stop       Stop PostgreSQL and Mailpit"
	@echo "make backend    Start only the API   (http://localhost:$(API_PORT))"
	@echo "make dashboard  Start only the dashboard (http://localhost:5173)"
	@echo "make contracts  Regenerate contracts/ (the API contract for the frontends) after changing the API"

dev: db
	@$(MAKE) -j2 backend dashboard

db:
	@docker compose up -d --wait postgres mailpit

stop:
	@docker compose stop postgres mailpit

backend:
	@test -f backend/.env || { echo "backend/.env is missing. Run: cd backend && uv run python -m app.cli setup"; exit 1; }
	@cd backend && uv run uvicorn app.main:app --reload --port $(API_PORT)

dashboard:
	@test -d dashboard-app/node_modules || $(PNPM) --dir dashboard-app install --frozen-lockfile
	@cd dashboard-app && VITE_API_URL=$(API_URL) $(PNPM) dev

contracts:
	@cd backend && uv run python -m app.cli export-contracts
