VERSION ?= v1_baseline

.PHONY: install check test-live download ingest index eval-smoke eval-full mcp-server api ui

install:
	uv sync

check:
	uv run ruff check .
	uv run ruff format --check .
	uv run pytest -m "not live" -q

test-live:
	uv run pytest -m live -q

download:
	uv run python scripts/download_sec.py

ingest:
	uv run python -m fin_agent.ingestion.cli

index:
	uv run python -m fin_agent.retrieval.cli

eval-smoke:
	uv run python -m fin_agent.evaluation.runner --config configs/$(VERSION).yaml --smoke

eval-full:
	uv run python -m fin_agent.evaluation.runner --config configs/$(VERSION).yaml

mcp-server:
	uv run python -m fin_agent.mcp_server.server

api:
	uv run uvicorn fin_agent.api.app:app --reload

ui:
	uv run streamlit run src/fin_agent/ui/streamlit_app.py
