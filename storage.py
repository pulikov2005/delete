"""SQLite persistence for bot users, cases, messages, moderators and sessions."""

from __future__ import annotations

import base64
import hashlib
import hmac
import os
import secrets
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any


DB_PATH = Path(os.getenv("DB_PATH", "bot.sqlite3"))
DB_PATH.parent.mkdir(parents=True, exist_ok=True)
RETURN_AFTER_DAYS = 14
PASSWORD_ITERATIONS = 310_000


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def connect() -> sqlite3.Connection:
    db = sqlite3.connect(DB_PATH, timeout=20)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA busy_timeout = 20000")
    return db


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, PASSWORD_ITERATIONS)
    return "pbkdf2_sha256${}${}${}".format(
        PASSWORD_ITERATIONS,
        base64.urlsafe_b64encode(salt).decode(),
        base64.urlsafe_b64encode(digest).decode(),
    )


def verify_password(password: str, encoded: str) -> bool:
    try:
        algorithm, rounds, salt_text, digest_text = encoded.split("$", 3)
        if algorithm != "pbkdf2_sha256":
            return False
        salt = base64.urlsafe_b64decode(salt_text.encode())
        expected = base64.urlsafe_b64decode(digest_text.encode())
        actual = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, int(rounds))
        return hmac.compare_digest(actual, expected)
    except (ValueError, TypeError):
        return False


def _columns(db: sqlite3.Connection, table: str) -> set[str]:
    return {row["name"] for row in db.execute(f"PRAGMA table_info({table})")}


def _add_column(db: sqlite3.Connection, table: str, name: str, sql_type: str) -> None:
    if name not in _columns(db, table):
        db.execute(f"ALTER TABLE {table} ADD COLUMN {name} {sql_type}")


def _new_ticket(db: sqlite3.Connection) -> str:
    while True:
        code = secrets.token_hex(3).upper()
        if not db.execute("SELECT 1 FROM conversations WHERE ticket_code = ?", (code,)).fetchone():
            return code


def init_db() -> None:
    with connect() as db:
        db.execute(
            """CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY,
                ticket_code TEXT NOT NULL UNIQUE,
                verified INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                started_at TEXT,
                source TEXT,
                last_activity_at TEXT
            )"""
        )
        for name, sql_type in (
            ("started_at", "TEXT"),
            ("source", "TEXT"),
            ("last_activity_at", "TEXT"),
            ("verified_at", "TEXT"),
            ("preferred_name", "TEXT"),
            ("onboarding_step", "TEXT NOT NULL DEFAULT 'ready'"),
        ):
            _add_column(db, "users", name, sql_type)

        db.execute(
            """CREATE TABLE IF NOT EXISTS panel_users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT NOT NULL UNIQUE,
                display_name TEXT NOT NULL,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL CHECK (role IN ('admin', 'moderator')),
                active INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL
            )"""
        )
        db.execute(
            """CREATE TABLE IF NOT EXISTS panel_sessions (
                token_hash TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL,
                csrf_token TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY (user_id) REFERENCES panel_users(id)
            )"""
        )
        db.execute("CREATE INDEX IF NOT EXISTS idx_panel_sessions_user ON panel_sessions(user_id)")

        db.execute(
            """CREATE TABLE IF NOT EXISTS conversations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                ticket_code TEXT NOT NULL UNIQUE,
                status TEXT NOT NULL DEFAULT 'new'
                    CHECK (status IN ('new', 'in_progress', 'waiting', 'resolved', 'archived')),
                assigned_moderator_id INTEGER,
                is_returning INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                last_message_at TEXT,
                closed_at TEXT,
                FOREIGN KEY (user_id) REFERENCES users(user_id),
                FOREIGN KEY (assigned_moderator_id) REFERENCES panel_users(id)
            )"""
        )
        for name, sql_type in (
            ("feedback_requested_at", "TEXT"),
            ("relief_answer", "TEXT"),
            ("specialist_rating", "INTEGER"),
            ("feedback_completed_at", "TEXT"),
            ("feedback_note", "TEXT"),
            ("feedback_note_status", "TEXT"),
            ("feedback_note_at", "TEXT"),
        ):
            _add_column(db, "conversations", name, sql_type)

        db.execute(
            """CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                direction TEXT NOT NULL CHECK (direction IN ('in', 'out')),
                message_type TEXT NOT NULL,
                body TEXT,
                file_id TEXT,
                file_name TEXT,
                mime_type TEXT,
                telegram_message_id INTEGER,
                is_read INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                FOREIGN KEY (user_id) REFERENCES users(user_id)
            )"""
        )
        for name, sql_type in (
            ("conversation_id", "INTEGER"),
            ("sender_id", "INTEGER"),
            ("deleted_at", "TEXT"),
            ("deleted_by", "INTEGER"),
            ("telegram_deleted", "INTEGER NOT NULL DEFAULT 0"),
            ("delete_error", "TEXT"),
        ):
            _add_column(db, "messages", name, sql_type)

        db.execute(
            """CREATE TABLE IF NOT EXISTS audit_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                actor_id INTEGER,
                action TEXT NOT NULL,
                conversation_id INTEGER,
                message_id INTEGER,
                details TEXT,
                created_at TEXT NOT NULL
            )"""
        )
        db.execute(
            """CREATE TABLE IF NOT EXISTS start_reminders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                scheduled_at TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'scheduled'
                    CHECK (status IN ('scheduled', 'sending', 'sent', 'cancelled', 'skipped', 'failed')),
                sent_at TEXT,
                error TEXT,
                telegram_message_id INTEGER,
                created_by INTEGER,
                created_at TEXT NOT NULL,
                FOREIGN KEY (user_id) REFERENCES users(user_id),
                FOREIGN KEY (created_by) REFERENCES panel_users(id)
            )"""
        )
        db.execute(
            """CREATE TABLE IF NOT EXISTS outreach_campaigns (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                message TEXT NOT NULL,
                scheduled_at TEXT NOT NULL,
                include_subscription_buttons INTEGER NOT NULL DEFAULT 0,
                created_by INTEGER,
                created_at TEXT NOT NULL,
                FOREIGN KEY (created_by) REFERENCES panel_users(id)
            )"""
        )
        _add_column(db, "start_reminders", "message", "TEXT NOT NULL DEFAULT ''")
        _add_column(db, "start_reminders", "include_subscription_buttons", "INTEGER NOT NULL DEFAULT 0")
        _add_column(db, "start_reminders", "telegram_message_id", "INTEGER")
        _add_column(db, "start_reminders", "campaign_id", "INTEGER")
        _add_column(db, "start_reminders", "check_clicked_at", "TEXT")
        _add_column(db, "start_reminders", "subscription_confirmed_at", "TEXT")
        _add_column(db, "start_reminders", "first_reply_at", "TEXT")
        db.execute("CREATE INDEX IF NOT EXISTS idx_messages_user_id_id ON messages(user_id, id)")
        db.execute("CREATE INDEX IF NOT EXISTS idx_messages_conversation ON messages(conversation_id, id)")
        db.execute("CREATE INDEX IF NOT EXISTS idx_messages_read ON messages(user_id, direction, is_read)")
        db.execute("CREATE INDEX IF NOT EXISTS idx_conversations_status ON conversations(status, last_message_at)")
        db.execute("CREATE INDEX IF NOT EXISTS idx_conversations_moderator ON conversations(assigned_moderator_id)")
        db.execute("CREATE INDEX IF NOT EXISTS idx_start_reminders_due ON start_reminders(status, scheduled_at)")
        db.execute("CREATE INDEX IF NOT EXISTS idx_start_reminders_campaign ON start_reminders(campaign_id, id)")
        db.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_start_reminders_active_user "
            "ON start_reminders(user_id) WHERE status IN ('scheduled', 'sending')"
        )

        # Bring conversations from the first deployed inbox into case-based storage.
        legacy_users = db.execute(
            """SELECT u.user_id, u.ticket_code, u.created_at, u.last_activity_at
               FROM users u WHERE EXISTS (SELECT 1 FROM messages m WHERE m.user_id=u.user_id
                   AND m.conversation_id IS NULL)"""
        ).fetchall()
        for user in legacy_users:
            ticket = user["ticket_code"]
            if db.execute("SELECT 1 FROM conversations WHERE ticket_code=?", (ticket,)).fetchone():
                ticket = _new_ticket(db)
            latest = db.execute(
                "SELECT MAX(created_at) AS last_at FROM messages WHERE user_id=? AND conversation_id IS NULL",
                (user["user_id"],),
            ).fetchone()["last_at"]
            cursor = db.execute(
                "INSERT INTO conversations (user_id, ticket_code, status, created_at, last_message_at) VALUES (?, ?, 'new', ?, ?)",
                (user["user_id"], ticket, user["created_at"], latest or user["last_activity_at"]),
            )
            db.execute(
                "UPDATE messages SET conversation_id=? WHERE user_id=? AND conversation_id IS NULL",
                (cursor.lastrowid, user["user_id"]),
            )

        db.execute(
            "UPDATE users SET verified_at = COALESCE(verified_at, created_at) WHERE verified=1 AND verified_at IS NULL"
        )

        admin_username = os.getenv("ADMIN_PANEL_USER", "").strip()
        admin_password = os.getenv("ADMIN_PANEL_PASSWORD", "")
        if admin_username and admin_password:
            row = db.execute("SELECT * FROM panel_users WHERE username=?", (admin_username,)).fetchone()
            if row is None:
                db.execute(
                    "INSERT INTO panel_users (username, display_name, password_hash, role, active, created_at) VALUES (?, ?, ?, 'admin', 1, ?)",
                    (admin_username, "Администратор", hash_password(admin_password), now_iso()),
                )
            else:
                if row["role"] != "admin" or not verify_password(admin_password, row["password_hash"]):
                    db.execute(
                        "UPDATE panel_users SET password_hash=?, role='admin', active=1, display_name='Администратор' WHERE id=?",
                        (hash_password(admin_password), row["id"]),
                    )
                    db.execute("DELETE FROM panel_sessions WHERE user_id=?", (row["id"],))


