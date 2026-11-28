"""Splunk HEC sink — Phase 3. Disabled by default (config.SPLUNK_ENABLED=False).

Bench: SPLUNK_URL points straight at brannigan's HEC (reachable per
docs/mqtt-bridge-setup.md's connectivity findings — same host, port 8088,
no tunnel needed from gen8i7X1; TBD whether that holds true from inside the
container's NAT path, see docs/PLAN.md Phase 3).

Production: SOCKS5_PROXY set once tailscaled (userspace mode) is bundled
into this image — see docs/PLAN.md "Key design decisions".
"""

import logging

import requests

import config

log = logging.getLogger("iox-metergw.splunk")


class SplunkSink:
    def __init__(self):
        self._session = requests.Session()
        self._session.headers.update({"Authorization": f"Splunk {config.SPLUNK_TOKEN}"})
        if config.SOCKS5_PROXY:
            self._session.proxies = {
                "http": config.SOCKS5_PROXY,
                "https": config.SOCKS5_PROXY,
            }
        self._url = config.SPLUNK_URL.rstrip("/") + "/services/collector/event"

    def send(self, payload: dict):
        event = {
            "event": payload,
            "sourcetype": config.SPLUNK_SOURCETYPE,
            "index": config.SPLUNK_INDEX,
        }
        resp = self._session.post(
            self._url, json=event, verify=config.SPLUNK_VERIFY_TLS, timeout=5
        )
        resp.raise_for_status()
        log.debug("Splunk HEC accepted event: %s", resp.text)
