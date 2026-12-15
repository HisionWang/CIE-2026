"""Independent oracles for issue, forwarding, RAW chains and the VADD waveform."""

from collections import Counter
from statistics import median

from common import require
from workloads import LENGTHS, SAMPLES, redirect_oracle, signed_byte, words


def stream():
    rng = words(0x54505554)
    coeff = (63, -11, 5, -3)
    for _ in range(SAMPLES):
        seed = [next(rng) for _ in range(8)]
        for length in (16, *LENGTHS):
            sums = list(seed)
            for i in range(length):
                idx = i % 8
                reg = idx + 1
                v = sum(signed_byte(sums[idx] >> (8*j))*c for j, c in enumerate(coeff))
                sums[idx] = v & 0xffffffff
                yield 0xc290000b | reg << 15 | reg << 7, sums[idx]


def expected_retirements(image):
    if image == "redirect":
        return redirect_oracle()[1]
    if image == "existing":
        return [(0xc220820b, n & 0xffffffff) for n in (204, 16, -130048, 131072, 0)]
    if image == "latency":
        return [(0xc220808b, 36)] * (16 + SAMPLES * sum(LENGTHS))
    if image == "throughput":
        return list(stream())
    raise ValueError(image)


def analyze_issue(image, retired):
    """Use issue ticks on instructions that eventually retired. Exclude gaps between calls."""
    if image not in ("throughput", "latency"):
        return {}
    chains = 8 if image == "throughput" else 1
    start = 0
    detail = []
    gaps, producers = Counter(), Counter()
    for sample in range(SAMPLES):
        if sample == 0 or chains > 1:
            start += 16  # unmeasured warmup
        for n in LENGTHS:
            window = retired[start:start+n]
            start += n
            launches = [q["issued"] for q in window]
            frequency = Counter(launches)
            require(len(window) == n and max(frequency.values()) <= 2, "Bad issue bandwidth")
            span = max(launches) - min(launches) + 1
            # Across chains issue can be out of order. Check data dependence
            # only along the same chain in architectural program order.
            for prev, q in zip(window, window[chains:]):
                distance = q["issued"] - prev["issued"]
                require(q["issued"] >= prev["wb"] and q["operands"][0] == prev["expected"],
                        "Dependent operand missed its producer")
                source = q["origins"][0]
                if source:
                    require(source == (prev["port"], prev["wb"]),
                            "RAW source came from another result with the same value")
                    producers["local" if prev["port"] == q["port"] else "cross"] += 1
                else:
                    producers["regfile"] += 1
                gaps[distance] += 1
            detail.append(dict(sample=sample, n=n, span=span,
                               double_issue=sum(v == 2 for v in frequency.values()),
                               active=len(frequency)))
    require(start == len(retired), "Wrong count including warmup")
    return dict(issue_windows=detail, chain_sources=dict(producers), dependent_intervals={str(k): v for k, v in sorted(gaps.items())},
                median_interval=median(list(gaps.elements())))


