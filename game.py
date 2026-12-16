"""Telegram Mini App game routes and persistent cat game state."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import sqlite3
import time
from datetime import date, datetime, timezone
from pathlib import Path
from urllib.parse import parse_qsl

from fastapi import APIRouter, Header, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

import storage


router = APIRouter()
GAME_PAGE = Path(__file__).parent / "game_web" / "index.html"
BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()

CATALOG: dict[str, dict] = {
    "bed_cozy": {"name": "Тёплая лежанка", "slot": "furniture", "price": 25, "icon": "🛏️", "description": "Место для сладкого сна"},
    "frog_friend": {"name": "Лягушка", "slot": "furniture", "price": 15, "icon": "🐸", "description": "Зелёный сосед у дома"},
    "berry_bush": {"name": "Ягодный куст", "slot": "furniture", "price": 30, "icon": "🫐", "description": "Украсит дом и сад"},
    "wizard_hat": {"name": "Шляпа мага", "slot": "head", "price": 20, "icon": "🧙", "description": "Для маленьких чудес"},
    "straw_hat": {"name": "Соломенная шляпа", "slot": "head", "price": 20, "icon": "👒", "description": "Для солнечных прогулок"},
    "flower_crown": {"name": "Венок", "slot": "head", "price": 20, "icon": "🌼", "description": "Цветы, собранные на лугу"},
    "pink_bow": {"name": "Бантик", "slot": "head", "price": 10, "icon": "🎀", "description": "Небольшой яркий акцент"},
    "dark_glasses": {"name": "Тёмные очки", "slot": "eyes", "price": 5, "icon": "🕶️", "description": "Котик-загадка"},
    "round_glasses": {"name": "Круглые очки", "slot": "eyes", "price": 5, "icon": "👓", "description": "Умный и любопытный вид"},
    "blue_collar": {"name": "Голубой ошейник", "slot": "neck", "price": 8, "icon": "🩵", "description": "Мягкий ошейник"},
    "bell_collar": {"name": "Ошейник с бубенчиком", "slot": "neck", "price": 12, "icon": "🔔", "description": "Тихонько звенит при ходьбе"},
    "tiny_backpack": {"name": "Рюкзачок", "slot": "back", "price": 20, "icon": "🎒", "description": "Для важных находок"},
    "leaf_cape": {"name": "Накидка-листик", "slot": "back", "price": 25, "icon": "🍃", "description": "Подарок от осеннего леса"},
}

SLOT_NONE = {"head": "Без украшения", "eyes": "Без украшения", "neck": "Без украшения", "back": "Без украшения"}


def init_game_storage() -> None:
    with sqlite3.connect(storage.DB_PATH, timeout=15) as db:
        db.execute("PRAGMA journal_mode=WAL")
        db.execute(
            """CREATE TABLE IF NOT EXISTS game_profiles (
                user_id INTEGER PRIMARY KEY,
                display_name TEXT NOT NULL,
                coins INTEGER NOT NULL DEFAULT 60,
                items_json TEXT NOT NULL DEFAULT '{}',
                equipment_json TEXT NOT NULL DEFAULT '{}',
                placed_json TEXT NOT NULL DEFAULT '[]',
                barberry_friend INTEGER NOT NULL DEFAULT 0,
                last_visit_day TEXT,
                last_seen_at TEXT,
                location TEXT NOT NULL DEFAULT 'home',
                pos_x REAL NOT NULL DEFAULT 45,
                pos_y REAL NOT NULL DEFAULT 70,
                created_at TEXT NOT NULL
            )"""
        )
        db.execute("CREATE INDEX IF NOT EXISTS idx_game_presence ON game_profiles(location, last_seen_at)")


def _connect() -> sqlite3.Connection:
    db = sqlite3.connect(storage.DB_PATH, timeout=15)
    db.row_factory = sqlite3.Row
    return db


def _telegram_user(init_data: str) -> dict:
    if not BOT_TOKEN or not init_data or len(init_data) > 12_000:
        raise HTTPException(status_code=401, detail="Открой игру из Telegram.")
    pairs = parse_qsl(init_data, keep_blank_values=True, strict_parsing=True)
    values = dict(pairs)
    if len(values) != len(pairs):
        raise HTTPException(status_code=401, detail="Не удалось проверить вход в игру.")
    received_hash = values.pop("hash", "")
    if not received_hash:
        raise HTTPException(status_code=401, detail="Не удалось проверить вход в игру.")
    check_string = "\n".join(f"{key}={value}" for key, value in sorted(values.items()))
    secret_key = hmac.new(b"WebAppData", BOT_TOKEN.encode(), hashlib.sha256).digest()
    expected_hash = hmac.new(secret_key, check_string.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected_hash, received_hash):
        raise HTTPException(status_code=401, detail="Не удалось проверить вход в игру.")
    try:
        auth_date = int(values.get("auth_date", "0"))
        user = json.loads(values.get("user", "{}"))
        user_id = int(user["id"])
    except (ValueError, TypeError, KeyError, json.JSONDecodeError):
        raise HTTPException(status_code=401, detail="Не удалось определить игрока.") from None
    now = int(time.time())
    if auth_date > now + 60 or now - auth_date > 86_400:
        raise HTTPException(status_code=401, detail="Открой игру заново из Telegram.")
    name = " ".join(str(user.get("first_name") or "Котёнок").split())[:40]
    return {"id": user_id, "name": name or "Котёнок"}


def _authorize(init_data: str | None) -> dict:
    try:
        return _telegram_user(init_data or "")
    except ValueError:
        raise HTTPException(status_code=401, detail="Не удалось проверить вход в игру.") from None


def _profile_dict(row: sqlite3.Row) -> dict:
    return {
        "name": row["display_name"],
        "coins": row["coins"],
        "items": json.loads(row["items_json"] or "{}"),
        "equipment": json.loads(row["equipment_json"] or "{}"),
        "placed": json.loads(row["placed_json"] or "[]"),
        "barberry_friend": bool(row["barberry_friend"]),
    }


def _ensure_profile(db: sqlite3.Connection, user: dict) -> sqlite3.Row:
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    db.execute(
        """INSERT INTO game_profiles (user_id, display_name, last_seen_at, created_at)
           VALUES (?, ?, ?, ?) ON CONFLICT(user_id) DO UPDATE SET display_name=excluded.display_name""",
        (user["id"], user["name"], now, now),
    )
    return db.execute("SELECT * FROM game_profiles WHERE user_id=?", (user["id"],)).fetchone()


def _first_visit_greeting(last_day: str | None, today: date) -> str | None:
    if not last_day:
        return "Привет! Я так рад, что ты заглянул(а). Давай устроимся поудобнее?"
    try:
        days = (today - date.fromisoformat(last_day)).days
    except ValueError:
        return None
    if days <= 0:
        return None
    if days >= 7:
        return "Давно тебя не видел! Я так рад, что ты снова здесь 💙"
    if days >= 3:
        return "Три дня без прогулок! Я скучал и очень рад тебе 🐾"
    if days == 2:
        return "Ты снова пришёл(ла)! Я уже соскучился 🐾"
    return "Тебя не было целый день, а я так скучал!"


class PresenceBody(BaseModel):
    location: str = "home"
    x: float = Field(default=45, ge=0, le=100)
    y: float = Field(default=70, ge=0, le=100)


class ItemBody(BaseModel):
    item_id: str = Field(min_length=1, max_length=40)


@router.get("/game")
async def game_page():
    return FileResponse(GAME_PAGE, media_type="text/html")


@router.post("/api/game/open")
async def game_open(x_telegram_init_data: str | None = Header(default=None)):
    user = _authorize(x_telegram_init_data)
    today = date.today()
    with _connect() as db:
        row = _ensure_profile(db, user)
        greeting = _first_visit_greeting(row["last_visit_day"], today)
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        db.execute(
            "UPDATE game_profiles SET last_seen_at=?, location='home', last_visit_day=? WHERE user_id=?",
            (now, today.isoformat(), user["id"]),
        )
        row = db.execute("SELECT * FROM game_profiles WHERE user_id=?", (user["id"],)).fetchone()
        return {"player": _profile_dict(row), "greeting": greeting, "catalog": CATALOG, "slots": SLOT_NONE}


@router.get("/api/game/state")
async def game_state(x_telegram_init_data: str | None = Header(default=None)):
    user = _authorize(x_telegram_init_data)
    with _connect() as db:
        row = _ensure_profile(db, user)
        return {"player": _profile_dict(row), "catalog": CATALOG, "slots": SLOT_NONE}


@router.post("/api/game/presence")
async def game_presence(payload: PresenceBody, x_telegram_init_data: str | None = Header(default=None)):
    user = _authorize(x_telegram_init_data)
    if payload.location not in {"home", "lawn"}:
        raise HTTPException(status_code=422, detail="Неизвестное место.")
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with _connect() as db:
        _ensure_profile(db, user)
        db.execute(
            "UPDATE game_profiles SET last_seen_at=?, location=?, pos_x=?, pos_y=? WHERE user_id=?",
            (now, payload.location, payload.x, payload.y, user["id"]),
        )
        if payload.location != "lawn":
            return {"players": []}
        threshold = datetime.now(timezone.utc).timestamp() - 45
        players = db.execute(
            """SELECT display_name, pos_x, pos_y, barberry_friend FROM game_profiles
               WHERE location='lawn' AND user_id<>? AND last_seen_at>=? ORDER BY last_seen_at DESC LIMIT 30""",
            (user["id"], datetime.fromtimestamp(threshold, timezone.utc).isoformat(timespec="seconds")),
        ).fetchall()
        return {"players": [{"name": p["display_name"], "x": p["pos_x"], "y": p["pos_y"], "friend": bool(p["barberry_friend"])} for p in players]}


@router.post("/api/game/friend")
async def game_friend(x_telegram_init_data: str | None = Header(default=None)):
    user = _authorize(x_telegram_init_data)
    with _connect() as db:
        _ensure_profile(db, user)
        db.execute("UPDATE game_profiles SET barberry_friend=1 WHERE user_id=?", (user["id"],))
        return {"ok": True}


@router.post("/api/game/buy")
async def game_buy(payload: ItemBody, x_telegram_init_data: str | None = Header(default=None)):
    user = _authorize(x_telegram_init_data)
    item = CATALOG.get(payload.item_id)
    if item is None:
        raise HTTPException(status_code=404, detail="Такой вещи нет в лавке.")
    with _connect() as db:
        row = _ensure_profile(db, user)
        items = json.loads(row["items_json"] or "{}")
        if items.get(payload.item_id):
            raise HTTPException(status_code=409, detail="Эта вещь уже есть в инвентаре.")
        if row["coins"] < item["price"]:
            raise HTTPException(status_code=409, detail="Пока не хватает монет.")
        items[payload.item_id] = 1
        equipment = json.loads(row["equipment_json"] or "{}")
        if item["slot"] in SLOT_NONE:
            equipment[item["slot"]] = payload.item_id
        db.execute(
            "UPDATE game_profiles SET coins=coins-?, items_json=?, equipment_json=? WHERE user_id=?",
            (item["price"], json.dumps(items, ensure_ascii=False), json.dumps(equipment, ensure_ascii=False), user["id"]),
        )
        fresh = db.execute("SELECT * FROM game_profiles WHERE user_id=?", (user["id"],)).fetchone()
        return {"player": _profile_dict(fresh)}


@router.post("/api/game/equip")
async def game_equip(payload: ItemBody, x_telegram_init_data: str | None = Header(default=None)):
    user = _authorize(x_telegram_init_data)
    with _connect() as db:
        row = _ensure_profile(db, user)
        equipment = json.loads(row["equipment_json"] or "{}")
        if payload.item_id.startswith("none:"):
            slot = payload.item_id.split(":", 1)[1]
            if slot not in SLOT_NONE:
                raise HTTPException(status_code=404, detail="Неизвестный слот украшения.")
            equipment[slot] = ""
        else:
            item = CATALOG.get(payload.item_id)
            items = json.loads(row["items_json"] or "{}")
            if item is None or item["slot"] not in SLOT_NONE or not items.get(payload.item_id):
                raise HTTPException(status_code=409, detail="Эту вещь сначала нужно купить.")
            equipment[item["slot"]] = payload.item_id
        db.execute("UPDATE game_profiles SET equipment_json=? WHERE user_id=?", (json.dumps(equipment), user["id"]))
        fresh = db.execute("SELECT * FROM game_profiles WHERE user_id=?", (user["id"],)).fetchone()
        return {"player": _profile_dict(fresh)}


@router.post("/api/game/place")
async def game_place(payload: ItemBody, x_telegram_init_data: str | None = Header(default=None)):
    user = _authorize(x_telegram_init_data)
    item = CATALOG.get(payload.item_id)
    if item is None or item["slot"] != "furniture":
        raise HTTPException(status_code=404, detail="Эту вещь нельзя разместить дома.")
    with _connect() as db:
        row = _ensure_profile(db, user)
        items = json.loads(row["items_json"] or "{}")
        if not items.get(payload.item_id):
            raise HTTPException(status_code=409, detail="Сначала купи эту вещь в лавке.")
        placed = json.loads(row["placed_json"] or "[]")
        if payload.item_id in placed:
            placed.remove(payload.item_id)
        else:
            placed.append(payload.item_id)
        db.execute("UPDATE game_profiles SET placed_json=? WHERE user_id=?", (json.dumps(placed), user["id"]))
        fresh = db.execute("SELECT * FROM game_profiles WHERE user_id=?", (user["id"],)).fetchone()
        return {"player": _profile_dict(fresh)}
