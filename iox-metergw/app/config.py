"""Env-var configuration for iox-metergw.

Every knob has a sane default for Phase 1 bench testing (Modbus read only,
stdout, both sinks disabled) so the app runs unmodified out of the
Dockerfile; Phase 2/3 flip the sinks on via app config / env at
`app-hosting install`/`app-hosting appid` time (docs/ios-xe/app-hosting-baseline.ios).
"""

import os


def _bool(name: str, default: bool) -> bool:
    val = os.environ.get(name)
    if val is None:
        return default
    return val.strip().lower() in ("1", "true", "yes", "on")


# --- Modbus source -----------------------------------------------------
MODBUS_HOST = os.environ.get("MODBUS_HOST", "10.10.10.2")
MODBUS_PORT = int(os.environ.get("MODBUS_PORT", "502"))
MODBUS_UNIT_ID = int(os.environ.get("MODBUS_UNIT_ID", "1"))
POLL_INTERVAL_S = float(os.environ.get("POLL_INTERVAL_S", "2"))
DEVICE_ID = os.environ.get("DEVICE_ID", "sim-meter-01")

# --- MQTT sink (Phase 2) -----------------------------------------------
MQTT_ENABLED = _bool("MQTT_ENABLED", False)
MQTT_HOST = os.environ.get("MQTT_HOST", "192.168.0.21")  # gen8i7X1 relay, see docs/mqtt-bridge-setup.md
MQTT_PORT = int(os.environ.get("MQTT_PORT", "1883"))
MQTT_TOPIC = os.environ.get("MQTT_TOPIC", "sites/lab/ir1101/meter01/telemetry")
MQTT_QOS = int(os.environ.get("MQTT_QOS", "1"))
MQTT_CLIENT_ID = os.environ.get("MQTT_CLIENT_ID", "iox-metergw")
MQTT_USERNAME = os.environ.get("MQTT_USERNAME", "")
MQTT_PASSWORD = os.environ.get("MQTT_PASSWORD", "")

# --- Splunk HEC sink (Phase 3) -----------------------------------------
SPLUNK_ENABLED = _bool("SPLUNK_ENABLED", False)
SPLUNK_URL = os.environ.get("SPLUNK_URL", "")  # e.g. https://100.81.70.37:8088
SPLUNK_TOKEN = os.environ.get("SPLUNK_TOKEN", "")
SPLUNK_SOURCETYPE = os.environ.get("SPLUNK_SOURCETYPE", "modbus:meter")
SPLUNK_INDEX = os.environ.get("SPLUNK_INDEX", "ot_lab")
SPLUNK_VERIFY_TLS = _bool("SPLUNK_VERIFY_TLS", False)  # bench: usually self-signed
# Production only — userspace tailscaled SOCKS5 proxy inside the container,
# see docs/PLAN.md "Key design decisions". Blank = direct connection (bench).
SOCKS5_PROXY = os.environ.get("SOCKS5_PROXY", "")

# --- Misc ---------------------------------------------------------------
LOG_LEVEL = os.environ.get("LOG_LEVEL", "INFO")
