"""Bit-exact digit inference and weight packing. Only the Python standard library is required."""

import json
from functools import lru_cache
from pathlib import Path

from train import raw

HERE = Path(__file__).resolve().parent
KERNELS = ("scalar", "row", "column", "dot", "acc")
NSAMPLES = 20
ABI_ROWS = 1797


def check(test, message):
    if not test:
        raise ValueError(message)


@lru_cache(maxsize=1)
def network():
    net = json.loads((HERE / "model.json").read_text())
    check(net["shift"] == 6, "Activation shift does not match vector.S")
    for i, rows, cols in ((1, 32, 64), (2, 10, 32)):
        w, b = net[f"w{i}"], net[f"b{i}"]
        check(len(w) == len(b) == rows and all(len(r) == cols for r in w), "Model dimensions")
        check(all(type(a) is int and -127 <= a <= 127 for row in w for a in row),
              "Non-integer or out-of-range weights")
        # Any prefix or strided subset, including the four partial sums in the
        # column kernel, lies in these bounds for all legal classifier inputs.
        for row, bias in zip(w, b):
            peak = 16 if i == 1 else 127
            low = sum(min(v, 0) for v in row) * peak
            high = sum(max(v, 0) for v in row) * peak
            bound = 1 << (15 if i == 1 else 31)
            check(-bound <= low <= high < bound, "Accumulator may overflow")
            check(type(bias) is int and -(1 << 31) <= low + bias and
                  high + bias + 32 < 1 << 31, "Bias out of range")
    return net


@lru_cache(maxsize=1)
def dataset():
    rows = [tuple(map(int, line.split(b","))) for line in raw().splitlines()]
    check(len(rows) == ABI_ROWS and all(len(r) == 65 and 0 <= r[-1] < 10 and
          min(r[:64]) >= 0 and max(r[:64]) <= 16 for r in rows), "Wrong UCI test data")
    return [(r[:64], r[64]) for r in rows]


def predict(x):
    net = network()

    def layer(i, inputs):
        return [sum(a*b for a, b in zip(row, inputs, strict=True)) + bias
                for row, bias in zip(net[f"w{i}"], net[f"b{i}"], strict=True)]

    hidden = [min(127, max(0, (v + 32) >> 6)) for v in layer(1, x)]
    logits = layer(2, hidden)
    return hidden, logits, logits.index(max(logits))


def checksum(hidden, logits):
    h = 2166136261
    for v in hidden + logits:
        h = ((h ^ v) * 16777619) & 0xffffffff
    return h


def pack(weights, block, strip):
    return [v for first in range(0, len(weights), block)
            for k in range(0, len(weights[0]), strip)
            for row in weights[first:first+block] for v in row[k:k+strip]]


def fixture():
    """Build-time weights only. Test labels, hidden and logits never enter classify()."""
    net = network()
    out = [f"#define NTEST {NSAMPLES}"]

    def array(name, values, bits=8):
        width = len(values[0]) if isinstance(values[0], (tuple, list)) else 0
        size = f"[{len(values)}]" + (f"[{width}]" if width else "")
        data = json.dumps(values, separators=(",", ":")).replace("[", "{").replace("]", "}")
        out.append(f"static const int{bits}_t {name}{size} ALIGNED = {data};")

    for i in (1, 2):
        w = net[f"w{i}"]
        array(f"b{i}", net[f"b{i}"], 32)
        array(f"w{i}", w)
        array(f"col{i}", [v for col in zip(*w, strict=True) for v in col], 8 if i == 1 else 16)
        array(f"short{i}", pack(w, 4, 32))
        array(f"acc{i}", pack(w, 8, 16))
    examples = dataset()[:NSAMPLES]
    outputs = [predict(x) for x, _ in examples]
    array("input_data", [x for x, _ in examples])
    array("labels", [y for _, y in examples])
    array("hidden", [h for h, _, _ in outputs])
    array("gold", [z for _, z, _ in outputs], 32)
    array("prediction", [b for _, _, b in outputs])
    return "\n".join(out) + "\n"


if __name__ == "__main__":
    correct = sum(predict(x)[2] == y for x, y in dataset())
    print(f"Integer top-1 {correct}/{ABI_ROWS} ({correct / ABI_ROWS:.2%})")
