.PHONY: setup install dev test lint docker-up docker-down

setup: install
	@test -f .env || (cp .env.example .env && echo "Created .env — fill in OPENAI_API_KEY and ELECTIONDATA_API_KEY before running 'make dev'.")

install:
	uv sync

dev:
	uv run uvicorn electiondata_chatbot_api.main:app --reload --port 8001

test:
	uv run pytest

lint:
	uv run ruff check src tests

docker-up:
	docker compose up --build

docker-down:
	docker compose down
