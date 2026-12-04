IMAGE ?= bondengine

.PHONY: run test bench run-local test-local docker-test

# ONE-COMMAND RUN (builds the container and runs the end-to-end demo + invariant checks)
run:
	docker build -t $(IMAGE) . && docker run --rm $(IMAGE)

test docker-test:
	docker build -t $(IMAGE) . && docker run --rm $(IMAGE) pytest -q

bench:
	docker build -t $(IMAGE) . && docker run --rm $(IMAGE) python benchmarks/bench_batch.py

# Without Docker (needs uv: https://docs.astral.sh/uv/)
run-local:
	uv sync --frozen && uv run --no-sync python run.py demo

test-local:
	uv sync --frozen && uv run --no-sync pytest -q
