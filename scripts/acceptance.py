"""Shared acceptance conditions for live simulations and offline evidence."""

import re
from pathlib import Path

from common import require

SUITES = {
    "hello": ("hello.log", ("hello xiangshan, I am ", "IP address ")),
    "existing": ("existing_five_cases.log", ("PASS=5 FAIL=0", "vadd: 2 4 6 8 10 12 14 16")),
    "regression": ("stage3_regression.log", (
        "FUNCTIONAL cases=136 variants=8 baseline=1 PASS=1224 FAIL=0 seed=0x56444f54",
        "STAGE3 PASS")),
    "latency": ("latency_serialized.log", ("LATENCY_CHECK FAIL=0", "STAGE3 PASS")),
    "contract": ("contract.log", ("CONTRACT traps=20 wide=792 acc=924 mixed=132 FAIL=0",)),
    "redirect": ("redirect.log", ("REDIRECT_CHECK vectors=768 FAIL=0",)),
    "extended": ("extended.log", ("EXT_CHECK windows=42 FAIL=0",)),
    "hazards": ("hazards.log", ("HAZARDS traps=2 mask=128 fp=128 branches=128 FAIL=0",)),
    "throughput": ("throughput.log", ("STREAM_CHECK windows=21 chains=8 FAIL=0",)),
    "sweep": ("sweep.log", ("SWEEP_CHECK windows=70 vectors=868 FAIL=0",)),
    "gemv": ("gemv.log", ("GEMV_CHECK windows=21 row_checks=1323 FAIL=0",)),
}
UNIT_MARKERS = ("NEMU_WIDE PASS random=2048", "NEMU_ACC PASS random=2048",
                "NEMU_UNIT PASS random=2048 illegal=20 store_abi=168 abi_bytes=1400 seed=0x56444f54")
KERNEL_MARKERS = ("NEMU_GEMV PASS shapes=133 calls=931 tails=64",
                  "NEMU_SWEEP PASS calls=30 chains=5",
                  "NEMU_EXTENDED PASS calls=84")
FAILURE = re.compile(
    r"ABORT|BAD TRAP|mismatch|FAIL=[1-9]|\bFAIL(?:ED|URE)?\b(?!\s*=0\b)|"
    r"critical[ _-]?error|\btimeout\b|_ERROR\b|assertion failed|Difftest disabled|"
    r"\bdifferent at pc\b|\bEXCEED(?:ED)? (?:MAX )?(?:CYCLE|INSTR)", re.I)


def plain(text):
    return re.sub(r"\x1b\[[0-9;]*m", "", text)


def validate_simulation(text, image, name, markers, reference=None):
    text = plain(text)
    require(not FAILURE.search(text), f"Simulation reported failure marker in {name}")
    require(text.count("Difftest enabled.") == 1 and text.count("HIT GOOD TRAP") == 1,
            f"Missing real DiffTest/GOOD TRAP: {name}")
    references = re.findall(r"^The reference model is (.+)$", text, re.M)
    images = re.findall(r"^The image is (.+)$", text, re.M)
    require(len(references) == 1 and (reference is None or references[0] == str(reference)),
            f"Missing or wrong reference path: {name}")
    require(len(images) == 1 and Path(images[0]).name == f"{image}.bin",
            f"Wrong guest image: {name}")
    for marker in markers:
        require(text.count(marker) == 1, f"Missing or repeated marker {marker!r}: {name}")
    return references[0]
