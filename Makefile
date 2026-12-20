# One command each: make install | make test | make lint
VENV := $(CURDIR)/backend/.venv
PIP := "$(VENV)/bin/python" -m pip --disable-pip-version-check
BIN ?= $(HOME)/.local/bin

install:
	cd frontend && npm ci && npm run build
	python3 -m venv "$(VENV)"
	$(PIP) install -r backend/requirements.txt
	$(PIP) install --no-deps --editable ./backend
	@mkdir -p "$(BIN)"
	@link="$(BIN)/shenanigans"; target="$(VENV)/bin/shenanigans"; \
	if [ "$$(readlink "$$link")" = "$$target" ]; then :; \
	elif [ -e "$$link" ] || [ -L "$$link" ]; then \
		echo "$$link already exists and is not from this checkout: remove it, or pass BIN=/another/folder" >&2; exit 1; \
	else ln -s "$$target" "$$link"; fi

dev:
	$(PIP) install -q -r backend/requirements-dev.txt

test: dev
	cd backend && "$(VENV)/bin/python" -m pytest -q

lint: dev
	cd backend && "$(VENV)/bin/python" -m ruff check .
	cd frontend && npm run lint

.PHONY: install dev test lint
