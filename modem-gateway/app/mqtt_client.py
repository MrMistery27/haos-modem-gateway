"""
mqtt_client.py – MQTT Integration for Home Assistant autodiscovery
"""
import json
import logging
import threading
import time
from typing import Optional
import paho.mqtt.client as mqtt

logger = logging.getLogger(__name__)

DISCOVERY_PREFIX = "homeassistant"
DEVICE_ID = "modem_gateway"
DEVICE_NAME = "GSM Modem Gateway"


class MQTTClient:
    def __init__(self, host: str, port: int = 1883, username: str = "", password: str = ""):
        self.host = host
        self.port = port
        self.username = username
        self.password = password
        self.client: Optional[mqtt.Client] = None
        self.connected = False
        self._connect()

    def _connect(self):
        try:
            self.client = mqtt.Client(client_id=DEVICE_ID, protocol=mqtt.MQTTv311)
            if self.username:
                self.client.username_pw_set(self.username, self.password)
            self.client.on_connect = self._on_connect
            self.client.on_disconnect = self._on_disconnect
            self.client.connect_async(self.host, self.port, keepalive=60)
            self.client.loop_start()
        except Exception as e:
            logger.error("MQTT connect failed: %s", e)

    def _on_connect(self, client, userdata, flags, rc):
        if rc == 0:
            self.connected = True
            logger.info("MQTT connected to %s:%s", self.host, self.port)
            self._publish_discovery()
        else:
            logger.error("MQTT connect error rc=%s", rc)

    def _on_disconnect(self, client, userdata, rc):
        self.connected = False
        logger.warning("MQTT disconnected rc=%s", rc)

    def _device_info(self):
        return {
            "identifiers": [DEVICE_ID],
            "name": DEVICE_NAME,
            "model": "Quectel EC25",
            "manufacturer": "Quectel",
        }

    def _publish_discovery(self):
        """Publish HA MQTT autodiscovery messages."""
        entities = [
            {
                "component": "sensor",
                "object_id": "modem_signal",
                "config": {
                    "name": "Modem Signalstärke",
                    "unique_id": "modem_gateway_signal",
                    "state_topic": f"{DEVICE_ID}/status",
                    "value_template": "{{ value_json.signal_percent }}",
                    "unit_of_measurement": "%",
                    "icon": "mdi:signal",
                    "device": self._device_info(),
                },
            },
            {
                "component": "sensor",
                "object_id": "modem_network",
                "config": {
                    "name": "Modem Netz",
                    "unique_id": "modem_gateway_network",
                    "state_topic": f"{DEVICE_ID}/status",
                    "value_template": "{{ value_json.network }}",
                    "icon": "mdi:sim",
                    "device": self._device_info(),
                },
            },
            {
                "component": "binary_sensor",
                "object_id": "modem_connected",
                "config": {
                    "name": "Modem Verbunden",
                    "unique_id": "modem_gateway_connected",
                    "state_topic": f"{DEVICE_ID}/status",
                    "value_template": "{{ value_json.connected }}",
                    "payload_on": "True",
                    "payload_off": "False",
                    "device_class": "connectivity",
                    "device": self._device_info(),
                },
            },
            {
                "component": "sensor",
                "object_id": "modem_last_sms_sender",
                "config": {
                    "name": "Letzte SMS von",
                    "unique_id": "modem_gateway_last_sms_sender",
                    "state_topic": f"{DEVICE_ID}/sms/received",
                    "value_template": "{{ value_json.sender }}",
                    "icon": "mdi:message-text",
                    "device": self._device_info(),
                },
            },
        ]
        for ent in entities:
            topic = f"{DISCOVERY_PREFIX}/{ent['component']}/{DEVICE_ID}/{ent['object_id']}/config"
            self._publish(topic, json.dumps(ent["config"]), retain=True)

    def _publish(self, topic: str, payload: str, retain: bool = False):
        if self.client and self.connected:
            self.client.publish(topic, payload, retain=retain)

    def publish_status(self, status: dict):
        self._publish(f"{DEVICE_ID}/status", json.dumps(status))

    def publish_sms_received(self, sms: dict):
        self._publish(f"{DEVICE_ID}/sms/received", json.dumps(sms))

    def disconnect(self):
        if self.client:
            self.client.loop_stop()
            self.client.disconnect()
