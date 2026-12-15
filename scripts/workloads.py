"""Host-side models of the target recurrences, GEMV, and retirement windows."""

SAMPLES = 7
LENGTHS = (16, 64, 256)
SHAPES = ((4, 64), (7, 131), (16, 512))
CHAINS = (1, 2, 4, 8, 16)
KERNELS = ("reduce", "dot", "mac", "mac4", "mul4", "dot4", "acc4")
TRAP_WORDS = (
    0xC020820B, 0xC220920B, 0xC620820B, 0xC220820B, 0xC220820B,
    0xC220820B, 0xC223020B, 0xC220820B, 0xC220820B, 0xC220820B,
    0xC220820B, 0xC220820B, 0xCA20820B, 0xCA20820B, 0xCA23020B,
    0xD220820B, 0xD220820B, 0xD020820B, 0xC220820B, 0xD3FF020B,
)
MASK32 = (1 << 32) - 1


def words(x):
    while True:
        x ^= (x << 13) & MASK32
        x ^= x >> 17
        x ^= (x << 5) & MASK32
        yield x


def signed_byte(x):
    return (x + 128) % 256 - 128


def checksum(values):
    result = 2166136261
    for value in values:
        result = ((result ^ (value & MASK32)) * 16777619) & MASK32
    return result


def stream_hashes():
    rng = words(0x54505554)
    hashes = {}
    for sample in range(SAMPLES):
        values = [next(rng) for _ in range(8)]
        # A dot writes a 32-bit result into an otherwise zero vector.
        for step in range(1, max(LENGTHS) // 8 + 1):
            values = [sum(signed_byte(x >> (8 * j)) * c for j, c in
                          enumerate((63, -11, 5, -3))) & MASK32 for x in values]
            if step * 8 in LENGTHS:
                hashes[sample, step * 8] = checksum(values)
    return hashes


def gemv_hashes():
    hashes = {}
    for rows, cols in SHAPES:
        rng = words(0x47454D56 ^ cols)
        for sample in range(SAMPLES):
            x = [signed_byte(next(rng)) for _ in range(cols)]
            # Padding consumes no PRNG words. Recompute every scalar row.
            y = [sum(xi * signed_byte(next(rng)) for xi in x) for _ in range(rows)]
            hashes[sample, rows, cols] = checksum(y)
    return hashes


def gemv_retired(rows, cols):
    """Count instructions strictly between matching rdinstret observations.

    The fences and counter reads contribute four. Row-wise kernels execute
    64-byte tiles and a scalar remainder. Blocked kernels consume 8- or 16-byte
    vectors with one final partial iteration. Remaining rows use height 1.
    """
    assert rows > 0 and cols > 0
    tiles, tail = divmod(cols, 64)
    counts = {}
    for kernel, overhead, body in (("reduce", 28, 52), ("dot", 27, 52), ("mac", 23, 30)):
        counts[kernel] = 7 + rows * (overhead + tiles * body + 8 * tail)

    groups, residual = divmod(rows, 4)
    for kernel, four, single in (("mac4", (36, 21, 15), (18, 9, 6)),
                                 ("mul4", (35, 22, 15), (17, 10, 6)),
                                 ("dot4", (29, 22, 22), (14, 10, 10)),
                                 ("acc4", (30, 16, 16), (15, 7, 7))):
        vectors, partial = divmod(cols, 8 if kernel == "dot4" else 16)

        def block(cost):
            return cost[0] + vectors * cost[1] + (cost[2] if partial else 0)

        counts[kernel] = (6 + groups * block(four) +
                          (2 + residual * block(single) if residual else 1))
    return counts


def sweep_golden(seeds, chains, n):
    """A control vadd and a recurrent vdot use the same scheduling template."""
    coeff = (0xFD05F53F, 0x02FF7F80, 0x57934513, 0x2D18714D)
    steps, remainder = divmod(n, chains)
    assert remainder == 0
    add, dot = [], []
    for x in seeds[:chains]:
        value = x
        for _ in range(steps):
            value = sum(signed_byte(value >> (8 * j)) * c
                        for j, c in enumerate((63, -11, 5, -3))) & MASK32
        dot.extend((value, 0, 0, 0))
        add.extend(((x if i == 0 else 0) + c * steps) & MASK32 for i, c in enumerate(coeff))
    return add, dot


def sweep_hashes():
    hashes = {}
    rng = words(0x53574550)
    for sample in range(SAMPLES):
        seeds = [next(rng) for _ in range(max(CHAINS))]
        for chains in CHAINS:
            for n in (64, 256):
                add, dot = sweep_golden(seeds, chains, n)
                hashes[sample, chains, n] = checksum(v for pair in zip(add, dot) for v in pair)
    return hashes


EXT_COEFF = (0x8305C97F112FF53F, 0x178307FF8000C000)


def extended_golden():
    """Mirror only architectural state, using signed, little-endian lanes."""
    rng = words(0x4A16ACCC)
    for sample in range(SAMPLES):
        initial = next(rng) | (next(rng) << 32)
        for wide in (0, 1):
            size, width = (2, 64) if wide else (1, 32)
            modulus = 1 << width
            value = seed = initial % modulus
            y = b"".join(x.to_bytes(8, "little") for x in EXT_COEFF)
            for step in range(1, max(LENGTHS) + 1):
                x = value.to_bytes(16, "little")
                total = 0 if wide else value
                for i in range(0, 16, size):
                    a, b = (int.from_bytes(v[i:i + size], "little", signed=True) for v in (x, y))
                    total += a * b
                value = total % modulus
                if step in LENGTHS:
                    yield (sample, wide, step), (seed, value)


def redirect_oracle():
    """Return branch summaries and the exact program-order custom retirements."""
    rng = words(0x52313438)
    x, y = [], []
    for _ in range(8):
        x.extend((next(rng) & 65535).to_bytes(2, "little"))
        y.extend((next(rng) & 65535).to_bytes(2, "little"))
    summaries, retirements = [], []
    for mode, base in enumerate((0xC200000B, 0xCA00000B, 0xD200000B)):
        size = 2 if mode == 1 else 1
        mask = (1 << (64 if mode == 1 else 32)) - 1
        data = {i: [int.from_bytes(buf[j:j+size], "little", signed=True)
                    for j in range(0, 8 if mode == 0 else 16, size)]
                for i, buf in ((1, x), (2, y))}
        acc = [0] * 4
        words_out = []
        taken = 0
        for _ in range(64):
            odd = next(rng) & 1
            taken += 1 - odd
            pairs = ([(1, 2), (2, 2), (1, 1), (2, 1)] if odd else
                     [(1, 1), (1, 2), (2, 2), (1, 1)])
            for j, (a, b) in enumerate(pairs):
                total = sum(u*v for u, v in zip(data[a], data[b]))
                acc[j] = (total + (acc[j] if mode == 2 else 0)) & mask
                word = base | a << 20 | b << 15 | (4 + j) << 7
                words_out.extend((acc[j], acc[j] >> 32))
                retirements.append((word, acc[j]))
        summaries.append((mode, taken, checksum(words_out)))
    return summaries, retirements
