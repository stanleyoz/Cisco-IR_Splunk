# Dev hub & remote access

The laptop ("tux") stays wired to the IR1101 and acts as the permanent
development/comms hub. You reach it over Tailscale from any other machine and
from there drive both paths to the router:

- **Serial console** — USB console cable, always attached, shared via a
  persistent terminal session.
- **Ethernet / IP** — the laptop is a **Tailscale subnet router** for
  `10.10.10.0/24` *and* the IR1101's **internet uplink**, so from anywhere on the
  tailnet you can `ssh admin@10.10.10.1` directly, and the router can reach the
  MQTT broker / Splunk through the laptop.

```
  other computers ──Tailscale──►  tux (laptop)  ──USB serial──►  IR1101 console
                                       │         ──Ethernet────►  IR1101 Vlan1 10.10.10.1
                                       │
                                       └─ subnet router: advertises 10.10.10.0/24
                                       └─ uplink: NAT 10.10.10.0/24 → wifi/internet + tailnet
```

---

## 1. Tailscale on the laptop

Install (Linux): <https://tailscale.com/download/linux> — it runs as the
`tailscaled` systemd service and survives reboots.

Enable IP forwarding (needed for subnet routing + uplink):

```bash
echo 'net.ipv4.ip_forward = 1'            | sudo tee /etc/sysctl.d/99-tailscale.conf
echo 'net.ipv6.conf.all.forwarding = 1'   | sudo tee -a /etc/sysctl.d/99-tailscale.conf
sudo sysctl -p /etc/sysctl.d/99-tailscale.conf
```

Bring it up as subnet router + SSH server:

```bash
sudo tailscale up --ssh --advertise-routes=10.10.10.0/24 --hostname=tux
```

Then in the Tailscale admin console → **Machines → tux → Edit route settings** →
approve `10.10.10.0/24`. (Or auto-approve it via an ACL `autoApprovers` entry.)

By default Tailscale masquerades traffic *into* advertised subnets, so tailnet →
`10.10.10.1` works immediately.

### Tailscale SSH ACL

In the admin console ACL editor, allow yourself in:

```jsonc
{
  "ssh": [
    {
      "action": "accept",
      "src":    ["autogroup:member"],
      "dst":    ["autogroup:self"],
      "users":  ["autogroup:nonroot", "stan"]
    }
  ]
}
```

From another machine (also on the tailnet): `ssh stan@tux` or
`tailscale ssh stan@tux`. No port forwarding, no exposed sshd. Keep the regular
`sshd` too as a fallback but consider binding it to the tailscale/LAN interfaces
only.

### Keep the hub awake

It's infrastructure now — stop it suspending:

```bash
sudo systemctl mask sleep.target suspend.target hibernate.target hybrid-sleep.target
```

(or set `HandleLidSwitch=ignore` in `/etc/systemd/logind.conf`).

---

## 2. IR1101 uplink through the laptop (topology C only)

**Skip this if the IR1101's `Gi0/0/0` is on the office LAN (topology A/B in
`PLAN.md`)** — that's the simpler uplink and needs none of the forwarding/NAT
below. Use this section only when there's no LAN drop for the router and it must
reach the internet/tailnet through the laptop.

### On the laptop — masquerade the router's traffic

Assuming the laptop's internet-facing interface is `wlan0`:

```bash
sudo iptables -t nat -A POSTROUTING -s 10.10.10.0/24 -o wlan0      -j MASQUERADE
sudo iptables -t nat -A POSTROUTING -s 10.10.10.0/24 -o tailscale0 -j MASQUERADE
sudo iptables -A FORWARD -s 10.10.10.0/24 -j ACCEPT
sudo iptables -A FORWARD -d 10.10.10.0/24 -m conntrack --ctstate ESTABLISHED,RELATED -j ACCEPT

# persist
sudo apt install iptables-persistent      # or: netfilter-persistent save
```

