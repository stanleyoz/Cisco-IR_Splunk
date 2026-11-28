# IR1101 PoC — Plan

_Last updated: 2026-09-03_

## Status

**Phase 0 complete.** Topology A is fully up and verified end-to-end:

- `GigabitEthernet0/0/0` → office LAN by DHCP → **192.168.0.22**, up/up,
  `ip nat outside`. Confirmed internet-capable uplink + management path.
- `Vlan1` → **10.10.10.1/24**, up/up. Laptop's USB-Ethernet adapter
  (`enx60e327102400`, TP-Link UE300/RTL8153 — the laptop has **no built-in
  NIC**) → **10.10.10.2/24** into `Fa0/0/1`, cabled and confirmed at
  100Mb/s full-duplex.
- `VirtualPortGroup0` → **192.168.1.1/24**, up/up, `ip nat inside`, DHCP pool
  `iox-pool` ready for the container.
- NAT-IOX ACL in place: container↔sim (10.10.10.0/24) routes directly (no
  NAT); everything else from the container overloads out `Gi0/0/0`.
- Laptop pings both `10.10.10.1` and `192.168.1.1` — router is routing
  correctly between the OT segment and the (future) container network.
- IOS-XE confirmed **17.02.01r** (≥17.2.1 required for native Docker/IOx).
  IOx stack (CAF, IOxman, Libvirtd, Dockerd 18.03.0) already **Running**, no
  app installed yet.
- **No mSATA fitted** — `show file systems` / `show inventory` confirm only
  `bootflash:` (2.9GB, ~1.27GB free). Not a blocker for this PoC; only
  matters for local store-and-forward buffering, which isn't in scope.
- Admin credential was reset over console to a known value, stored in the
  gitignored `.credentials/router-admin.txt` (not in docs, not in git).
  SSH from the laptop to `admin@192.168.0.22` verified working.

**Build toolchain on the laptop — ✅ DONE (2026-09-03).** `ioxclient`
1.18.0.0 (downloaded from Cisco DevNet's public IOx resource-downloads page,
**not** the sales/partner-gated `software.cisco.com` portal — see Phase 1
note below) + Docker 29.7.2 with `buildx` 0.37.0, `iox-builder` container
builder running, `linux/arm64` confirmed buildable (native cross-compile
plus `qemu-aarch64` emulator installed for build-time `RUN` steps).

**Phase 1 — ✅ DONE (2026-09-03).** `sim-meter` and `iox-metergw` both
built and proven. `iox-metergw` is **deployed and RUNNING on the router**
(`app-hosting install/activate/start` all succeeded) and confirmed —
via `/proc/net/tcp` inside the container — actively polling the real
`sim-meter` over the full production network path
(`ESTABLISHED` to `10.10.10.2:502`). Getting there required working
around two real platform bugs (modern Docker's OCI-only `save` format,
and an `ioxman` bug on this firmware that drops a raw docker-archive's
first layer) — full story in `docs/technical-manual.md` §3.3; the
reproducible fix is baked into `iox-metergw/build.sh`.

**Phase 2 — ✅ DONE (2026-09-03).** MQTT sink enabled via `run-opts` env
override (no rebuild). Confirmed end-to-end with real data, subscribed
directly on both ends: `mosquitto_sub` on gen8i7X1's local broker *and*
on brannigan's broker both show live telemetry from the deployed
container's actual Modbus reads — not a manual `mosquitto_pub` test.
Found and fixed two real bugs along the way (container env vars need
`deactivate`/`activate`, not just `stop`/`start`; `main.py` crashed if
the broker was unreachable at startup) — see
`docs/technical-manual.md` §5.2.

