"""
database.py – SQLite persistence for contacts, SMS inbox/outbox, settings
"""
import sqlite3
import threading
import logging
from datetime import datetime
from typing import Optional

logger = logging.getLogger(__name__)
DB_PATH = "/data/modem_gateway.db"


class DatabaseManager:
    def __init__(self, path: str = DB_PATH):
        self.path = path
        self._local = threading.local()
        self._init_db()

    def _conn(self) -> sqlite3.Connection:
        if not hasattr(self._local, "conn") or self._local.conn is None:
            self._local.conn = sqlite3.connect(self.path, check_same_thread=False)
            self._local.conn.row_factory = sqlite3.Row
        return self._local.conn

    def _init_db(self):
        c = self._conn()
        c.executescript("""
            CREATE TABLE IF NOT EXISTS contacts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                number TEXT NOT NULL UNIQUE,
                notes TEXT DEFAULT '',
                created_at TEXT DEFAULT (datetime('now'))
            );
            CREATE TABLE IF NOT EXISTS sms_inbox (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                sender TEXT NOT NULL,
                message TEXT NOT NULL,
                timestamp TEXT NOT NULL,
                modem_index INTEGER,
                read INTEGER DEFAULT 0,
                deleted INTEGER DEFAULT 0,
                received_at TEXT DEFAULT (datetime('now'))
            );
            CREATE TABLE IF NOT EXISTS sms_outbox (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                recipient TEXT NOT NULL,
                recipient_name TEXT DEFAULT '',
                message TEXT NOT NULL,
                timestamp TEXT DEFAULT (datetime('now')),
                status TEXT DEFAULT 'sent'
            );
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS known_contacts (
                number TEXT PRIMARY KEY,
                first_seen TEXT DEFAULT (datetime('now')),
                message_count INTEGER DEFAULT 0
            );
        """)
        c.commit()

    # ── Contacts ──────────────────────────────────────────────────────────────

    def get_contacts(self) -> list:
        rows = self._conn().execute(
            "SELECT * FROM contacts ORDER BY name COLLATE NOCASE"
        ).fetchall()
        return [dict(r) for r in rows]

    def get_contact_by_number(self, number: str) -> Optional[dict]:
        row = self._conn().execute(
            "SELECT * FROM contacts WHERE number = ?", (number,)
        ).fetchone()
        return dict(row) if row else None

    def create_contact(self, name: str, number: str, notes: str = "") -> dict:
        c = self._conn()
        cur = c.execute(
            "INSERT INTO contacts (name, number, notes) VALUES (?, ?, ?)",
            (name, number, notes),
        )
        c.commit()
        return {"id": cur.lastrowid, "name": name, "number": number, "notes": notes}

    def update_contact(self, cid: int, name: str, number: str, notes: str = "") -> bool:
        c = self._conn()
        c.execute(
            "UPDATE contacts SET name=?, number=?, notes=? WHERE id=?",
            (name, number, notes, cid),
        )
        c.commit()
        return c.total_changes > 0

    def delete_contact(self, cid: int) -> bool:
        c = self._conn()
        c.execute("DELETE FROM contacts WHERE id=?", (cid,))
        c.commit()
        return c.total_changes > 0

    # ── SMS Inbox ─────────────────────────────────────────────────────────────

    def get_inbox(self, limit: int = 50, offset: int = 0) -> list:
        rows = self._conn().execute(
            "SELECT * FROM sms_inbox WHERE deleted=0 ORDER BY id DESC LIMIT ? OFFSET ?",
            (limit, offset),
        ).fetchall()
        return [dict(r) for r in rows]

    def save_sms(self, sender: str, message: str, timestamp: str, modem_index: int = None) -> int:
        c = self._conn()
        # Duplikat-Schutz: gleicher modem_index → nicht nochmal speichern
        if modem_index is not None:
            existing = c.execute(
                "SELECT id FROM sms_inbox WHERE modem_index=?", (modem_index,)
            ).fetchone()
            if existing:
                return existing[0]
        cur = c.execute(
            "INSERT INTO sms_inbox (sender, message, timestamp, modem_index) VALUES (?, ?, ?, ?)",
            (sender, message, timestamp, modem_index),
        )
        c.commit()
        return cur.lastrowid

    def mark_read(self, sms_id: int):
        c = self._conn()
        c.execute("UPDATE sms_inbox SET read=1 WHERE id=?", (sms_id,))
        c.commit()

    def delete_inbox_sms(self, sms_id: int) -> bool:
        c = self._conn()
        c.execute("UPDATE sms_inbox SET deleted=1 WHERE id=?", (sms_id,))
        c.commit()
        return c.total_changes > 0

    def unread_count(self) -> int:
        row = self._conn().execute(
            "SELECT COUNT(*) FROM sms_inbox WHERE read=0 AND deleted=0"
        ).fetchone()
        return row[0] if row else 0

    # ── SMS Outbox ────────────────────────────────────────────────────────────

    def save_outbox(self, recipient: str, message: str, status: str = "sent", recipient_name: str = "") -> int:
        c = self._conn()
        cur = c.execute(
            "INSERT INTO sms_outbox (recipient, recipient_name, message, status) VALUES (?, ?, ?, ?)",
            (recipient, recipient_name, message, status),
        )
        c.commit()
        return cur.lastrowid

    def get_outbox(self, limit: int = 50) -> list:
        rows = self._conn().execute(
            "SELECT * FROM sms_outbox ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
        return [dict(r) for r in rows]

    # ── Settings ──────────────────────────────────────────────────────────────

    def get_setting(self, key: str, default: str = "") -> str:
        row = self._conn().execute(
            "SELECT value FROM settings WHERE key=?", (key,)
        ).fetchone()
        return row[0] if row else default

    def set_setting(self, key: str, value: str):
        c = self._conn()
        c.execute(
            "INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, value),
        )
        c.commit()

    def get_all_settings(self) -> dict:
        rows = self._conn().execute("SELECT key, value FROM settings").fetchall()
        return {r[0]: r[1] for r in rows}
