# tools — serial console helpers

Run on the dev laptop, against the IR1101 USB console (`/dev/ttyUSB0`, CP210x,
9600 8N1). Needs `pyserial` and membership of the `dialout` group (or sudo).

| script | what it does |
|---|---|
| `sercheck.py [port]` | non-invasive: sends only CRs, prints what the router replies. Confirms baud + that the console is alive. |
| `phase0_collect.py [port] [baud]` | enters enable (aborts if a password is set), disables the pager, runs `show version / inventory / license / iox-service / app-hosting / ip int brief / running-config`, saves a transcript to `../docs/phase0/device-facts-<timestamp>.txt`. Read-only. |

```bash
python3 tools/sercheck.py
python3 tools/phase0_collect.py
```

Status: `sercheck.py` run 2026-09-02 → router answered `Router>` at 9600, console
login open, no enable password. Next: `phase0_collect.py`.