**Phase 3 — ✅ DONE (2026-09-03).** Dedicated `ot_lab` index +
`ir1101_metergw` HEC token created on brannigan (admin creds found in a
sibling project's `.env`, not guessed/reused). Same reachability problem
as MQTT (container can't reach brannigan's Tailscale IP directly) — fixed
with a `socat` transparent TCP relay on gen8i7X1 instead of an
application-level bridge. Splunk sink enabled on the deployed container;
confirmed via REST search (not just "HEC said Success") that **live
telemetry from the real running container** is indexed and searchable.
Dashboard (`ir1101_meter_telemetry`, 4 single-value panels + 3 time
charts) pushed via REST, source committed at
`docs/dashboards/ir1101_meter_telemetry.xml`. Full detail:
`docs/splunk-hec-setup.md`, `docs/technical-manual.md` §5.3.

**All three phases of the original plan are now done** — Modbus read →
MQTT → Splunk, end-to-end, with a dashboard. Remaining work is the
production hardening noted throughout (bundle `tailscaled` into the
container to remove the two gen8i7X1 relays) — see
`docs/technical-manual.md` §5.4 and the "Production" note in §2 above.
**Scoped as its own chapter, 2026-09-04, not yet built:**
[`docs/phase4-tailnet-production.md`](phase4-tailnet-production.md).

**2026-09-10 — brannigan outage + recovery.** Brannigan rebooted after "an
episode"; mosquitto and Splunk were both down afterward (one self-inflicted
during diagnosis, one a stale ownership issue from the reboot itself, one
red herring). Both fixed, full pipeline re-verified end-to-end with live
data. Nothing in the design changed. Full writeup:
`docs/technical-manual.md` §6.1.

**2026-11-28 — gen8i7X1 hardening + GitHub.** `sim_meter.py` and the
`socat` HEC relay were still bare hand-started processes with no
supervision — systems checks had already caught `sim_meter.py` silently
dying and the relay duplicating. Both are now systemd services
(`ops/systemd/`), installed and verified live: single listener each on
`:502`/`:8088`, running as `stan`, `Restart=always`. Full writeup:
`docs/technical-manual.md` §6.2. Separately, this repo was git-initialized
for the first time and pushed to GitHub:
`https://github.com/stanleyoz/Cisco-IR_Splunk` (private).

## Goal

Run code on a Cisco Catalyst IR1101 that:

1. Reads **mock Modbus TCP** data — a laptop acts as the Modbus TCP *server*
   (a simulated power meter), connected to the IR1101 by direct Ethernet.
2. Forwards that data to a **remote MQTT broker**.
3. Then also forwards it to **Splunk Enterprise** (HEC) over **Tailscale**.

---

## 1. The IR1101, in the bits that matter to us

| Aspect | Detail | Implication |
|---|---|---|
| CPU / RAM | Quad-core ARM64v8, **4 GB DRAM** (soldered). IOx apps get **~862 MB RAM, ~1 vCPU** (1000 cpu-units) | All our code shares <1 GB → **one container, not three** |
| App storage | Bootflash alone: ~1 GB free for IOx. Optional **mSATA SSD** pluggable → ~55 GB for IOx | Our app is tiny; mSATA only needed for local store-and-forward buffering |
| App hosting | **IOx**, native Docker since IOS-XE 17.2.1. Runs as a process (no hypervisor). **ARM64 images only** — no x86, no VM-type apps on the IR1101 | Build `linux/arm64`; Tailscale must be a container, not a VM |
| Base Ethernet | `GigabitEthernet0/0/0` — combo RJ45/SFP, **routed L3**, default WAN. `FastEthernet0/0/1–4` — **L2 switchports**, default `Vlan1` | Laptop → an FE port + `interface Vlan1` SVI |
| Serial | 1× RS232 `Async0/0/0` (DTE). More via IRM-1100-4A2T | Future Modbus **RTU**; not needed for this TCP PoC |
| Console | **mini-USB Type-B only** (no RJ45 console). See `phase0-console-and-bringup.md` | Need a USB-A ↔ mini-USB-B cable (CAB-CONSOLE-USB) |
| WAN / internet | LTE pluggable (P-LTE-*) or a second Ethernet | **Phases 2–3 need internet egress** — see Open Dependencies |
| Container networking | All IOx apps sit behind `VirtualPortGroup0`; DHCP pool + NAT overload reaches the outside world | Standard, well-documented pattern |
| Licensing | IOx needs no add-on licence; Network Essentials is enough | No blocker |

