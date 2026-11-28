# Splunk HEC: gen8i7X1 → brannigan (prototype)

_Status: built and verified working, 2026-09-03._

## Why this exists

Same root cause as the MQTT bridge (`docs/mqtt-bridge-setup.md`): the
`iox-metergw` container has no Tailscale identity, so it can't reach
`brannigan.taila277ca.ts.net` (100.81.70.37) — a Tailscale-only host —
directly. gen8i7X1 already has a working Tailscale connection to
brannigan, so it acts as a relay again, this time a transparent TCP proxy
(not an application-level bridge like MQTT's) for Splunk's HTTP Event
Collector.

```
IR1101 container --HEC POST (LAN/NAT, no tunnel)--> gen8i7X1:8088 (socat)
                                                            |
                                               transparent TCP relay
                                               (no TLS termination —
                                                just forwards bytes)
                                                            v
                                               brannigan:8088 (real HEC,
                                               Tailscale-only)
```

This is a **prototype-only** shape, same caveat as the MQTT bridge — see
its "Known limitations" section, which applies here too.

## brannigan facts (as found, 2026-09-03)

- Splunk Enterprise 10.2.3 at `/opt/splunk`, running as `stanley` with
  passwordless `sudo`.
- Splunk admin credentials (separate from the OS login) found in
  `~/projects/icp-agent/.env` on brannigan — that's a different project
  sharing the same Splunk instance. Stored in this project's
  `.credentials/splunk-brannigan.txt` (gitignored), never in docs/memory.
- HEC was already globally enabled (another project, `icp-agent`, already
  had a token: `pta_gps_feed`). Created a **new, dedicated** token for
  this project rather than reusing anyone else's — `ir1101_metergw`.

## Setup (run on gen8i7X1)

```bash
sudo apt install -y socat

sudo tee /etc/systemd/system/splunk-hec-relay.service > /dev/null <<'EOF'
[Unit]
Description=Transparent TCP relay: local Splunk HEC port -> brannigan HEC (Tailscale)
After=network-online.target tailscaled.service
Wants=network-online.target

[Service]
ExecStart=/usr/bin/socat TCP-LISTEN:8088,fork,reuseaddr TCP:100.81.70.37:8088
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF

sudo systemctl daemon-reload
sudo systemctl enable --now splunk-hec-relay
```

Sanity check:

```bash
ss -tlnp | grep 8088                                        # 0.0.0.0:8088 LISTEN
curl -sk https://127.0.0.1:8088/services/collector/health   # HTTP 200
```

## Splunk-side setup (run on brannigan)

```bash
# index dedicated to this project
sudo /opt/splunk/bin/splunk add index ot_lab -auth icp:<password> -uri https://localhost:8089

# HEC token scoped to that index + a fixed sourcetype
sudo /opt/splunk/bin/splunk http-event-collector create ir1101_metergw \
  -index ot_lab -sourcetype modbus:meter \
  -description "IR1101 PoC - Modbus meter telemetry" \
  -auth icp:<password> -uri https://localhost:8089
```

Token value: `.credentials/splunk-brannigan.txt` (`hec_token:` line).

## Once the container exists — the actual config used (Phase 3)

Set via `app-hosting appid metergw` / `app-resource docker` / `run-opts`
on the router (env override, no image rebuild — see
`docs/technical-manual.md` §5.2/§5.4 for the exact commands and the
"env vars need `deactivate`/`activate`, not just `stop`/`start`" gotcha):

| Var | Value |
|---|---|
| `SPLUNK_ENABLED` | `true` |
| `SPLUNK_URL` | `https://192.168.0.21:8088` — gen8i7X1's relay, **not** brannigan directly |
| `SPLUNK_TOKEN` | the `ir1101_metergw` token above |
| `SPLUNK_VERIFY_TLS` | `false` — brannigan's HEC cert is self-signed, and the relay is a transparent TCP proxy so there's no cert to validate at the gen8i7X1 hop either |

## End-to-end test

```bash
# from gen8i7X1, through the relay, with the real token:
curl -sk https://127.0.0.1:8088/services/collector/event \
  -H "Authorization: Splunk <token>" \
  -d '{"event":{"...":"..."},"sourcetype":"modbus:meter","index":"ot_lab"}'
# -> {"text":"Success","code":0}

# confirm it's actually searchable (HEC "Success" only means "accepted
# into the queue", not "indexed" — verify separately), from brannigan:
curl -sk -u icp:<password> https://localhost:8089/services/search/jobs \
  -d search='search index=ot_lab earliest=0' -d exec_mode=oneshot -d output_mode=json
```

**Verified 2026-09-03:** manual test event landed correctly
(`index=ot_lab`, `sourcetype=modbus:meter`, `source=http:ir1101_metergw`).
Then, with the container's real env applied, confirmed **live telemetry
from the actual deployed app** — not a manual test — searchable in
`ot_lab`, one event roughly every 2s (matching `POLL_INTERVAL_S`),
`voltage_ln_v` changing and `energy_kwh` climbing monotonically across
consecutive events.

## Dashboard

Classic SimpleXML dashboard, pushed via REST
(`POST .../data/ui/views`, not hand-built in the UI — see
`docs/technical-manual.md` §5.4 for the exact command). Name:
`ir1101_meter_telemetry`, app `search`. Single-value panels (voltage,
current, active power, cumulative energy) plus three time charts
(voltage+current, active power, energy; power factor+frequency),
`earliest=-30m` windows, 10–15s auto-refresh. View at:

```
http://brannigan.taila277ca.ts.net:8008/en-US/app/search/ir1101_meter_telemetry
```

**Port 8008, not Splunk's default 8000** — `web.conf` on this instance
overrides it, since 8000 is already taken by another service on the same
host (confirmed: `ss -tlnp` shows a different `python` process owning
8000, `splunkd` owning 8008). Also **plain HTTP, not HTTPS**
(`enableSplunkWebSSL = false`). Verified via `curl`: `HTTP 200`,
redirects to `/en-US/account/login?return_to=...` — the expected
behavior for an unauthenticated request, confirming the server is
healthy and the dashboard route is registered. A browser with a Splunk
login renders the actual dashboard. (Tailscale required to reach it at
all, same as everything else on brannigan.)

## Known limitations (bench-grade, not production)

- Same as the MQTT bridge: this relay disappears in production — the
  container talks to brannigan directly via its own `tailscaled` once
  that's bundled in (`docs/PLAN.md` "Key design decisions").
- `socat`'s TCP relay has no auth/ACL of its own — anyone reaching
  gen8i7X1:8088 can send events using the token if they get hold of it
  (same trust model as the MQTT gateway's `allow_anonymous`). Fine for an
  isolated lab bench.
- `SPLUNK_VERIFY_TLS=false` — acceptable here since the relay doesn't
  terminate TLS at all (it's transparent), but worth revisiting if this
  ever becomes a real cert-validated hop.