def ensure_user(user_id: int) -> dict[str, Any]:
    with connect() as db:
        row = db.execute("SELECT * FROM users WHERE user_id=?", (user_id,)).fetchone()
        if row is None:
            ticket = secrets.token_hex(3).upper()
            db.execute(
                "INSERT INTO users (user_id, ticket_code, created_at) VALUES (?, ?, ?)",
                (user_id, ticket, now_iso()),
            )
            row = db.execute("SELECT * FROM users WHERE user_id=?", (user_id,)).fetchone()
        return dict(row)


def record_start(user_id: int, source: str | None) -> None:
    ensure_user(user_id)
    stamp = now_iso()
    with connect() as db:
        db.execute(
            "UPDATE users SET started_at=COALESCE(started_at, ?), source=COALESCE(source, ?), last_activity_at=? WHERE user_id=?",
            (stamp, source, stamp, user_id),
        )
        db.execute(
            "UPDATE start_reminders SET status='cancelled' WHERE user_id=? AND status='scheduled' AND COALESCE(message, '')=''",
            (user_id,),
        )


def record_user_activity(user_id: int) -> None:
    stamp = now_iso()
    with connect() as db:
        db.execute("UPDATE users SET last_activity_at=? WHERE user_id=?", (stamp, user_id))
        db.execute(
            "UPDATE start_reminders SET status='cancelled' WHERE user_id=? AND status='scheduled' AND COALESCE(message, '')=''",
            (user_id,),
        )


def is_verified(user_id: int) -> bool:
    with connect() as db:
        row = db.execute("SELECT verified FROM users WHERE user_id=?", (user_id,)).fetchone()
        return bool(row and row["verified"])


def mark_verified(user_id: int) -> bool:
    with connect() as db:
        cursor = db.execute(
            "UPDATE users SET verified=1, verified_at=COALESCE(verified_at, ?), onboarding_step='awaiting_name_choice' WHERE user_id=? AND verified=0",
            (now_iso(), user_id),
        )
        if cursor.rowcount == 0:
            db.execute("UPDATE users SET onboarding_step='awaiting_name_choice' WHERE user_id=?", (user_id,))
        db.execute(
            "UPDATE start_reminders SET status='cancelled' WHERE user_id=? AND status='scheduled' AND COALESCE(message, '')=''",
            (user_id,),
        )
        return cursor.rowcount > 0


def get_onboarding_step(user_id: int) -> str:
    with connect() as db:
        row = db.execute("SELECT onboarding_step FROM users WHERE user_id=?", (user_id,)).fetchone()
        return row["onboarding_step"] if row else "ready"


def set_onboarding_step(user_id: int, step: str) -> None:
    with connect() as db:
        db.execute("UPDATE users SET onboarding_step=? WHERE user_id=?", (step, user_id))


def set_preferred_name(user_id: int, name: str | None) -> None:
    with connect() as db:
        db.execute(
            "UPDATE users SET preferred_name=?, onboarding_step='ready' WHERE user_id=?",
            (name, user_id),
        )


def get_user(user_id: int) -> dict[str, Any] | None:
    with connect() as db:
        row = db.execute("SELECT * FROM users WHERE user_id=?", (user_id,)).fetchone()
        return dict(row) if row else None


