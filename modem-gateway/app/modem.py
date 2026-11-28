"""
modem.py – AT-Command Interface for Quectel EC25 GSM Modem
"""
import serial
import threading
import time
import re
import logging
from typing import Callable, Optional

logger = logging.getLogger(__name__)


class ModemManager:
    def __init__(self, port: str = "/dev/ttyUSB2", baud_rate: int = 115200):
        self.port = port
        self.baud_rate = baud_rate
        self.serial: Optional[serial.Serial] = None
        self.lock = threading.Lock()
        self.connected = False
        self._polling_thread: Optional[threading.Thread] = None
        self._stop_polling = threading.Event()
        self._sms_callback: Optional[Callable] = None
        self._last_sms_indices: set = set()
        self._connect()

    # -------------------------------------------------------------------------
    # Connection management
    # -------------------------------------------------------------------------

    def _connect(self) -> bool:
        """Open serial connection to the modem."""
        try:
            if self.serial and self.serial.is_open:
                self.serial.close()
            self.serial = serial.Serial(
                port=self.port,
                baudrate=self.baud_rate,
                timeout=2,
                write_timeout=5,
            )
            time.sleep(0.5)
            # Basic sanity check
            resp = self._raw_command("AT", timeout=3)
            if "OK" in resp:
                self.connected = True
                logger.info("Modem connected on %s", self.port)
                self._init_modem()
                return True
            else:
                logger.warning("Modem did not respond OK: %s", resp)
                self.connected = False
                return False
        except serial.SerialException as e:
            logger.error("Serial connection failed: %s", e)
            self.connected = False
            return False

    def _reconnect(self):
        """Attempt reconnect with back-off."""
        while not self.connected and not self._stop_polling.is_set():
            logger.info("Attempting modem reconnect in 5 s…")
            time.sleep(5)
            self._connect()

    def _init_modem(self):
        """Set initial modem settings."""
        cmds = [
            "ATE0",        # echo off
            "AT+CMGF=1",   # SMS text mode
            "AT+CNMI=2,1,0,0,0",  # new SMS notification
        ]
        for cmd in cmds:
            self._raw_command(cmd, timeout=2)

    # -------------------------------------------------------------------------
    # Raw I/O
    # -------------------------------------------------------------------------



    @staticmethod
    def _decode_ucs2_if_needed(text: str) -> str:
        """Decode UCS-2 hex string to readable text if needed."""
        t = text.strip()
        if len(t) >= 4 and len(t) % 4 == 0 and all(c in "0123456789ABCDEFabcdef" for c in t):
            try:
                decoded = bytes.fromhex(t).decode("utf-16-be")
                if decoded.isprintable() or any(ord(c) > 127 for c in decoded):
                    return decoded
            except Exception:
                pass
        return text

    @staticmethod
    def _needs_ucs2(text: str) -> bool:
        """Check if text requires UCS-2 encoding (contains non-GSM7 chars)."""
        gsm7 = set('@£$¥èéùìòÇ\nØø\rÅåΔ_ΦΓΛΩΠΨΣΘΞ\x1bÆæßÉ !\"#¤%&\'()*+,-./0123456789:;<=>?¡ABCDEFGHIJKLMNOPQRSTUVWXYZÄÖÑÜ§¿abcdefghijklmnopqrstuvwxyzäöñüà')
        return any(c not in gsm7 for c in text)

    @staticmethod
    def _encode_ucs2(text: str) -> str:
        """Encode text to UCS-2 hex string."""
        return text.encode('utf-16-be').hex().upper()

    @staticmethod
    def _encode_phone_ucs2(number: str) -> str:
        """Encode phone number to UCS-2 hex string."""
        return number.encode('utf-16-be').hex().upper()

    def _raw_command(self, cmd: str, timeout: float = 2) -> str:
        """Send raw AT command and return full response string."""
        if self.serial is None or not self.serial.is_open:
            return ""
        try:
            with self.lock:
                self.serial.timeout = timeout
                self.serial.reset_input_buffer()
                self.serial.write((cmd + "\r\n").encode())
                time.sleep(0.1)
                raw = b""
                deadline = time.time() + timeout
                while time.time() < deadline:
                    chunk = self.serial.read(self.serial.in_waiting or 1)
                    if chunk:
                        raw += chunk
                        if b"OK\r\n" in raw or b"ERROR" in raw or b"\x1a" in raw:
                            break
                    else:
                        time.sleep(0.05)
                return raw.decode(errors="replace").strip()
        except (serial.SerialException, OSError) as e:
            logger.error("Serial error during command '%s': %s", cmd, e)
            self.connected = False
            threading.Thread(target=self._reconnect, daemon=True).start()
            return ""

    def at_command(self, cmd: str, timeout: float = 2) -> str:
        """Public raw AT command access."""
        return self._raw_command(cmd, timeout=timeout)

    # -------------------------------------------------------------------------
    # Status & Info
    # -------------------------------------------------------------------------

    def get_status(self) -> dict:
        """Return dict with modem status information."""
        status = {
            "connected": self.connected,
            "port": self.port,
            "signal_percent": 0,
            "signal_raw": 0,
            "network": "",
            "sim_imsi": "",
            "model": "",
            "revision": "",
        }
        if not self.connected:
            return status

        # Model info (ATI)
        ati = self._raw_command("ATI", timeout=3)
        for line in ati.splitlines():
            line = line.strip()
            if line and line not in ("ATI", "OK", ""):
                if not status["model"]:
                    status["model"] = line
                elif not status["revision"]:
                    status["revision"] = line

        # Signal quality
        csq = self._raw_command("AT+CSQ", timeout=3)
        m = re.search(r"\+CSQ:\s*(\d+),(\d+)", csq)
        if m:
            raw = int(m.group(1))
            status["signal_raw"] = raw
            if raw == 99:
                status["signal_percent"] = 0  # unknown
            else:
                status["signal_percent"] = round(raw / 31 * 100)

        # Network operator
        cops = self._raw_command("AT+COPS?", timeout=5)
        m = re.search(r'\+COPS:\s*\d+,\d+,"([^"]+)"', cops)
        if m:
            status["network"] = m.group(1)

        # SIM IMSI
        cimi = self._raw_command("AT+CIMI", timeout=3)
        for line in cimi.splitlines():
            line = line.strip()
            if re.match(r"^\d{15}$", line):
                status["sim_imsi"] = line
                break

        return status

    # -------------------------------------------------------------------------
    # SMS
    # -------------------------------------------------------------------------

    def send_sms(self, number: str, message: str) -> bool:
        """Send an SMS. Returns True on success."""
        if not self.connected:
            logger.error("Cannot send SMS: modem not connected")
            return False
        try:
            with self.lock:
                self.serial.timeout = 10
                use_ucs2 = self._needs_ucs2(message)
                if use_ucs2:
                    # UCS-2 Modus für Umlaute/Emojis
                    self.serial.write(b'AT+CSCS="UCS2"\r\n')
                    time.sleep(0.3)
                    self.serial.write(b"AT+CMGF=1\r\n")
                    time.sleep(0.3)
                    self.serial.reset_input_buffer()
                    encoded_number = self._encode_phone_ucs2(number)
                    cmd = f'AT+CMGS="{encoded_number}"\r\n'
                else:
                    # Standard GSM-7 Modus
                    self.serial.write(b'AT+CSCS="GSM"\r\n')
                    time.sleep(0.3)
                    self.serial.write(b"AT+CMGF=1\r\n")
                    time.sleep(0.3)
                    self.serial.reset_input_buffer()
                    cmd = f'AT+CMGS="{number}"\r\n'
                self.serial.write(cmd.encode())
                time.sleep(0.5)
                # Wait for '>' prompt
                deadline = time.time() + 5
                buf = b""
                while time.time() < deadline:
                    chunk = self.serial.read(self.serial.in_waiting or 1)
                    buf += chunk
                    if b">" in buf:
                        break
                    time.sleep(0.1)
                if b">" not in buf:
                    logger.error("No '>' prompt received for SMS send")
                    return False
                # Send message text + Ctrl+Z
                if use_ucs2:
                    encoded_msg = self._encode_ucs2(message)
                    self.serial.write((encoded_msg + "\x1a").encode())
                else:
                    self.serial.write((message + "\x1a").encode())
                # Wait for OK or +CMGS response
                deadline = time.time() + 15
                buf = b""
                while time.time() < deadline:
                    chunk = self.serial.read(self.serial.in_waiting or 1)
                    buf += chunk
                    decoded = buf.decode(errors="replace")
                    if "OK" in decoded or "+CMGS:" in decoded:
                        # Zeichensatz zurücksetzen auf GSM
                        self.serial.write(b'AT+CSCS="GSM"\r\n')
                        time.sleep(0.3)
                        logger.info("SMS sent to %s", number)
                        return True
                    if "ERROR" in decoded:
                        logger.error("SMS send error: %s", decoded)
                        return False
                    time.sleep(0.2)
                logger.error("SMS send timeout")
                return False
        except (serial.SerialException, OSError) as e:
            logger.error("Serial error during SMS send: %s", e)
            self.connected = False
            threading.Thread(target=self._reconnect, daemon=True).start()
            return False

    def read_sms(self) -> list:
        """Read all SMS messages from modem memory."""
        if not self.connected:
            return []
        # Ensure text mode
        self._raw_command("AT+CMGF=1", timeout=2)
        raw = self._raw_command('AT+CMGL="ALL"', timeout=10)
        return self._parse_sms_list(raw)

    def _parse_sms_list(self, raw: str) -> list:
        """Parse output of AT+CMGL="ALL"."""
        messages = []
        lines = raw.splitlines()
        i = 0
        while i < len(lines):
            line = lines[i].strip()
            # Header line: +CMGL: index,"stat","sender",,"timestamp"
            m = re.match(
                r'\+CMGL:\s*(\d+),"([^"]*?)","([^"]*?)"[^,]*,(".*?")?',
                line,
            )
            if m:
                idx = int(m.group(1))
                stat = m.group(2).strip()
                sender = m.group(3).strip()
                timestamp_raw = m.group(4) or ""
                timestamp = timestamp_raw.strip('"')
                # Next line(s) are the message body
                body_lines = []
                i += 1
                while i < len(lines):
                    next_line = lines[i].strip()
                    if next_line.startswith("+CMGL:") or next_line in ("OK", "ERROR"):
                        break
                    body_lines.append(lines[i])
                    i += 1
                raw_message = "\n".join(body_lines).strip()
                messages.append({
                    "index": idx,
                    "sender": self._decode_ucs2_if_needed(sender),
                    "timestamp": timestamp,
                    "message": self._decode_ucs2_if_needed(raw_message),
                    "read": stat in ("REC READ", "STO SENT"),
                })
                continue
            i += 1
        return messages

    def delete_sms(self, index: int) -> bool:
        """Delete SMS by modem storage index."""
        if not self.connected:
            return False
        resp = self._raw_command(f"AT+CMGD={index}", timeout=5)
        return "OK" in resp

    # -------------------------------------------------------------------------
    # Call management
    # -------------------------------------------------------------------------

    def get_active_calls(self) -> list:
        """Return list of active calls via AT+CLCC."""
        if not self.connected:
            return []
        raw = self._raw_command("AT+CLCC", timeout=3)
        calls = []
        for line in raw.splitlines():
            m = re.match(
                r"\+CLCC:\s*(\d+),(\d+),(\d+),(\d+),(\d+)(?:,\"([^\"]*)\",(\d+))?",
                line.strip(),
            )
            if m:
                calls.append({
                    "idx": int(m.group(1)),
                    "direction": "outgoing" if int(m.group(2)) else "incoming",
                    "status": int(m.group(3)),
                    "number": m.group(6) or "",
                })
        return calls

    def hangup(self) -> bool:
        """Hang up active call."""
        if not self.connected:
            return False
        resp = self._raw_command("AT+CHUP", timeout=5)
        return "OK" in resp

    # -------------------------------------------------------------------------
    # Background polling
    # -------------------------------------------------------------------------

    def start_polling(self, callback: Callable):
        """Start background thread that checks for new SMS every 10 s."""
        self._sms_callback = callback
        self._stop_polling.clear()
        # Seed known indices
        try:
            existing = self.read_sms()
            self._last_sms_indices = {msg["index"] for msg in existing}
        except Exception:
            self._last_sms_indices = set()

        self._polling_thread = threading.Thread(
            target=self._poll_loop, daemon=True, name="modem-poll"
        )
        self._polling_thread.start()
        logger.info("SMS polling started")

    def stop_polling(self):
        """Stop the background polling thread."""
        self._stop_polling.set()
        if self._polling_thread:
            self._polling_thread.join(timeout=15)

    def _poll_loop(self):
        """Background loop: check for new SMS every 10 s."""
        was_offline = not self.connected
        while not self._stop_polling.is_set():
            try:
                if self.connected:
                    if was_offline:
                        # Gerade wieder verbunden: Indices neu setzen, keine alten SMS als neu behandeln
                        existing = self.read_sms()
                        self._last_sms_indices = {msg["index"] for msg in existing}
                        was_offline = False
                        logger.info("Modem reconnected, seeded %d SMS indices", len(self._last_sms_indices))
                    else:
                        messages = self.read_sms()
                        current_indices = {msg["index"] for msg in messages}
                        new_indices = current_indices - self._last_sms_indices
                        if new_indices and self._sms_callback:
                            new_msgs = [m for m in messages if m["index"] in new_indices]
                            for msg in new_msgs:
                                logger.info(
                                    "New SMS from %s: %s…",
                                    msg["sender"],
                                    msg["message"][:40],
                                )
                                self._sms_callback(msg)
                        self._last_sms_indices = current_indices
                else:
                    was_offline = True
                    self._reconnect()
            except Exception as e:
                logger.exception("Error in SMS polling loop: %s", e)
            self._stop_polling.wait(10)
