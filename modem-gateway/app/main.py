"""
main.py – FastAPI application for GSM Modem Gateway
"""
import asyncio
import threading
import json
import logging
import os
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Optional

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from fastapi.requests import Request
from pydantic import BaseModel
import httpx

from modem import ModemManager
from database import DatabaseManager
from mqtt_client import MQTTClient

# ── Logging ──────────────────────────────────────────────────────────────────
logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger(__name__)

# ── Config from env ───────────────────────────────────────────────────────────
SERIAL_PORT   = os.getenv("SERIAL_PORT", "/dev/ttyUSB2")
BAUD_RATE     = int(os.getenv("BAUD_RATE", "115200"))
MQTT_ENABLED  = os.getenv("MQTT_ENABLED", "false").lower() == "true"
MQTT_HOST     = os.getenv("MQTT_HOST", "core-mosquitto")
MQTT_PORT     = int(os.getenv("MQTT_PORT", "1883"))
MQTT_USER     = os.getenv("MQTT_USERNAME", "")
MQTT_PASS     = os.getenv("MQTT_PASSWORD", "")
AI_ENABLED    = os.getenv("AI_ENABLED", "false").lower() == "true"
SUPERVISOR_TOKEN = os.getenv("SUPERVISOR_TOKEN", "")
HA_API = "http://supervisor/core/api"
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "")

# ── Globals ───────────────────────────────────────────────────────────────────
modem: Optional[ModemManager] = None
db: Optional[DatabaseManager] = None
mqtt: Optional[MQTTClient] = None
ws_clients: list[WebSocket] = []
_main_loop: asyncio.AbstractEventLoop = None

# ── Lifespan ──────────────────────────────────────────────────────────────────
@asynccontextmanager
async def lifespan(app: FastAPI):
    global modem, db, mqtt
    global _main_loop
    _main_loop = asyncio.get_event_loop()
    logger.info("Starting Modem Gateway…")
    db = DatabaseManager()
    modem = ModemManager(port=SERIAL_PORT, baud_rate=BAUD_RATE)
    modem.start_polling(on_sms_received)
    if MQTT_ENABLED:
        mqtt = MQTTClient(MQTT_HOST, MQTT_PORT, MQTT_USER, MQTT_PASS)
    # Background status broadcaster
    asyncio.create_task(status_broadcaster())
    yield
    if modem:
        modem.stop_polling()
    if mqtt:
        mqtt.disconnect()
    logger.info("Modem Gateway stopped.")

import os
INGRESS_PATH = os.getenv("INGRESS_PATH", "")
app = FastAPI(title="GSM Modem Gateway", lifespan=lifespan, root_path=INGRESS_PATH)
app.mount("/static", StaticFiles(directory="/app/static"), name="static")
templates = Jinja2Templates(directory="/app/templates")

# ── WebSocket broadcast ───────────────────────────────────────────────────────
async def broadcast(data: dict):
    dead = []
    for ws in ws_clients:
        try:
            await ws.send_json(data)
        except Exception:
            dead.append(ws)
    for ws in dead:
        ws_clients.remove(ws)

async def status_broadcaster():
    """Push modem status to all connected WebSocket clients every 5 s."""
    while True:
        await asyncio.sleep(5)
        if modem and ws_clients:
            status = modem.get_status()
            await broadcast({"type": "status", "data": status})
            if mqtt:
                mqtt.publish_status(status)

def on_sms_received(sms: dict):
    """Called by modem polling when a new SMS arrives."""
    if db:
        db.save_sms(
            sender=sms["sender"],
            message=sms["message"],
            timestamp=sms.get("timestamp", datetime.now().isoformat()),
            modem_index=sms.get("index"),
        )
    if mqtt:
        mqtt.publish_sms_received(sms)
    if _main_loop:
        asyncio.run_coroutine_threadsafe(
            broadcast({"type": "sms", "data": sms}),
            _main_loop,
        )
    logger.info("New SMS from %s saved to DB", sms["sender"])

    # KI Auto-Antwort - immer aus DB lesen (nicht aus startup-env)
    if db:
        ai_auto = db.get_setting("ai_auto_reply", "false") == "true"
        api_key = db.get_setting("anthropic_api_key", ANTHROPIC_API_KEY)
        logger.info("AI check: auto=%s api_key=%s", ai_auto, bool(api_key))
        if ai_auto:
            if api_key:
                threading.Thread(
                    target=ai_reply,
                    args=(sms["sender"], sms["message"]),
                    daemon=True
                ).start()
            else:
                logger.warning("AI auto-reply: kein Anthropic API Key konfiguriert!")


