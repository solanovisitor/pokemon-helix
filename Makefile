.DEFAULT_GOAL := help
.PHONY: help setup demo test smoke container-smoke setup-adaptive bootstrap-adaptive test-adaptive check-public

UV ?= uv
PYTHON ?= python3
HELIX_SMOKE_IMAGE ?= helix-lab-public-smoke:local

help:
	@printf '%s\n' 'make setup            Prepare Python 3.12 from the dependency lock' 'make demo             Compare the two synthetic lab conditions' 'make test             Run the public host unit suite' 'make smoke            Test the real loopback service and durable replay' 'make container-smoke  Test the service in restricted Linux ARM64 Docker'
	@printf '%s\n' 'make setup-adaptive   Prepare the separate adaptive Python environment' 'make bootstrap-adaptive Reconstruct/verify adaptive native source (first run downloads upstream)' 'make test-adaptive    Build the host preprocessor and run adaptive tests offline' 'make check-public     Verify file inventories, links, hashes and synthetic identities'

setup:
	$(UV) sync --locked --python 3.12 --extra generation

demo:
	$(UV) run --offline --frozen python -m companion.demo

test:
	$(UV) run --offline --frozen python -m unittest discover -s tests -v

smoke:
	$(UV) run --offline --frozen python platform/rg34xx/smoke.py

setup-adaptive:
	$(UV) sync --project adaptive --locked --python 3.12 --extra generation

bootstrap-adaptive:
	$(PYTHON) scripts/bootstrap-game.py --bundle adaptive/native-source --destination adaptive/game

test-adaptive:
	$(MAKE) -C adaptive/game/tools/preproc
	$(UV) run --directory adaptive --offline --frozen python -m unittest discover -s tests -v

check-public:
	$(PYTHON) scripts/check-public.py
	$(PYTHON) scripts/check-public-native-fixtures.py
	$(PYTHON) scripts/check-adaptive-public.py

container-smoke:
	docker build --platform linux/arm64 -f platform/rg34xx/Dockerfile -t "$(HELIX_SMOKE_IMAGE)" .
	docker run --rm --platform linux/arm64 --network none --read-only --tmpfs /tmp:rw,noexec,nosuid,size=16m --cap-drop ALL --security-opt no-new-privileges --pids-limit 64 --memory 256m --cpus 1 "$(HELIX_SMOKE_IMAGE)"
