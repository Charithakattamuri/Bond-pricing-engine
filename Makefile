IMAGE ?= bondengine

.PHONY: run test bench serve run-local test-local docker-test

# ONE-COMMAND RUN (builds the container and runs the end-to-end demo + invariant checks)
run:
	docker build -t $(IMAGE) . && docker run --rm $(IMAGE)

test docker-test:
	docker build -t $(IMAGE) . && docker run --rm $(IMAGE) pytest -q

# Web UI + API on http://localhost:8000
serve:
	docker build -t $(IMAGE) . && docker run --rm -p 8000:8000 $(IMAGE) python run.py serve --host 0.0.0.0

bench:
	docker build -t $(IMAGE) . && docker run --rm $(IMAGE) python benchmarks/bench_batch.py

# Without Docker (needs uv: https://docs.astral.sh/uv/)
run-local:
	uv sync --frozen && uv run --no-sync python run.py demo

test-local:
	uv sync --frozen && uv run --no-sync pytest -q
