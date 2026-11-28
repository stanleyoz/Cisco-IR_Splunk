# IR1101 Modbus → MQTT / Splunk PoC

Proof-of-concept: a Cisco Catalyst **IR1101** rugged router reads mock Modbus TCP
data from a laptop (simulated power meter) via an IOx container, then forwards it
to (1) a remote MQTT broker and (2) Splunk Enterprise HEC over Tailscale.

## Layout

| Path | What it is | Runs where |
|------|------------|------------|
| `docs/PLAN.md` | Full phased plan, architecture, decisions, connectivity options | — |
| `docs/phase0-console-and-bringup.md` | Console cable, terminal settings, first-boot bring-up, laptop IP | — |
| `docs/dev-hub-and-remote-access.md` | Laptop as jump host: Tailscale SSH, subnet routing, shared serial console | Laptop |
| `docs/ios-xe/app-hosting-baseline.ios` | IOS-XE config for IOx networking / NAT / uplink | IR1101 |
| `sim-meter/` | Modbus TCP **server** simulating a power meter | **Laptop** |
| `iox-metergw/` | The IOx **container** app: Modbus poll → stdout → MQTT → Splunk | **IR1101** |
| `tools/` | Serial console helpers (`sercheck.py`, `phase0_collect.py`) | **Laptop** |

## Quick start

```bash
# 1. Laptop: run the simulated meter (Phase 1)
cd sim-meter && python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
sudo python sim_meter.py            # listens on 0.0.0.0:502

# 2. Build + package the IOx app (needs Docker buildx + ioxclient)
cd ../iox-metergw && ./build.sh

# 3. Install on the IR1101 (see docs/PLAN.md Phase 1)
```

## Status

- [~] Phase 0 — **serial console confirmed** (`/dev/ttyUSB0`, 9600 8N1, `Router>`,
      console login open, no enable password). Next: `tools/phase0_collect.py` to
      grab `show version` / IOx state / licensing, then apply
      `docs/ios-xe/app-hosting-baseline.ios`.
- [ ] Phase 1 — Modbus TCP read into the container
- [ ] Phase 2 — publish to MQTT broker
- [ ] Phase 3 — Tailscale + Splunk HEC