def delete_user_data(user_id: int, actor_id: int) -> bool:
    """Permanently remove one end user's records and their contribution to reports."""
    stamp = now_iso()
    with connect() as db:
        exists = db.execute("SELECT 1 FROM users WHERE user_id=?", (user_id,)).fetchone()
        if exists is None:
            return False

        # Remove actions that point at this person's conversations/messages, plus
        # outreach audit entries that only identify a recipient in their details.
        db.execute(
            """DELETE FROM audit_log
               WHERE conversation_id IN (SELECT id FROM conversations WHERE user_id=?)
                  OR message_id IN (SELECT id FROM messages WHERE user_id=?)
                  OR details=?
                  OR details GLOB ?""",
            (user_id, user_id, f"user {user_id}", f"campaign *, user {user_id} at *"),
        )
        db.execute("DELETE FROM messages WHERE user_id=?", (user_id,))
        # Older versions briefly created these optional payment tables.
        for table in ("donations", "donation_amount_state"):
            exists = db.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
            ).fetchone()
            if exists:
                db.execute(f"DELETE FROM {table} WHERE user_id=?", (user_id,))
        db.execute("DELETE FROM conversations WHERE user_id=?", (user_id,))
        db.execute("DELETE FROM start_reminders WHERE user_id=?", (user_id,))
        db.execute("DELETE FROM users WHERE user_id=?", (user_id,))

        # Keep the administrator's deletion action without retaining the person's ID.
        db.execute(
            "INSERT INTO audit_log (actor_id, action, details, created_at) VALUES (?, 'user_data_deleted', ?, ?)",
            (actor_id, "User records removed from inbox and statistics", stamp),
        )
    return True


def list_started_users(
    query: str | None = None,
    segment: str = "all",
    limit: int = 500,
) -> list[dict[str, Any]]:
    clauses = ["u.started_at IS NOT NULL"]
    params: list[Any] = []
    if segment == "waiting":
        clauses.append(
            "u.verified=0 AND NOT EXISTS(SELECT 1 FROM messages m WHERE m.user_id=u.user_id AND m.direction='in')"
        )
    elif segment == "verified":
        clauses.append("u.verified=1")
    elif segment == "messaged":
        clauses.append("EXISTS(SELECT 1 FROM messages m WHERE m.user_id=u.user_id AND m.direction='in')")
    if query:
        like = f"%{query.strip()}%"
        clauses.append("(u.ticket_code LIKE ? OR CAST(u.user_id AS TEXT) LIKE ? OR COALESCE(u.preferred_name, '') LIKE ?)")
        params.extend((like, like, like))
    params.append(max(1, min(limit, 2000)))
    with connect() as db:
        rows = db.execute(
            f"""SELECT u.user_id, u.ticket_code, u.started_at, u.verified, u.verified_at,
                       u.preferred_name, u.last_activity_at,
                       (SELECT COUNT(*) FROM messages m WHERE m.user_id=u.user_id AND m.direction='in') AS incoming_count,
                       (SELECT r.status FROM start_reminders r WHERE r.user_id=u.user_id ORDER BY r.id DESC LIMIT 1) AS reminder_status,
                       (SELECT r.scheduled_at FROM start_reminders r WHERE r.user_id=u.user_id ORDER BY r.id DESC LIMIT 1) AS reminder_scheduled_at,
                       (SELECT r.sent_at FROM start_reminders r WHERE r.user_id=u.user_id ORDER BY r.id DESC LIMIT 1) AS reminder_sent_at,
                       (SELECT r.error FROM start_reminders r WHERE r.user_id=u.user_id ORDER BY r.id DESC LIMIT 1) AS reminder_error,
                       (SELECT substr(r.message,1,160) FROM start_reminders r WHERE r.user_id=u.user_id ORDER BY r.id DESC LIMIT 1) AS last_outgoing_text,
                       (SELECT r.telegram_message_id FROM start_reminders r WHERE r.user_id=u.user_id ORDER BY r.id DESC LIMIT 1) AS last_outgoing_message_id
                FROM users u WHERE {' AND '.join(clauses)}
                ORDER BY u.started_at DESC LIMIT ?""",
            params,
        ).fetchall()
    return [
        {
            **dict(row),
            "verified": bool(row["verified"]),
            "returned_since_start": bool(row["last_activity_at"] and row["started_at"] and row["last_activity_at"] > row["started_at"]),
            "can_remind": True,
        }
        for row in rows
    ]


def list_incoming_activity(moderator_id: int | None = None, limit: int = 5000) -> list[dict[str, Any]]:
    clause = "WHERE c.assigned_moderator_id=?" if moderator_id is not None else ""
    args: list[Any] = [moderator_id] if moderator_id is not None else []
    args.append(max(1, min(limit, 10000)))
    with connect() as db:
        rows = db.execute(
            f"""SELECT c.id AS conversation_id, c.ticket_code,
                       MAX(m.id) AS latest_message_id,
                       SUM(CASE WHEN m.is_read=0 THEN 1 ELSE 0 END) AS unread_count
                FROM conversations c JOIN messages m ON m.conversation_id=c.id AND m.direction='in'
                {clause}
                GROUP BY c.id ORDER BY latest_message_id DESC LIMIT ?""",
            args,
        ).fetchall()
    return [dict(row) for row in rows]


def queue_start_messages(
    user_ids: list[int],
    message: str,
    scheduled_at: str,
    actor_id: int,
    include_subscription_buttons: bool = False,
) -> dict[str, int]:
    skipped = 0
    stamp = now_iso()
    with connect() as db:
        recipients: list[int] = []
        for user_id in dict.fromkeys(user_ids):
            user = db.execute(
                "SELECT 1 FROM users WHERE user_id=? AND started_at IS NOT NULL",
                (user_id,),
            ).fetchone()
            if user is None:
                skipped += 1
                continue
            active = db.execute(
                "SELECT id, status FROM start_reminders WHERE user_id=? AND status IN ('scheduled','sending')",
                (user_id,),
            ).fetchone()
            if active and active["status"] == "sending":
                skipped += 1
                continue
            recipients.append(user_id)

        if not recipients:
            return {"queued": 0, "skipped": skipped, "campaign_id": 0}

        campaign_cursor = db.execute(
            """INSERT INTO outreach_campaigns
               (message, scheduled_at, include_subscription_buttons, created_by, created_at)
               VALUES (?, ?, ?, ?, ?)""",
            (message, scheduled_at, int(include_subscription_buttons), actor_id, stamp),
        )
        campaign_id = int(campaign_cursor.lastrowid)
        for user_id in recipients:
            # Keep the previous campaign's canceled recipient record for its report.
            db.execute(
                "UPDATE start_reminders SET status='cancelled' WHERE user_id=? AND status='scheduled'",
                (user_id,),
            )
            db.execute(
                """INSERT INTO start_reminders
                   (user_id, scheduled_at, status, message, include_subscription_buttons,
                    campaign_id, created_by, created_at)
                   VALUES (?, ?, 'scheduled', ?, ?, ?, ?, ?)""",
                (user_id, scheduled_at, message, int(include_subscription_buttons), campaign_id, actor_id, stamp),
            )
            db.execute(
                "INSERT INTO audit_log (actor_id, action, details, created_at) VALUES (?, 'start_message_queued', ?, ?)",
                (actor_id, f"campaign {campaign_id}, user {user_id} at {scheduled_at}", stamp),
            )
    return {"queued": len(recipients), "skipped": skipped, "campaign_id": campaign_id}


