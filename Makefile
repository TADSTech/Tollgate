.PHONY: dev demo test lint

dev:
	uv run tollgate dev

demo:
	uv run tollgate demo

test:
	uv run pytest -q

lint:
	uv run ruff check src tests && uv run ruff format --check src tests