def replay_network(arch, wakeup, records, transactions, event_rows, writes):
    """Check each visible OG0 request and every used register or forwarding input.

    The first bypass register holds the most recent output when invalid. The
    second takes its value unconditionally. Use the parent output observations
    to predict both without reading either internal register.
    """
    from bisect import bisect_left
    stats = Counter()
    writes_by_time = {p: sorted(v) for p, v in writes.items()}
    active_ports = (13, 15) if arch == "fast" else (13,)
    by_launch = {(q["issued"], q["port"]): q for q in transactions if "issued" in q}
    bypass = {}
    for tick, _, tag, values in event_rows(records["sources"], {"B"}):
        port, dest, ready = map(int, values[:3])
        # NewPipelineConnectPipe captures the selected data on this edge.
        # The execution unit sees the request on the next edge. A redirect
        # can clear the connecting register before the parent sees valid.
        key = tick + 1, port
        require(ready == 1 and len(values) == 12 and port in active_ports and key not in bypass
                and 0 <= dest <= 255, f"Spurious vector bypass request at {key}")
        if key not in by_launch:
            require(any(q["tag"] == tag and q["detail"][0] == dest and
                        q["allocated"] <= tick and tick - 1 <= q.get("redirect", -5) <= tick + 1
                        for q in transactions), f"Missing launch after selection at {key}")
            stats["cancel_between_select_and_execute"] += 1
            continue
        q = by_launch[key]
        require(q["tag"] == tag and q["detail"][0] == dest, "Bypass destination mismatch")
        bypass[key] = q
        q["origins"] = []
        for i in range(3 if q["op"] == 0x167 else 2):
            kind, producer, reg = values[3+i*3:6+i*3]
            kind, producer = int(kind), int(producer)
            if kind == 8:
                q["origins"].append(None)
                expected = int(reg, 16)
                stats["register"] += 1
            else:
                require(wakeup == "1" and kind in (1, 2, 3) and producer in (1, 2),
                        f"Unrecognized VF selector at {key} operand {i}: {kind}/{producer}")
                unit = 13 if producer == 1 else 15
                if kind == 1:
                    src_tick = tick
                else:
                    times = writes_by_time[unit]
                    index = bisect_left(times, tick - (kind - 2)) - 1
                    require(index >= 0, "No previously recorded producer")
                    src_tick = times[index]
                require(src_tick in writes[unit], "Selected missing producer")
                q["origins"].append((unit, src_tick))
                expected = writes[unit][src_tick][2]
                stats[{1: "forward", 2: "bypass", 3: "bypass2"}[kind]] += 1
                stats["cross_port" if unit != port else "same_port"] += 1
            require(q["operands"][i] == expected, f"Wrong VF data at {key} operand {i}")
    require(bypass.keys() == by_launch.keys(), "Missing vector bypass observations")
    attempts = {}
    for tick, _, tag, values in event_rows(records["queue"], {"D"}):
        port, dest, meta, ready, retry = values
        port = int(port)
        require(port in active_ports and (tick, port) not in attempts and
                (ready, retry) in (("0", "1"), ("1", "0")), "Bad OG0 response")
        info = tag, int(dest), int(meta, 16)
        attempts[tick, port] = (info, ready == "1")
        stats["og0_requests"] += 1
        if ready == "0":
            stats["og0_rejected"] += 1
    for (tick, port), q in by_launch.items():
        info = q["tag"], q["detail"][0], q["packed"]
        # OG0 to OG1 to OG2 to NewPipelineConnectPipe.
        require(attempts.get((tick-3, port)) == (info, True),
                f"No matching accepted OG0 for {(tick, port, info)}")
    stats["og0_accepted_no_launch"] = stats["og0_requests"] - stats["og0_rejected"] - len(by_launch)
    require(stats["og0_accepted_no_launch"] >= 0, "More launches than OG0 accepts")
    return dict(stats)


def vadd(records):
    """Check the two handshakes, mode, low lanes, physical destination and all copies."""
    candidates = []
    for port in (13, 15):
        ticks = {}
        for line in records[f"add{port}"].splitlines():
            values = line.split(",")
            t = int(values[0])
            require(len(values) == 17 and t not in ticks and 0 <= t < 5000, "Bad VADD waveform")
            ticks[t] = values
        require(len(ticks) > 3000 and list(ticks) == list(range(min(ticks), 5000)), "Short VADD trace")
        for tick, row in ticks.items():
            if row[1] != "1" or (int(row[5], 16), int(row[6], 16)) != (0x80000, 0x40):
                continue
            require(row[2] == "1" and row[7:9] == ["0", "8"], "Incorrect VADD control")
            values = [int(s, 16) & ((1 << 64)-1) for s in row[9:11]]
            require(values == [0x0807060504030201]*2, "Incorrect VADD source data")
            nxt = ticks[tick+1]
            require(nxt[11:15] == ["1", "1", *row[3:5]] and nxt[16] == "1" and
                    int(nxt[15], 16) & ((1<<64)-1) == 0x100e0c0a08060402, "Wrong VADD output")
            candidates.append(dict(port=port, issue=tick, writeback=tick+1, rob=int(row[3]),
                                   pdest=int(row[4]), a=row[9], b=row[10], result=nxt[15]))
    require(len(candidates) == 1, "Expected one VADD in the basic test")
    return candidates[0]
