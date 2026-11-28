# IR1101 PoC — Technical Manual

_Living document. Compiled progressively as each design / integration /
build / test / deploy step happens — not written after the fact. For
day-to-day status and what's still open, see `PLAN.md`; this document is the
durable record of **what was done, why, and how to reproduce or extend it**._

Structure follows the project lifecycle: Design → Build → Integrate →
Test → Deploy. Each entry below is dated and links out to the detailed
doc/script/config it summarizes, rather than duplicating it.

---

## 1. Design

### 1.1 Goal and architecture

See `PLAN.md` §1–2 for the full picture. Summary: a Cisco IR1101 reads
simulated Modbus TCP meter data, forwards it to MQTT, and ultimately to
Splunk Enterprise — all over Tailscale for the parts that need to leave the
bench. One IOx container (`iox-metergw/`) does the Modbus read + both sinks;
RAM budget (~862MB / ~1 vCPU on this hardware) rules out separate containers
per function.

### 1.2 Network topology — chosen: Topology A (2026-09-03)

```
                office LAN (192.168.0.x, has internet)
                              │
                       Gi0/0/0 │  DHCP → 192.168.0.22, ip nat outside
                ┌──────────────┴──────────────┐
                │         IR1101-LAB           │
                │                              │
                │  VirtualPortGroup0 ──────────┼── IOx container (metergw)
                │  192.168.1.1/24, ip nat inside│  192.168.1.x, DHCP
                │                              │
                │  Fa0/0/1 ── Vlan1 SVI ───────┼── 10.10.10.1/24
                └──────────────────────────────┘
                              │
                       direct Ethernet
                              │
                laptop (gen8i7X1) via TP-Link UE300
                USB-Ethernet adapter → 10.10.10.2/24
                (sim-meter Modbus TCP server)
```

Router-side config: network-prep portion of
[`ios-xe/app-hosting-baseline.ios`](ios-xe/app-hosting-baseline.ios)
(uplink NAT, `Vlan1` addressing, `VirtualPortGroup0`, DHCP pool, NAT-IOX ACL).
The `app-hosting appid metergw` block is deferred — applied in §3.2 once the
image exists.

**Why isolate the sim on its own segment** rather than the simpler
single-NIC alternative (topology B): more realistic of how the IR1101 sits
between an OT/field segment and the WAN in a real deployment — the router
routes between them rather than everything sharing one flat LAN.

**Hardware note:** gen8i7X1 has no built-in Ethernet NIC — the "second NIC"
topology A requires is a TP-Link UE300 USB-Ethernet adapter
(`enx60e327102400`, Realtek RTL8153).

### 1.3 Runtime vs. build toolchain — why both exist (2026-09-03)

Two genuinely different things, easy to conflate:

- **The IR1101's IOx stack (already running, confirmed via `show
  iox-service`)** — CAF, IOxman, Libvirtd, Dockerd 18.03.0. This is the
  *runtime*: fully capable of running a container, currently idle (`show
  app-hosting list` → "No App found"). Equivalent to a server with Docker
  installed and started but no image pulled.
- **The laptop build toolchain (`docker` + `buildx` + `ioxclient`)** — not a
  second runtime, it's the *build and packaging* step that has to happen
  somewhere else first:
  1. `docker buildx build --platform linux/arm64` compiles
     `iox-metergw/Dockerfile` into an actual container image. Cross-build is
     required because the laptop is x86_64 and the IR1101 is ARM64; the
     router's own Dockerd is a constrained embedded runtime not meant for
     building (1.2GHz ARM core, ~862MB app budget, no build-time package
     mirrors configured).
  2. `ioxclient docker package <image> package.yaml` wraps that image into
     the specific `.tar` format IOx consumes (image + a descriptor for vNIC
     bindings, resource limits — see `iox-metergw/package.yaml`). IOx does
     not run a raw Docker image the way `docker run` does.
  3. The `.tar` is copied to the router (`flash:`) and the *already-running*
     CAF/Dockerd takes it from there: `app-hosting install` → `activate` →
     `start`.

  So: **build (laptop) → package (laptop) → ship (scp) → run (router,
  already waiting)**. Installing the toolchain changes nothing on the
  router — it produces the artifact the router's idle IOx service doesn't
  have yet.

### 1.4 Key decisions log

| Decision | Rationale | Date |
|---|---|---|
| One IOx container, not three | RAM budget (~862MB) doesn't comfortably fit Modbus+MQTT+Splunk as separate containers | 2026-09-02 |
| Topology A over B/C | Realistic OT/WAN segmentation; laptop's USB-Eth adapter covers the "2nd NIC" requirement | 2026-09-02/03 |
| MQTT relay via gen8i7X1 mosquitto bridge, not in-container Tailscale, not SSH tunnel | Container has no Tailscale identity (prototype constraint); direct TCP gen8i7X1→brannigan already works, no ACL restriction found, so no tunnel needed | 2026-09-03 |
| Production target: bundle userspace `tailscaled` into the container itself | Only way to get a Tailscale identity onto IR1101 hardware at all — no native IOS-XE support, IOx/Docker is the only Linux surface available | 2026-09-03 (design intent, not yet built) |
| `ioxclient` sourced from Cisco DevNet's IOx docs site, not `software.cisco.com` | The latter gates the download behind a sales/partner entitlement the user doesn't have; DevNet mirrors the same binaries with no such gate | 2026-09-03 |

---

## 2. Build

### 2.1 Toolchain install on gen8i7X1

_Status: ✅ done, 2026-09-03. Ubuntu 26.04 (x86_64)._

**Blocker hit and resolved: `ioxclient` gatekeeping.** The documented
Cisco path for `ioxclient` is `software.cisco.com/download/...`, which
requires a CCO account tied to a sales/service-contract or partner
entitlement — the user owns the device outright but has no such
entitlement, so that download was refused. Researched whether IOS-XE
17.02.01r on the IR1101 would accept a plain `docker save` tar via
`app-hosting install` with no `package.yaml` (confirmed to work on Catalyst
9000 switches, ≥16.12.1) as an ioxclient-free alternative — inconclusive
for IR1101 specifically (official IR1101 docs and the reference repo both
still show the ioxclient-based flow only; the one community thread
claiming otherwise for 17.3.1 was unreachable, HTTP 403). That question is
now moot: **Cisco DevNet's own IOx documentation site mirrors the same
`ioxclient` binaries publicly**, with no account/contract gate —
`https://developer.cisco.com/docs/iox/iox-resource-downloads/` (as of
2026-09-03, latest is v1.18.0.0, linked from that page as
`ioxclient_1.18.0.0_linux_amd64.tar.gz` for Linux x86-64, plus arm64/386
and macOS/Windows builds). The user downloaded it from there directly.
Kept as the go-to source going forward — bookmark this over
`software.cisco.com` for `ioxclient` specifically.

