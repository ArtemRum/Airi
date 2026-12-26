.PHONY: install setup setup-voice backend frontend test lint build dev

install:
	bash scripts/install.sh

setup:
	cd backend && uv sync
	cd frontend && npm install

setup-voice:
	cd backend && uv sync --extra voice-stt --extra voice-tts

backend:
	cd backend && uv run uvicorn companion.main:app --app-dir src --reload --host 127.0.0.1 --port 8000

frontend:
	cd frontend && npm run dev -- --host 127.0.0.1

test:
	cd backend && uv run pytest -q
	cd frontend && npm test

lint:
	cd backend && uv run ruff check src tests
	cd frontend && npm run typecheck

build:
	cd frontend && npm run build

dev:
	bash scripts/dev.sh
