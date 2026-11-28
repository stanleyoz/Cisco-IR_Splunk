# Phase 4 — Production topology: `tailscaled` in the container

_Status: **DESIGN / SCOPING ONLY — nothing here is built yet.** This is a
new chapter, not a revision of the Phase 0–3 design. Those docs
(`PLAN.md`, `technical-manual.md`, `mqtt-bridge-setup.md`,
`splunk-hec-setup.md`) describe the bench prototype that is currently
live and running — nothing in this file changes or invalidates them. If
this phase ships, the deployed *container* changes; the router config,
Modbus read logic, and MQTT topic/payload shape do not._

## 1. Why

The Phase 1–3 prototype works, but two of its four hops exist only
because the container has no Tailscale identity: gen8i7X1 runs a
mosquitto gateway+bridge for MQTT, and a separate `socat` relay for
Splunk HEC. Both are workarounds for the same root cause, not
independent problems — fixing the root cause (give the container a
Tailscale identity) removes both at once, and simplifies the transport
to a single protocol end-to-end.

## 2. Target architecture

```
gen8i7X1                      IR1101                         brannigan
┌──────────────┐   Modbus TCP ┌─────────────────────────┐  MQTT  ┌──────────────────┐
│  sim-meter   │──────────────▶  iox-metergw container   │────────▶  mosquitto broker │
│  (unchanged) │  direct Eth  │  ┌─────────────────────┐ │ Tail-  │  (unchanged)      │
│              │              │  │ modbus_client.py     │ │ scale, │         │         │
│  no relay    │              │  │ mqtt_sink.py (+SOCKS)│ │ via    │         ▼         │
│  role        │              │  │ tailscaled (userspace)│ │ Gi0/0/0│  mqtt_to_splunk.py│
│  anymore     │              │  └─────────────────────┘ │ → WAN  │  (new, this doc)  │
└──────────────┘              └─────────────────────────┘        │         │         │
                                                                   │         ▼         │
                                                                   │  Splunk HEC       │
                                                                   │  localhost:8088   │
                                                                   │  (no network hop) │
                                                                   └──────────────────┘
```

**What moves:**
- `tailscaled` (userspace mode) runs *inside* `iox-metergw`, giving the
  container its own Tailscale identity. It reaches brannigan directly
  over the router's existing `Gi0/0/0` NAT/internet uplink — no new
  router config needed, that path is already open.
- `mqtt_sink.py` publishes through `tailscaled`'s local SOCKS5 proxy
  instead of a plain LAN connection. Same broker, same topic, same
  payload — only the transport underneath changes.
- Splunk ingestion moves from "container POSTs to HEC over a relay" to
  "brannigan subscribes to its own broker and feeds Splunk locally." A
  new small always-running script on brannigan, not a container change.

**What's retired:** gen8i7X1's mosquitto gateway/bridge and the
`splunk-hec-relay` (`socat`) systemd service — both fully torn down.
gen8i7X1 goes back to being just the meter simulator host, nothing else.

**What's unchanged:** router network config (Topology A, NAT-IOX ACL,
`VirtualPortGroup0`), `modbus_client.py`, the MQTT topic/payload schema,
brannigan's mosquitto broker itself, the Splunk index/token
(`ot_lab`/`ir1101_metergw`), the dashboard.

## 3. Component changes

### 3.1 `iox-metergw` container

- **Bundle `tailscaled`.** Alpine base — check `apk` for a `tailscale`
  package first; if unavailable at a usable version, pull the static
  `tailscaled`/`tailscale` binaries from Tailscale's own release
  tarballs instead. Run in **userspace networking mode**
  (`--tun=userspace-networking --socks5-server=localhost:1055`) — no
  `NET_ADMIN`/`tun` device needed, which the IOx app-hosting resource
  model almost certainly doesn't grant anyway.
- **Multi-process entrypoint.** The image currently `ENTRYPOINT`s
  straight into `python3 main.py` (PID 1). Needs a small shell wrapper
  instead: start `tailscaled` in the background, `tailscale up
  --authkey=$TS_AUTHKEY --hostname=ir1101-metergw --ssh=false`, wait for
  it to actually authenticate (poll `tailscale status` — don't just
  sleep a fixed time), *then* exec into `python3 main.py`. If
  `tailscaled` dies, the wrapper should probably die too (`exec` at the
  end, not backgrounding the Python process) so `app-hosting`'s own
  restart handling applies to the whole thing as one unit.
- **`mqtt_sink.py` needs SOCKS5 support.** `paho-mqtt` supports a SOCKS
  proxy via `client.proxy_set(proxy_type=socks.SOCKS5, proxy_addr=...,
  proxy_port=1055)`, but needs the `PySocks` package added to
  `requirements.txt`. The `SOCKS5_PROXY` config knob already exists in
  `app/config.py` (scaffolded back in Phase 1, unused until now) —
  `mqtt_sink.py` just needs to actually read it and call `proxy_set()`
  when it's non-empty.
- **`TS_AUTHKEY`.** An ephemeral, tagged Tailscale auth key
  (`tag:ir1101` or similar), generated from the tailnet admin console,
  passed in via `app-hosting appid metergw` / `run-opts` env — same
  mechanism already used for `MQTT_*`/`SPLUNK_*` today, no new plumbing
  needed there.