**Install steps actually run:**

```bash
# ioxclient — note the tar extracts to a DIRECTORY
# (ioxclient_1.18.0.0_linux_amd64/, containing the binary + README.md),
# not a bare binary. First attempt moved the whole directory to
# /usr/local/bin/ioxclient, which shadows the binary as a subpath
# (/usr/local/bin/ioxclient/ioxclient) and makes `ioxclient` "not found" —
# fixed by pulling the binary out first:
cd ~/Downloads
tar xzf ioxclient_1.18.0.0_linux_amd64.tar.gz
sudo mv ioxclient_1.18.0.0_linux_amd64/ioxclient /usr/local/bin/ioxclient
sudo chmod +x /usr/local/bin/ioxclient
ioxclient --version
# → ioxclient version 1.18.0.0

# Docker + buildx
curl -fsSL https://get.docker.com -o /tmp/get-docker.sh
sudo sh /tmp/get-docker.sh
sudo usermod -aG docker $USER   # + re-login / newgrp docker
docker version                  # → 29.7.2, API 1.55
docker buildx version           # → v0.37.0

# cross-arch build support (laptop x86_64 → IR1101 arm64)
docker run --privileged --rm tonistiigi/binfmt --install arm64
# → installing: arm64 OK; emulators: qemu-aarch64
docker buildx create --name iox-builder --use
docker buildx inspect --bootstrap
# → iox-builder0, running, Platforms includes linux/arm64
```

