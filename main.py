"""HTTP entry point for BotHost; the Telegram long-polling worker runs beside it."""

import asyncio
import hashlib
import hmac
import json
import logging
import os
import random
import re
import sqlite3
import threading
import time
import xml.etree.ElementTree as ET
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from urllib.parse import parse_qsl
from zoneinfo import ZoneInfo

import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse

import game
import social_game
from bot import DB_PATH, TOKEN, TelegramError, api as telegram_api, main as run_bot


@asynccontextmanager
async def lifespan(app: FastAPI):
    if not TOKEN:
        raise RuntimeError("Set BOT_TOKEN in the hosting service environment.")
    worker = threading.Thread(target=run_bot, name="telegram-poller", daemon=True)
    worker.start()
    app.state.bot_worker = worker
    yield


app = FastAPI(title="Cat Moderator", lifespan=lifespan)
APP_DIR = Path(__file__).resolve().parent
MINIAPP_SHOP_ITEMS = {
    "bed": {"name": "Лежанка", "price": 15, "icon": "🛏️", "category": "decor", "detail": "Уютное место для котика."},
    "frog": {"name": "Лягушка", "price": 10, "icon": "🐸", "category": "decor", "detail": "Маленькая зелёная соседка."},
    "berry_bush": {"name": "Ягодный куст", "price": 12, "icon": "🫐", "category": "decor", "detail": "Украшение для лужайки."},
    "witch_hat": {"name": "Шляпа мага", "price": 20, "icon": "🧙", "category": "head", "detail": "Украшение на голову."},
    "cowboy_hat": {"name": "Шляпа ковбоя", "price": 20, "icon": "🤠", "category": "head", "detail": "Украшение на голову."},
    "flower_crown": {"name": "Венок", "price": 10, "icon": "🌼", "category": "head", "detail": "Украшение на голову."},
    "ear_bow": {"name": "Бантик на ухе", "price": 10, "icon": "🎀", "category": "head", "detail": "Украшение на голову."},
    "antlers": {"name": "Оленьи рожки", "price": 20, "icon": "🦌", "category": "head", "detail": "Сезонное украшение."},
    "elf_hat": {"name": "Колпак эльфа", "price": 15, "icon": "🧝", "category": "head", "detail": "Сезонное украшение."},
    "halo": {"name": "Нимб", "price": 20, "icon": "😇", "category": "head", "detail": "Украшение на голову."},
    "knit_hat": {"name": "Вязаная шапочка", "price": 15, "icon": "🧢", "category": "head", "detail": "Тёплая вязаная шапочка с помпоном."},
    "party_hat": {"name": "Праздничный колпак", "price": 15, "icon": "🎉", "category": "head", "detail": "Украшение на голову."},
    "santa_hat": {"name": "Колпак Санты", "price": 20, "icon": "🎅", "category": "head", "detail": "Сезонное украшение."},
    "sunglasses": {"name": "Тёмные очки", "price": 10, "icon": "🕶️", "category": "face", "detail": "Украшение на мордочку."},
    "glasses": {"name": "Очки", "price": 5, "icon": "👓", "category": "face", "detail": "Украшение на мордочку."},
}
MINIAPP_ACTIONS = {
    "pet": "погладить котика",
    "play": "поиграть с котиком",
    "call": "позвать котика",
}
MINIAPP_NPC_KEY = "barbarisik"


@app.get("/miniapp")
def miniapp_page() -> FileResponse:
    return FileResponse(
        APP_DIR / "miniapp.html",
        headers={"Cache-Control": "no-store, no-cache, must-revalidate, max-age=0"},
    )


@app.get("/audio/river-flows-in-you.mp3")
def piano_audio_track() -> FileResponse:
    audio_path = APP_DIR / "assets" / "river-flows-in-you.mp3"
    if not audio_path.is_file():
        raise HTTPException(status_code=404, detail="Аудиофайл не найден.")
    return FileResponse(
        audio_path,
        media_type="audio/mpeg",
        headers={"Cache-Control": "public, max-age=86400"},
    )


@app.get("/audio/we-wish-you-a-merry-christmas.aac")
def piano_christmas_track() -> FileResponse:
    audio_path = APP_DIR / "assets" / "we-wish-you-a-merry-christmas.aac"
    if not audio_path.is_file():
        raise HTTPException(status_code=404, detail="Аудиофайл не найден.")
    return FileResponse(
        audio_path,
        media_type="audio/aac",
        headers={"Cache-Control": "public, max-age=86400"},
    )


def _validated_miniapp_data(init_data: str) -> tuple[int, int]:
    if not TOKEN or not init_data or len(init_data) > 4096:
        raise HTTPException(status_code=401, detail="Не удалось проверить Telegram.")
    try:
        fields = dict(parse_qsl(init_data, keep_blank_values=True, strict_parsing=True))
        received_hash = fields.pop("hash")
        auth_date = int(fields["auth_date"])
        user = json.loads(fields["user"])
        start_param = fields["start_param"]
    except (KeyError, TypeError, ValueError, json.JSONDecodeError):
        raise HTTPException(status_code=401, detail="Не удалось проверить Telegram.") from None
    data_check_string = "\n".join(f"{key}={value}" for key, value in sorted(fields.items()))
    secret_key = hmac.new(b"WebAppData", TOKEN.encode("utf-8"), hashlib.sha256).digest()
    calculated_hash = hmac.new(secret_key, data_check_string.encode("utf-8"), hashlib.sha256).hexdigest()
    now = int(time.time())
    if not hmac.compare_digest(calculated_hash, received_hash) or auth_date > now + 60 or auth_date < now - 86400:
        raise HTTPException(status_code=401, detail="Сеанс Telegram устарел. Открой котика из беседы ещё раз.")
    match = re.fullmatch(r"cat_(-?\d+)", start_param)
    try:
        user_id = int(user["id"])
        chat_id = int(match.group(1)) if match else 0
    except (KeyError, TypeError, ValueError):
        raise HTTPException(status_code=400, detail="Не получилось определить котика этой беседы.") from None
    if not user_id or not chat_id:
        raise HTTPException(status_code=400, detail="Открой приложение кнопкой из /cat в беседе.")
    return user_id, chat_id


