# sim-meter

Stand-in for a real power meter. A `pymodbus` TCP server on the laptop
(gen8i7X1), listening on `10.10.10.2:502` (the OT-segment IP, per
`docs/PLAN.md` topology A), serving live-changing holding registers that
`iox-metergw` polls.

## Setup

Ubuntu's system Python is externally-managed (PEP 668) — use a venv:

```bash
cd sim-meter
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## Run

Port 502 is privileged (<1024). Either:

```bash
sudo .venv/bin/python3 sim_meter.py
```

or grant the venv's python the one capability it needs, once, and run
unprivileged after that:

```bash
sudo setcap 'cap_net_bind_service=+ep' .venv/bin/python3
.venv/bin/python3 sim_meter.py
```

For a quick smoke test with no privilege at all, use a high port and point
`iox-metergw`'s `MODBUS_PORT` at it instead:

```bash
MODBUS_LISTEN_PORT=5020 .venv/bin/python3 sim_meter.py
```

## What it does

- Serves `register_map.py`'s six holding registers (mirrors
  `iox-metergw/app/register_map.py` — see the note in both files).
- `voltage_ln_v`, `current_a`, `power_factor`, `frequency_hz` random-walk
  around plausible baselines every `SIM_UPDATE_INTERVAL_S` (default 1s).
- `active_power_kw` derived from those (`V × I × PF / 1000`).
- `energy_kwh` monotonically increases (`active_power_kw × Δt`), starting
  at an arbitrary 10000.0 — a real meter reading, not zeroed each run.

## Verify independently of iox-metergw

```bash
pip install pymodbus[repl]   # optional, or just use modpoll / mbpoll if installed
python3 -c "
from pymodbus.client import ModbusTcpClient
from pymodbus.payload import BinaryPayloadDecoder
from pymodbus.constants import Endian
c = ModbusTcpClient('127.0.0.1', port=502)
c.connect()
r = c.read_holding_registers(0, count=2, slave=1)
d = BinaryPayloadDecoder.fromRegisters(r.registers, byteorder=Endian.BIG, wordorder=Endian.BIG)
print('voltage_ln_v =', d.decode_32bit_float())
"
```

Expect a float around 230, changing slightly each run.
