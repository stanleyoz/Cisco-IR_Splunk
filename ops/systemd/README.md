# systemd units — gen8i7X1

Two services that were previously run by hand (and silently died/duplicated
between sessions — see `docs/technical-manual.md` §6.1 and the 2026-10-27
systems check): the meter simulator, and the Splunk HEC relay to brannigan.

- **`sim-meter.service`** — `sim-meter/sim_meter.py`, the Modbus TCP server
  standing in for the real power meter. Binds `:502` via
  `AmbientCapabilities=CAP_NET_BIND_SERVICE` instead of running as root or
  `setcap`-ing the shared system `python3` (which would grant the
  capability to *every* process using that binary, not just this one).
- **`splunk-hec-relay.service`** — the `socat` transparent relay,
  `:8088` → `brannigan.taila277ca.ts.net:8088`. Referenced by this exact
  name already in `docs/phase4-tailnet-production.md` as the thing to
  retire once the container gets its own Tailscale identity; until then,
  this makes it supervised instead of a bare manual process.

Both: `Restart=always` so a crash or a transient brannigan outage (like
2026-10-27's reboot) doesn't require a manual restart — the mosquitto
bridge itself is unaffected here since mosquitto is already a proper
systemd service (`gateway.conf`/`bridge-brannigan.conf` in
`/etc/mosquitto/conf.d/`), this was the gap.

## Install

There are currently unmanaged manual processes holding the same ports —
stop those first or the new services will fail to bind.

```bash
# 1. stop the manual processes (both currently running as root)
sudo pkill -f 'sim_meter.py'
sudo pkill -f 'socat TCP-LISTEN:8088'

# 2. install the unit files
sudo cp ops/systemd/sim-meter.service ops/systemd/splunk-hec-relay.service /etc/systemd/system/
sudo systemctl daemon-reload

# 3. enable + start both
sudo systemctl enable --now sim-meter.service
sudo systemctl enable --now splunk-hec-relay.service

# 4. verify
sudo systemctl status sim-meter.service splunk-hec-relay.service --no-pager
ss -tln | grep -E ':502|:8088'
```

## Redeploy after editing a unit file

```bash
sudo cp ops/systemd/<name>.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl restart <name>.service
```