def ai_reply(sender: str, message: str):
    """Generate AI response via Anthropic Claude API and send as SMS."""
    try:
        api_key = ANTHROPIC_API_KEY
        if db:
            api_key = db.get_setting("anthropic_api_key", api_key)
        if not api_key:
            logger.error("AI reply: kein Anthropic API Key konfiguriert!")
            return
        logger.info("Generating Claude reply for SMS from %s", sender)
        headers = {
            "x-api-key": api_key,
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        }
        # System-Prompt aus DB lesen
        system_prompt = "Du bist ein freundlicher SMS-Assistent. Antworte kurz und natürlich (maximal 160 Zeichen)."
        if db:
            custom = db.get_setting("ai_system_prompt", "")
            if custom:
                system_prompt = custom

        # Erstkonktakt direkt per SQL prüfen
        is_first = True
        if db:
            try:
                conn = db._conn()
                conn.execute("""CREATE TABLE IF NOT EXISTS known_contacts (
                    number TEXT PRIMARY KEY,
                    first_seen TEXT DEFAULT (datetime('now')),
                    message_count INTEGER DEFAULT 0)""")
                row = conn.execute("SELECT number FROM known_contacts WHERE number=?", (sender,)).fetchone()
                is_first = row is None
                conn.execute("INSERT INTO known_contacts (number, message_count) VALUES (?,1) ON CONFLICT(number) DO UPDATE SET message_count=message_count+1", (sender,))
                conn.commit()
            except Exception as e:
                logger.warning("known_contacts Fehler: %s", e)

        # Kontext-Nachricht aufbauen
        user_content = message
        if is_first:
            user_content = f"[ERSTKONTAKT - stelle dich kurz vor] {message}"

        payload = {
            "model": "claude-haiku-4-5",
            "max_tokens": 300,
            "system": system_prompt,
            "messages": [
                {
                    "role": "user",
                    "content": user_content
                }
            ],
        }
        resp = httpx.post(
            "https://api.anthropic.com/v1/messages",
            json=payload,
            headers=headers,
            timeout=30,
        )
        logger.info("=== Anthropic Response: %s ===", resp.status_code)
        if resp.status_code == 200:
            data = resp.json()
            reply_text = data["content"][0]["text"].strip()[:160]
            logger.info("=== AI Antwort: %s ===", reply_text[:80])
            if reply_text and modem:
                success = modem.send_sms(sender, reply_text)
                if success and db:
                    db.save_outbox(sender, reply_text, "sent", "[KI-Antwort]")
                logger.info("Claude reply sent to %s: %s", sender, reply_text[:50])
        else:
            logger.error("=== Anthropic API FEHLER: %s – %s ===", resp.status_code, resp.text[:500])
    except Exception as e:
        logger.error("AI reply failed: %s", e)

# ── Routes ────────────────────────────────────────────────────────────────────
@app.get("/", response_class=HTMLResponse)
async def index(request: Request):
    return templates.TemplateResponse("index.html", {"request": request})

@app.get("/api/status")
async def get_status():
    if not modem:
        raise HTTPException(503, "Modem not initialized")
    return modem.get_status()

@app.get("/api/sms/inbox")
async def get_inbox(limit: int = 50, offset: int = 0):
    if not db:
        raise HTTPException(503, "DB not initialized")
    msgs = db.get_inbox(limit=limit, offset=offset)
    # Resolve contact names
    for m in msgs:
        contact = db.get_contact_by_number(m["sender"])
        m["sender_name"] = contact["name"] if contact else ""
    return {"messages": msgs, "unread": db.unread_count()}