- **Strip `splunk_sink.py`.** Per decision below (§4), removed from the
  image entirely rather than left disabled — its only real dependency,
  `requests` (+ `certifi`/`charset-normalizer`/`idna`/`urllib3`
  transitively), is worth not carrying once `tailscaled` is added to
  the same tight resource budget. `SPLUNK_*` config vars in
  `app/config.py` and the `SPLUNK_ENABLED` branch in `main.py` go too.

### 3.2 brannigan: `mqtt_to_splunk.py` (new)

Simple, not a Splunk add-on/modular input (per decision below) — one
small script, systemd-managed:

```python
# sketch, not final — subscribes to the same topic iox-metergw
# publishes to, POSTs each message to Splunk HEC on localhost (no
# network hop at this point, both processes are on brannigan)
import json, paho.mqtt.client as mqtt, requests

HEC_URL = "https://localhost:8088/services/collector/event"
HEC_TOKEN = "..."  # from .credentials/splunk-brannigan.txt
TOPIC = "sites/lab/ir1101/meter01/telemetry"

def on_message(client, userdata, msg):
    payload = json.loads(msg.payload)
    event = {"event": payload, "sourcetype": "modbus:meter", "index": "ot_lab"}
    requests.post(HEC_URL, json=event,
                   headers={"Authorization": f"Splunk {HEC_TOKEN}"},
                   verify=False, timeout=5)

client = mqtt.Client()
client.on_message = on_message
client.connect("127.0.0.1", 1883)
client.subscribe(TOPIC)
client.loop_forever()
```

Packaged as a `systemd` unit (`mqtt-to-splunk.service`), same pattern as
`splunk-hec-relay.service` before it — except this one's a real,
permanent piece of brannigan's own stack, not a relay to be retired
later.

### 3.3 Retired

- gen8i7X1: `mosquitto` (gateway+bridge role — the package itself can
  stay installed if gen8i7X1 has other uses for it, just the
  `gateway.conf`/`bridge-brannigan.conf` config and the service's
  reason for running go away), `splunk-hec-relay.service`.
- Router config: none — `NAT-IOX`, `VirtualPortGroup0`, etc. all stay
  exactly as-is; the container's outbound traffic still exits via
  `Gi0/0/0`, just wrapped in a Tailscale tunnel now instead of going out
  as plain MQTT/HTTPS.

## 4. Decisions (2026-09-04)

| Decision | Rationale |
|---|---|
| brannigan-side bridge = plain script, not a Splunk add-on | Smaller, matches the project's existing style (small scripts over frameworks throughout), easy to audit |
| `splunk_sink.py` stripped from the image, not just disabled | Its only real cost is `requests` + transitive deps; not worth carrying once `tailscaled` needs headroom in the same ~128MB budget |
| New chapter, not a rewrite of Phase 0–3 docs | The prototype stays live and documented as-is; this is additive |

## 5. Open dependencies — must resolve before building

1. **Tailscale ACL reachability.** brannigan (100.81.70.37) is a node
   *shared into* gen8i7X1's tailnet (`tail52ce98`) from a different
   tailnet (`taila277ca`, owned by `innovationcentralau@`) — this was
   established back in the Phase 2 MQTT bridge work. **Unconfirmed:**
   whether a brand-new node joining `tail52ce98` (the container) would
   automatically be able to reach that shared-in node, or whether it
   needs an explicit ACL grant from `innovationcentralau@`. Needs
   checking before assuming this design works at all — possibly the
   single biggest risk in this whole plan.
2. **Ephemeral auth key.** Needs generating from whichever tailnet the
   container joins — access to that admin console, not yet confirmed
   who has it for this specific purpose.
3. **`tailscaled` on Alpine.** Not yet confirmed whether Alpine's `apk`
   ships a usable `tailscale` package, or whether the static binary
   release needs pulling in manually (affects `Dockerfile` complexity
   and image size).
4. **Resource budget.** `tailscaled` has a real memory footprint:
   current `custom` profile (128MB / 400 cpu-units) will likely need
   bumping — still comfortably inside the ~862MB/~1000-unit whole-device
   ceiling (`docs/PLAN.md` §1), just needs the actual number picked once
   `tailscaled`'s footprint on ARM64/userspace-mode is measured.
5. **`PySocks` + `paho-mqtt` proxy support** — not yet tested against a
   real userspace-mode `tailscaled` SOCKS5 endpoint from Python; worth a
   quick standalone smoke test before wiring it into `mqtt_sink.py`
   proper.

## 6. Suggested build order

1. Resolve dependency #1 first (Tailscale ACL) — everything else is
   wasted effort if the container genuinely can't reach brannigan once
   it has its own identity.
2. Get `tailscaled` running standalone in a throwaway container on
   gen8i7X1 (userspace mode, SOCKS5 up) — prove the mechanism before
   touching `iox-metergw`.
3. Build `mqtt_to_splunk.py` on brannigan and test it against the
   *existing* prototype's MQTT stream (it doesn't care where messages
   come from) — decouples this piece from the container work entirely.
4. Only then: `Dockerfile`/entrypoint changes, `mqtt_sink.py` SOCKS5
   support, strip `splunk_sink.py`, rebuild, redeploy.
5. Cut over: once verified working end-to-end, retire gen8i7X1's two
   relay services.
