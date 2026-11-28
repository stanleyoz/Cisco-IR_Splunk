"""MQTT sink — Phase 2. Disabled by default (config.MQTT_ENABLED=False);
Phase 1 only needs the stdout log line in main.py.

Publishes the same JSON payload shape used everywhere in this project (see
docs/PLAN.md "Consistent payload"). Target broker for the prototype is
gen8i7X1's relay bridge, not brannigan directly — see
docs/mqtt-bridge-setup.md for why.
"""

import json
import logging

import paho.mqtt.client as mqtt

import config

log = logging.getLogger("iox-metergw.mqtt")


class MqttSink:
    def __init__(self):
        self._client = mqtt.Client(client_id=config.MQTT_CLIENT_ID)
        if config.MQTT_USERNAME:
            self._client.username_pw_set(config.MQTT_USERNAME, config.MQTT_PASSWORD)
        self._client.on_connect = self._on_connect
        self._client.on_disconnect = self._on_disconnect
        self._started = False

    def _on_connect(self, client, userdata, flags, rc):
        log.info("MQTT connected to %s:%s (rc=%s)", config.MQTT_HOST, config.MQTT_PORT, rc)

    def _on_disconnect(self, client, userdata, rc):
        log.warning("MQTT disconnected (rc=%s) — paho will auto-reconnect via loop_start", rc)

    def connect(self):
        # connect_async() + loop_start() never raises synchronously if the
        # broker is unreachable at startup — paho retries in its own
        # background thread instead. A plain connect() here would crash
        # the whole app on a momentarily-down broker (hit this for real:
        # gen8i7X1's mosquitto config had gone missing, and the container
        # failed to start at all until it was restored — see
        # docs/technical-manual.md §5.2).
        self._client.connect_async(config.MQTT_HOST, config.MQTT_PORT, keepalive=30)
        self._client.loop_start()
        self._started = True
        log.info("MQTT sink starting, connecting to %s:%s in background",
                  config.MQTT_HOST, config.MQTT_PORT)

    def close(self):
        if self._started:
            self._client.loop_stop()
            self._client.disconnect()

    def publish(self, payload: dict):
        if not self._client.is_connected():
            log.debug("MQTT not connected yet, dropping this sample (paho is retrying)")
            return
        body = json.dumps(payload)
        info = self._client.publish(config.MQTT_TOPIC, body, qos=config.MQTT_QOS)
        info.wait_for_publish(timeout=5)
        log.debug("published to %s: %s", config.MQTT_TOPIC, body)