def _miniapp_daily_greeting(db: sqlite3.Connection, chat_id: int, user_id: int) -> str | None:
    today = datetime.now(ZoneInfo("Asia/Yekaterinburg")).date()
    row = db.execute(
        "SELECT last_opened_day FROM miniapp_cat_visits WHERE chat_id=? AND user_id=?",
        (chat_id, user_id),
    ).fetchone()
    if row and str(row["last_opened_day"]) == today.isoformat():
        return None

    days_away = 0
    if row:
        try:
            previous_day = datetime.strptime(str(row["last_opened_day"]), "%Y-%m-%d").date()
            days_away = max(0, (today - previous_day).days)
        except ValueError:
            days_away = 0

    if days_away >= 7:
        lines = ["Ты целую неделю не заходил… Я очень скучал!", "Я уже думал, что ты про меня забыл. Хорошо, что ты вернулся!"]
    elif days_away >= 3:
        lines = ["Тебя не было несколько дней. Я всё ждал, когда ты заглянешь.", "Мне было немного грустно без тебя. Побудь со мной?", "Я так рад, что ты снова дома!"]
    elif days_away >= 1:
        lines = ["Тебя не было целый день, а я так скучал.", "Я голоден! Хорошо, что ты заглянул.", "А я тебя люблю!", "Я рад, что ты ко мне зашёл."]
    else:
        lines = ["А я тебя люблю!", "Я рад, что ты ко мне зашёл."]

    db.execute(
        "INSERT INTO miniapp_cat_visits(chat_id,user_id,last_opened_day) VALUES(?,?,?) "
        "ON CONFLICT(chat_id,user_id) DO UPDATE SET last_opened_day=excluded.last_opened_day",
        (chat_id, user_id, today.isoformat()),
    )
    db.commit()
    return random.choice(lines)


def _miniapp_inventory_state(db: sqlite3.Connection, cat_id: int) -> dict[str, object]:
    rows = db.execute(
        "SELECT item_key,quantity,is_active FROM cat_items WHERE cat_id=? AND quantity>0 ORDER BY item_key",
        (cat_id,),
    ).fetchall()
    positions = db.execute(
        "SELECT item_key,scene,x,y FROM miniapp_decor_positions WHERE cat_id=?",
        (cat_id,),
    ).fetchall()
    return {
        "inventory": [
            {"item_key": str(row["item_key"]), "quantity": int(row["quantity"])} for row in rows
        ],
        "active_items": [str(row["item_key"]) for row in rows if int(row["is_active"] or 0)],
        "decor_positions": {
            str(row["item_key"]): {"scene": str(row["scene"]), "x": float(row["x"]), "y": float(row["y"])}
            for row in positions
        },
    }


def _miniapp_today() -> str:
    return datetime.now(ZoneInfo("Asia/Yekaterinburg")).date().isoformat()


@app.post("/api/miniapp/cat")
async def miniapp_cat(request: Request) -> dict[str, object]:
    try:
        body = await request.json()
        init_data = str(body.get("init_data", ""))
    except (ValueError, AttributeError):
        raise HTTPException(status_code=400, detail="Не удалось прочитать запрос.") from None
    user_id, chat_id = _validated_miniapp_data(init_data)
    db: sqlite3.Connection | None = None
    try:
        db = _miniapp_db()
        cat = game._current_cat(db, chat_id, user_id)
        if not cat:
            raise HTTPException(status_code=404, detail="В этой беседе у тебя пока нет котика.")
        greeting = _miniapp_daily_greeting(db, chat_id, user_id)
        message_count = int(db.execute(
            "SELECT COALESCE(SUM(message_count),0) FROM cat_days WHERE cat_id=?",
            (cat["cat_id"],),
        ).fetchone()[0])
        inventory_state = _miniapp_inventory_state(db, int(cat["cat_id"]))
        daily_actions = db.execute(
            "SELECT action FROM miniapp_daily_actions WHERE chat_id=? AND user_id=? AND day=?",
            (chat_id, user_id, _miniapp_today()),
        ).fetchall()
        return {
            "user_id": int(user_id),
            "name": cat["name"],
            "color": cat["color"],
            "mood": int(cat["mood"]),
            "max_mood": game.MAX_MOOD,
            "fish": int(cat["fish"]),
            "stones": int(cat["stones"]),
            "feeder_food": int(cat["feeder_food"]),
            "feeder_level": int(cat["feeder_level"]),
            "message_count": message_count,
            "in_shelter": bool(cat["in_shelter"]),
            "tree_visible": social_game._tree_visible(db, int(cat["cat_id"])),
            "appearance_seed": int(cat["cat_id"]),
            "appearance_snapshot": _read_appearance_snapshot(cat["appearance_snapshot"]),
            **inventory_state,
            "daily_actions": [str(row["action"]) for row in daily_actions],
            "greeting": greeting,
        }
    except HTTPException:
        raise
    except Exception:
        logging.exception("Mini App failed to load a cat for user %s in chat %s", user_id, chat_id)
        raise HTTPException(
            status_code=500,
            detail="Не удалось загрузить котика. Попробуй ещё раз; если ошибка повторится, сообщи администратору.",
        ) from None
    finally:
        if db is not None:
            db.close()


