# MQTT bridge: gen8i7X1 → brannigan (prototype)

_Status: built and verified working, 2026-09-03._

## Why this exists

The IR1101's `iox-metergw` container has no Tailscale identity, so it can't
reach `brannigan.taila277ca.ts.net` (100.81.70.37) — a Tailscale-only host —
directly. The dev laptop, gen8i7X1, already has a working Tailscale
connection to brannigan, so it acts as a relay: a local mosquitto broker the
container can reach over the LAN/NAT path, bridged one-way out to
brannigan's own broker.

```
IR1101 container --MQTT (LAN/NAT, no tunnel)--> gen8i7X1 mosquitto:1883
                                                       |
                                          one-way bridge, plain TCP
                                          (no SSH tunnel needed — direct
                                           TCP to brannigan's Tailscale IP
                                           already works, ACL allows it)
                                                       v
                                          brannigan mosquitto:1883
                                          (100.81.70.37 — bound to its
                                           Tailscale IP only, deliberately
                                           not reachable off-tailnet)
```

This is a **prototype-only** shape. For production, the plan is to bundle a
userspace `tailscaled` into the IR1101 container itself so it can reach
brannigan directly over its own `Gi0/0/0` internet path — see `docs/PLAN.md`
Phase 3 and the IR1101 PoC memory notes. This bridge doesn't need to be torn
down for that to happen; it's just not on the production data path.

## brannigan facts (as found, 2026-09-03)

Probed over password SSH (`stanley@brannigan.taila277ca.ts.net`):

- `mosquitto` 2.0.11 already installed and running, listening on
  **100.81.70.37:1883 only** — bound to its Tailscale IP, not `0.0.0.0`.
  Deliberately not reachable off-tailnet.
- Splunk Enterprise at `/opt/splunk` — not a systemd unit named `splunk`,
  but `:8088` (HEC), `:8089` (management), `:8000` (web) are all listening.
- Raw TCP from gen8i7X1 to both `100.81.70.37:1883` and `:8088` connects
  successfully with **no SSH tunnel** — the cross-tailnet ACL between
  gen8i7X1's tailnet (tail52ce98) and brannigan's (taila277ca, shared in
  from innovationcentralau@) already permits this traffic.

## Install & configure (run on gen8i7X1)

```bash
# 1. Install mosquitto broker + CLI clients
sudo apt-get update
sudo apt-get install -y mosquitto mosquitto-clients

# 2. Local listener — accepts the IR1101 container's connections.
#    The container's NAT'd traffic arrives looking like it's from
#    192.168.0.22 (the router's own LAN address via VirtualPortGroup0's
#    overload NAT out Gi0/0/0), so bind broadly rather than to one IP.
sudo tee /etc/mosquitto/conf.d/gateway.conf > /dev/null <<'EOF'
listener 1883 0.0.0.0
allow_anonymous true
EOF

# 3. One-way bridge out to brannigan's broker
sudo tee /etc/mosquitto/conf.d/bridge-brannigan.conf > /dev/null <<'EOF'
connection to-brannigan
address 100.81.70.37:1883
topic sites/lab/ir1101/# out 0
bridge_protocol_version mqttv311
cleansession true
notifications false
start_type automatic
restart_timeout 5 30
EOF

# 4. Restart + enable at boot
sudo systemctl restart mosquitto
sudo systemctl enable mosquitto

# 5. Sanity check — service up, and an established outbound connection to
#    brannigan (the log line wording for "bridge connected" varies by
#    version, so checking the socket directly is more reliable):
sudo systemctl status mosquitto --no-pager
ss -tnp | grep 1883
```

A healthy bridge shows an `ESTAB` socket from the laptop's Tailscale IP to
`100.81.70.37:1883`, e.g.:

```
ESTAB  100.64.130.9:44274   100.81.70.37:1883
```

## End-to-end test

No SSH to brannigan needed for this — subscribe directly against its broker
(already proven reachable), publish locally, confirm arrival:

```bash
# Terminal A: subscribe straight to brannigan's broker
mosquitto_sub -h 100.81.70.37 -p 1883 -t 'sites/lab/ir1101/#' -v

# Terminal B: publish to the LOCAL gen8i7X1 broker (what the container will do)
mosquitto_pub -h 127.0.0.1 -p 1883 -t 'sites/lab/ir1101/meter01/telemetry' \
  -m '{"ts":"2026-09-03T12:00:00Z","device":"sim-meter-01","measurements":{"voltage_ln_v":230.1}}'
```

**Verified 2026-09-03:** message published on `127.0.0.1:1883` arrived on
`mosquitto_sub` pointed directly at brannigan's broker. Bridge confirmed
working end-to-end.

## Once the container exists (Phase 1)

Point `iox-metergw`'s MQTT sink at `MQTT_HOST=192.168.0.22`-reachable, i.e.
the router's own LAN address is *not* the target — set `MQTT_HOST` to
gen8i7X1's LAN IP (`192.168.0.21`), port `1883`, topic
`sites/lab/ir1101/meter01/telemetry`. Traffic reaches gen8i7X1 via the
router's `ip nat inside source list NAT-IOX ... overload` path already
configured (see `docs/ios-xe/app-hosting-baseline.ios`).

## Known limitations (bench-grade, not production)

- `allow_anonymous true` + bind to `0.0.0.0` on gen8i7X1 — fine for an
  isolated lab bench, not fine if this box is ever less isolated. Add
  username/password or a listener ACL before that changes.
- The bridge is one-way (`out` only) — brannigan can't push anything back
  down to the IR1101 side through this path, which is intentional for now.
- This relay disappears in production; the container talks to brannigan
  directly via its own `tailscaled`. Don't build long-term dependencies on
  gen8i7X1 staying in this path.
