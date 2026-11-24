.PHONY: install install-geo dev api web test build docker backtest

install:
	cd backend && python -m pip install -r requirements-dev.txt
	cd frontend && npm install

install-geo:
	cd backend && python -m pip install -r requirements-geo.txt

api:
	cd backend && set -a && [ -f ../.env ] && . ../.env; set +a; uvicorn app.main:app --reload --port 8000

web:
	cd frontend && npm run dev

dev:
	$(MAKE) -j2 api web

test:
	cd backend && DRISHTI_MODE=demo python -m pytest -q

build:
	cd frontend && npm run build

docker:
	docker compose up --build

backtest:
	cd backend && set -a && [ -f ../.env ] && . ../.env; set +a; python scripts/backtest.py --city delhi --start 2026-11-01 --end 2026-11-16
