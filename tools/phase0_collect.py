#!/usr/bin/env python3
"""Phase 0 - collect IR1101 device facts over the serial console.

Read-only: enters enable mode, disables the pager, runs a batch of `show`
commands, and saves a transcript to ~/projects/IR1101/docs/phase0/.

Aborts cleanly if `enable` asks for a password.
"""
import datetime
import pathlib
import sys
import time

import serial

PORT = sys.argv[1] if len(sys.argv) > 1 else "/dev/ttyUSB0"
BAUD = int(sys.argv[2]) if len(sys.argv) > 2 else 9600

# (command, hard timeout seconds)
CMDS = [
    ("show version", 30),
    ("show inventory", 20),
    ("show license summary", 20),
    ("show license udi", 15),
    ("show license status", 25),
    ("show iox-service", 20),
    ("show app-hosting list", 15),
    ("show app-hosting infra", 20),
    ("show ip interface brief", 15),
    ("show interfaces description", 15),
    ("show platform", 25),
    ("dir flash:", 15),
    ("dir bootflash:", 15),
    ("show running-config", 90),
]


def read_until_idle(s, idle=1.5, hard=30.0):
    buf = bytearray()
    last = time.time()
    start = time.time()
    while time.time() - start < hard:
        chunk = s.read(4096)
        if chunk:
            buf += chunk
            last = time.time()
            if b"--More--" in chunk or b" --More-- " in chunk:
                s.write(b" ")
                s.flush()
        elif time.time() - last > idle:
            break
    return buf.decode("utf-8", "replace")


def send(s, cmd, idle=1.5, hard=30.0):
    s.reset_input_buffer()
    s.write((cmd + "\r").encode())
    s.flush()
    time.sleep(0.3)
    return read_until_idle(s, idle, hard)


def main() -> int:
    with serial.Serial(
        PORT, BAUD, timeout=0.3, rtscts=False, dsrdtr=False, xonxoff=False
    ) as s:
        s.write(b"\r")
        time.sleep(0.5)
        prime = read_until_idle(s, 0.8, 5)
        print("initial prompt:", repr(prime.strip()[-40:]))

        out = send(s, "enable", idle=1.0, hard=6)
        if "assword" in out:
            print("\n!! 'enable' requires a password - not stored, aborting.")
            print("   Run it interactively:  sudo screen /dev/ttyUSB0 9600")
            s.write(b"\r")
            return 2

        send(s, "terminal length 0", idle=0.8, hard=5)
        send(s, "terminal width 0", idle=0.8, hard=5)

        chunks = [f"# IR1101 Phase 0 collection - {datetime.datetime.now().isoformat()}\n"]
        for cmd, hard in CMDS:
            print(f">> {cmd}")
            o = send(s, cmd, idle=1.5, hard=hard)
            chunks.append(f"\n\n===== {cmd} =====\n{o}")

        send(s, "terminal no length", idle=0.8, hard=5)
        s.write(b"\r")

    ts = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    outdir = pathlib.Path.home() / "projects" / "IR1101" / "docs" / "phase0"
    outdir.mkdir(parents=True, exist_ok=True)
    outfile = outdir / f"device-facts-{ts}.txt"
    outfile.write_text("".join(chunks))
    print(f"\nsaved -> {outfile}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