def cancel_start_reminders(user_ids: list[int], actor_id: int) -> int:
    cancelled = 0
    stamp = now_iso()
    with connect() as db:
        for user_id in dict.fromkeys(user_ids):
            cursor = db.execute(
                "UPDATE start_reminders SET status='cancelled' WHERE user_id=? AND status='scheduled'",
                (user_id,),
            )
            if cursor.rowcount:
                db.execute(
                    "INSERT INTO audit_log (actor_id, action, details, created_at) VALUES (?, 'start_reminder_cancelled', ?, ?)",
                    (actor_id, f"user {user_id}", stamp),
                )
                cancelled += cursor.rowcount
    return cancelled


def claim_due_start_reminders(limit: int = 50) -> list[dict[str, Any]]:
    stamp = now_iso()
    claimed: list[dict[str, Any]] = []
    with connect() as db:
        rows = db.execute(
            "SELECT id, user_id, message, include_subscription_buttons, campaign_id, created_by FROM start_reminders WHERE status='scheduled' AND scheduled_at<=? ORDER BY scheduled_at, id LIMIT ?",
            (stamp, max(1, min(limit, 200))),
        ).fetchall()
        for row in rows:
            cursor = db.execute(
                "UPDATE start_reminders SET status='sending' WHERE id=? AND status='scheduled'",
                (row["id"],),
            )
            if cursor.rowcount:
                claimed.append({
                    "id": int(row["id"]),
                    "user_id": int(row["user_id"]),
                    "message": row["message"] or "",
                    "include_subscription_buttons": bool(row["include_subscription_buttons"]),
                    "campaign_id": row["campaign_id"],
                    "created_by": row["created_by"],
                })
    return claimed


def record_start_reminder_check(reminder_id: int, user_id: int) -> bool:
    with connect() as db:
        cursor = db.execute(
            """UPDATE start_reminders SET check_clicked_at=COALESCE(check_clicked_at, ?)
               WHERE id=? AND user_id=? AND status='sent'""",
            (now_iso(), reminder_id, user_id),
        )
        return cursor.rowcount > 0


def record_start_reminder_subscription(reminder_id: int, user_id: int) -> bool:
    stamp = now_iso()
    with connect() as db:
        row = db.execute(
            """SELECT r.sent_at, u.verified_at FROM start_reminders r
               JOIN users u ON u.user_id=r.user_id
               WHERE r.id=? AND r.user_id=? AND r.status='sent' AND r.check_clicked_at IS NOT NULL""",
            (reminder_id, user_id),
        ).fetchone()
        if not row or not row["sent_at"] or not row["verified_at"] or row["verified_at"] < row["sent_at"]:
            return False
        cursor = db.execute(
            """UPDATE start_reminders SET subscription_confirmed_at=COALESCE(subscription_confirmed_at, ?)
               WHERE id=? AND user_id=? AND status='sent'""",
            (stamp, reminder_id, user_id),
        )
        return cursor.rowcount > 0


def list_outreach_campaigns(limit: int = 100) -> list[dict[str, Any]]:
    with connect() as db:
        rows = db.execute(
            """SELECT c.id, c.message, c.scheduled_at, c.created_at, c.include_subscription_buttons,
                      COUNT(r.id) AS recipients,
                      SUM(CASE WHEN r.status='sent' THEN 1 ELSE 0 END) AS sent,
                      SUM(CASE WHEN r.status='failed' THEN 1 ELSE 0 END) AS failed,
                      SUM(CASE WHEN r.status='cancelled' THEN 1 ELSE 0 END) AS cancelled,
                      SUM(CASE WHEN r.check_clicked_at IS NOT NULL THEN 1 ELSE 0 END) AS check_clicked,
                      SUM(CASE WHEN r.subscription_confirmed_at IS NOT NULL THEN 1 ELSE 0 END) AS subscribed,
                      SUM(CASE WHEN r.first_reply_at IS NOT NULL THEN 1 ELSE 0 END) AS replied
               FROM outreach_campaigns c LEFT JOIN start_reminders r ON r.campaign_id=c.id
               GROUP BY c.id ORDER BY c.id DESC LIMIT ?""",
            (max(1, min(limit, 500)),),
        ).fetchall()
    return [{**dict(row), "include_subscription_buttons": bool(row["include_subscription_buttons"])} for row in rows]


def get_outreach_campaign(campaign_id: int) -> dict[str, Any] | None:
    with connect() as db:
        campaign = db.execute(
            """SELECT id, message, scheduled_at, created_at, include_subscription_buttons
               FROM outreach_campaigns WHERE id=?""",
            (campaign_id,),
        ).fetchone()
        if campaign is None:
            return None
        recipients = db.execute(
            """SELECT r.status, r.scheduled_at, r.sent_at, r.error,
                      r.check_clicked_at, r.subscription_confirmed_at, r.first_reply_at,
                      u.ticket_code, u.preferred_name
               FROM start_reminders r JOIN users u ON u.user_id=r.user_id
               WHERE r.campaign_id=? ORDER BY r.id""",
            (campaign_id,),
        ).fetchall()
    return {
        **dict(campaign),
        "include_subscription_buttons": bool(campaign["include_subscription_buttons"]),
        "recipients": [dict(row) for row in recipients],
    }


def start_reminder_eligible(user_id: int) -> bool:
    with connect() as db:
        row = db.execute(
            """SELECT u.verified, u.started_at, u.last_activity_at,
                      EXISTS(SELECT 1 FROM messages m WHERE m.user_id=u.user_id AND m.direction='in') AS has_messages
               FROM users u WHERE u.user_id=? AND u.started_at IS NOT NULL""",
            (user_id,),
        ).fetchone()
    return bool(
        row
        and not row["verified"]
        and not row["has_messages"]
        and (not row["last_activity_at"] or row["last_activity_at"] <= row["started_at"])
    )


def finish_start_reminder(
    reminder_id: int,
    status: str,
    error: str | None = None,
    telegram_message_id: int | None = None,
) -> None:
    if status not in {"sent", "skipped", "failed"}:
        raise ValueError("Invalid reminder status")
    sent_at = now_iso() if status == "sent" else None
    with connect() as db:
        db.execute(
            "UPDATE start_reminders SET status=?, sent_at=?, error=?, telegram_message_id=? WHERE id=? AND status='sending'",
            (status, sent_at, error[:500] if error else None, telegram_message_id, reminder_id),
        )


def save_outreach_in_existing_conversation(
    user_id: int,
    message: str,
    telegram_message_id: int,
    sender_id: int | None,
) -> bool:
    with connect() as db:
        row = db.execute(
            "SELECT id FROM conversations WHERE user_id=? ORDER BY id DESC LIMIT 1",
            (user_id,),
        ).fetchone()
    if row is None:
        return False
    save_message(
        user_id=user_id,
        direction="out",
        message_type="text",
        body=message,
        telegram_message_id=telegram_message_id,
        conversation_id=int(row["id"]),
        sender_id=sender_id,
    )
    return True


