# One command each: make install | make test | make lint
UV ?= uv

install:
	cd frontend && npm ci && npm run build
	$(UV) tool install --editable ./backend

test:
	cd backend && $(UV) run pytest -q

lint:
	cd backend && $(UV) run ruff check .
	cd frontend && npm run lint

.PHONY: install test lint
