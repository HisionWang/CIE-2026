PYTHON ?= python3
RUN = PYTHON="$(PYTHON)" bash ./run.sh

.PHONY: all fetch patch doctor build nemu emu apps test unit hello stage2 regression latency analyze check selftest package clean help
.DEFAULT_GOAL := help
.NOTPARALLEL:

help:
	@printf '%s\n' \
	  'make all                    Fetch, patch, build, test and summarize latency' \
	  'make fetch CACHE=/xs-env    Optional read-only local Git object cache' \
	  'make patch check            Apply patches and verify complete source hashes' \
	  'make doctor                 Check host tools; never installs OS packages' \
	  'make build                  Build NEMU, MinimalConfig emu and four test images' \
	  'make nemu | emu | apps       Build an individual component' \
	  'make test                   Run all required tests with DiffTest enabled' \
	  'make unit | hello | stage2 | regression | latency' \
	  'make analyze                Validate logs; write CSV, JSON and a result table' \
	  'make selftest               Optional script regression tests, no RTL needed' \
	  'make package                Optional submission archive' \
	  'make clean                  Remove local .deps/, .build/, results/ and dist/'

all:
	$(RUN) all $(if $(CACHE),--cache "$(CACHE)",)

fetch:
	$(RUN) fetch $(if $(CACHE),--cache "$(CACHE)",)
patch:
	$(RUN) patch
check:
	$(RUN) check
doctor:
	$(RUN) doctor
build:
	$(RUN) build
nemu emu apps:
	$(RUN) build --component $@
test:
	$(RUN) test
unit hello regression latency:
	$(RUN) test --suite $@
stage2:
	$(RUN) test --suite existing
analyze selftest package:
	$(RUN) $@

clean:
	rm -rf -- .deps .build results dist