@app.post("/api/miniapp/inventory/action")
async def miniapp_inventory_action(request: Request) -> dict[str, object]:
    body, user_id, chat_id = await _miniapp_payload(request)
    action = str(body.get("action", ""))
    db = _miniapp_db()
    try:
        cat = game._current_cat(db, chat_id, user_id)
        if not cat:
            raise HTTPException(status_code=404, detail="В этой беседе у тебя пока нет котика.")
        if int(cat["in_shelter"] or 0):
            raise HTTPException(status_code=403, detail="Котик пока в приюте. Сначала забери его домой.")
        if action == "refill_feeder":
            message = social_game._refill_feeder(db, cat)
        elif action == "toggle_tree":
            if not social_game._item_count(db, int(cat["cat_id"]), "tree"):
                raise HTTPException(status_code=400, detail="У котика пока нет ёлочки.")
            visible = not social_game._tree_visible(db, int(cat["cat_id"]))
            db.execute(
                "UPDATE cat_items SET is_active=? WHERE cat_id=? AND item_key='tree' AND quantity>0",
                (int(visible), cat["cat_id"]),
            )
            db.commit()
            message = "Ёлочка теперь показывается рядом с котиком." if visible else "Ёлочка теперь скрыта."
        elif action == "toggle_decor":
            item_key = str(body.get("item_key", ""))
            item = MINIAPP_SHOP_ITEMS.get(item_key)
            if not item or item["category"] != "decor":
                raise HTTPException(status_code=400, detail="Это украшение нельзя разместить здесь.")
            owned = db.execute(
                "SELECT quantity,is_active FROM cat_items WHERE cat_id=? AND item_key=?",
                (cat["cat_id"], item_key),
            ).fetchone()
            if not owned or int(owned["quantity"]) < 1:
                raise HTTPException(status_code=400, detail="Этого украшения пока нет в инвентаре.")
            active = not bool(owned["is_active"])
            db.execute(
                "UPDATE cat_items SET is_active=? WHERE cat_id=? AND item_key=?",
                (int(active), cat["cat_id"], item_key),
            )
            db.commit()
            message = f"{item['name']} {'появился в игровом мире' if active else 'убран в инвентарь'}."
        elif action == "position_cat":
            scene = str(body.get("scene", ""))
            if scene != "home":
                raise HTTPException(status_code=400, detail="Котика можно перемещать только в домике.")
            try:
                x, y = float(body.get("x")), float(body.get("y"))
            except (TypeError, ValueError):
                raise HTTPException(status_code=400, detail="Не удалось определить место для котика.") from None
            if not (8 <= x <= 92 and 10 <= y <= 88):
                raise HTTPException(status_code=400, detail="Это место находится за пределами комнаты.")
            db.execute(
                "INSERT INTO miniapp_decor_positions(cat_id,item_key,scene,x,y,updated_at) VALUES(?,?,?,?,?,?) "
                "ON CONFLICT(cat_id,item_key) DO UPDATE SET scene='home',x=excluded.x,y=excluded.y,updated_at=excluded.updated_at",
                (cat["cat_id"], "cat", "home", x, y, int(time.time())),
            )
            db.commit()
            message = "Котик устроился на новом месте."
        elif action == "position_decor":
            item_key = str(body.get("item_key", ""))
            item = MINIAPP_SHOP_ITEMS.get(item_key)
            named_special = {"tree": "Ёлочка", "feeder": "Автокормушка"}
            if item_key not in {"bed", "frog", "berry_bush", "tree", "feeder"} or (
                item_key not in named_special and (not item or item["category"] != "decor")
            ):
                raise HTTPException(status_code=400, detail="Это украшение нельзя разместить в игровом мире.")
            if not social_game._item_count(db, int(cat["cat_id"]), item_key):
                raise HTTPException(status_code=400, detail="Этого украшения пока нет в инвентаре.")
            scene = str(body.get("scene", ""))
            if scene != "home":
                raise HTTPException(status_code=400, detail="Этот предмет можно поставить только в домике котика.")
            try:
                x, y = float(body.get("x")), float(body.get("y"))
            except (TypeError, ValueError):
                raise HTTPException(status_code=400, detail="Не удалось определить место для предмета.") from None
            if not (8 <= x <= 92 and 10 <= y <= 88):
                raise HTTPException(status_code=400, detail="Это место находится за пределами сцены.")
            db.execute(
                "INSERT INTO miniapp_decor_positions(cat_id,item_key,scene,x,y,updated_at) VALUES(?,?,?,?,?,?) "
                "ON CONFLICT(cat_id,item_key) DO UPDATE SET scene=excluded.scene,x=excluded.x,y=excluded.y,updated_at=excluded.updated_at",
                (cat["cat_id"], item_key, scene, x, y, int(time.time())),
            )
            db.execute(
                "UPDATE cat_items SET is_active=1 WHERE cat_id=? AND item_key=?",
                (cat["cat_id"], item_key),
            )
            db.commit()
            item_name = item["name"] if item else named_special[item_key]
            message = f"{item_name} поставлен в выбранное место дома."
        elif action == "equip_cosmetic":
            item_key = str(body.get("item_key", ""))
            item = MINIAPP_SHOP_ITEMS.get(item_key)
            if not item or item["category"] not in {"head", "face"}:
                raise HTTPException(status_code=400, detail="Это украшение нельзя надеть на котика.")
            owned = db.execute(
                "SELECT quantity,is_active FROM cat_items WHERE cat_id=? AND item_key=?",
                (cat["cat_id"], item_key),
            ).fetchone()
            if not owned or int(owned["quantity"]) < 1:
                raise HTTPException(status_code=400, detail="Этого украшения пока нет в инвентаре.")
            active = not bool(owned["is_active"])
            if active:
                siblings = [key for key, value in MINIAPP_SHOP_ITEMS.items() if value["category"] == item["category"]]
                placeholders = ",".join("?" for _ in siblings)
                db.execute(
                    f"UPDATE cat_items SET is_active=0 WHERE cat_id=? AND item_key IN ({placeholders})",
                    (cat["cat_id"], *siblings),
                )
            db.execute(
                "UPDATE cat_items SET is_active=? WHERE cat_id=? AND item_key=?",
                (int(active), cat["cat_id"], item_key),
            )
            db.commit()
            message = f"{item['name']} {'надето на котика' if active else 'снято'}."
        else:
            raise HTTPException(status_code=400, detail="Неизвестное действие с предметом.")
        cat = game._current_cat(db, chat_id, user_id)
        return {
            "message": message,
            "fish": int(cat["fish"]),
            "stones": int(cat["stones"]),
            "feeder_food": int(cat["feeder_food"]),
            "feeder_level": int(cat["feeder_level"]),
            "tree_visible": social_game._tree_visible(db, int(cat["cat_id"])),
            **_miniapp_inventory_state(db, int(cat["cat_id"])),
        }
    finally:
        db.close()


@app.post("/api/miniapp/shop/buy")
async def miniapp_shop_buy(request: Request) -> dict[str, object]:
    body, user_id, chat_id = await _miniapp_payload(request)
    item_key = str(body.get("item_key", ""))
    item = MINIAPP_SHOP_ITEMS.get(item_key)
    if not item:
        raise HTTPException(status_code=400, detail="Такого предмета нет в лавке.")
    db = _miniapp_db()
    try:
        db.execute("BEGIN IMMEDIATE")
        cat = game._current_cat(db, chat_id, user_id)
        if not cat:
            raise HTTPException(status_code=404, detail="В этой беседе у тебя пока нет котика.")
        if int(cat["in_shelter"] or 0):
            raise HTTPException(status_code=403, detail="Котик пока в приюте. Сначала забери его домой.")
        owned = db.execute(
            "SELECT quantity FROM cat_items WHERE cat_id=? AND item_key=?",
            (cat["cat_id"], item_key),
        ).fetchone()
        if owned and int(owned["quantity"]) > 0:
            raise HTTPException(status_code=409, detail="Этот предмет уже есть в инвентаре.")
        cost = int(item["price"])
        if int(cat["stones"]) < cost:
            raise HTTPException(status_code=400, detail=f"Не хватает камушков. Нужно {cost}, у котика {cat['stones']}.")
        if not game.change_stones(db, cat, -cost, "покупка декора Mini App", user_id, str(item["name"])):
            raise HTTPException(status_code=400, detail="Не удалось списать камушки. Обнови экран и попробуй снова.")
        initially_active = 1 if item["category"] == "decor" else 0
        if item["category"] in {"head", "face"}:
            equipped = db.execute(
                "SELECT 1 FROM cat_items WHERE cat_id=? AND is_active=1 AND item_key IN (" +
                ",".join("?" for key, value in MINIAPP_SHOP_ITEMS.items() if value["category"] == item["category"]) + ") LIMIT 1",
                (cat["cat_id"], *[key for key, value in MINIAPP_SHOP_ITEMS.items() if value["category"] == item["category"]]),
            ).fetchone()
            initially_active = 0 if equipped else 1
        db.execute(
            "INSERT INTO cat_items(cat_id,item_key,quantity,is_active) VALUES(?,?,1,?) "
            "ON CONFLICT(cat_id,item_key) DO UPDATE SET quantity=1,is_active=excluded.is_active",
            (cat["cat_id"], item_key, initially_active),
        )
        db.commit()
        cat = game._current_cat(db, chat_id, user_id)
        return {
            "message": f"Куплено: {item['name']} за {cost} камушков.",
            "stones": int(cat["stones"]),
            "tree_visible": social_game._tree_visible(db, int(cat["cat_id"])),
            **_miniapp_inventory_state(db, int(cat["cat_id"])),
        }
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