def create_or_get_conversation(user_id: int) -> dict[str, Any]:
    stamp = now_iso()
    cutoff = (datetime.now(timezone.utc) - timedelta(days=RETURN_AFTER_DAYS)).isoformat()
    with connect() as db:
        latest = db.execute(
            "SELECT * FROM conversations WHERE user_id=? ORDER BY id DESC LIMIT 1", (user_id,)
        ).fetchone()
        if latest and latest["status"] in {"new", "in_progress", "waiting"}:
            activity = latest["last_message_at"] or latest["created_at"]
            if activity and activity >= cutoff:
                return dict(latest)
            db.execute(
                "UPDATE conversations SET status='resolved', closed_at=? WHERE id=?",
                (stamp, latest["id"]),
            )
        count = db.execute("SELECT COUNT(*) FROM conversations WHERE user_id=?", (user_id,)).fetchone()[0]
        cursor = db.execute(
            "INSERT INTO conversations (user_id, ticket_code, status, is_returning, created_at) VALUES (?, ?, 'new', ?, ?)",
            (user_id, _new_ticket(db), int(count > 0), stamp),
        )
        return dict(db.execute("SELECT * FROM conversations WHERE id=?", (cursor.lastrowid,)).fetchone())


def save_message(
    *,
    user_id: int,
    direction: str,
    message_type: str,
    body: str | None = None,
    file_id: str | None = None,
    file_name: str | None = None,
    mime_type: str | None = None,
    telegram_message_id: int | None = None,
    conversation_id: int | None = None,
    sender_id: int | None = None,
) -> int:
    ensure_user(user_id)
    if conversation_id is None:
        conversation_id = create_or_get_conversation(user_id)["id"]
    stamp = now_iso()
    with connect() as db:
        cursor = db.execute(
            """INSERT INTO messages (user_id, direction, message_type, body, file_id, file_name,
               mime_type, telegram_message_id, is_read, created_at, conversation_id, sender_id)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                user_id, direction, message_type, body, file_id, file_name, mime_type,
                telegram_message_id, 0 if direction == "in" else 1, stamp, conversation_id, sender_id,
            ),
        )
        db.execute("UPDATE users SET last_activity_at=? WHERE user_id=?", (stamp, user_id))
        if direction == "in":
            db.execute(
                "UPDATE conversations SET last_message_at=?, status=CASE WHEN status='waiting' THEN 'in_progress' ELSE status END WHERE id=?",
                (stamp, conversation_id),
            )
            outreach = db.execute(
                """SELECT id FROM start_reminders
                   WHERE user_id=? AND campaign_id IS NOT NULL AND status='sent'
                     AND sent_at IS NOT NULL AND sent_at<=? AND first_reply_at IS NULL
                   ORDER BY sent_at DESC, id DESC LIMIT 1""",
                (user_id, stamp),
            ).fetchone()
            if outreach:
                db.execute(
                    "UPDATE start_reminders SET first_reply_at=? WHERE id=? AND first_reply_at IS NULL",
                    (stamp, outreach["id"]),
                )
        else:
            db.execute(
                "UPDATE conversations SET last_message_at=?, status=CASE WHEN status IN ('new','in_progress') THEN 'waiting' ELSE status END WHERE id=?",
                (stamp, conversation_id),
            )
        return int(cursor.lastrowid)


def list_conversations(
    *,
    status_filter: str | None = None,
    query: str | None = None,
    moderator_id: int | None = None,
    include_all: bool = False,
    limit: int = 250,
) -> list[dict[str, Any]]:
    clauses = ["1=1"]
    params: list[Any] = []
    if status_filter and status_filter != "all":
        clauses.append("c.status=?")
        params.append(status_filter)
    if moderator_id is not None and not include_all:
        clauses.append("c.assigned_moderator_id=?")
        params.append(moderator_id)
    if query:
        clauses.append(
            "(c.ticket_code LIKE ? OR COALESCE(u.preferred_name,'') LIKE ? OR EXISTS "
            "(SELECT 1 FROM messages ms WHERE ms.conversation_id=c.id AND COALESCE(ms.body,'') LIKE ?))"
        )
        term = f"%{query.strip()}%"
        params.extend([term, term, term])
    params.append(max(1, min(limit, 500)))
    with connect() as db:
        rows = db.execute(
            f"""SELECT c.id AS conversation_id, c.user_id, c.ticket_code, c.status, c.assigned_moderator_id,
                       c.is_returning, c.created_at, c.last_message_at, u.verified, u.source,
                       u.preferred_name, m.display_name AS moderator_name,
                       (SELECT body FROM messages x WHERE x.conversation_id=c.id ORDER BY x.id DESC LIMIT 1) AS last_body,
                       (SELECT message_type FROM messages x WHERE x.conversation_id=c.id ORDER BY x.id DESC LIMIT 1) AS last_message_type,
                       (SELECT COUNT(*) FROM messages x WHERE x.conversation_id=c.id AND x.direction='in' AND x.is_read=0) AS unread_count
                FROM conversations c JOIN users u ON u.user_id=c.user_id
                LEFT JOIN panel_users m ON m.id=c.assigned_moderator_id
                WHERE {' AND '.join(clauses)}
                ORDER BY CASE c.status WHEN 'new' THEN 0 WHEN 'in_progress' THEN 1 WHEN 'waiting' THEN 2 ELSE 3 END,
                         COALESCE(c.last_message_at,c.created_at) DESC LIMIT ?""",
            params,
        ).fetchall()
        return [dict(row) for row in rows]


def get_conversation(conversation_id: int) -> dict[str, Any] | None:
    with connect() as db:
        row = db.execute(
            """SELECT c.*, u.preferred_name, u.verified, u.source, m.display_name AS moderator_name
               FROM conversations c JOIN users u ON u.user_id=c.user_id
               LEFT JOIN panel_users m ON m.id=c.assigned_moderator_id WHERE c.id=?""",
            (conversation_id,),
        ).fetchone()
        return dict(row) if row else None


def get_messages(conversation_id: int) -> list[dict[str, Any]]:
    with connect() as db:
        rows = db.execute(
            """SELECT m.*, p.display_name AS sender_name, p.role AS sender_role
               FROM messages m LEFT JOIN panel_users p ON p.id=m.sender_id
               WHERE m.conversation_id=? ORDER BY m.id""",
            (conversation_id,),
        ).fetchall()
        return [dict(row) for row in rows]


def get_feedback_case(conversation_id: int, user_id: int) -> dict[str, Any] | None:
    with connect() as db:
        row = db.execute(
            """SELECT id, user_id, ticket_code, assigned_moderator_id, feedback_requested_at,
                      relief_answer, specialist_rating, feedback_completed_at,
                      feedback_note, feedback_note_status, feedback_note_at
               FROM conversations
               WHERE id=? AND user_id=? AND feedback_requested_at IS NOT NULL""",
            (conversation_id, user_id),
        ).fetchone()
        return dict(row) if row else None


def record_relief_answer(conversation_id: int, user_id: int, answer: str) -> bool:
    if answer not in {"yes", "a_little", "not_yet", "skip"}:
        return False
    with connect() as db:
        cursor = db.execute(
            """UPDATE conversations SET relief_answer=?
               WHERE id=? AND user_id=? AND feedback_requested_at IS NOT NULL
                 AND relief_answer IS NULL""",
            (answer, conversation_id, user_id),
        )
        return cursor.rowcount == 1


def record_specialist_rating(conversation_id: int, user_id: int, rating: int | None) -> dict[str, Any] | None:
    if rating is not None and not 1 <= rating <= 5:
        return None
    stamp = now_iso()
    with connect() as db:
        row = db.execute(
            """SELECT relief_answer, specialist_rating, feedback_completed_at, feedback_note FROM conversations
               WHERE id=? AND user_id=? AND feedback_requested_at IS NOT NULL""",
            (conversation_id, user_id),
        ).fetchone()
        if row is None or row["feedback_completed_at"] is not None or row["relief_answer"] is None:
            return None
        show_support = row["relief_answer"] in {"yes", "a_little"} and rating is not None and rating >= 4
        ask_reason = rating is not None and rating <= 3 and row["feedback_note"] is None
        next_note_status = (
            "offered" if ask_reason else
            "support_offered" if show_support else
            "followup"
        ) if row["feedback_note"] is None else None
        db.execute(
            """UPDATE conversations
               SET specialist_rating=?, feedback_completed_at=?,
                   feedback_note_status=CASE WHEN feedback_note IS NULL THEN ? ELSE feedback_note_status END
               WHERE id=? AND user_id=?""",
            (rating, stamp, next_note_status, conversation_id, user_id),
        )
        return {
            "relief_answer": row["relief_answer"],
            "rating": rating,
            "ask_reason": ask_reason,
            "show_support": show_support,
        }


def request_feedback_reason(conversation_id: int, user_id: int) -> bool:
    with connect() as db:
        cursor = db.execute(
            """UPDATE conversations SET feedback_note_status='waiting'
               WHERE id=? AND user_id=? AND feedback_requested_at IS NOT NULL
                 AND specialist_rating BETWEEN 1 AND 3 AND feedback_note_status='offered'
                 AND feedback_note IS NULL""",
            (conversation_id, user_id),
        )
        return cursor.rowcount == 1


def skip_feedback_reason(conversation_id: int, user_id: int) -> bool:
    with connect() as db:
        cursor = db.execute(
            """UPDATE conversations SET feedback_note_status='skipped'
               WHERE id=? AND user_id=? AND feedback_requested_at IS NOT NULL
                 AND specialist_rating BETWEEN 1 AND 3
                 AND feedback_note_status IN ('offered','waiting') AND feedback_note IS NULL""",
            (conversation_id, user_id),
        )
        return cursor.rowcount == 1


def close_feedback_support_prompt(conversation_id: int, user_id: int) -> None:
    with connect() as db:
        db.execute(
            """UPDATE conversations SET feedback_note_status='support_declined'
               WHERE id=? AND user_id=? AND feedback_note_status='support_offered' AND feedback_note IS NULL""",
            (conversation_id, user_id),
        )


def record_pending_feedback_text(user_id: int, text: str) -> bool:
    note = text.strip()[:3000]
    if not note:
        return False
    stamp = now_iso()
    cutoff = (datetime.now(timezone.utc) - timedelta(hours=24)).isoformat()
    with connect() as db:
        row = db.execute(
            """SELECT id, feedback_note_status FROM conversations
               WHERE user_id=? AND feedback_requested_at IS NOT NULL AND feedback_note IS NULL
                 AND (
                     (feedback_completed_at IS NULL AND feedback_requested_at>=?)
                     OR (feedback_note_status IN ('offered','waiting','support_offered','followup')
                         AND feedback_completed_at>=?)
                 )
               ORDER BY feedback_requested_at DESC LIMIT 1""",
            (user_id, cutoff, cutoff),
        ).fetchone()
        if row is None:
            return False
        status = "answered" if row["feedback_note_status"] in {"offered", "waiting"} else "free_text"
        cursor = db.execute(
            """UPDATE conversations SET feedback_note=?, feedback_note_status=?, feedback_note_at=?
               WHERE id=? AND feedback_note IS NULL""",
            (note, status, stamp, row["id"]),
        )
        return cursor.rowcount == 1


def mark_conversation_read(conversation_id: int) -> None:
    with connect() as db:
        db.execute(
            "UPDATE messages SET is_read=1 WHERE conversation_id=? AND direction='in'",
            (conversation_id,),
        )


def mark_status(conversation_id: int, status: str, actor_id: int) -> dict[str, Any] | None:
    stamp = now_iso()
    closed = stamp if status in {"resolved", "archived"} else None
    with connect() as db:
        current = db.execute(
            """SELECT c.status, c.user_id, c.assigned_moderator_id, c.feedback_requested_at,
                      EXISTS(SELECT 1 FROM messages m WHERE m.conversation_id=c.id AND m.direction='out') AS has_reply
               FROM conversations c WHERE c.id=?""",
            (conversation_id,),
        ).fetchone()
        if current is None:
            return None
        request_feedback = (
            status == "resolved"
            and current["status"] != "resolved"
            and current["feedback_requested_at"] is None
            and current["has_reply"]
        )
        db.execute(
            "UPDATE conversations SET status=?, closed_at=?, feedback_requested_at=CASE WHEN ? THEN ? ELSE feedback_requested_at END WHERE id=?",
            (status, closed, int(request_feedback), stamp, conversation_id),
        )
        db.execute(
            "INSERT INTO audit_log (actor_id, action, conversation_id, details, created_at) VALUES (?, 'status', ?, ?, ?)",
            (actor_id, conversation_id, status, stamp),
        )
        if request_feedback:
            return {
                "conversation_id": conversation_id,
                "user_id": int(current["user_id"]),
                "moderator_id": current["assigned_moderator_id"],
            }
    return None


def get_support_report(limit: int = 500) -> dict[str, Any]:
    limit = max(1, min(int(limit), 1000))
    with connect() as db:
        ratings = db.execute(
            """SELECT c.ticket_code, c.relief_answer, c.specialist_rating, c.feedback_completed_at,
                      c.feedback_note, c.feedback_note_status, c.feedback_note_at, c.feedback_requested_at,
                      u.preferred_name, p.display_name AS moderator_name
               FROM conversations c JOIN users u ON u.user_id=c.user_id
               LEFT JOIN panel_users p ON p.id=c.assigned_moderator_id
               WHERE c.feedback_requested_at IS NOT NULL
               ORDER BY COALESCE(c.feedback_note_at, c.feedback_completed_at, c.feedback_requested_at) DESC LIMIT ?""",
            (limit,),
        ).fetchall()
        moderators = db.execute(
            """SELECT p.display_name,
                      COUNT(c.specialist_rating) AS rating_count,
                      ROUND(AVG(c.specialist_rating), 2) AS average_rating,
                      SUM(CASE WHEN c.relief_answer IN ('yes','a_little') THEN 1 ELSE 0 END) AS felt_better
               FROM panel_users p LEFT JOIN conversations c ON c.assigned_moderator_id=p.id
                   AND c.specialist_rating IS NOT NULL
               WHERE p.role='moderator' GROUP BY p.id ORDER BY p.display_name"""
        ).fetchall()
    return {
        "ratings": [dict(row) for row in ratings],
        "moderators": [dict(row) for row in moderators],
    }


def assign_conversations(conversation_ids: list[int], moderator_id: int | None, actor_id: int) -> int:
    stamp = now_iso()
    updated = 0
    with connect() as db:
        if moderator_id is not None:
            moderator = db.execute(
                "SELECT id FROM panel_users WHERE id=? AND role='moderator' AND active=1", (moderator_id,)
            ).fetchone()
            if not moderator:
                return 0
        for conversation_id in dict.fromkeys(conversation_ids):
            cur = db.execute(
                "UPDATE conversations SET assigned_moderator_id=?, status=CASE WHEN ? IS NOT NULL AND status='new' THEN 'in_progress' ELSE status END WHERE id=? AND assigned_moderator_id IS NOT ?",
                (moderator_id, moderator_id, conversation_id, moderator_id),
            )
            if cur.rowcount:
                updated += 1
                db.execute(
                    "INSERT INTO audit_log (actor_id, action, conversation_id, details, created_at) VALUES (?, 'assign', ?, ?, ?)",
                    (actor_id, conversation_id, str(moderator_id) if moderator_id is not None else "unassigned", stamp),
                )
    return updated


def mark_conversations_status(conversation_ids: list[int], status: str, actor_id: int) -> int:
    if status not in {"new", "in_progress", "waiting", "resolved", "archived"}:
        return 0
    stamp = now_iso()
    closed = stamp if status in {"resolved", "archived"} else None
    updated = 0
    with connect() as db:
        for conversation_id in dict.fromkeys(conversation_ids):
            cur = db.execute(
                "UPDATE conversations SET status=?, closed_at=? WHERE id=?",
                (status, closed, conversation_id),
            )
            if cur.rowcount:
                updated += 1
                db.execute(
                    "INSERT INTO audit_log (actor_id, action, conversation_id, details, created_at) VALUES (?, 'status', ?, ?, ?)",
                    (actor_id, conversation_id, status, stamp),
                )
    return updated


def assign_conversation(conversation_id: int, moderator_id: int | None, actor_id: int) -> bool:
    stamp = now_iso()
    with connect() as db:
        if moderator_id is not None:
            moderator = db.execute(
                "SELECT id FROM panel_users WHERE id=? AND role='moderator' AND active=1", (moderator_id,)
            ).fetchone()
            if not moderator:
                return False
        cur = db.execute(
            "UPDATE conversations SET assigned_moderator_id=?, status=CASE WHEN ? IS NOT NULL AND status='new' THEN 'in_progress' ELSE status END WHERE id=?",
            (moderator_id, moderator_id, conversation_id),
        )
        if cur.rowcount:
            db.execute(
                "INSERT INTO audit_log (actor_id, action, conversation_id, details, created_at) VALUES (?, 'assign', ?, ?, ?)",
                (actor_id, conversation_id, str(moderator_id) if moderator_id is not None else "unassigned", stamp),
            )
            return True
        return False


def assign_oldest_unassigned(count: int, moderator_id: int, actor_id: int) -> int:
    count = max(1, min(int(count), 500))
    with connect() as db:
        rows = db.execute(
            "SELECT id FROM conversations WHERE assigned_moderator_id IS NULL AND status IN ('new','in_progress','waiting') ORDER BY created_at LIMIT ?",
            (count,),
        ).fetchall()
    return assign_conversations([int(row["id"]) for row in rows], moderator_id, actor_id)


def get_message(message_id: int) -> dict[str, Any] | None:
    with connect() as db:
        row = db.execute("SELECT * FROM messages WHERE id=?", (message_id,)).fetchone()
        return dict(row) if row else None


def get_message_file(message_id: int) -> dict[str, Any] | None:
    with connect() as db:
        row = db.execute(
            "SELECT id, conversation_id, file_id, file_name, mime_type FROM messages WHERE id=?",
            (message_id,),
        ).fetchone()
        return dict(row) if row and row["file_id"] else None


def mark_message_deleted(message_id: int, actor_id: int, telegram_deleted: bool, error: str | None = None) -> None:
    stamp = now_iso()
    with connect() as db:
        row = db.execute("SELECT conversation_id FROM messages WHERE id=?", (message_id,)).fetchone()
        db.execute(
            "UPDATE messages SET deleted_at=?, deleted_by=?, telegram_deleted=?, delete_error=? WHERE id=?",
            (stamp if telegram_deleted else None, actor_id, int(telegram_deleted), error, message_id),
        )
        db.execute(
            "INSERT INTO audit_log (actor_id, action, conversation_id, message_id, details, created_at) VALUES (?, 'delete_message', ?, ?, ?, ?)",
            (actor_id, row["conversation_id"] if row else None, message_id,
             "deleted in Telegram" if telegram_deleted else (error or "Telegram deletion failed"), stamp),
        )


def list_moderators() -> list[dict[str, Any]]:
    with connect() as db:
        rows = db.execute(
            """SELECT p.id, p.username, p.display_name, p.active, p.created_at,
                      (SELECT COUNT(*) FROM conversations c WHERE c.assigned_moderator_id=p.id
                         AND c.status IN ('new','in_progress','waiting')) AS active_cases
               FROM panel_users p WHERE p.role='moderator' ORDER BY p.created_at DESC"""
        ).fetchall()
        return [dict(row) for row in rows]


def create_moderator(username: str, display_name: str, password: str) -> int:
    with connect() as db:
        cursor = db.execute(
            "INSERT INTO panel_users (username, display_name, password_hash, role, active, created_at) VALUES (?, ?, ?, 'moderator', 1, ?)",
            (username, display_name, hash_password(password), now_iso()),
        )
        return int(cursor.lastrowid)


def set_moderator_active(moderator_id: int, active: bool, actor_id: int) -> None:
    stamp = now_iso()
    with connect() as db:
        db.execute("UPDATE panel_users SET active=? WHERE id=? AND role='moderator'", (int(active), moderator_id))
        if not active:
            db.execute("DELETE FROM panel_sessions WHERE user_id=?", (moderator_id,))
            db.execute("UPDATE conversations SET assigned_moderator_id=NULL WHERE assigned_moderator_id=?", (moderator_id,))
        db.execute(
            "INSERT INTO audit_log (actor_id, action, details, created_at) VALUES (?, 'moderator_access', ?, ?)",
            (actor_id, f"{moderator_id}:{int(active)}", stamp),
        )


def authenticate_panel_user(username: str, password: str) -> dict[str, Any] | None:
    with connect() as db:
        row = db.execute("SELECT * FROM panel_users WHERE username=? AND active=1", (username,)).fetchone()
        if row is None or not verify_password(password, row["password_hash"]):
            return None
        return {"id": row["id"], "username": row["username"], "display_name": row["display_name"], "role": row["role"]}


def create_panel_session(user_id: int, hours: int = 12) -> tuple[str, str]:
    token = secrets.token_urlsafe(40)
    csrf = secrets.token_urlsafe(24)
    digest = hashlib.sha256(token.encode()).hexdigest()
    stamp = datetime.now(timezone.utc)
    with connect() as db:
        db.execute(
            "INSERT INTO panel_sessions (token_hash, user_id, csrf_token, expires_at, created_at) VALUES (?, ?, ?, ?, ?)",
            (digest, user_id, csrf, (stamp + timedelta(hours=hours)).isoformat(), stamp.isoformat()),
        )
    return token, csrf


def get_panel_session(token: str) -> dict[str, Any] | None:
    digest = hashlib.sha256(token.encode()).hexdigest()
    with connect() as db:
        row = db.execute(
            """SELECT p.id, p.username, p.display_name, p.role, p.active, s.csrf_token, s.expires_at, s.token_hash
               FROM panel_sessions s JOIN panel_users p ON p.id=s.user_id
               WHERE s.token_hash=?""",
            (digest,),
        ).fetchone()
        if not row or not row["active"] or row["expires_at"] <= now_iso():
            if row:
                db.execute("DELETE FROM panel_sessions WHERE token_hash=?", (digest,))
            return None
        return dict(row)


def delete_panel_session(token: str) -> None:
    digest = hashlib.sha256(token.encode()).hexdigest()
    with connect() as db:
        db.execute("DELETE FROM panel_sessions WHERE token_hash=?", (digest,))


def audit(actor_id: int, action: str, details: str | None = None, conversation_id: int | None = None) -> None:
    with connect() as db:
        db.execute(
            "INSERT INTO audit_log (actor_id, action, conversation_id, details, created_at) VALUES (?, ?, ?, ?, ?)",
            (actor_id, action, conversation_id, details, now_iso()),
        )


def get_stats(start_date: str | None = None, end_date: str | None = None) -> dict[str, Any]:
    bounds: list[str] = []
    args: list[Any] = []
    if start_date:
        bounds.append("substr({column},1,10)>=?")
        args.append(start_date)
    if end_date:
        bounds.append("substr({column},1,10)<=?")
        args.append(end_date)

    def where_for(column: str) -> tuple[str, list[Any]]:
        return (" AND ".join(part.format(column=column) for part in bounds) or "1=1", list(args))

    starts_where, starts_args = where_for("started_at")
    verified_where, verified_args = where_for("verified_at")
    messages_where, messages_args = where_for("created_at")
    cases_where, cases_args = where_for("created_at")

    with connect() as db:
        totals = db.execute(
            f"""SELECT
                (SELECT COUNT(*) FROM users WHERE started_at IS NOT NULL AND {starts_where}) AS started,
                (SELECT COUNT(*) FROM users WHERE verified=1 AND verified_at IS NOT NULL AND {verified_where}) AS verified,
                (SELECT COUNT(DISTINCT user_id) FROM messages WHERE direction='in' AND {messages_where}) AS messaged,
                (SELECT COUNT(*) FROM messages WHERE direction='in' AND {messages_where}) AS received,
                (SELECT COUNT(*) FROM messages WHERE direction='out' AND {messages_where}) AS replied,
                (SELECT COUNT(*) FROM conversations WHERE {cases_where}) AS cases,
                (SELECT COUNT(*) FROM conversations WHERE is_returning=1 AND {cases_where}) AS returning_cases""",
            starts_args + verified_args + messages_args + messages_args + messages_args + cases_args + cases_args,
        ).fetchone()
        status_rows = db.execute(
            f"SELECT status, COUNT(*) AS count FROM conversations WHERE {cases_where} GROUP BY status",
            cases_args,
        ).fetchall()
        moderator_cases_where, moderator_cases_args = where_for("c.created_at")
        moderator_messages_where, moderator_messages_args = where_for("m.created_at")
        moderator_rows = db.execute(
            f"""SELECT p.display_name, p.active,
                       (SELECT COUNT(*) FROM conversations c WHERE c.assigned_moderator_id=p.id AND {moderator_cases_where}) AS assigned_cases,
                       (SELECT COUNT(*) FROM messages m WHERE m.sender_id=p.id AND m.direction='out' AND {moderator_messages_where}) AS replies
                FROM panel_users p WHERE p.role='moderator' ORDER BY p.created_at""",
            moderator_cases_args + moderator_messages_args,
        ).fetchall()
        source_where, source_args = where_for("started_at")
        source_rows = db.execute(
            f"""SELECT COALESCE(NULLIF(source,''),'direct') AS source, COUNT(*) AS users
                FROM users WHERE started_at IS NOT NULL AND {source_where}
                GROUP BY COALESCE(NULLIF(source,''),'direct') ORDER BY users DESC""",
            source_args,
        ).fetchall()
        daily = db.execute(
            f"""SELECT day,
                SUM(starts) AS starts, SUM(verified) AS verified, SUM(cases) AS cases,
                SUM(incoming) AS incoming, SUM(outgoing) AS outgoing
                FROM (
                    SELECT substr(started_at,1,10) AS day, 1 AS starts, 0 AS verified, 0 AS cases, 0 AS incoming, 0 AS outgoing
                    FROM users WHERE started_at IS NOT NULL AND {starts_where}
                    UNION ALL
                    SELECT substr(verified_at,1,10), 0, 1, 0, 0, 0 FROM users WHERE verified_at IS NOT NULL AND {verified_where}
                    UNION ALL
                    SELECT substr(created_at,1,10), 0, 0, 1, 0, 0 FROM conversations WHERE {cases_where}
                    UNION ALL
                    SELECT substr(created_at,1,10), 0, 0, 0, 1, 0 FROM messages WHERE direction='in' AND {messages_where}
                    UNION ALL
                    SELECT substr(created_at,1,10), 0, 0, 0, 0, 1 FROM messages WHERE direction='out' AND {messages_where}
                ) GROUP BY day ORDER BY day""",
            starts_args + verified_args + cases_args + messages_args + messages_args,
        ).fetchall()
        return {
            **dict(totals),
            "statuses": {row["status"]: row["count"] for row in status_rows},
            "moderators": [dict(row) for row in moderator_rows],
            "sources": [dict(row) for row in source_rows],
            "daily": [dict(row) for row in daily],
        }