@app.get("/api/sms/outbox")
async def get_outbox():
    if not db:
        raise HTTPException(503, "DB not initialized")
    return {"messages": db.get_outbox()}

class SmsSendRequest(BaseModel):
    number: str
    message: str

@app.post("/api/sms/send")
async def send_sms(req: SmsSendRequest):
    if not modem:
        raise HTTPException(503, "Modem not initialized")
    if not req.number or not req.message:
        raise HTTPException(400, "number and message required")
    success = modem.send_sms(req.number, req.message)
    if success and db:
        contact = db.get_contact_by_number(req.number)
        db.save_outbox(
            recipient=req.number,
            message=req.message,
            status="sent",
            recipient_name=contact["name"] if contact else "",
        )
    return {"success": success}

@app.delete("/api/sms/{sms_id}")
async def delete_sms(sms_id: int):
    if not db:
        raise HTTPException(503, "DB not initialized")
    db.delete_inbox_sms(sms_id)
    return {"success": True}

@app.post("/api/sms/{sms_id}/read")
async def mark_read(sms_id: int):
    if not db:
        raise HTTPException(503, "DB not initialized")
    db.mark_read(sms_id)
    return {"success": True}

# Contacts
@app.get("/api/contacts")
async def get_contacts():
    if not db:
        raise HTTPException(503, "DB not initialized")
    return {"contacts": db.get_contacts()}

class ContactRequest(BaseModel):
    name: str
    number: str
    notes: Optional[str] = ""

@app.post("/api/contacts")
async def create_contact(req: ContactRequest):
    if not db:
        raise HTTPException(503, "DB not initialized")
    return db.create_contact(req.name, req.number, req.notes or "")

@app.put("/api/contacts/{cid}")
async def update_contact(cid: int, req: ContactRequest):
    if not db:
        raise HTTPException(503, "DB not initialized")
    ok = db.update_contact(cid, req.name, req.number, req.notes or "")
    if not ok:
        raise HTTPException(404, "Contact not found")
    return {"success": True}

@app.delete("/api/contacts/{cid}")
async def delete_contact(cid: int):
    if not db:
        raise HTTPException(503, "DB not initialized")
    db.delete_contact(cid)
    return {"success": True}

# Settings
@app.get("/api/settings")
async def get_settings():
    if not db:
        raise HTTPException(503, "DB not initialized")
    defaults = {
        "serial_port": SERIAL_PORT,
        "baud_rate": str(BAUD_RATE),
        "ai_enabled": str(AI_ENABLED).lower(),
        "ai_auto_reply": "false",
        "mqtt_enabled": str(MQTT_ENABLED).lower(),
        "mqtt_host": MQTT_HOST,
        "mqtt_port": str(MQTT_PORT),
    }
    saved = db.get_all_settings()
    defaults.update(saved)
    return defaults

class SettingsRequest(BaseModel):
    settings: dict

@app.post("/api/settings")
async def save_settings(req: SettingsRequest):
    if not db:
        raise HTTPException(503, "DB not initialized")
    for k, v in req.settings.items():
        db.set_setting(k, str(v))
    return {"success": True}

# AT command (debug)
@app.post("/api/at")
async def raw_at(payload: dict):
    if not modem:
        raise HTTPException(503, "Modem not initialized")
    cmd = payload.get("cmd", "AT")
    result = modem.at_command(cmd, timeout=float(payload.get("timeout", 2)))
    return {"response": result}

# WebSocket
@app.websocket("/ws")
async def websocket_endpoint(ws: WebSocket):
    await ws.accept()
    ws_clients.append(ws)
    try:
        # Send initial status immediately
        if modem:
            await ws.send_json({"type": "status", "data": modem.get_status()})
        while True:
            await ws.receive_text()  # keep alive
    except WebSocketDisconnect:
        if ws in ws_clients:
            ws_clients.remove(ws)