@app.post("/api/miniapp/cat/action")
async def miniapp_cat_action(request: Request) -> dict[str, object]:
    body, user_id, chat_id = await _miniapp_payload(request)
    action = str(body.get("action", ""))
    if action not in MINIAPP_ACTIONS:
        raise HTTPException(status_code=400, detail="Неизвестное действие с котиком.")
    db = _miniapp_db()
    try:
        cat = game._current_cat(db, chat_id, user_id)
        if not cat:
            raise HTTPException(status_code=404, detail="В этой беседе у тебя пока нет котика.")
        if int(cat["in_shelter"] or 0):
            raise HTTPException(status_code=403, detail="Котик пока в приюте. Сначала забери его домой.")
        today = _miniapp_today()
        with db:
            try:
                db.execute(
                    "INSERT INTO miniapp_daily_actions(chat_id,user_id,day,action,created_at) VALUES(?,?,?,?,?)",
                    (chat_id, user_id, today, action, int(time.time())),
                )
            except sqlite3.IntegrityError:
                raise HTTPException(status_code=409, detail="Это действие уже выполнено сегодня.") from None
            if action == "pet":
                db.execute(
                    "UPDATE cats SET mood=MIN(?,mood+1) WHERE cat_id=?",
                    (game.MAX_MOOD, cat["cat_id"]),
                )
        cat = game._current_cat(db, chat_id, user_id)
        used = db.execute(
            "SELECT action FROM miniapp_daily_actions WHERE chat_id=? AND user_id=? AND day=?",
            (chat_id, user_id, today),
        ).fetchall()
        message = {
            "pet": f"Ты погладил(а) {cat['name']}. Он довольно замурчал.",
            "play": f"{cat['name']} немного поиграл и весело подпрыгнул.",
            "call": f"Ты позвал(а) {cat['name']}. Котик сразу обернулся!",
        }[action]
        return {"message": message, "mood": int(cat["mood"]), "daily_actions": [str(row["action"]) for row in used]}
    finally:
        db.close()


@app.post("/api/miniapp/npc/interact")
async def miniapp_npc_interact(request: Request) -> dict[str, object]:
    body, user_id, chat_id = await _miniapp_payload(request)
    action = str(body.get("action", "talk"))
    if action not in {"talk", "befriend"}:
        raise HTTPException(status_code=400, detail="Неизвестное действие.")
    db = _miniapp_db()
    try:
        cat = game._current_cat(db, chat_id, user_id)
        if not cat:
            raise HTTPException(status_code=404, detail="В этой беседе у тебя пока нет котика.")
        if int(cat["in_shelter"] or 0):
            raise HTTPException(status_code=403, detail="Котик пока в приюте. Сначала забери его домой.")
        row = db.execute(
            "SELECT story_stage,befriended FROM miniapp_npc_progress WHERE chat_id=? AND user_id=? AND npc_key=?",
            (chat_id, user_id, MINIAPP_NPC_KEY),
        ).fetchone()
        if action == "befriend":
            db.execute(
                "INSERT INTO miniapp_npc_progress(chat_id,user_id,npc_key,story_stage,befriended,last_talk_day) "
                "VALUES(?,?,?,2,1,?) ON CONFLICT(chat_id,user_id,npc_key) DO UPDATE SET "
                "story_stage=MAX(story_stage,2),befriended=1,last_talk_day=excluded.last_talk_day",
                (chat_id, user_id, MINIAPP_NPC_KEY, _miniapp_today()),
            )
            db.commit()
            return {"title": "Барбарисик", "text": "Он рад знакомству и остаётся на лужайке. Пока дружба — это только история, без дополнительных бонусов.", "befriended": True, "view": "welcome"}

        if not row:
            db.execute(
                "INSERT INTO miniapp_npc_progress(chat_id,user_id,npc_key,story_stage,befriended,last_talk_day) "
                "VALUES(?,?,?,1,0,?)",
                (chat_id, user_id, MINIAPP_NPC_KEY, _miniapp_today()),
            )
            db.commit()
            return {"title": "Барбарисик", "text": "Сначала проверю все уголки. Потом выберу самый тёплый.", "befriended": False, "view": "first"}

        befriended = bool(row["befriended"])
        stage = int(row["story_stage"])
        if befriended:
            lines = [
                "Я уже знаю эту лужайку наизусть. Но с другом здесь всё равно уютнее.",
                "Сегодня нашёл самое солнечное место. Приходи посидеть рядом!",
                "Я присмотрел за лужайкой, пока тебя не было.",
                "Слышал, как поют птицы? Мне нравится наш тихий уголок.",
            ]
            text = random.choice(lines)
            view = "friend"
        elif action == "talk":
            text = "Когда-то я прятался в старом сарае и боялся грозы. Однажды вышел наружу, нашёл эту лужайку и понял: здесь всегда найдётся тёплый уголок и кто-нибудь, кто рад встрече."
            view = "story"
            db.execute(
                "UPDATE miniapp_npc_progress SET story_stage=2,last_talk_day=? WHERE chat_id=? AND user_id=? AND npc_key=?",
                (_miniapp_today(), chat_id, user_id, MINIAPP_NPC_KEY),
            )
            db.commit()
        else:
            text = "Я пока привыкаю к новой лужайке. Спасибо, что заглядываешь!"
            view = "welcome"
        db.execute(
            "UPDATE miniapp_npc_progress SET last_talk_day=? WHERE chat_id=? AND user_id=? AND npc_key=?",
            (_miniapp_today(), chat_id, user_id, MINIAPP_NPC_KEY),
        )
        db.commit()
        return {"title": "История Барбарисика" if view == "story" else "Барбарисик", "text": text, "befriended": befriended, "view": view}
    finally:
        db.close()


async def _miniapp_payload(request: Request) -> tuple[dict[str, object], int, int]:
    try:
        body = await request.json()
    except (ValueError, AttributeError):
        raise HTTPException(status_code=400, detail="Не удалось прочитать запрос.") from None
    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="Не удалось прочитать запрос.")
    user_id, chat_id = _validated_miniapp_data(str(body.get("init_data", "")))
    return body, user_id, chat_id


def _miniapp_db() -> sqlite3.Connection:
    db = sqlite3.connect(str(DB_PATH), timeout=10)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA busy_timeout=10000")
    return db


