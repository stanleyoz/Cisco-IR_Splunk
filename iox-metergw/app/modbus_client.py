"""Thin wrapper around pymodbus for reading the simulated meter's holding
registers and decoding them into the measurements dict used by main.py.

32-bit float, big-endian word order (Endian.BIG for both word and byte
order) — matches sim-meter/sim_meter.py and docs/PLAN.md's register table.
"""

import logging

from pymodbus.client import ModbusTcpClient
from pymodbus.constants import Endian
from pymodbus.payload import BinaryPayloadDecoder

from register_map import REGISTER_MAP, REGISTERS_PER_FLOAT

log = logging.getLogger("iox-metergw.modbus")


class ModbusReadError(Exception):
    pass


class MeterClient:
    def __init__(self, host: str, port: int, unit_id: int = 1):
        self.host = host
        self.port = port
        self.unit_id = unit_id
        self._client = ModbusTcpClient(host, port=port)

    def connect(self) -> bool:
        return self._client.connect()

    def close(self):
        self._client.close()

    def read_all(self) -> dict:
        """Read every measurement in REGISTER_MAP in one pass. Raises
        ModbusReadError on any failure so main.py's poll loop can log +
        retry rather than crash the container."""
        measurements = {}
        for name, address in REGISTER_MAP.items():
            measurements[name] = self._read_float(address)
        return measurements

    def _read_float(self, address: int) -> float:
        try:
            result = self._client.read_holding_registers(
                address, count=REGISTERS_PER_FLOAT, slave=self.unit_id
            )
        except Exception as exc:  # pymodbus raises a mix of exception types
            raise ModbusReadError(f"transport error reading @{address}: {exc}") from exc

        if result is None or result.isError():
            raise ModbusReadError(f"Modbus exception reading @{address}: {result}")

        decoder = BinaryPayloadDecoder.fromRegisters(
            result.registers, byteorder=Endian.BIG, wordorder=Endian.BIG
        )
        return decoder.decode_32bit_float()
