.PHONY: test lint fmt check backup watch doctor art

PYTHON ?= python

test:
	$(PYTHON) -m pytest -q

lint:
	$(PYTHON) -m ruff check bot streamer api tests scripts netlify

fmt:
	$(PYTHON) -m ruff check --fix bot streamer api tests scripts netlify

check: lint test

backup:
	$(PYTHON) scripts/backup_data.py

watch:
	$(PYTHON) scripts/watch_worker.py

doctor:
	$(PYTHON) scripts/doctor.py

probe-stations:
	$(PYTHON) scripts/probe_stations.py

art:
	$(PYTHON) scripts/sync_bundled_art.py
	$(PYTHON) scripts/fetch_station_art.py --skip-existing
	$(PYTHON) scripts/seed_art_from_local.py