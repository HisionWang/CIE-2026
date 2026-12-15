PYTHON ?= python3
RUN = PYTHON="$(PYTHON)" bash ./run.sh

.PHONY: all fetch patch doctor build nemu emu apps test unit kernels hello stage2 regression latency throughput contract gemv sweep hazards extended redirect analyze check selftest package slice sta route power prove ppa-tools fu-sta fu-route fu-test parent-test network-sta network-route feedback steady events original baseline original-route original-network digits equivalence clean help
.DEFAULT_GOAL := help
.NOTPARALLEL:

help:
	@printf '%s\n' \
	  'make all                    Fetch, patch, build, test and summarize all measurements' \
	  'make fetch CACHE=/xs-env    Optional read-only local Git object cache' \
	  'make patch check            Apply patches and verify complete source hashes' \
	  'make doctor                 Check host tools; never installs OS packages' \
	  'make build                  Build NEMU, MinimalConfig emu and eleven test images' \
	  'make nemu | emu | apps       Build an individual component' \
	  'make test                   Run all required tests with DiffTest enabled' \
	  'make unit | kernels | hello | stage2 | regression | latency | contract | throughput | gemv | sweep | hazards | extended | redirect' \
	  'make analyze                Validate logs and write CSV, JSON and result tables' \
	  'make slice                  Check all datapaths with the cycle-level scoreboard' \
	  'make ppa-tools              Optional local OpenROAD, OpenSTA and sv2v on Ubuntu x86-64' \
	  'make sta | route            Map to two cell libraries, optionally route Nangate45' \
	  'make layout                 Extract DEF placement and critical nets after make route' \
	  'make power                  Estimate activity-based power from the latest make route' \
	  'make fu-sta | fu-route      Measure actual generated execution units after make emu' \
	  'make prove                  Prove emitted dot arithmetic and enable alignment after make emu' \
	  'make fu-test                Check generated ALU and MAC including back-to-back issue' \
	  'make parent-test            Replay redirects and mixed ops on the generated VF execution units' \
	  'make network-sta            Map the actual vector scheduler and bypass logic to Nangate45' \
	  'make network-route          Route the VF operand network and vector scheduler after network-sta' \
	  'make steady                 Repeat dependency sweep over 1024 and 4096 operations' \
	  'make feedback               Time register-to-register forwarding after parent-test and network-sta' \
	  'make digits                 Time a quantized MLP and check all 1797 examples on NEMU' \
	  'make events                 Trace real issue, squash, writeback and commit with DiffTest' \
	  'make baseline               Build the pre-change RTL/NEMU in a separate directory' \
	  'make mac-proof              Prove retimed MAC equality against the original RTL' \
	  'make original               Run the same latency/throughput/sweep images on the old core' \
	  'make original-route         Measure the original execution units in the same physical flow' \
	  'make original-network       Measure original scheduler and bypass network' \
	  'make equivalence            Compare Nangate45 logic before and after routing' \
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
unit kernels hello regression latency throughput contract gemv sweep hazards extended redirect:
	$(RUN) test --suite $@
stage2:
	$(RUN) test --suite existing
slice sta route fu-sta fu-route:
	$(RUN) ppa $@ $(PPA_ARGS)
fu-test parent-test network-sta network-route feedback steady events digits layout equivalence power prove ppa-tools:
	$(RUN) $@ $(PPA_ARGS)
baseline:
	$(RUN) baseline $(if $(CACHE),--cache "$(CACHE)",)
ifndef ORIGINAL_DEPS
ORIGINAL_DEPS := $(if $(VDOT_BUILD),$(VDOT_BUILD),.build)/original/xs-env
original original-route original-network mac-proof: baseline
endif
mac-proof:
	$(RUN) mac-proof --original-rtl "$(ORIGINAL_DEPS)/XiangShan/build/rtl" $(PPA_ARGS)
original:
	$(RUN) original --original-deps "$(ORIGINAL_DEPS)"
original-network:
	$(RUN) network-sta --original-rtl "$(ORIGINAL_DEPS)/XiangShan/build/rtl"
original-route:
	$(RUN) ppa fu-route --original-rtl "$(ORIGINAL_DEPS)/XiangShan/build/rtl" $(PPA_ARGS)
analyze selftest package:
	$(RUN) $@

clean:
	rm -rf -- .deps .build results dist
