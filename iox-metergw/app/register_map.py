"""Modbus holding-register map for the simulated meter.

Mirrors sim-meter/register_map.py — kept as two copies (sim server side,
container client side) deliberately, since they ship in separate
processes/images; see docs/PLAN.md "Modbus register map" for the source of
truth table. Any change here must be mirrored there too.

All values: FC03 (read holding registers) / FC16 (write, sim side only),
32-bit float, big-endian word order, 0-based PDU addresses, 2 registers
(4 bytes) per measurement.
"""

from collections import OrderedDict

# name -> starting register address (0-based)
REGISTER_MAP = OrderedDict(
    [
        ("voltage_ln_v", 0),
        ("current_a", 2),
        ("active_power_kw", 4),
        ("power_factor", 6),
        ("frequency_hz", 8),
        ("energy_kwh", 10),
    ]
)

REGISTERS_PER_FLOAT = 2

# total register span, e.g. for allocating the sim's datastore block
TOTAL_REGISTERS = max(REGISTER_MAP.values()) + REGISTERS_PER_FLOAT
