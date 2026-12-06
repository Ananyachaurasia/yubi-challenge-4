IMG ?= yubi-voice-audit

.PHONY: run run-local test bench clean

# One command: build the container and run the full pipeline end-to-end (< 3 min).
run:
	docker build -t $(IMG) .
	docker run --rm -v "$(CURDIR)/results:/app/results" $(IMG)

# Same thing without Docker (Python 3.12, standard library only).
run-local:
	PYTHONPATH=src python3 -m voiceaudit.cli demo

test:
	PYTHONPATH=src python3 -m pytest -q

bench:
	PYTHONPATH=src python3 -m voiceaudit.cli bench

clean:
	rm -rf results .pytest_cache **/__pycache__
