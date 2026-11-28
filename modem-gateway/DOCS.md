# GSM Modem Gateway

Steuere dein Quectel EC25 GSM-Modem direkt aus Home Assistant heraus.

## Features

- 📩 SMS senden & empfangen
- 👤 Kontaktbuch mit Nummernverwaltung
- 📊 Live-Statusanzeige (Signal, Netz, SIM)
- 🔔 Automatische HA-Benachrichtigung bei neuer SMS
- 🤖 KI-Antwort-Modus (Whisper + Piper)
- 📡 MQTT-Integration für HA-Automationen

## Einrichtung

1. Add-on installieren und starten
2. Web-UI über "Öffnen" aufrufen
3. Seriellen Port prüfen (Standard: `/dev/ttyUSB2`)
4. Optional: MQTT für HA-Automationen aktivieren

## MQTT-Entitäten

Nach Aktivierung erscheinen folgende Entitäten in HA:

| Entität | Typ | Beschreibung |
|---|---|---|
| `sensor.modem_signal` | Sensor | Signalstärke in % |
| `sensor.modem_network` | Sensor | Netzname |
| `binary_sensor.modem_connected` | Binärsensor | Verbindungsstatus |
| `sensor.modem_last_sms_sender` | Sensor | Absender letzter SMS |

## AT-Debug

Unter Einstellungen → AT-Befehl können rohe AT-Kommandos direkt an das Modem gesendet werden.
