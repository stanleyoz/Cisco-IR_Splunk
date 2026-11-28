"""sim_meter — a pymodbus TCP server standing in for a real power meter.

Runs on the laptop (gen8i7X1), listens on 0.0.0.0:502, serves the holding
registers in register_map.py as live-changing 32-bit floats, big-endian
word order — matches iox-metergw/app/modbus_client.py's decoding exactly.

Binding to port 502 needs a privileged process — see README.md for the
sudo / setcap options. Override with MODBUS_LISTEN_PORT for a plain-user
smoke test.
"""

import logging
import os
import random
import threading
import time

from pymodbus.constants import Endian
from pymodbus.datastore import (
    ModbusSequentialDataBlock,
    ModbusServerContext,
    ModbusSlaveContext,
)
from pymodbus.payload import BinaryPayloadBuilder
from pymodbus.server import StartTcpServer

from register_map import REGISTER_MAP, TOTAL_REGISTERS

log = logging.getLogger("sim-meter")

LISTEN_HOST = os.environ.get("MODBUS_LISTEN_HOST", "0.0.0.0")
LISTEN_PORT = int(os.environ.get("MODBUS_LISTEN_PORT", "502"))
UPDATE_INTERVAL_S = float(os.environ.get("SIM_UPDATE_INTERVAL_S", "1"))

# Baseline values + how much each wanders per tick (simple random walk,
# clamped to a plausible band around baseline).
BASELINES = {
    "voltage_ln_v": (230.0, 2.0, 220.0, 240.0),
    "current_a": (12.0, 1.0, 5.0, 25.0),
    "power_factor": (0.97, 0.01, 0.85, 1.00),
    "frequency_hz": (50.0, 0.03, 49.8, 50.2),
}


def _write_float(store: ModbusSlaveContext, address: int, value: float):
    builder = BinaryPayloadBuilder(byteorder=Endian.BIG, wordorder=Endian.BIG)
    builder.add_32bit_float(value)
    store.setValues(3, address, builder.to_registers())


def _simulate_forever(store: ModbusSlaveContext):
    state = {name: baseline for name, (baseline, *_rest) in BASELINES.items()}
    energy_kwh = 10000.0  # arbitrary starting meter reading, monotonically increasing

    while True:
        for name, (baseline, step, lo, hi) in BASELINES.items():
            state[name] = min(hi, max(lo, state[name] + random.uniform(-step, step)))

        active_power_kw = (
            state["voltage_ln_v"] * state["current_a"] * state["power_factor"] / 1000.0
        )
        energy_kwh += active_power_kw * (UPDATE_INTERVAL_S / 3600.0)

        values = {
            **state,
            "active_power_kw": active_power_kw,
            "energy_kwh": energy_kwh,
        }

        for name, address in REGISTER_MAP.items():
            _write_float(store, address, values[name])

        log.debug("tick: %s", {k: round(v, 3) for k, v in values.items()})
        time.sleep(UPDATE_INTERVAL_S)


def main():
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )

    store = ModbusSlaveContext(
        hr=ModbusSequentialDataBlock(0, [0] * TOTAL_REGISTERS), zero_mode=True
    )
    context = ModbusServerContext(slaves=store, single=True)

    threading.Thread(target=_simulate_forever, args=(store,), daemon=True).start()

    log.info(
        "sim-meter listening on %s:%s, updating every %ss",
        LISTEN_HOST,
        LISTEN_PORT,
        UPDATE_INTERVAL_S,
    )
    StartTcpServer(context=context, address=(LISTEN_HOST, LISTEN_PORT))


if __name__ == "__main__":
    main()