def _read_appearance_snapshot(raw: object) -> dict[str, str] | None:
    if not raw:
        return None
    try:
        value = json.loads(str(raw))
    except (TypeError, ValueError, json.JSONDecodeError):
        return None
    if not isinstance(value, dict) or not isinstance(value.get("svg"), str):
        return None
    return value


def _validated_appearance_snapshot(value: object, color: str) -> dict[str, str]:
    if not isinstance(value, dict):
        raise HTTPException(status_code=400, detail="Не получилось сохранить внешность котика.")
    expected_fields = {"svg", "pattern", "accessory", "label", "tailLabel", "eye"}
    if set(value) != expected_fields or any(not isinstance(value[key], str) for key in expected_fields):
        raise HTTPException(status_code=400, detail="Не получилось сохранить внешность котика.")

    metadata = {key: value[key] for key in expected_fields if key != "svg"}
    patterns = {"лысый", "трёхцветный окрас", "полоски", "пятнышки", "маска", "светлая грудка", "без отметин"}
    accessories = {"бантик", "медальон", "колокольчик", "звёздочка"}
    eyes = {"изумрудные", "голубые", "янтарные", "сиреневые", "зелёные"}
    labels = {f"{color} котик", "лысый котик", "трёхцветный котик"}
    if (
        metadata["pattern"] not in patterns
        or metadata["accessory"] not in accessories
        or metadata["label"] not in labels
        or metadata["tailLabel"] not in {"", "огромный хвост"}
        or metadata["eye"] not in eyes
    ):
        raise HTTPException(status_code=400, detail="Не получилось сохранить внешность котика.")

    svg = value["svg"]
    if len(svg) > 16000:
        raise HTTPException(status_code=400, detail="Изображение котика слишком большое.")
    svg_namespace = "http://www.w3.org/2000/svg"
    try:
        root = ET.fromstring(svg)
    except ET.ParseError:
        raise HTTPException(status_code=400, detail="Не получилось сохранить изображение котика.") from None
    if root.tag != f"{{{svg_namespace}}}svg" or root.attrib.get("viewBox") != "0 0 320 300":
        raise HTTPException(status_code=400, detail="Не получилось сохранить изображение котика.")

    allowed_tags = {"svg", "defs", "clipPath", "ellipse", "path", "rect", "circle", "g"}
    allowed_attrs = {
        "class", "viewBox", "aria-hidden", "id", "cx", "cy", "rx", "ry", "r", "x", "y",
        "width", "height", "d", "fill", "stroke", "stroke-width", "stroke-linecap",
        "stroke-linejoin", "opacity", "clip-path", "transform",
    }
    number_pattern = re.compile(r"^-?(?:\d+(?:\.\d+)?|\.\d+)$")
    path_pattern = re.compile(r"^[MmLlHhVvCcSsQqTtAaZz0-9.,+\-\s]+$")
    transform_pattern = re.compile(r"^[A-Za-z]+\([0-9.,+\-\s]+\)(?:\s+[A-Za-z]+\([0-9.,+\-\s]+\))*$")
    color_pattern = re.compile(r"^(?:none|#[0-9A-Fa-f]{3,8}|rgb\(\d{1,3},\s*\d{1,3},\s*\d{1,3}\))$")
    element_count = 0
    for element in root.iter():
        element_count += 1
        local_tag = element.tag.rsplit("}", 1)[-1]
        if element.tag.startswith("{") and not element.tag.startswith(f"{{{svg_namespace}}}"):
            raise HTTPException(status_code=400, detail="Недопустимый формат изображения котика.")
        if local_tag not in allowed_tags or element.text and element.text.strip():
            raise HTTPException(status_code=400, detail="Недопустимый формат изображения котика.")
        for key, raw_attr in element.attrib.items():
            attr = key.rsplit("}", 1)[-1]
            if attr not in allowed_attrs:
                raise HTTPException(status_code=400, detail="Недопустимый формат изображения котика.")
            if attr in {"cx", "cy", "rx", "ry", "r", "x", "y", "width", "height", "stroke-width", "opacity"}:
                if not number_pattern.fullmatch(raw_attr):
                    raise HTTPException(status_code=400, detail="Недопустимый формат изображения котика.")
            elif attr == "d":
                if not path_pattern.fullmatch(raw_attr):
                    raise HTTPException(status_code=400, detail="Недопустимый формат изображения котика.")
            elif attr == "transform":
                if not transform_pattern.fullmatch(raw_attr):
                    raise HTTPException(status_code=400, detail="Недопустимый формат изображения котика.")
            elif attr in {"fill", "stroke"}:
                if not color_pattern.fullmatch(raw_attr):
                    raise HTTPException(status_code=400, detail="Недопустимый формат изображения котика.")
            elif attr == "clip-path" and raw_attr != "url(#bodyClip)":
                raise HTTPException(status_code=400, detail="Недопустимый формат изображения котика.")
            elif attr == "id" and raw_attr != "bodyClip":
                raise HTTPException(status_code=400, detail="Недопустимый формат изображения котика.")
            elif attr == "class" and raw_attr != "cat":
                raise HTTPException(status_code=400, detail="Недопустимый формат изображения котика.")
            elif attr == "stroke-linecap" and raw_attr not in {"round", "butt", "square"}:
                raise HTTPException(status_code=400, detail="Недопустимый формат изображения котика.")
            elif attr == "stroke-linejoin" and raw_attr not in {"round", "miter", "bevel"}:
                raise HTTPException(status_code=400, detail="Недопустимый формат изображения котика.")
            elif attr == "viewBox" and raw_attr != "0 0 320 300":
                raise HTTPException(status_code=400, detail="Недопустимый формат изображения котика.")
            elif attr == "aria-hidden" and raw_attr != "true":
                raise HTTPException(status_code=400, detail="Недопустимый формат изображения котика.")
    if element_count > 100:
        raise HTTPException(status_code=400, detail="Изображение котика слишком сложное.")

    ET.register_namespace("", svg_namespace)
    safe_svg = ET.tostring(root, encoding="unicode", short_empty_elements=True)
    return {"svg": safe_svg, **metadata}


@app.post("/api/miniapp/cat/appearance")
async def miniapp_lock_cat_appearance(request: Request) -> dict[str, object]:
    body, user_id, chat_id = await _miniapp_payload(request)
    db = _miniapp_db()
    try:
        cat = game._current_cat(db, chat_id, user_id)
        if not cat:
            raise HTTPException(status_code=404, detail="В этой беседе у тебя пока нет котика.")
        saved = _read_appearance_snapshot(cat["appearance_snapshot"])
        if saved is None:
            snapshot = _validated_appearance_snapshot(body.get("appearance"), str(cat["color"]))
            db.execute(
                "UPDATE cats SET appearance_snapshot=? WHERE cat_id=? AND (appearance_snapshot IS NULL OR appearance_snapshot='')",
                (json.dumps(snapshot, ensure_ascii=False), cat["cat_id"]),
            )
            db.commit()
            row = db.execute(
                "SELECT appearance_snapshot FROM cats WHERE cat_id=?", (cat["cat_id"],)
            ).fetchone()
            saved = _read_appearance_snapshot(row["appearance_snapshot"] if row else None)
        if saved is None:
            raise HTTPException(status_code=500, detail="Не удалось закрепить внешность котика.")
        return {"appearance_snapshot": saved}
    finally:
        db.close()


