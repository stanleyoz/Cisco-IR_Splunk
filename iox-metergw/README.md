# iox-metergw

Single IOx container: reads the simulated meter over Modbus TCP, forwards
to MQTT (Phase 2) and Splunk HEC (Phase 3). One container, not three — see
`docs/PLAN.md` §1 for why (RAM budget).

Full design/decisions/status: `docs/technical-manual.md`. Day-to-day plan
and phase exit criteria: `docs/PLAN.md`.

## Layout

```
iox-metergw/
├── Dockerfile
├── package.yaml       # reference draft — see the note at its top
├── requirements.txt
├── build.sh           # docker buildx build (arm64) + ioxclient docker package
└── app/
    ├── main.py         # poll loop, entrypoint
    ├── config.py        # all env-var knobs, one place
    ├── modbus_client.py # pymodbus wrapper, decodes big-endian floats
    ├── register_map.py  # measurement name -> register address
    ├── mqtt_sink.py      # Phase 2, disabled by default
    └── splunk_sink.py    # Phase 3, disabled by default
```

## Config (env vars)

See `app/config.py` for the full list and defaults. The ones you'll touch
per phase:

| Var | Phase | Default | Notes |
|---|---|---|---|
| `MODBUS_HOST` | 1 | `10.10.10.2` | laptop's OT-segment IP, see `docs/PLAN.md` topology |
| `POLL_INTERVAL_S` | 1 | `2` | |
| `MQTT_ENABLED` | 2 | `false` | flip to `true` once Phase 1 passes |
| `MQTT_HOST` | 2 | `192.168.0.21` | gen8i7X1's LAN IP — the relay bridge, not brannigan directly, see `docs/mqtt-bridge-setup.md` |
| `SPLUNK_ENABLED` | 3 | `false` | |
| `SPLUNK_URL` | 3 | *(empty)* | e.g. `https://100.81.70.37:8088` |
| `SPLUNK_TOKEN` | 3 | *(empty)* | HEC token, not yet created |
| `SOCKS5_PROXY` | prod only | *(empty)* | only once `tailscaled` is bundled into the image, see `docs/PLAN.md` "Key design decisions" |

## Build

```bash
./build.sh              # tags iox-metergw:0.1.0
./build.sh 0.2.0         # or pin a version
```

Produces `out/iox-metergw.tar` — the IOx package, ready to ship.

**Why this isn't a simple `docker buildx build` + `ioxclient package`:**
this router hits two real platform bugs (modern Docker's OCI-only `save`
format, and an `ioxman` bug that drops the first layer in a raw-archive
input) — worked around by running an isolated old Docker daemon
(`docker:20.10-dind`) and using `ioxclient`'s image-name flow against it
instead. Full story: `docs/technical-manual.md` §3.3. Requires
`ioxclient` 1.10.1.0 at `~/ioxclient-1.10.1` (or set `IOXCLIENT_OLD`) —
see §2.1 there for where to get it. `skopeo` also required
(`sudo apt install -y skopeo`).

## Deploy — ✅ proven working, 2026-09-03

```bash
scp -O out/iox-metergw.tar admin@192.168.0.22:flash:iox-metergw.tar
```

(`-O` forces the legacy SCP protocol — modern `scp` defaults to SFTP,
which IOS-XE's SCP server doesn't speak. Also needs
`ip scp server enable` on the router once, done in Phase 0.)

Over router console/SSH:

```
app-hosting install appid metergw package flash:iox-metergw.tar
app-hosting activate appid metergw
app-hosting start appid metergw
show app-hosting detail appid metergw   ! confirm State: RUNNING
app-hosting connect appid metergw session   ! shell in
```

Confirmed 2026-09-03: `State: RUNNING`, correct entry-point
(`python3 main.py`), got a DHCP lease on `VPG0` (`192.168.1.10`), and —
checked from inside the container via `cat /proc/net/tcp` — an
`ESTABLISHED` connection to `10.10.10.2:502` (the real `sim-meter`). Full
detail: `docs/technical-manual.md` §3.3 findings #8–9.

**Update cycle** (change the image, ship a new version):

```
app-hosting stop appid metergw
app-hosting deactivate appid metergw
app-hosting uninstall appid metergw
! then re-run the install/activate/start sequence above with the new tar
```

The `app-hosting appid metergw` vNIC config in
`docs/ios-xe/app-hosting-baseline.ios` (`app-vnic gateway0
virtualportgroup 0 guest-interface 0`) was applied once, ahead of the
first install — no need to reapply per version.

## Local smoke test (before touching the router at all)

Run the image directly with `docker run`, pointed at the laptop's own
Modbus sim once `sim-meter/` exists (not yet scaffolded — see
`docs/PLAN.md` Phase 1), to catch bugs before a `scp`+`app-hosting install`
round-trip:

```bash
docker run --rm -e MODBUS_HOST=127.0.0.1 iox-metergw:0.1.0
```

(Cross-arch `docker run` of an arm64 image on this x86_64 laptop works via
the `qemu-aarch64` emulator installed for buildx — see
`docs/technical-manual.md` §2.1 — just slower than native.)
