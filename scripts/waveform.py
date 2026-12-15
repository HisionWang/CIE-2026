"""Lossless VCD export of the rising-edge observations from AddLog in tests/observe.sv."""

from common import require

FIELDS = (
    ("io_in_valid", 1), ("io_in_ready", 1), ("in_rob_epoch_times_48_plus_index", 7),
    ("io_in_bits_pdest", 8), ("io_in_bits_fuType", 35), ("io_in_bits_fuOpType", 9),
    ("io_in_bits_vpu_vsew", 2), ("src4_low8_vl", 8), ("io_in_bits_src_0", 128),
    ("io_in_bits_src_1", 128), ("io_out_valid", 1), ("io_out_ready", 1),
    ("out_rob_epoch_times_48_plus_index", 7), ("io_out_bits_pdest", 8),
    ("io_out_bits_data_0", 128), ("all_data_copies_equal", 1))
HEX = (4, 5, 8, 9, 14)


def vcd(records):
    """One display unit per sample. No invented clock edges or sub-cycle transitions."""
    samples = {}
    lines = ["$comment Rising edge samples. 1 ns = 1 tick for display only. $end", "$timescale 1 ns $end"]
    for port in (13, 15):
        lines.append(f"$scope module ExeUnit_{port} $end")
        for i, (label, bits) in enumerate(FIELDS):
            suffix = "" if bits == 1 else f" [{bits-1}:0]"
            lines.append(f"$var wire {bits} p{port}_{i} {label}{suffix} $end")
        lines.append("$upscope $end")
        for line in records[f"add{port}"].splitlines():
            tick, *row = line.split(",")
            values = tuple(int(v, 16 if i in HEX else 10) for i, v in enumerate(row))
            entry = samples.setdefault(int(tick), {})
            require(port not in entry and len(values) == len(FIELDS), "Duplicate tick or bad sample")
            entry[port] = values
    require(samples and max(samples) == 4999, "Missing or incomplete pin trace")
    lines.append("$enddefinitions $end")
    previous = {}
    for tick, ports in sorted(samples.items()):
        changes = []
        require(set(ports) == {13, 15}, f"Pin traces are not aligned at {tick}")
        for port, row in ports.items():
            for i, (value, (_, bits)) in enumerate(zip(row, FIELDS, strict=True)):
                require(0 <= value < (1 << bits), "Overflow in pin trace")
                key = f"p{port}_{i}"
                if previous.get(key) != value:
                    previous[key] = value
                    changes.append((f"b{value:b} " if bits > 1 else str(value)) + key)
        if changes or tick == 4999:
            lines += [f"#{tick}", *changes]
    return "\n".join(lines) + "\n"