def _miniapp_cat_card(
    db: sqlite3.Connection, chat_id: int, user_id: int, include_appearance: bool = False,
) -> dict[str, object] | None:
    cat = game._current_cat(db, chat_id, user_id)
    if not cat:
        return None
    owner = db.execute(
        "SELECT username,first_name FROM known_users WHERE chat_id=? AND user_id=?",
        (chat_id, user_id),
    ).fetchone()
    username = str(owner["username"] or "") if owner else ""
    first_name = str(owner["first_name"] or "участник") if owner else "участник"
    active_items = db.execute(
        "SELECT item_key FROM cat_items WHERE cat_id=? AND quantity>0 AND is_active=1 ORDER BY item_key",
        (cat["cat_id"],),
    ).fetchall()
    decor_positions = db.execute(
        "SELECT item_key,scene,x,y FROM miniapp_decor_positions WHERE cat_id=?",
        (cat["cat_id"],),
    ).fetchall()
    card: dict[str, object] = {
        "user_id": int(user_id),
        "owner_name": first_name,
        "username": username,
        "owner_label": f"@{username}" if username else first_name,
        "cat_name": str(cat["name"]),
        "color": str(cat["color"]),
        "appearance_seed": int(cat["cat_id"]),
        "mood": int(cat["mood"]),
        "max_mood": game.MAX_MOOD,
        "in_shelter": bool(cat["in_shelter"]),
        "tree_visible": social_game._tree_visible(db, int(cat["cat_id"])),
        "active_items": [str(row["item_key"]) for row in active_items],
        "decor_positions": {
            str(row["item_key"]): {"scene": str(row["scene"]), "x": float(row["x"]), "y": float(row["y"])}
            for row in decor_positions
        },
        "has_family": bool(social_game._active_marriage(db, chat_id, user_id)),
    }
    if include_appearance:
        card["appearance_snapshot"] = _read_appearance_snapshot(cat["appearance_snapshot"])
    return card


@app.post("/api/miniapp/lawn")
async def miniapp_lawn(request: Request) -> dict[str, object]:
    body, user_id, chat_id = await _miniapp_payload(request)
    scene = str(body.get("scene", "home"))
    if scene not in {"home", "lawn"}:
        raise HTTPException(status_code=400, detail="Неизвестная локация.")
    db = _miniapp_db()
    try:
        cat = _miniapp_cat_card(db, chat_id, user_id, include_appearance=True)
        if not cat:
            raise HTTPException(status_code=404, detail="В этой беседе у тебя пока нет котика.")
        now = int(time.time())
        db.execute(
            "CREATE TABLE IF NOT EXISTS miniapp_lawn_presence ("
            "chat_id INTEGER NOT NULL,user_id INTEGER NOT NULL,updated_at INTEGER NOT NULL,"
            "PRIMARY KEY(chat_id,user_id))"
        )
        db.execute("DELETE FROM miniapp_lawn_presence WHERE updated_at<?", (now - 45,))
        if scene == "lawn":
            db.execute(
                "INSERT INTO miniapp_lawn_presence(chat_id,user_id,updated_at) VALUES(?,?,?) "
                "ON CONFLICT(chat_id,user_id) DO UPDATE SET updated_at=excluded.updated_at",
                (chat_id, user_id, now),
            )
            active = db.execute(
                "SELECT user_id FROM miniapp_lawn_presence WHERE chat_id=? AND user_id<>? AND updated_at>=? "
                "ORDER BY updated_at DESC LIMIT 20",
                (chat_id, user_id, now - 45),
            ).fetchall()
            players = [
                card for row in active
                if (card := _miniapp_cat_card(db, chat_id, int(row["user_id"]), include_appearance=True))
            ]
        else:
            db.execute(
                "DELETE FROM miniapp_lawn_presence WHERE chat_id=? AND user_id=?",
                (chat_id, user_id),
            )
            players = []
        db.commit()
        return {"players": players, "decorations": [], "updated_at": now}
    finally:
        db.close()


def _miniapp_pair(user_a: int, user_b: int) -> tuple[int, int]:
    return (user_a, user_b) if user_a < user_b else (user_b, user_a)


def _miniapp_friendship(
    db: sqlite3.Connection, chat_id: int, user_a: int, user_b: int,
) -> sqlite3.Row | None:
    first, second = _miniapp_pair(user_a, user_b)
    return db.execute(
        "SELECT * FROM miniapp_friendships WHERE chat_id=? AND user_a=? AND user_b=?",
        (chat_id, first, second),
    ).fetchone()


async def _miniapp_notify(db: sqlite3.Connection, user_id: int, text: str) -> bool:
    private = db.execute(
        "SELECT chat_id FROM private_chats WHERE user_id=?", (user_id,)
    ).fetchone()
    if not private:
        return False
    try:
        await asyncio.to_thread(
            telegram_api, "sendMessage", {"chat_id": int(private["chat_id"]), "text": text}
        )
        return True
    except TelegramError as exc:
        logging.info("Mini App notification was not delivered to user %s: %s", user_id, exc)
        return False