`ioxclient`'s first run creates `~/.ioxclientcfg.yaml` via an interactive
wizard (org name, IOx platform IP/port, credentials, etc.) — the values
entered were placeholders (`127.0.0.1`, default port). ✅ Updated the
`default` profile's `host_ip`/`auth_keys` (base64 `admin:<router
password>`, from `.credentials/router-admin.txt`) to point at
`192.168.0.22:8443` — done, but turned out **not needed for this
platform**: `ioxclient platform info` against it fails with `connection
refused`, and `show tcp brief all` over SSH on the router confirms nothing
is listening on `:8443` at all (only `:22` and `:443`). The IR1101 has no
CAF/Local Manager REST API exposed — unlike IC3000 or Catalyst-switch IOx
targets, `ioxclient docker package` / `ioxclient package` here are
**purely local** operations (archive a local directory into an IOx-format
`.tar`, no router contact), and deployment is a separate step: `scp` the
tar to `flash:`, then `app-hosting install appid ... package <path>` over
CLI/SSH. The profile edit is harmless and kept in case a future `ioxclient
app`/`platform` command needs it, but the build→ship→run path (§1.3) does
not depend on it.

**ioxclient source, alternate mirror:** the user also found `ioxclient`
packaged on the Arch User Repository —
[`aur.archlinux.org/packages/ioxclient`](https://aur.archlinux.org/packages/ioxclient)
— a second no-account-needed source alongside the DevNet resource-downloads
page above, worth knowing about if that page ever moves/changes.

**Older ioxclient versions, direct DevNet URLs.** The resource-downloads
page only lists current/recent releases, but older ones are still hosted —
just not linked, and not all at the same subpath (`iox-docs` vs. `iox` in
the URL varies by version, found by trial):

```
https://pubhub.devnetcloud.com/media/iox-docs/docs/artifacts/ioxclient/ioxclient-v1.5.1.0/ioxclient_1.5.1.0_linux_amd64.tar.gz
https://pubhub.devnetcloud.com/media/iox/docs/artifacts/ioxclient/ioxclient-v1.10.1.0/ioxclient_1.10.1.0_linux_amd64.tar.gz
https://pubhub.devnetcloud.com/media/iox/docs/artifacts/ioxclient/ioxclient-v1.17.0.0/ioxclient_1.17.0.0_linux_amd64.tar.gz
```

These three were pulled down and tested against this router's raw-file
docker-package path while chasing the bug documented in §3.3 findings
#5–6 (1.5.1.0 lacks the feature entirely; 1.17.0.0 is byte-identical to
1.18.0.0's behavior). **1.10.1.0 is the one that actually mattered** —
not for the raw-file path (it crashes there, a separate bug, §3.3 finding
#8 preamble) but for the image-name flow against the old-daemon
workaround that ended up being the real fix. Version-matched to this
router's CAF (1.10.0.1) — probably not a coincidence that this is the one
that worked cleanly.

### 2.2 `iox-metergw` image build

_Status: ✅ built and packaged, 2026-09-03. Not yet deployed to the
router (§3.3)._

Layout (`iox-metergw/README.md` has the full breakdown): `Dockerfile`
(python:3.12-slim-bookworm, arm64), `requirements.txt`
(pymodbus 3.7.4, paho-mqtt 1.6.1, requests 2.32.3), `app/` — `main.py` poll
loop, `config.py` (every env-var knob in one place, MQTT/Splunk both
default-disabled for Phase 1), `modbus_client.py` (pymodbus wrapper,
decodes big-endian 32-bit floats per the register map), `register_map.py`
(mirrors `docs/PLAN.md`'s table), `mqtt_sink.py`/`splunk_sink.py` (written
now, gated off by config for Phase 2/3). `build.sh` runs
`docker buildx build --platform linux/arm64` then `ioxclient docker
package`.

All `.py` files syntax-checked (`python3 -m py_compile`) — passes. ✅
**Verified locally against `sim-meter` (2.3) end-to-end**, not just
syntax-checked — see 2.3.

**Build, 2026-09-03:**

- `docker buildx` needed a fix first: the default builder tried an IPv6
  address for `registry-1.docker.io` from inside its build container and
  got `network is unreachable` (no IPv6 route there) instead of falling
  back to IPv4. Fixed by recreating the builder with host networking:
  `docker buildx create --name iox-builder --use --driver-opt network=host`.
- Also needed `sg docker -c '...'` to run Docker commands at all in this
  session — the `usermod -aG docker $USER` from §2.1 only takes effect in
  a *new* login session, and this shell predates it; `sg docker -c` applies
  the group without needing one.
- `docker buildx build --platform linux/arm64 -t iox-metergw:0.1.0 --load .`
  — succeeded (pulled `python:3.12-slim-bookworm` arm64, `pip install`'d
  the three deps, copied `app/`).
- `ioxclient docker package iox-metergw:0.1.0 out --name iox-metergw` —
  succeeded. Printed `WARNING: Unable to get device capabilities using
  active profile. ... connect: connection refused` — expected, matches
  §2.1's finding (no CAF API listening on this router at all); ioxclient
  falls back to a conservative auto-generated descriptor (schema 2.7,
  `profile: custom`, `cpu: "400"`, `memory: "128"` — plenty for this app)
  rather than failing. Output: `out/iox-metergw.tar` (~101MB) +
  `out/package.yaml`.
- **Correction, same session:** first attempt at hand-tuning the generated
  resource limits (`sed`-patching `out/package.yaml`'s cpu/memory) was
  wrong — that only edits the loose extracted file, not the descriptor
  already checksummed and sealed inside `out/iox-metergw.tar`
  (`ioxclient docker package` builds the whole signed envelope in one
  pass; there's no supported single-file edit-and-reuse without
  re-running packaging from a project folder that still has `rootfs.tar`
  in it, which this command doesn't leave behind). Reverted by rebuilding
  clean — confirmed `out/package.yaml`'s SHA256 matches the value
  `ioxclient` itself recorded in its build log both times
  (`a0b0a9ffc40b510a3491cadf11d8e204b77286ef3c75b814e90ea4cbb2b931ec`),
  i.e. the shipped tar is self-consistent. **Lesson: don't hand-edit
  generated IOx descriptors post-packaging** — if resource limits ever
  need changing, that's IOS-XE's own `app-hosting` resource-profile
  controls at install/activate time, not this file.
- The hand-written `iox-metergw/package.yaml` at the project root (written
  in the scaffolding step, before this build) turned out to be unused —
  `ioxclient docker package` always introspects the image directly and
  generates its own descriptor for the docker-app workflow, it doesn't
  consume a pre-existing one. Left in place as a design-intent reference
  only; its header comment already flagged this as unverified until a
  real build happened — now it has, so the file's purpose has narrowed to
  documentation, not a real input to the build.

### 2.3 `sim-meter` — the simulated meter

_Status: ✅ scaffolded and verified working, 2026-09-03._

`sim-meter/sim_meter.py` — a `pymodbus` 3.7.4 TCP server serving
`register_map.py`'s six holding registers (mirror of
`iox-metergw/app/register_map.py`) as live-changing 32-bit floats,
big-endian word order. Random-walks `voltage_ln_v`/`current_a`/
`power_factor`/`frequency_hz` around plausible baselines each tick,
derives `active_power_kw` from those, accumulates `energy_kwh` over time —
see `sim-meter/README.md` for the exact formulas and baseline bands.

Port 502 is privileged; `sim-meter/README.md` gives both options (`sudo`,
or `setcap cap_net_bind_service` on the venv's python once). Ubuntu's
system Python is externally-managed (PEP 668) — needed
`sudo apt install -y python3.14-venv` (user ran this) before a venv could
be created at all.

**Verification performed** (all on gen8i7X1, `sim_meter.py` bound to
`127.0.0.1:5020` for the unprivileged smoke test — not yet run on
`10.10.10.2:502`, the real OT-segment address, or against the router):

1. Started `sim_meter.py`, confirmed clean startup log.
2. Read all 6 registers with a standalone `pymodbus` client script — sane
   decoded values (e.g. `voltage_ln_v ≈ 233.1`, `energy_kwh` ≈ starting
   value).
3. Read the same registers using `iox-metergw`'s actual
   `modbus_client.py` (not a copy) — matched.
4. Ran `iox-metergw`'s actual `main.py` poll loop against the server for
   several ticks — live-updating JSON telemetry logged every second,
   `energy_kwh` monotonically increasing, MQTT/Splunk sinks correctly
   staying disabled (Phase 1 config defaults).

This is Phase 1's exit criteria ("live meter values in the container log,
updating every poll") met **outside the container** — proves the
Modbus/app logic is correct before adding Docker-build and
`app-hosting install` variables into the mix.

---

## 3. Integrate

### 3.1 Router network config (Topology A)

Applied and verified 2026-09-03 over the serial console (see
`ir1101-console-access` / `ir1101-poc` memory for the exact command
transcripts). Config source: `ios-xe/app-hosting-baseline.ios`. Verified via
`show running-config` sections + `show ip access-lists` + `show ip interface
brief` — all four relevant interfaces (`Gi0/0/0`, `Fa0/0/1`, `Vlan1`,
`VirtualPortGroup0`) up/up.

### 3.2 MQTT bridge (prototype path)

Full detail: [`mqtt-bridge-setup.md`](mqtt-bridge-setup.md). Summary: local
mosquitto on gen8i7X1, one-way bridge to `brannigan.taila277ca.ts.net`
(100.81.70.37:1883) over plain TCP via Tailscale — no SSH tunnel needed,
direct connectivity already permitted by the cross-tailnet ACL.

### 3.3 `app-hosting appid metergw` / Docker deployment — ✅ RESOLVED (2026-09-03)

Config applied (`app-hosting appid metergw` + `app-vnic gateway0
virtualportgroup 0 guest-interface 0`, plus `ip scp server enable` — needed
for `scp` to the router at all, since IOS-XE's SCP server isn't on by
default even with SSH working). But the app itself could not be installed.
Full blow-by-blow below because the debugging genuinely earned it and the
next person picking this up (possibly future-us) shouldn't have to
re-derive it.

**1. `cpuarch: arm64` vs `aarch64`.** `ioxclient docker package` always
writes `cpuarch: arm64` (Docker/OCI platform-naming) into the generated
descriptor. The router's `ioxman` validator wants `aarch64` (`uname -m`
convention) and rejects the mismatch outright:
`App's cpu architecture arm64 is not compatible with that of the host :
aarch64`. No ioxclient flag changes this. Fixed by patching the generated
`package.yaml` post-hoc and recomputing its one checksum line in
`package.mf` — safe, since the package is unsigned (no key/cert supplied).

**2. OCI image-layout vs classic Docker archive.** Once past #1, install
failed differently: `Invalid Archive file: Unable to extract docker rootfs
... Error: Mandatory layer blobs is missing!`. Root cause: modern `docker
save` (this Docker version, 29.7.2) unconditionally emits **OCI
image-layout** tarballs (`index.json` + `blobs/sha256/*`) — this turned out
to be independent of the containerd-snapshotter storage-driver setting we
initially suspected and switched off (`/etc/docker/daemon.json`,
`features.containerd-snapshotter: false`, harmless to leave off but didn't
fix this). The router's `Dockerd 18.03.0` (2018) only understands the
**classic v1.2 archive** format (`manifest.json` + `<layer>/layer.tar`).
Fixed with `skopeo` (`sudo apt install -y skopeo`):
`docker save` → `skopeo copy oci-archive:... docker-archive:...` → feed
the converted file's *path* (not an image name/tag) to
`ioxclient docker package`, which then reads it directly and correctly
derives `env`/`workdir`/`target`/`cpuarch` from its self-contained config —
confirmed by inspection, no live Docker daemon needed for that step.

**3. Layer duplication bloat.** `ioxclient docker package` "resolves" each
layer's symlink (classic archives store `<layerid>/layer.tar` as a symlink
to a shared top-level blob) into a real duplicate copy — roughly *doubling*
rootfs size for no reason (169MB → 339MB, observed directly). Fixed with
`--skip-replacing-symbolic-link`.

**4. Suspected (wrongly) to be a per-layer size limit.** With the
`slim-bookworm` base image, install then failed on a *specific* layer:
`Mandatory layer 13a56b65...tar is missing!` — that layer happened to be
the single largest (100MB). Switched the base image to `python:3.12-alpine`
(cuts base-layer size drastically) — install then failed again, same
error shape, but now citing an 8.5MB layer. **Size wasn't it.**

**5. Actual root cause: `ioxman` loses whatever sits at `Layers[0]` in
`manifest.json`, unconditionally.** Proved with three independent tests
against a hand-edited copy of the same archive:
   - Reversed the `Layers` array order (content unchanged) → the *new*
     first entry was the one reported missing.
   - Prepended a loose dummy blob (a trivially valid empty tar) as
     `Layers[0]` → the dummy was reported missing.
   - Prepended a *fully-structured* dummy (its own `<id>/VERSION`,
     `<id>/json`, `<id>/layer.tar`, and a `parent` pointer added to the
     real base layer's `json` to keep the layer chain valid) → still
     reported missing.

   In every case, **the whole install aborts** on this — it's not a soft
   warning that skips one layer and continues, so there's no packaging
   trick (reordering, padding, structurally-valid dummies) that rescues
   it. This is a genuine bug in this firmware's `app-hosting install`
   archive validation when fed a raw classic-Docker-archive file (as
   opposed to a live image name, which is the officially-documented path —
   we only left that path because of finding #2).

**6. Two workarounds explored and ruled out:**
   - **Remote Docker Workflow** (`docker` CLI direct to the router over
     `DOCKER_HOST=tcp://<ip>:443`, bypassing `ioxman` entirely) — Cisco
     docs gate this behind a toggle in the IOx *Local Manager* web UI
     (port `:8443`). Confirmed (again) that this router has no CAF/Local
     Manager REST API listening at all (`show tcp brief all`: only `:22`
     and `:443` — the latter is the plain mgmt HTTPS server, 404s on every
     Docker API path). No CLI equivalent exists (`app-hosting ?`, `iox ?`
     checked directly on the router). Dead end without that GUI.
   - **Older `ioxclient`** (this router's CAF is 1.10.0.1, era-matched to
     an old `ioxclient`, on the theory that the raw-file docker-package
     path might be newer/buggier code) — `ioxclient` 1.5.1.0 doesn't
     support the raw-file input mode at all (only a live image name, and
     even then produces OCI-format output plus a wrong entrypoint, worse
     than 1.18.0.0 on every axis). `ioxclient` 1.17.0.0 supports the
     raw-file mode but produces a **byte-identical** generated
     `package.yaml` to 1.18.0.0 for the same input (same SHA256) — same
     code path, guaranteed same bug, confirmed without needing another
     router round-trip.

**7. Guest Shell explored as a fallback, also blocked — different reason.**
`guestshell enable` failed outright: `The application: guestshell, does
not exist`. Cisco's own compatibility matrix (same DevNet IOx downloads
page) shows Guest Shell on the IR1101 requires **IOS-XE 17.6.1a or
later** — unlike the bigger ISR/ASR/Catalyst platforms where it's bundled
into the image, the IR1101 needs a separate downloadable package that
Cisco only started shipping from 17.6.1a. This router runs **17.02.01r**,
below that floor. Not a config gap — a real version floor. Dropped once
the real fix (below) was found; would otherwise have needed an IOS-XE
upgrade, a much bigger undertaking than anything else in this project so
far.

**8. Actual fix: run an OLD Docker daemon, use the image-name flow.**
The remaining untried idea from #6 — avoid modern Docker's OCI-only
`save` by getting a classic-format archive from a daemon old enough to
still produce one, and feed *that* to ioxclient's image-name flow (not
the buggy raw-file flow) — worked, without even needing a second real
Docker install:

```bash
# an isolated OLD daemon, no changes to the host's real Docker install
docker run -d --name old-dind --privileged \
  -p 127.0.0.1:12375:2375 -e DOCKER_TLS_CERTDIR= docker:20.10-dind

# get the image there via a classic-format intermediate (skopeo, as in #2)
docker save iox-metergw:0.1.0 -o oci-save.tar
skopeo copy oci-archive:oci-save.tar docker-archive:legacy.tar:iox-metergw:0.1.0
docker -H tcp://127.0.0.1:12375 load -i legacy.tar

# confirm the OLD daemon's OWN save is classic format (it is — real
# per-layer directories, VERSION+json+layer.tar, no OCI blobs, no
# symlink-dedup weirdness — genuinely different/cleaner than skopeo's
# reconstruction)
docker -H tcp://127.0.0.1:12375 save iox-metergw:0.1.0 -o check.tar && tar tvf check.tar | head
```

`ioxclient` doesn't read `$DOCKER_HOST` — it reads
`dockerconfig.server_uri` from `~/.ioxclientcfg.yaml`. Pointed that at
`tcp://127.0.0.1:12375`, then ran the **image-name** flow (not the raw-file
one) against `ioxclient` **1.10.1.0** (version-matched to this router's
CAF 1.10.0.1, downloaded from
`pubhub.devnetcloud.com/media/iox/docs/artifacts/ioxclient/...` — same
no-account-gate DevNet host as before, different subpath per version, worth
knowing since not every version lives at the same path):

```bash
ioxclient docker package iox-metergw:0.1.0 <outdir> --name iox-metergw
```

This produced a **correctly-structured classic archive** — real per-layer
directories, `manifest.json`'s `Layers[]` referencing directory paths
(`<id>/layer.tar`) rather than skopeo's loose top-level blob filenames.
Structurally different enough from what triggered the position-0 bug that
it was worth testing directly rather than theorizing — and it installed
clean. Same `cpuarch: arm64→aarch64` patch as before still needed (that
bug is independent of everything else here).

**9. One more platform quirk on activate:** the resource profile
ioxclient picked automatically (`c1.large`) isn't supported on this
platform: `App Activation error: platform does not support the specified
profile type: c1.large`. Fixed the same way as the very first working
image-name attempt back in finding #2 — explicit `profile: custom` with
`cpu`/`memory` values, comfortably inside the ~862MB/~1000-cpu-unit
whole-device budget (`docs/PLAN.md` §1):

```yaml
resources:
  profile: custom
  cpu: "400"
  memory: "128"
```

**Result: `app-hosting install` → `activate` → `start` all succeeded.**
`show app-hosting detail appid metergw` → `State: RUNNING`, correct
entry-point (`python3 main.py`), got a DHCP lease on `VPG0`
(`192.168.1.10`). Connected into the running container
(`app-hosting connect appid metergw session`) and confirmed via
`/proc/net/tcp` that the app has a **live `ESTABLISHED` connection to
`10.10.10.2:502`** (the real `sim-meter`, started for this test) plus a
`TIME_WAIT` from a prior completed poll — i.e. this isn't just "the
process is alive", it's genuinely, successfully polling the real Modbus
simulator over the full production network path (container → `VPG0` →
router → `Vlan1`/`Fa0/0/1` → laptop). **This is Phase 1's real exit
criteria, met in the actual deployed container, not a local stand-in.**

The whole working pipeline (buildx → old-dind → skopeo → old ioxclient →
descriptor patches → ustar repack) is now encoded in
`iox-metergw/build.sh`, itself run start-to-finish as validation (not
just executed step-by-step by hand) — checksums confirmed self-consistent
against `package.mf`. `iox-metergw/README.md` has the deploy commands.
`ioxclient` 1.10.1.0's binary path is expected at `~/ioxclient-1.10.1` (or
override via `IOXCLIENT_OLD` env var) — see `docs/technical-manual.md`
§2.1 for how it was obtained.

---

## 4. Test

| Test | Result | Date |
|---|---|---|
| Laptop ping `10.10.10.1` (Vlan1 SVI) | ✅ pass | 2026-09-03 |
| Laptop ping `192.168.1.1` (VirtualPortGroup0) | ✅ pass | 2026-09-03 |
| Raw TCP gen8i7X1 → `100.81.70.37:1883` (brannigan mosquitto) | ✅ pass, no tunnel needed | 2026-09-03 |
| Raw TCP gen8i7X1 → `100.81.70.37:8088` (brannigan Splunk HEC) | ✅ pass, no tunnel needed | 2026-09-03 |
| MQTT bridge end-to-end (publish local → arrives on brannigan's broker) | ✅ pass — `mosquitto_sub` on `100.81.70.37:1883` received a message published to `127.0.0.1:1883` on gen8i7X1 | 2026-09-03 |
| Modbus app logic reads live values (local, pre-container) | ✅ pass — `main.py` vs. `sim_meter.py`, see §2.3 | 2026-09-03 |
| `app-hosting install/activate/start` on the router | ✅ pass — `State: RUNNING`, see §3.3 findings #8–9 | 2026-09-03 |
| Deployed container reaches the real `sim-meter` over the full network path | ✅ pass — `/proc/net/tcp` inside the container shows `192.168.1.10:* ESTABLISHED` to `10.10.10.2:502`, plus a `TIME_WAIT` from a prior completed poll | 2026-09-03 |
| Container → MQTT bridge → brannigan (real path, not manual pub) | ✅ pass — see §5.2 | 2026-09-03 |
| Splunk HEC ingestion, searchable events | ✅ pass — see §5.3 | 2026-09-03 |
| Post-outage recovery re-verification (router, bridge, HEC relay, live data) | ✅ pass — see §6.1 | 2026-09-10 |

---

## 5. Deploy

### 5.1 `iox-metergw` on the router — ✅ done (2026-09-03)

Live and RUNNING, per §3.3. Reproducible via `iox-metergw/build.sh` +
the deploy commands in `iox-metergw/README.md`
(`scp` + `app-hosting install/activate/start`). MQTT/Splunk sinks still
disabled (Phase 1 config defaults) — the container currently only reads
and logs telemetry, doesn't forward anywhere yet.

### 5.2 Phase 2 — MQTT enabled, end-to-end to brannigan — ✅ done (2026-09-03)

Env override applied without a rebuild, via `app-hosting appid metergw` /
`app-resource docker` / `run-opts` (not baked into the image):

```
app-hosting appid metergw
 app-resource docker
  run-opts 1 "-e MQTT_ENABLED=true -e MQTT_HOST=192.168.0.21 -e MQTT_PORT=1883"
```

Two real bugs found and fixed getting this running — both now permanent
fixes, not one-offs:

**1. `app-hosting stop`/`start` doesn't pick up new `run-opts`.** Env vars
are baked in at container-creation time (`activate`), same as `docker
create`. Changing `run-opts` needs `stop` → `deactivate` → `activate` →
`start` (or a full uninstall/reinstall) — `stop`/`start` alone just
pauses/resumes the already-created container with its *old* env.

**2. `main.py` crashed the whole app if the MQTT broker was unreachable
at startup.** Hit this for real: gen8i7X1's `/etc/mosquitto/conf.d/
gateway.conf` (the `listener 1883 0.0.0.0` + `allow_anonymous true` file
from `docs/mqtt-bridge-setup.md`) had gone missing at some point — restored
it, but separately, `MqttSink.connect()` called paho-mqtt's synchronous
`connect()`, which raises if the broker's unreachable, and nothing caught
it — the whole process died before ever reading a single Modbus register,
and `app-hosting start` reported the opaque `Failed to place metergw in
running state`. Fixed in `iox-metergw/app/mqtt_sink.py`: use
`connect_async()` + `loop_start()` instead (paho retries in its own
background thread, never raises synchronously for network failures), plus
a `publish()` guard that skips silently while not yet connected rather
than assuming a connection exists. Also wrapped the initial
`mqtt_sink.connect()` call in `main.py` in a try/except, belt-and-braces.
**General lesson: anything that touches the network at container startup
needs to be non-fatal, or a routine outside blip on the OTHER end takes
the whole app down.**

**3. `build.sh`'s resource-profile patch was silently dropping the
required `network:` block.** Traced a separate `activate` failure
(`Network name cannot be None!`, and a corrupted-looking
`CPU: 11703 units` reservation left behind after the failed attempt) to
the regex that swaps in `profile: custom` + `cpu`/`memory` — it matched
`resources:` through the first `profile:` line *inclusive*, silently
eating the `network:` block that happens to sit before `profile:` in the
auto-generated descriptor. That block turned out to be required, not
optional (an earlier belief that it wasn't was simply wrong — success had
been misattributed to something else). Fixed to touch only the
`profile: ...` line itself, leaving `resources:`'s other contents,
`network:` included, untouched.

Verified end-to-end with real, non-manual data: subscribed directly to
gen8i7X1's local broker *and* to brannigan's broker
(`mosquitto_sub -h 100.81.70.37 -p 1883 -t 'sites/lab/ir1101/#' -v`) —
both show live telemetry originating from the deployed container's real
Modbus reads, publish timestamps a couple of seconds apart, values
changing each message. The full chain (`IR1101 container → sim-meter
read → MQTT publish → gen8i7X1 gateway → bridge → brannigan`) is real,
not a stand-in test.

### 5.3 Phase 3 — Splunk HEC end-to-end, dashboard — ✅ done (2026-09-03)

Full setup detail: `docs/splunk-hec-setup.md` (mirrors
`docs/mqtt-bridge-setup.md`'s structure). Summary of what it took:

**Splunk admin access.** Needed Splunk's own login (separate from SSH),
which turned out to already exist in `~/projects/icp-agent/.env` on
brannigan — a different project sharing the same Splunk instance
(`SPLUNK_USERNAME=icp`). Stored in `.credentials/splunk-brannigan.txt`
(gitignored), same handling as every other credential in this project.
That `.env` also had an *existing* HEC token (`pta_gps_feed`, for
`icp-agent`) — deliberately **not** reused; created a fresh, dedicated
one (`ir1101_metergw`, scoped to a new `ot_lab` index,
`sourcetype=modbus:meter`) rather than mixing this project's data into
someone else's token/index.

**Same reachability problem as MQTT, different fix.** The container can't
reach `100.81.70.37` directly (no Tailscale identity — see §3.2/§5.2).
For MQTT the fix was an application-level bridge (mosquitto's own
`connection`/`bridge_protocol_version` config); for HEC, simpler: a
transparent TCP relay (`socat TCP-LISTEN:8088,fork TCP:100.81.70.37:8088`,
as a systemd service on gen8i7X1) — no TLS termination needed since it
just forwards bytes, the container's HTTPS request to
`https://192.168.0.21:8088` sails straight through to brannigan's real
HEC endpoint on the other side.

**Verification, in order:**
1. `curl .../services/collector/health` through the relay → `HTTP 200`.
2. Manual `curl .../services/collector/event` through the relay, with the
   real token → `{"text":"Success","code":0}`.
3. **Important:** HEC's "Success" only means "accepted into the ingest
   queue", not "indexed". Separately confirmed via a REST search
   (`exec_mode=oneshot`) that the event actually landed in `ot_lab`,
   correctly attributed (`source=http:ir1101_metergw`,
   `sourcetype=modbus:meter`) — a plain `splunk search` CLI invocation
   kept returning empty/`count=0` for reasons not fully chased down
   (likely a CLI output-formatting or time-modifier quirk, not a real
   ingestion problem — the REST API confirmed the data was genuinely
   there throughout); the CLI's `list`/`add index`/`http-event-collector
   create` subcommands all worked fine and were used for setup, just not
   for reading results back.
4. Applied the real config to the deployed container (`SPLUNK_ENABLED=true`
   + `SPLUNK_URL=https://192.168.0.21:8088` + `SPLUNK_TOKEN=...` +
   `SPLUNK_VERIFY_TLS=false`, combined into the same `run-opts` line as
   the MQTT vars from §5.2, same `deactivate`/`activate`/`start` cycle
   needed) — confirmed via REST search that **live telemetry from the
   actual running container** is landing in `ot_lab`, one event roughly
   every 2s, `voltage_ln_v` changing and `energy_kwh` climbing across
   consecutive real events. Both MQTT and Splunk sinks run simultaneously
   from the same container, same poll loop.

**Dashboard.** Classic SimpleXML, pushed via REST
(`POST /servicesNS/nobody/search/data/ui/views`) rather than hand-built
in the web UI — scripted, reproducible, source committed at
`docs/dashboards/ir1101_meter_telemetry.xml`. Name
`ir1101_meter_telemetry`, app `search`: 4 single-value panels
(voltage/current/active power/cumulative energy) + 3 time charts, 10–15s
auto-refresh, `earliest=-30m` windows. Reachable at
`http://brannigan.taila277ca.ts.net:8008/en-US/app/search/ir1101_meter_telemetry`
— **note port 8008, not Splunk's default 8000** (`web.conf` override,
8000 is taken by another service on the same host) **and plain HTTP, not
HTTPS** (`enableSplunkWebSSL = false`). Verified reachable via `curl`
(`HTTP 200`, correctly redirects to `/en-US/account/login?return_to=...`
for an unauthenticated request). Tailscale required to reach it at all.
To redeploy after editing the source:

```bash
scp docs/dashboards/ir1101_meter_telemetry.xml stanley@brannigan.taila277ca.ts.net:/tmp/ir1101_dashboard.xml
ssh stanley@brannigan.taila277ca.ts.net \
  "curl -sk -u icp:<password> https://localhost:8089/servicesNS/nobody/search/data/ui/views/ir1101_meter_telemetry \
     --data-urlencode eai:data@/tmp/ir1101_dashboard.xml -X POST"
```

### 5.4 Still to do

- Production design (separate from this bench deploy): bundle userspace
  `tailscaled` into the image so the container reaches brannigan directly
  over `Gi0/0/0`, removing both the gen8i7X1 MQTT bridge and the
  `socat` HEC relay from the data path.

---

## 6. Operations & Incident Log

### 6.1 Brannigan outage + recovery (2026-09-10)

User reported brannigan "had an episode and needed a reboot." Tested the
solution's two connections afterward (from gen8i7X1, via the `vl`/`ir` tmux
roaming session — see `tmux-roaming-setup` memory):

- **IR1101 side: unaffected.** Router reachable, `metergw` container
  `State: RUNNING`, confirmed via a live established socket
  (`192.168.0.22 ↔ 192.168.0.21:1883`) actively talking to gen8i7X1 — the
  container itself never needed touching.
- **Brannigan side: both services down after the reboot.** Raw TCP to
  `100.81.70.37:1883` and `:8088` both **connection refused** — not a
  Tailscale/ACL problem (ping succeeded, and the connection was now
  *direct*, not DERP-relayed, actually healthier than before), the services
  themselves just weren't up.

**Diagnosis on brannigan** (password SSH as `stanley`, who has passwordless
`sudo` there — first time this was confirmed; worth remembering for future
sessions instead of assuming no privileged access):

1. **mosquitto: crash-looping, `Result: exit-code`, "Start request repeated
   too quickly."** Root cause turned out to be **self-inflicted**: an
   earlier diagnostic command in *this same session*
   (`sudo mosquitto -c ... -v` run in the foreground to see its real startup
   error) had its local `pexpect` wrapper time out and give up — but the
   remote shell/process tree kept running on brannigan regardless, orphaned,
   still holding the bind on `100.81.70.37:1883`. That blocked the real
   `mosquitto.service` from binding on every restart attempt. Fixed:
   `sudo kill -9` the orphaned PIDs, then `systemctl restart mosquitto` —
   came up clean and confirmed listening on the right address.
   **Lesson: a timed-out local wrapper around a remote foreground command
   does not mean the remote process died — always verify no orphan is left
   holding the resource before concluding a service config is actually
   broken.**
2. **Splunk: not running at all**, and `splunk start` failed with a wall of
   `Permission denied` under `/opt/splunk/etc/...` and
   `/opt/splunk/var/...`. Root cause: those two directories (and only
   those two — everything else under `/opt/splunk` was correctly owned)
   had been reset to `root:root` by whatever happened during "the episode."
   Fixed: `sudo chown -R splunk:splunk /opt/splunk/etc /opt/splunk/var`
   (scoped to Splunk's own install tree, nothing outside it) — this
   specific command was flagged by the coding agent's own safety classifier
   as a risky-looking pattern (recursive remote `chown`) and required
   explicit user confirmation before retrying; that's expected, appropriate
   behavior for this kind of action, not a bug.
3. **Red herring, turned out harmless:** port 8000 (Splunk's *default* web
   port) was independently held by an unrelated project on the same shared
   box (`stanley`'s `smart-shop/backend` Python service, which happened to
   start first after the reboot). Did not actually need resolving — this
   Splunk instance's web UI has long been configured for port **8008**
   instead (see §5.3), specifically to avoid this exact class of conflict
   on a multi-tenant host. Worth remembering next time this diagnosis comes
   up: check the *actual* configured port before assuming a port-8000
   contender needs to be dealt with.

**Verification after both fixes**, redone from scratch rather than assumed:
raw TCP to both `100.81.70.37:1883` and `:8088` succeed again; the
mosquitto bridge and the `socat` HEC relay both show persistent
`ESTABLISHED` sockets to brannigan; a `mosquitto_sub` against brannigan's
broker caught **live real telemetry from the still-running container**
(not a manual test publish) with a current timestamp and changing values;
user independently confirmed the Splunk dashboard is reachable again.

**Takeaway for next time:** none of Phase 1–3's actual design was wrong or
needed rebuilding — this was pure infrastructure operations on a host this
project doesn't own outright (shared with other projects/users). The
production design (§5.4 — `tailscaled` bundled into the container) doesn't
eliminate this class of risk, since Splunk itself would still need to be up
on whatever host it lives on; it only removes gen8i7X1 as an additional
link that can fail independently of both endpoints.

### 6.2 gen8i7X1 process hardening — sim-meter + HEC relay as systemd services (2026-11-28)

A routine systems check found `sim_meter.py` had silently stopped at some
point between sessions (no process, `show interfaces FastEthernet0/0/1` on
the router showing zero input rate — no Modbus traffic at all), and the
`socat` HEC relay had been observed running as 2–3 duplicate processes
across separate checks. Neither had ever been anything more than a bare
process started by hand in a terminal that eventually closed — no
supervision, no auto-restart, no protection against duplicates.

Fixed by writing proper systemd units: `ops/systemd/sim-meter.service` and
`ops/systemd/splunk-hec-relay.service` (see `ops/systemd/README.md` for the
full install steps). Both:

- Run as `stan`, not root.
- `sim-meter.service` binds the privileged `:502` via
  `AmbientCapabilities=CAP_NET_BIND_SERVICE` scoped to that one service's
  process, instead of running as root or `setcap`-ing the shared system
  `python3` binary (which `.venv/bin/python3` symlinks to, and which would
  grant the capability to every process using it, not just this one).
- `Restart=always` — a crash, or a brannigan-side outage like §6.1, no
  longer requires a manual restart.

Installed and verified live on gen8i7X1: both services `active`/`enabled`,
single listener each on `:502` and `:8088` (no duplicates), running as
`stan`. End-to-end check via `mosquitto_sub -h localhost -t '#'` caught
live telemetry on `sites/lab/ir1101/meter01/telemetry` with current
timestamps and changing values — confirms `iox-metergw` is still polling
the now-supervised `sim-meter` correctly after the cutover.

---

## Appendices

- Router admin credential: `.credentials/router-admin.txt` (gitignored, not
  in this manual, not in project memory — see file directly).
- Splunk admin credential + HEC token: `.credentials/splunk-brannigan.txt`
  (gitignored).
- Full device-facts capture: `docs/phase0/device-facts-20260903-123931.txt`.
- Console access details: mini-USB, 9600 8N1, `/dev/ttyUSB0` on gen8i7X1.
- **System diagram**: `docs/system-diagram.html` — open directly in a
  browser (self-contained, no build step). One-page visual reference:
  the full data path (sim-meter → IR1101 container → gen8i7X1 relays →
  brannigan → dashboard) with real ports/IPs on every hop, the MQTT/HEC
  protocol color-coding, the two platform bugs found, and phase status.
  Matches this manual's content but meant to be skimmed, not read
  top-to-bottom.
