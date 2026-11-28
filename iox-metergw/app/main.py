"""iox-metergw — single-container Modbus TCP -> MQTT -> Splunk gateway.

Phase 1 (current): read the simulated meter over Modbus TCP, build the
telemetry payload, log it to stdout. MQTT_ENABLED/SPLUNK_ENABLED are False
by default so this runs standalone with no broker/Splunk present — see
docs/PLAN.md phased plan and docs/technical-manual.md §4 for exit criteria
per phase.

Visible via `app-hosting connect appid metergw session` / Local Manager app
logs once deployed (docs/PLAN.md §5 cheat-sheet).
"""

import datetime
import logging
import sys
import time

import config
from modbus_client import MeterClient, ModbusReadError

log = logging.getLogger("iox-metergw")


def build_payload(measurements: dict) -> dict:
    return {
        "ts": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "device": config.DEVICE_ID,
        "source": "modbus-tcp",
        "measurements": measurements,
    }


def main():
    logging.basicConfig(
        level=getattr(logging, config.LOG_LEVEL.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        stream=sys.stdout,
    )
    log.info(
        "starting: modbus=%s:%s poll=%ss mqtt_enabled=%s splunk_enabled=%s",
        config.MODBUS_HOST,
        config.MODBUS_PORT,
        config.POLL_INTERVAL_S,
        config.MQTT_ENABLED,
        config.SPLUNK_ENABLED,
    )

    meter = MeterClient(config.MODBUS_HOST, config.MODBUS_PORT, config.MODBUS_UNIT_ID)

    mqtt_sink = None
    if config.MQTT_ENABLED:
        from mqtt_sink import MqttSink

        mqtt_sink = MqttSink()
        try:
            mqtt_sink.connect()
        except Exception:
            log.exception("MQTT sink failed to start — continuing without it")
            mqtt_sink = None

    splunk_sink = None
    if config.SPLUNK_ENABLED:
        from splunk_sink import SplunkSink

        splunk_sink = SplunkSink()

    if not meter.connect():
        log.error("could not connect to Modbus server at %s:%s — retrying in loop",
                   config.MODBUS_HOST, config.MODBUS_PORT)

    try:
        while True:
            try:
                if not meter._client.is_socket_open():
                    meter.connect()
                measurements = meter.read_all()
                payload = build_payload(measurements)
                log.info("telemetry: %s", payload)

                if mqtt_sink is not None:
                    try:
                        mqtt_sink.publish(payload)
                    except Exception:
                        log.exception("MQTT publish failed")

                if splunk_sink is not None:
                    try:
                        splunk_sink.send(payload)
                    except Exception:
                        log.exception("Splunk HEC send failed")

            except ModbusReadError as exc:
                log.warning("read failed: %s", exc)

            time.sleep(config.POLL_INTERVAL_S)
    except KeyboardInterrupt:
        pass
    finally:
        meter.close()
        if mqtt_sink is not None:
            mqtt_sink.close()


if __name__ == "__main__":
    main()