def _miniapp_social_state(
    db: sqlite3.Connection, chat_id: int, user_id: int,
) -> dict[str, object]:
    if not _miniapp_cat_card(db, chat_id, user_id):
        raise HTTPException(status_code=404, detail="Сначала создай котика в этой беседе.")

    friendship_rows = db.execute(
        "SELECT user_a,user_b FROM miniapp_friendships WHERE chat_id=? AND status='accepted' "
        "AND (user_a=? OR user_b=?) ORDER BY updated_at DESC",
        (chat_id, user_id, user_id),
    ).fetchall()
    friends: list[dict[str, object]] = []
    for row in friendship_rows:
        friend_id = int(row["user_b"] if int(row["user_a"]) == user_id else row["user_a"])
        card = _miniapp_cat_card(db, chat_id, friend_id)
        if card:
            friends.append(card)

    request_rows = db.execute(
        "SELECT * FROM miniapp_friendships WHERE chat_id=? AND status='pending' "
        "AND (user_a=? OR user_b=?) ORDER BY created_at DESC LIMIT 50",
        (chat_id, user_id, user_id),
    ).fetchall()
    incoming_friends: list[dict[str, object]] = []
    outgoing_friends: list[dict[str, object]] = []
    for row in request_rows:
        sender_id = int(row["requested_by"])
        other_id = int(row["user_b"] if int(row["user_a"]) == user_id else row["user_a"])
        card = _miniapp_cat_card(db, chat_id, other_id)
        if not card:
            continue
        card["requester_id"] = sender_id
        (outgoing_friends if sender_id == user_id else incoming_friends).append(card)

    candidate_rows = db.execute(
        "SELECT c.user_id FROM cats c WHERE c.chat_id=? AND c.user_id<>? AND c.cat_id=("
        "SELECT MAX(c2.cat_id) FROM cats c2 WHERE c2.chat_id=c.chat_id AND c2.user_id=c.user_id) "
        "ORDER BY c.name COLLATE NOCASE LIMIT 250",
        (chat_id, user_id),
    ).fetchall()
    candidates: list[dict[str, object]] = []
    for row in candidate_rows:
        target_id = int(row["user_id"])
        card = _miniapp_cat_card(db, chat_id, target_id)
        if not card:
            continue
        relation = _miniapp_friendship(db, chat_id, user_id, target_id)
        if not relation:
            card["friend_status"] = "none"
        elif relation["status"] == "accepted":
            card["friend_status"] = "friends"
        elif relation["status"] == "pending":
            card["friend_status"] = "pending_out" if int(relation["requested_by"]) == user_id else "pending_in"
        else:
            card["friend_status"] = "none"
        candidates.append(card)

    marriage = social_game._active_marriage(db, chat_id, user_id)
    family: dict[str, object] | None = None
    if marriage:
        partner_id = int(marriage["user_b"] if int(marriage["user_a"]) == user_id else marriage["user_a"])
        family = {
            "partner": _miniapp_cat_card(db, chat_id, partner_id, include_appearance=True),
            "my_cat": _miniapp_cat_card(db, chat_id, user_id, include_appearance=True),
            "married_on": str(marriage["married_on"] or ""),
        }

    marriage_rows = db.execute(
        "SELECT applicant_id,target_id,created_at FROM miniapp_marriage_requests "
        "WHERE chat_id=? AND status='pending' AND (applicant_id=? OR target_id=?) "
        "ORDER BY created_at DESC LIMIT 20",
        (chat_id, user_id, user_id),
    ).fetchall()
    incoming_marriages: list[dict[str, object]] = []
    outgoing_marriages: list[dict[str, object]] = []
    for row in marriage_rows:
        applicant_id, target_id = int(row["applicant_id"]), int(row["target_id"])
        card = _miniapp_cat_card(db, chat_id, applicant_id if target_id == user_id else target_id)
        if not card:
            continue
        card["applicant_id"] = applicant_id
        (outgoing_marriages if applicant_id == user_id else incoming_marriages).append(card)

    own_cat = game._current_cat(db, chat_id, user_id)
    return {
        "friends": friends,
        "candidates": candidates,
        "friend_requests_in": incoming_friends,
        "friend_requests_out": outgoing_friends,
        "family": family,
        "marriage_requests_in": incoming_marriages,
        "marriage_requests_out": outgoing_marriages,
        "stones": int(own_cat["stones"]),
    }


@app.post("/api/miniapp/social/state")
async def miniapp_social_state(request: Request) -> dict[str, object]:
    _body, user_id, chat_id = await _miniapp_payload(request)
    db = _miniapp_db()
    try:
        db.execute("PRAGMA query_only=ON")
        return _miniapp_social_state(db, chat_id, user_id)
    finally:
        db.close()


@app.post("/api/miniapp/social/profile")
async def miniapp_friend_profile(request: Request) -> dict[str, object]:
    body, user_id, chat_id = await _miniapp_payload(request)
    try:
        target_id = int(body.get("target_id", 0))
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="Не получилось определить друга.") from None
    if target_id <= 0 or target_id == user_id:
        raise HTTPException(status_code=400, detail="Неверный пользователь.")
    db = _miniapp_db()
    try:
        db.execute("PRAGMA query_only=ON")
        relation = _miniapp_friendship(db, chat_id, user_id, target_id)
        card = _miniapp_cat_card(db, chat_id, target_id, include_appearance=True) if relation and relation["status"] == "accepted" else None
        if not card:
            raise HTTPException(status_code=404, detail="Профиль доступен только подтверждённым друзьям.")
        return card
    finally:
        db.close()


@app.post("/api/miniapp/friends/request")
async def miniapp_friend_request(request: Request) -> dict[str, object]:
    body, user_id, chat_id = await _miniapp_payload(request)
    try:
        target_id = int(body.get("target_id", 0))
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="Не получилось определить друга.") from None
    if target_id <= 0 or target_id == user_id:
        raise HTTPException(status_code=400, detail="Нельзя отправить заявку самому себе.")
    db = _miniapp_db()
    try:
        sender = _miniapp_cat_card(db, chat_id, user_id)
        target = _miniapp_cat_card(db, chat_id, target_id)
        if not sender or not target:
            raise HTTPException(status_code=404, detail="Найти можно только участника этой беседы с котиком.")
        first, second = _miniapp_pair(user_id, target_id)
        now = int(time.time())
        relation = _miniapp_friendship(db, chat_id, user_id, target_id)
        if relation and relation["status"] == "accepted":
            raise HTTPException(status_code=409, detail="Вы уже друзья.")
        if relation and relation["status"] == "pending":
            if int(relation["requested_by"]) == user_id:
                raise HTTPException(status_code=409, detail="Заявка уже отправлена.")
            raise HTTPException(status_code=409, detail="У тебя уже есть входящая заявка. Открой раздел «Друзья» и прими её.")
        with db:
            db.execute(
                "INSERT INTO miniapp_friendships(chat_id,user_a,user_b,requested_by,status,created_at,updated_at) "
                "VALUES(?,?,?,?,'pending',?,?) ON CONFLICT(chat_id,user_a,user_b) DO UPDATE SET "
                "requested_by=excluded.requested_by,status='pending',created_at=excluded.created_at,updated_at=excluded.updated_at",
                (chat_id, first, second, user_id, now, now),
            )
        delivered = await _miniapp_notify(
            db, target_id,
            f"🐾 {sender['owner_name']} ({sender['cat_name']}) отправил(а) тебе заявку в друзья. "
            "Она появится в Mini App: /cat → Мой кот 2D → Котоуслуги → Друзья.",
        )
        return {"ok": True, "notified": delivered, "detail": "Заявка отправлена."}
    finally:
        db.close()


