PY ?= .venv/Scripts/python
ifeq ($(OS),)
PY = .venv/bin/python
endif

.PHONY: install scan offline api ui test lint eval export sample

install:
	python -m venv .venv && $(PY) -m pip install -r requirements.txt

scan:            ## full scan of every enabled source
	$(PY) -m app.cli scan

offline:         ## replay the last scan from the raw cache (no network)
	$(PY) -m app.cli scan --offline

api:
	$(PY) -m uvicorn app.api.main:app --port 8000

ui:
	$(PY) -m streamlit run ui/streamlit_app.py

test:
	$(PY) -m pytest -q

lint:
	$(PY) -m ruff check app eval tests ui

eval:
	$(PY) -m eval.run_eval

sample:          ## write the committed sample-run exports
	$(PY) -m app.cli export --out data/exports --prefix sample_run
