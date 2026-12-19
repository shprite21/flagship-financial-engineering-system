# Linux maintainer checks. Native Windows verification remains verify-v2.ps1.
.DEFAULT_GOAL := help
PYTHON ?= python3.12
NODE ?= node
NPM ?= npm
ENGINE_VENV ?= $(CURDIR)/.tools/fes-linux-venv
ENGINE_PYTHON ?= $(ENGINE_VENV)/bin/python

.PHONY: help check-linux-tools setup-linux verify-linux verify-ledgers verify-public-tools verify-review-research check-linux-engine test-linux-engine test-linux-web test-linux-gateway build-linux-web

help:
	@printf '%s\n' \
	  'make setup-linux         Install the engine and web lockfiles (Python 3.12, Node 24).' \
	  'make verify-linux        Run retained ledgers, offline fixture tests, engine, gateway, web and build.' \
	  'make verify-ledgers      Check committed derived ledgers and source hashes (full Git history).' \
	  'make verify-public-tools Test public-data tooling with offline fixtures; no downloads.' \
	  'make verify-review-research Test offline risk diagnostics and paired hedge/pricer experiments.' \
	  'Use a separate checkout on WSL; node_modules contains platform-specific packages.' \
	  'Private raw-price replay, Windows native launch, and provider/broker access are not verified.'

check-linux-tools:
	@test "$$(uname -s)" = Linux || { echo 'Use Linux/WSL or verify-v2.ps1 on Windows.' >&2; exit 1; }
	@test ! -e apps/web/node_modules/.bin/vinext.cmd || \
	  { echo 'Windows web dependencies detected. Use a separate Linux/WSL checkout.' >&2; exit 1; }
	@"$(PYTHON)" -c 'import sys; sys.exit(0 if sys.version_info[:2] == (3, 12) else "Linux verification requires Python 3.12.")'
	@"$(NODE)" -e 'if (process.versions.node.split(".")[0] !== "24") { console.error("Linux verification requires Node 24."); process.exit(1); }'

setup-linux: check-linux-tools
	"$(PYTHON)" -m venv "$(ENGINE_VENV)"
	"$(ENGINE_VENV)/bin/python" -m pip --disable-pip-version-check install -r apps/engine/requirements.lock.txt
	"$(ENGINE_VENV)/bin/python" -m pip --disable-pip-version-check check
	cd apps/web && "$(NPM)" run install:ci

# No user HOME or exported credentials enter the test suite. Loopback fixtures
# still work on hosted Linux; this is not a network sandbox.
verify-linux: private MAKEOVERRIDES :=
verify-linux: check-linux-tools check-linux-engine
	@scratch=$$(mktemp -d) || exit 1; \
	trap 'rm -rf -- "$$scratch"' EXIT; \
	env -i MAKEFLAGS="$$MAKEFLAGS" PATH="$$PATH" HOME="$$scratch" TMPDIR="$$scratch" LANG=C.UTF-8 TZ=UTC CI="$${CI:-}" \
	  OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 PYTHONNOUSERSITE=1 \
	  PYTHONDONTWRITEBYTECODE=1 PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 \
	  "$(MAKE)" PYTHON="$(PYTHON)" NODE="$(NODE)" ENGINE_PYTHON="$(ENGINE_PYTHON)" \
	  verify-ledgers verify-public-tools verify-review-research test-linux-engine test-linux-web test-linux-gateway build-linux-web

check-linux-engine:
	@test -x "$(ENGINE_PYTHON)" || { echo 'Missing engine environment: run make setup-linux.' >&2; exit 1; }
	@"$(ENGINE_PYTHON)" -c 'import sys; sys.exit(0 if sys.version_info[:2] == (3, 12) else "Use a Python 3.12 engine environment.")'

verify-ledgers:
	@git cat-file -e b1e0f25ffdd9cad6f0118c412817830398de94b8^{commit} 2>/dev/null || \
	  { echo 'Archived study source is missing. Use a full Git checkout (git fetch --unshallow for a shallow clone).' >&2; exit 1; }
	"$(PYTHON)" -B research/validation/verify.py
	"$(PYTHON)" -B research/allocation/verify.py
	@echo 'Verified derived results only; private raw-price replay was not run.'

verify-public-tools:
	"$(PYTHON)" -B -m unittest discover -s research/public-replay -v

verify-review-research: check-linux-engine
	"$(ENGINE_PYTHON)" -B -m unittest discover -v -s research/engine-improvements/risk
	"$(ENGINE_PYTHON)" -B -m unittest discover -v -s research/engine-improvements/hedge-frontier
	"$(ENGINE_PYTHON)" -B -m pytest -q -p no:cacheprovider research/validation/hmm_exact

test-linux-engine:
	cd apps/engine && "$(ENGINE_PYTHON)" -B -m pytest --tb=short

test-linux-web:
	cd apps/web && "$(NODE)" --test tests/*.test.mjs
	"$(NODE)" --test research/execution/paper-receipt.test.mjs

test-linux-gateway:
	cd apps/web && Q_ENGINE_PYTHON="$(ENGINE_PYTHON)" "$(NODE)" --test ../gateway/tests/*.test.mjs

build-linux-web:
	cd apps/web && "$(NODE)" node_modules/typescript/bin/tsc --noEmit --incremental false
	cd apps/web && "$(NODE)" node_modules/vinext/dist/cli.js build