The `tailscale0` MASQUERADE line is what lets the IR1101 reach Splunk's `100.x`
address (traffic looks like it comes from the laptop's tailnet IP).

### On the IR1101 — default route to the laptop

Add to the config (extends `ios-xe/app-hosting-baseline.ios`):

```
ip route 0.0.0.0 0.0.0.0 10.10.10.2
```

The container already NATs `192.168.1.0/24` → `10.10.10.1` (Vlan1), so from the
laptop's side all router traffic appears as `10.10.10.1` and the single
`-s 10.10.10.0/24` rule covers it.

### Consequence for Phase 3

With this in place the **container no longer needs its own userspace Tailscale**
for the dev bench — `splunk_sink.py` can POST straight to
`https://100.x.y.z:8088` with `SOCKS5_PROXY` left blank. Keep the in-container
Tailscale approach documented for a production deployment where the laptop isn't
in the path.

---

## 3. Serial console — shared, persistent, logged

### Stable device name

The USB adapter enumerates as `/dev/ttyUSB0` today but can move. Pin it:

```bash
udevadm info -a -n /dev/ttyUSB0 | grep -E 'idVendor|idProduct|serial' | head
# CP210x is usually idVendor 10c4 / idProduct ea60
echo 'SUBSYSTEM=="tty", ATTRS{idVendor}=="10c4", ATTRS{idProduct}=="ea60", SYMLINK+="ir1101-console", MODE="0660", GROUP="dialout"' \
  | sudo tee /etc/udev/rules.d/99-ir1101-console.rules
sudo udevadm control --reload && sudo udevadm trigger
```

If you later add a second CP210x (Modbus RTU), match on `ATTRS{serial}` instead.

Let your user open it without sudo:

```bash
sudo usermod -aG dialout $USER    # log out/in to take effect
```

### Persistent session

Run the console inside a **tmux** session so it survives SSH drops and multiple
people can attach. Use `picocom` as the inner terminal — its escape key
(`Ctrl-a Ctrl-x` to quit) doesn't clash with tmux's `Ctrl-b`:

```bash
sudo apt install tmux picocom

tmux new -s console \
  "picocom --baud 9600 --flow n --imap lfcrlf \
           --logfile $HOME/ir1101-console-\$(date +%F).log /dev/ir1101-console"
```

Optionally make it a user systemd service so it's always up:

```ini
# ~/.config/systemd/user/ir1101-console.service
[Unit]
Description=IR1101 serial console (tmux + picocom)
[Service]
Type=forking
ExecStart=/usr/bin/tmux new-session -d -s console "picocom --baud 9600 --flow n --logfile %h/ir1101-console.log /dev/ir1101-console"
ExecStop=/usr/bin/tmux kill-session -t console
Restart=on-failure
[Install]
WantedBy=default.target
```

```bash
systemctl --user daemon-reload
systemctl --user enable --now ir1101-console
loginctl enable-linger $USER      # runs even when you're not logged in
```

### From a remote machine

```bash
ssh stan@tux            # (Tailscale SSH)
tmux attach -t console  # you're on the IR1101 console
#   detach: Ctrl-b then d   (picocom keeps running)
#   quit picocom entirely:  Ctrl-a Ctrl-x   (don't, unless you mean it)
```

### Alternative: `ser2net` (network serial port)

If you'd rather hit the console with PuTTY/`telnet`/multiple independent tools
from remote instead of sharing one tmux:

```bash
sudo apt install ser2net
# /etc/ser2net.yaml
connection: &ir1101
  accepter: tcp,localhost,7001
  connector: serialdev,/dev/ir1101-console,9600n81,local
```

Then `telnet localhost 7001` on the laptop, or from remote over Tailscale
`telnet tux 7001` (bind to `0.0.0.0` only if you trust the tailnet ACLs).
`conserver` is the heavier option if you want multi-user with audit logging.

---

## 4. Typical remote dev loop

1. `ssh stan@tux`
2. Build the container there: `cd ~/projects/IR1101/iox-metergw && ./build.sh`
3. Push + install: `scp dist/metergw.tar.gz admin@10.10.10.1:flash:/` then the
   `app-hosting` commands (router reachable directly over the tailnet subnet route).
4. Watch it: `tmux attach -t console`, or
   `ssh admin@10.10.10.1` then `app-hosting connect appid metergw session`.
5. Run the Modbus sim on the laptop: `sudo systemctl --user start sim-meter`
   (or just `python ~/projects/IR1101/sim-meter/sim_meter.py`).
