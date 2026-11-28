# Phase 0 — Console access & first bring-up

New to Cisco IoT kit? Start here. Two separate things people conflate:

- **Console** = a *serial* connection. No IP address involved at all. This is how
  you talk to the router before it has any network config.
- **Management IP** = after you've consoled in and configured an interface, you
  can SSH / open the WebUI over Ethernet. That step *does* need a laptop IP.

---

## 1. Console in (serial — no IP needed)

### Which port

The IR1101 base unit has **one console port: a mini-USB Type-B connector** on the
front panel (marked with a USB icon / "CONSOLE"). Notes:

- There is **no RJ45 console port** on the IR1101 (unlike most older Cisco gear).
- The base unit's **RJ45 serial port is _not_ a console** — it's an RS232 async
  DTE port (`Async0/0/0`) for field devices. It isn't active at boot and cannot
  be used for initial config. Don't plug your console cable there.
- Don't confuse the **USB-A host port** (for USB sticks) with the **mini-USB-B
  console port**.

### Cable

- Cisco part: **CAB-CONSOLE-USB** (USB-A → mini-USB-B, ~6 ft). Not included in the
  box.
- Any good-quality **USB-A to mini-USB-B _data_ cable** works (not a
  charge-only cable).
- The USB console uses a **Silicon Labs CP210x** USB-to-UART bridge:
  - **Linux:** `cp210x` kernel driver is built in. Device appears as
    `/dev/ttyUSB0` (check `dmesg | tail` or `ls /dev/ttyUSB*` after plugging in).
  - **macOS:** recent versions work out of the box; otherwise install the SiLabs
    VCP driver.
  - **Windows:** may need the SiLabs VCP driver
    (<https://www.silabs.com/developers/usb-to-uart-bridge-vcp-drivers>).
    Then it shows up as `COMx` in Device Manager.

### Terminal settings

| Setting | Value |
|---|---|
| Baud rate | **9600** (factory default; a few units ship at 115200 — try that if 9600 is garbled) |
| Data bits | 8 |
| Parity | None |
| Stop bits | 1 |
| Flow control | **None** (important) |

### Connect

```bash
# Linux (screen)
sudo screen /dev/ttyUSB0 9600
#   exit: Ctrl-A then k, then y

# Linux (minicom) — more forgiving of the IR1101 USB console quirks
sudo minicom -D /dev/ttyUSB0 -b 9600

# macOS
sudo screen /dev/tty.SLAB_USBtoUART 9600
```

On Windows use **PuTTY** → Connection type *Serial*, Serial line `COMx`, Speed
`9600`.

> Known quirk: on some IR1101 units PuTTY over the USB console can "mask" typed
> input or show nothing until you press Enter a few times / power-cycle the
> router while connected. `minicom` or `screen` on Linux tends to be more
> reliable. Press Enter a few times after connecting to get a prompt.

### What you should see

- If the router is mid-boot: ROMMON / IOS-XE boot messages.
- Fresh from factory (or after `write erase` + reload): the
  **System Configuration Dialog** —
  `Would you like to enter the initial configuration dialog? [yes/no]:` →
  answer **no** (we'll configure by hand).
- Otherwise: `Router>` or `Router#`. `enable` to get to `#`.

---

## 2. Give the router a management IP, connect the laptop

Once you have a `#` prompt:

```
enable
configure terminal

hostname IR1101-LAB

! management SVI on the built-in L2 switch ports Fa0/0/1-4 (default VLAN 1)
interface Vlan1
 ip address 10.10.10.1 255.255.255.0
 no shutdown

! a local login so SSH / WebUI works
username admin privilege 15 secret <CHOOSE-A-PASSWORD>
ip domain name lab.local
crypto key generate rsa modulus 2048
ip ssh version 2
line vty 0 4
 login local
 transport input ssh

! WebUI / Local Manager
ip http secure-server
ip http authentication local

end
write memory
```

### Laptop side (static IP)

Plug the laptop into **any of `Fa0/0/1`–`Fa0/0/4`** (the four Fast Ethernet
ports), then set a static IPv4 config:

| Setting | Value |
|---|---|
| IP address | **10.10.10.2** |
| Subnet mask | **255.255.255.0** |
| Default gateway | **10.10.10.1** |
| DNS | leave blank (or 8.8.8.8) |

Linux example:

```bash
sudo ip addr add 10.10.10.2/24 dev eth0
sudo ip link set eth0 up
```

### Verify

```bash
ping 10.10.10.1            # from the laptop
ssh admin@10.10.10.1
# WebUI: https://10.10.10.1   (accept the self-signed cert)
```

From the router: `ping 10.10.10.2` should also succeed.

> There is **no reliable factory-default IP** on the IR1101 — you must console in
> first and configure `Vlan1` (or another interface) as above. Do not expect a
> "192.168.1.1 out of the box" like a home router.

---

## 3. Check the software is ready for IOx

```
show version | include IOS XE|uptime|System image
show license summary
show iox
show app-hosting infra
show app-hosting list
```

- IOS-XE **17.2.1+** is required for native Docker; aim for **17.9+**.
- If `show iox` shows services not running, enable it:

  ```
  configure terminal
   iox
  end
  write memory
  ```

  Then re-check `show iox` until `IOx service (CAF/HA/IOxman)` are all `Running`.

---

## 4. Next

Apply [`ios-xe/app-hosting-baseline.ios`](ios-xe/app-hosting-baseline.ios) to set
up the container network + NAT, then move to **Phase 1** in
[`PLAN.md`](PLAN.md).