@app.post("/api/miniapp/friends/respond")
async def miniapp_friend_response(request: Request) -> dict[str, object]:
    body, user_id, chat_id = await _miniapp_payload(request)
    try:
        requester_id = int(body.get("requester_id", 0))
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="Не получилось определить заявку.") from None
    if requester_id <= 0 or requester_id == user_id:
        raise HTTPException(status_code=400, detail="Неверная заявка.")
    db = _miniapp_db()
    try:
        relation = _miniapp_friendship(db, chat_id, user_id, requester_id)
        if not relation or relation["status"] != "pending" or int(relation["requested_by"]) != requester_id:
            raise HTTPException(status_code=404, detail="Эта заявка уже закрыта.")
        accepted = body.get("accept") is True
        status = "accepted" if accepted else "declined"
        with db:
            db.execute(
                "UPDATE miniapp_friendships SET status=?,updated_at=? WHERE chat_id=? AND user_a=? AND user_b=?",
                (status, int(time.time()), chat_id, relation["user_a"], relation["user_b"]),
            )
        if accepted:
            recipient = _miniapp_cat_card(db, chat_id, user_id)
            await _miniapp_notify(
                db, requester_id,
                f"🐾 {recipient['owner_name']} принял(а) твою заявку в друзья. "
                "Теперь вы можете смотреть профили котиков в Котоуслугах.",
            )
        return {"ok": True, "accepted": accepted}
    finally:
        db.close()


@app.post("/api/miniapp/family/propose")
async def miniapp_marriage_propose(request: Request) -> dict[str, object]:
    body, user_id, chat_id = await _miniapp_payload(request)
    try:
        target_id = int(body.get("target_id", 0))
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="Не получилось определить друга.") from None
    if target_id <= 0 or target_id == user_id:
        raise HTTPException(status_code=400, detail="Неверный пользователь.")
    db = _miniapp_db()
    try:
        applicant = _miniapp_cat_card(db, chat_id, user_id)
        target = _miniapp_cat_card(db, chat_id, target_id)
        relation = _miniapp_friendship(db, chat_id, user_id, target_id)
        if not applicant or not target or not relation or relation["status"] != "accepted":
            raise HTTPException(status_code=403, detail="Подать заявление можно только другу, который принял твою заявку.")
        if social_game._active_marriage(db, chat_id, user_id) or social_game._active_marriage(db, chat_id, target_id):
            raise HTTPException(status_code=409, detail="Один из вас уже состоит в семье.")
        pending = db.execute(
            "SELECT 1 FROM miniapp_marriage_requests WHERE chat_id=? AND status='pending' "
            "AND (applicant_id IN (?,?) OR target_id IN (?,?)) LIMIT 1",
            (chat_id, user_id, target_id, user_id, target_id),
        ).fetchone()
        if pending:
            raise HTTPException(status_code=409, detail="У одного из вас уже есть ожидающее приглашение в ЗАГС.")
        applicant_cat = game._current_cat(db, chat_id, user_id)
        if not applicant_cat or int(applicant_cat["stones"]) < 10:
            raise HTTPException(status_code=400, detail="Для заявления нужно 10 камушков.")
        now = int(time.time())
        with db:
            if not game.change_stones(db, applicant_cat, -10, "заявление в ЗАГС", user_id, target["owner_name"]):
                raise HTTPException(status_code=400, detail="Не хватает 10 камушков для заявления.")
            db.execute(
                "INSERT INTO miniapp_marriage_requests(chat_id,applicant_id,target_id,status,created_at) "
                "VALUES(?,?,?,'pending',?)",
                (chat_id, user_id, target_id, now),
            )
        delivered = await _miniapp_notify(
            db, target_id,
            f"💍 {applicant['owner_name']} ({applicant['cat_name']}) подал(а) заявление в ЗАГС. "
            "Ответь в Mini App: /cat → Мой кот 2D → Котоуслуги → Моя семья.",
        )
        return {"ok": True, "notified": delivered, "detail": "Заявление отправлено за 10 камушков."}
    finally:
        db.close()


@app.post("/api/miniapp/family/respond")
async def miniapp_marriage_response(request: Request) -> dict[str, object]:
    body, user_id, chat_id = await _miniapp_payload(request)
    try:
        applicant_id = int(body.get("applicant_id", 0))
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="Не получилось определить приглашение.") from None
    if applicant_id <= 0 or applicant_id == user_id:
        raise HTTPException(status_code=400, detail="Неверное приглашение.")
    db = _miniapp_db()
    try:
        proposal = db.execute(
            "SELECT * FROM miniapp_marriage_requests WHERE chat_id=? AND applicant_id=? AND target_id=? "
            "AND status='pending' ORDER BY request_id DESC LIMIT 1",
            (chat_id, applicant_id, user_id),
        ).fetchone()
        if not proposal:
            raise HTTPException(status_code=404, detail="Приглашение уже закрыто.")
        accepted = body.get("accept") is True
        if accepted:
            relation = _miniapp_friendship(db, chat_id, applicant_id, user_id)
            if not relation or relation["status"] != "accepted":
                raise HTTPException(status_code=409, detail="Вы больше не друзья. Заявление нельзя принять.")
            if social_game._active_marriage(db, chat_id, applicant_id) or social_game._active_marriage(db, chat_id, user_id):
                raise HTTPException(status_code=409, detail="Один из вас уже состоит в семье.")
        today = game._today().isoformat()
        status = "accepted" if accepted else "declined"
        with db:
            db.execute(
                "UPDATE miniapp_marriage_requests SET status=?,responded_at=? WHERE request_id=? AND status='pending'",
                (status, int(time.time()), proposal["request_id"]),
            )
            if accepted:
                first, second = _miniapp_pair(applicant_id, user_id)
                db.execute(
                    "INSERT INTO marriages(chat_id,user_a,user_b,status,proposed_by,proposed_on,married_on,ended_on) "
                    "VALUES(?,?,?,'married',?,?,?,NULL) ON CONFLICT(chat_id,user_a,user_b) DO UPDATE SET "
                    "status='married',proposed_by=excluded.proposed_by,proposed_on=excluded.proposed_on,married_on=excluded.married_on,ended_on=NULL",
                    (chat_id, first, second, applicant_id, today, today),
                )
                db.execute(
                    "DELETE FROM marriage_weekly_rolls WHERE chat_id=? AND user_a=? AND user_b=?",
                    (chat_id, first, second),
                )
        if accepted:
            responder = _miniapp_cat_card(db, chat_id, user_id)
            await _miniapp_notify(
                db, applicant_id,
                f"💍🎉 {responder['owner_name']} принял(а) заявление! Вы теперь семья. Открой Котоуслуги → Моя семья.",
            )
        else:
            await _miniapp_notify(db, applicant_id, "💌 Твоё заявление в ЗАГС отклонили.")
        return {"ok": True, "accepted": accepted}
    finally:
        db.close()


@app.get("/")
@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


if __name__ == "__main__":
    port = int(os.getenv("SERVER_PORT", os.getenv("PORT", "8000")))
    uvicorn.run(app, host="0.0.0.0", port=port)
