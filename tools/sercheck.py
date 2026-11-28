#!/usr/bin/env python3
"""Non-invasive serial comms check to the IR1101 console.

Opens the port, sends only carriage returns, and prints whatever the router
sends back. Tries 9600 first, then 115200.
"""
import sys
import time
import serial

PORT = sys.argv[1] if len(sys.argv) > 1 else "/dev/ttyUSB0"


def probe(baud: int) -> bytes:
    with serial.Serial(
        PORT, baud, bytesize=8, parity="N", stopbits=1,
        timeout=0.3, rtscts=False, dsrdtr=False, xonxoff=False,
    ) as s:
        s.reset_input_buffer()
        s.reset_output_buffer()
        got = bytearray()
        for _ in range(6):                 # ~3s total
            s.write(b"\r")
            s.flush()
            time.sleep(0.5)
            got += s.read(4096)
        return bytes(got)


for baud in (9600, 115200):
    print(f"\n--- {PORT} @ {baud} 8N1 ------------------------------------")
    try:
        data = probe(baud)
    except Exception as exc:  # noqa: BLE001
        print(f"  open/IO error: {exc}")
        continue
    if not data:
        print("  (no bytes received - router may be silent until input, or wrong baud)")
        continue
    print(f"  {len(data)} bytes received:")
    print("  ----- decoded -----")
    print(data.decode("utf-8", "replace"))
    print("  ----- repr -----")
    print(repr(data))
    if any(32 <= b < 127 or b in (9, 10, 13) for b in data):
        print(f"\n  >> looks like a valid console at {baud} baud")
        break
