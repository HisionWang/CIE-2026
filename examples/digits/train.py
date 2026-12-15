#!/usr/bin/env python3
"""Regenerate the small integer classifier from the original UCI training partition."""

import argparse
import gzip
import hashlib
import io
import json
import os
from pathlib import Path

HERE = Path(__file__).resolve().parent
TRAIN_SHA = "e1b683cc211604fe8fd8c4417e6a69f31380e0c61d4af22e93cc21e9257ffedd"
TEST_SHA = "6ebb3d2fee246a4e99363262ddf8a00a3c41bee6014c373ed9d9216ba7f651b8"


def raw(training=False):
    dataset = "optdigits.tra.gz" if training else "optdigits.tes.gz"
    content = gzip.decompress((HERE / dataset).read_bytes())
    if hashlib.sha256(content).hexdigest() != (TRAIN_SHA if training else TEST_SHA):
        raise ValueError(f"UCI input hash mismatch: {dataset}")
    return content


def train():
    # numpy 1.26.4, CPU only. The inference and verification paths do not
    # require numpy. No statistics or hyperparameters are fitted to test data.
    os.environ.update(OPENBLAS_NUM_THREADS="1", MKL_NUM_THREADS="1", OMP_NUM_THREADS="1")
    import numpy as np
    data = np.loadtxt(io.BytesIO(raw(True)), delimiter=",", dtype=np.int64)
    rng = np.random.RandomState(42)
    weights = [rng.randn(64, 32) / np.sqrt(32), np.zeros(32),
               rng.randn(32, 10) / np.sqrt(16), np.zeros(10)]
    mean = data[:, :64].mean(0)
    x = (data[:, :64] - mean) / 8
    labels = np.eye(10)[data[:, 64]]
    # Adam with a linear learning rate schedule, ReLU and L2 weight decay.
    first = [np.zeros_like(w) for w in weights]
    second = [np.zeros_like(w) for w in weights]
    step = 0
    for epoch in range(80):
        order = rng.permutation(len(data))
        rate = .004 * (1 - epoch / 80) + .0004
        for start in range(0, len(data), 64):
            indices = order[start:start+64]
            step += 1
            batch = x[indices]
            a, b, c, d = weights
            hidden = np.maximum(batch @ a + b, 0)
            z = hidden @ c + d
            ex = np.exp(z - z.max(axis=1, keepdims=True))
            dy = (ex / ex.sum(axis=1, keepdims=True) - labels[indices]) / len(indices)
            dh = (dy @ c.T) * (hidden > 0)
            gradients = (batch.T @ dh + .0005 * a, dh.sum(axis=0),
                         hidden.T @ dy + .0005 * c, dy.sum(axis=0))
            for j, grad in enumerate(gradients):
                first[j] = .9 * first[j] + .1 * grad
                second[j] = .999 * second[j] + .001 * grad * grad
                m = first[j] / (1 - .9**step)
                v = second[j] / (1 - .999**step)
                weights[j] -= rate * m / (np.sqrt(v) + 1.e-8)
    # Fold input centering into the first bias. Choose a power-of-two
    # activation scale from the largest observed training activation.
    a, b, c, d = weights
    s1, s2 = 127 / np.abs(a).max(), 127 / np.abs(c).max()
    w1, w2 = (np.rint(v).astype(np.int64) for v in (a*s1, c*s2))
    b1 = np.rint(b*s1*8 - mean @ w1).astype(np.int64)
    peak = np.max(data[:, :64] @ w1 + b1)
    shift = int(np.ceil(np.log2(peak / 127)))
    b2 = np.rint(d*s2*s1*8 / 2**shift).astype(np.int64)
    return dict(w1=w1.T.tolist(), b1=b1.tolist(), w2=w2.T.tolist(), b2=b2.tolist(), shift=shift)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, help="Optionally write the retrained model")
    args = parser.parse_args()
    model = train()
    if args.out:
        args.out.write_text(json.dumps(model, separators=(",", ":")) + "\n")
    if model != json.loads((HERE / "model.json").read_text()):
        raise SystemExit("Retrained integer weights differ. Check numpy/BLAS versions.")
    print("TRAIN PASS all integer parameters match")
