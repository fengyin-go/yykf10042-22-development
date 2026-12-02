.PHONY: install backend frontend test replay

install:
	cd backend && python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
	cd frontend && npm ci

backend:
	cd backend && ./run.sh

frontend:
	cd frontend && npm run dev

test:
	cd backend && .venv/bin/python -m unittest app.tests.test_handover -v

replay:
	cd backend && .venv/bin/python -m app.scenarios.run