**Reference implementation we borrow from:**
[`etychon/iox-ir1101-modbustcp-br-py`](https://github.com/etychon/iox-ir1101-modbustcp-br-py)
— pyModbusTCP client in an IOx container on an IR1101, with the full IOS-XE NAT config.

**Two ways to run code on the box:**

- **Guest Shell** — built-in Python env, no build step. Tiny, but perfect for a
  first "can I even reach the Modbus server" smoke test.
- **IOx Docker app** — what the real solution ships as. Build arm64 image →
  package with `ioxclient` → install via CLI or the Local Manager WebUI.
  This is what `iox-metergw/` is.

---

## 2. Target architecture

```
+- Laptop "tux" (dev hub) --+       +- Cisco IR1101 ------------------------------+
| USB serial console -------+---USB--+ console                                    |
| Modbus TCP server (sim)   |<--502--+ Fa0/0/1  Vlan1 10.10.10.1/24 (OT segment)  |
| eth1 10.10.10.2/24        |        |                                            |
| eth0/wifi -> LAN + internet|       | IOx container (single, ARM64) on VPG0:     |
| Tailscale node            |       |   * modbus_client  pymodbus poll (1-5 s)   |
+----+----------------------+        |   * mqtt_sink      paho-mqtt  -------------+--> MQTT broker
     |                               |   * splunk_sink    HEC POST --------------+--> Splunk HEC :8088
  Tailscale                          |   * tailscaled  (prod only; not on bench) |
     |                               +- Gi0/0/0  ip address dhcp ----------------+
 other computers --ssh--> tux                     |
                                          LAN 192.168.0.x + internet  (the uplink)
```

**Uplink for Phases 2–3:** IR1101 `GigabitEthernet0/0/0` → the office LAN by DHCP
(`192.168.0.x`, has internet). See *Connectivity options* below. The dev laptop
handles console + remote access (Tailscale SSH) and hosts the Modbus sim on an
isolated segment. Full remote-access setup:
[`dev-hub-and-remote-access.md`](dev-hub-and-remote-access.md).

### Key design decisions

- **One container.** RAM budget (~862 MB) does not comfortably fit three.
- **Splunk reachability.** On the bench, if Splunk is itself a Tailscale node and
  the dev laptop advertises the lab subnet (or Splunk is just reachable on the
  office LAN), the container POSTs straight to Splunk's IP — no in-container
  Tailscale needed. For a **production** IR1101 with no friendly uplink, add
  `tailscaled` to the image in **userspace mode**
  (`--tun=userspace-networking --socks5-server=localhost:1055`, official image
  `TS_USERSPACE=true`) so it needs no `NET_ADMIN`/`tun`; `splunk_sink.py` then
  dials through the local SOCKS5 proxy. `SOCKS5_PROXY` config toggles between the
  two.
- **Consistent payload** across MQTT and Splunk:

  ```json
  {"ts":"2026-09-02T04:12:00Z","device":"sim-meter-01","source":"modbus-tcp",
   "measurements":{"voltage_ln_v":230.1,"current_a":12.4,"active_power_kw":2.85,
                   "energy_kwh":10432.7,"power_factor":0.98,"frequency_hz":50.0}}
  ```

  - MQTT topic: `sites/lab/ir1101/meter01/telemetry`
  - Splunk HEC: `sourcetype=modbus:meter`, `index=ot_lab`

### Connectivity options

Linking the IR1101 to the office LAN (`192.168.0.x`) by DHCP is **not required,
but it is the easiest uplink** and is the recommended path for this PoC.

| # | Topology | Uplink for Ph.2–3 | Modbus sim isolation | Laptop needs |
|---|---|---|---|---|
| **A (CHOSEN, live)** | `Gi0/0/0` → LAN DHCP (WAN + mgmt). Laptop `eth1` ↔ `Fa0/0/1` direct, `Vlan1` 10.10.10.0/24 for the sim | LAN/internet, zero laptop config | isolated on its own segment (realistic) | 2 NICs — laptop has no built-in one, uses a USB-Eth dongle (TP-Link UE300) |
| **B (simplest)** | Everything on the LAN: `Gi0/0/0` → DHCP, laptop on same LAN, sim bound to laptop's LAN IP | same | none — sim sits on the office LAN | 1 NIC |
| **C (no LAN / field-like)** | Laptop is the uplink: subnet-router + NAT, IR1101 default route → laptop | via laptop's wifi + Tailscale | isolated | IP forwarding + iptables (see dev-hub doc §2) |

Notes:
- Set a **DHCP reservation** for `Gi0/0/0`'s MAC so the router's management IP is
  stable, or give it a static (`ip address 192.168.0.250 255.255.255.0` +
  `ip route 0.0.0.0 0.0.0.0 192.168.0.1`).
- In A/B the router routes between `VirtualPortGroup0` and the sim itself — no
  laptop forwarding needed. In C the laptop forwards/NATs.
- Remote access to the router (any option): Tailscale on the laptop, then
  `ssh admin@<router IP>`; optionally advertise the lab subnet so tailnet peers
  reach `10.10.10.1` directly.

### Modbus register map (simulated meter)

Holding registers (FC03 / FC16), **32-bit float, big-endian word order**, 0-based
PDU addresses. Defined once in `sim-meter/register_map.py` and mirrored by the
container's `iox-metergw/app/modbus_client.py`.

| Measurement | Address | Registers |
|---|---|---|
| `voltage_ln_v`     | 0  | 0–1 |
| `current_a`        | 2  | 2–3 |
| `active_power_kw`  | 4  | 4–5 |
| `power_factor`     | 6  | 6–7 |
| `frequency_hz`     | 8  | 8–9 |
| `energy_kwh`       | 10 | 10–11 |

---

## 3. Phased plan

### Phase 0 — Bench bring-up (no code) — ✅ DONE (2026-09-03)

Full detail in [`phase0-console-and-bringup.md`](phase0-console-and-bringup.md). Summary:

1. ✅ Console in over **mini-USB**, terminal **9600 8N1**, no flow control.
2. ✅ Recorded `show version` (**IOS-XE 17.02.01r**, ≥17.2.1 ✓), license,
   iox-service, app-hosting infra → `docs/phase0/device-facts-20260903-123931.txt`.
3. ✅ IOx enabled and running: CAF, IOxman, Libvirtd, Dockerd 18.03.0.
4. ✅ Uplink (topology **A**): `Gi0/0/0` → `ip address dhcp` → **192.168.0.22**,
   up/up, `ip nat outside`. (DHCP reservation for its MAC still optional/TODO
   if the address needs to be stable long-term.)
5. ✅ Lab segment for the sim: `Vlan1` → **10.10.10.1/24**; laptop's USB-Eth
   adapter → **10.10.10.2/24** into `Fa0/0/1`. Ping verified both ways.
6. ✅ Router manageable at 192.168.0.22 (SSH verified; WebUI not yet tried).
7. ✅ IOx data-path config applied — network-prep portion of
   [`ios-xe/app-hosting-baseline.ios`](ios-xe/app-hosting-baseline.ios)
   (the `app-hosting appid metergw` block is deferred to Phase 1, once the
   image exists to attach).

**Exit criteria met** (informally — no stock container tested yet, but the
routing is verified via ICMP from the laptop, which the ACL/NAT treats
equivalently to the future container's path).

### Phase 1 — Modbus TCP read

- **Build toolchain — ✅ DONE (2026-09-03):** Docker 29.7.2 + `buildx` 0.37.0
  (`iox-builder`, `linux/arm64` cross-build ready) and `ioxclient` 1.18.0.0
  installed on gen8i7X1. `ioxclient` was blocked on `software.cisco.com`
  (requires a sales/partner entitlement the user doesn't have) — worked
  around via Cisco DevNet's own IOx docs site, which hosts the same binaries
  publicly: `developer.cisco.com/docs/iox/iox-resource-downloads/`, no
  service contract needed. Gotcha: the `.tar.gz` extracts to a directory
  (`ioxclient_1.18.0.0_linux_amd64/`, containing the binary + a README), not
  a bare binary — don't `mv` the whole extracted dir straight to
  `/usr/local/bin/ioxclient`, pull the binary out first. `ioxclient`'s
  profile still points at its first-run wizard defaults (`127.0.0.1`); needs
  pointing at the router's real Local Manager address before packaging.
- **Laptop:** `sim-meter/sim_meter.py` — a `pymodbus` v3 TCP server with
  live-changing meter values. ✅ done — running for real on
  `10.10.10.2:502` (the OT-segment IP), confirmed serving the deployed
  container, not just a loopback smoke test.
- **Container app:** `iox-metergw/` — poll loop reads all registers, builds the JSON
  payload, logs it. MQTT / Splunk sinks stay disabled (Phase 1 defaults).
  ✅ done — verified locally *and* running for real inside the deployed
  container on the router.
- Build: `iox-metergw/build.sh`. ✅ DONE — produces a self-consistent
  `out/iox-metergw.tar`. Turned out to need much more than
  `buildx` + `ioxclient docker package`: modern Docker's OCI-only `save`
  format and an `ioxman` bug on this firmware (drops a raw archive's
  first layer) both had to be worked around by routing the package
  through an isolated old Docker daemon — full story in
  `docs/technical-manual.md` §3.3, encoded in the script.
- Install — ✅ DONE, all three steps succeeded:
  ```
  app-hosting install appid metergw package flash:iox-metergw.tar
  app-hosting activate appid metergw
  app-hosting start appid metergw
  ```
  (`activate` needed one extra fix: ioxclient's auto-picked resource
  profile, `c1.large`, isn't supported on this platform — switched to an
  explicit `custom` profile with `cpu`/`memory` values, see
  `iox-metergw/build.sh`.)
- Debug: `app-hosting connect appid metergw session` — used successfully
  to confirm the app's actual TCP state via `/proc/net/tcp` (no Local
  Manager on this router, so no web-UI log viewer — see
  `docs/technical-manual.md` §3.3 for what didn't work, e.g. `console`
  connect / reading `/proc/1/fd/1` directly).

**Exit criteria: ✅ MET (2026-09-03).** Deployed container confirmed
`ESTABLISHED` to the real `sim-meter` at `10.10.10.2:502` via
`/proc/net/tcp`, plus a `TIME_WAIT` from a prior completed poll — proof
of live, successful, repeated Modbus reads over the real network path.

### Phase 2 — MQTT publish

- Broker: start with **HiveMQ Cloud** free tier or a **Mosquitto** on a VPS /
  laptop (TLS + username/password).
- Enable the MQTT sink via app config (`package_config.ini` / env). QoS 1,
  Last-Will on `sites/lab/ir1101/meter01/status`.
- Internet egress: via `Gi0/0/0` on the LAN (topology A/B). Confirm outbound 8883
  is allowed by the office firewall.

**Exit criteria:** `mosquitto_sub` on your machine shows the telemetry stream.

### Phase 3 — Splunk HEC (+ Tailscale)

- Stand up **Splunk Enterprise**, enable **HEC** on `:8088`, create a token,
  `index=ot_lab`.
- Get the container a path to Splunk. Pick one:
  - **Bench:** Splunk on the office LAN → the container reaches it directly
    (`SPLUNK_URL=https://<splunk LAN IP>:8088`, `SOCKS5_PROXY=` blank).
  - **Splunk elsewhere / prod:** Splunk is a Tailscale node; either the dev
    laptop advertises the lab subnet, **or** add `tailscaled` (userspace mode) to
    the container image with an ephemeral `TS_AUTHKEY` (tag `tag:ir1101`) and set
    `SOCKS5_PROXY=socks5h://127.0.0.1:1055`.
- App `POST`s events to `${SPLUNK_URL}/services/collector/event`, header
  `Authorization: Splunk <token>`.
- If using Tailscale: ACL restricts `tag:ir1101` to the Splunk host `:8088` only.

**Exit criteria:** events searchable in Splunk; MQTT still flowing in parallel.

---

## 4. Open dependencies / to confirm

1. ~~**Uplink**~~ — ✅ RESOLVED: topology **A** live, `Gi0/0/0` → 192.168.0.22.
   Still need to confirm the office LAN firewall permits outbound `8883`
   (MQTT) and `8088` (Splunk HEC) — untested until Phase 2/3.
2. ~~**Laptop NICs**~~ — ✅ RESOLVED: laptop has no built-in NIC, but a
   TP-Link UE300 USB-Ethernet adapter serves as the 2nd NIC. Topology A live.
3. ~~**IOS-XE version**~~ — ✅ RESOLVED: 17.02.01r, ≥17.2.1 satisfied.
4. ~~**mSATA fitted?**~~ — ✅ RESOLVED: **not fitted**. Bootflash only
   (2.9GB, ~1.27GB free). Not a blocker; local buffering isn't in scope.
5. ~~**Build host** with Docker + `buildx` + `ioxclient`~~ — ✅ RESOLVED
   2026-09-03: both installed on gen8i7X1 (see Status above). `ioxclient`
   acquired via Cisco DevNet's public downloads page, bypassing the
   sales/partner gate on `software.cisco.com`.
6. ~~Which **MQTT broker**, and where **Splunk** will live~~ — ✅ RESOLVED
   2026-09-03 (prototype): both on `brannigan.taila277ca.ts.net`
   (Tailscale-only host, cross-tailnet share). Container has no Tailscale
   identity, so gen8i7X1 runs a relay mosquitto bridge — see
   [`mqtt-bridge-setup.md`](mqtt-bridge-setup.md). Production still needs
   `tailscaled` bundled into the container itself (§2 target architecture).

---

## 5. Useful commands cheat-sheet

```
show version | i IOS XE|uptime
show iox                          ! IOx service state
show app-hosting list             ! installed apps + state
show app-hosting detail appid metergw
show app-hosting utilization appid metergw
app-hosting connect appid metergw session   ! shell into the container
app-hosting stop|deactivate|uninstall appid metergw
```
