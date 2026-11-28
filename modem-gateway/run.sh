#!/usr/bin/with-contenv bashio

export SERIAL_PORT=$(bashio::config 'serial_port')
export BAUD_RATE=$(bashio::config 'baud_rate')
export AI_ENABLED=$(bashio::config 'ai_enabled')
export AI_AUTO_REPLY=$(bashio::config 'ai_auto_reply')
export MQTT_ENABLED=$(bashio::config 'mqtt_enabled')
export MQTT_HOST=$(bashio::config 'mqtt_host')
export MQTT_PORT=$(bashio::config 'mqtt_port')
export MQTT_USERNAME=$(bashio::config 'mqtt_username')
export MQTT_PASSWORD=$(bashio::config 'mqtt_password')

export ANTHROPIC_API_KEY=$(bashio::config 'anthropic_api_key')
bashio::log.info "Starting GSM Modem Gateway on ${SERIAL_PORT}..."
cd /app
exec uvicorn main:app --host 0.0.0.0 --port 8080 --log-level info
