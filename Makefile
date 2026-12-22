# Same checks as .github/workflows/ci.yml, for running before a push.
PYTHON ?= python3

.PHONY: help install lint js-check js-test test coverage check run clean

help:
	@echo "make install   install Python dependencies plus coverage and ruff"
	@echo "make lint      ruff check"
	@echo "make js-check  syntax check of the dashboard ES modules"
	@echo "make js-test   dashboard unit tests (node --test)"
	@echo "make test      Python unit tests"
	@echo "make coverage  Python tests with the CI coverage gate (80%)"
	@echo "make check     everything CI runs in the test job"
	@echo "make run       start the server without the Arduino (AGV_ARDUINO_ENABLED=0)"

install:
	$(PYTHON) -m pip install -r requirements.txt coverage ruff

lint:
	ruff check .

js-check:
	@tmp=$$(mktemp -d); \
	for f in pc_agv/web/static/painel.js pc_agv/web/static/js/*.js; do \
		cp "$$f" "$$tmp/verificar.mjs"; \
		node --check "$$tmp/verificar.mjs" || { echo "syntax error in $$f"; rm -rf "$$tmp"; exit 1; }; \
	done; rm -rf "$$tmp"; echo "JavaScript syntax ok"

js-test:
	node --test tests/js/*.test.mjs

test:
	$(PYTHON) -m unittest discover -s tests

coverage:
	$(PYTHON) -m coverage run --source=pc_agv -m unittest discover -s tests
	$(PYTHON) -m coverage report --fail-under=80

check: lint js-check js-test coverage

run:
	AGV_ARDUINO_ENABLED=0 $(PYTHON) -m pc_agv.iniciar_sistema

clean:
	rm -rf .coverage htmlcov build dist
	find . -name __pycache__ -type d -prune -exec rm -rf {} +
