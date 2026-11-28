"""HTTP entry point for BotHost; the Telegram long-polling worker runs beside it."""

import hashlib
import hmac
import json
import logging
import os
import re
import sqlite3
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import parse_qsl

import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse

import game
from bot import DB_PATH, TOKEN, main as run_bot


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


@app.get("/miniapp")
def miniapp_page() -> FileResponse:
    return FileResponse(APP_DIR / "miniapp.html")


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
        # The polling worker already performs schema setup at startup. Keep this
        # request read-only so opening the Mini App never runs migrations.
        db = sqlite3.connect(str(DB_PATH), timeout=10)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA query_only=ON")
        cat = game._current_cat(db, chat_id, user_id)
        if not cat:
            raise HTTPException(status_code=404, detail="В этой беседе у тебя пока нет котика.")
        message_count = int(db.execute(
            "SELECT COALESCE(SUM(message_count),0) FROM cat_days WHERE cat_id=?",
            (cat["cat_id"],),
        ).fetchone()[0])
        return {
            "name": cat["name"],
            "color": cat["color"],
            "personality": cat["personality"],
            "mood": int(cat["mood"]),
            "max_mood": game.MAX_MOOD,
            "fish": int(cat["fish"]),
            "stones": int(cat["stones"]),
            "message_count": message_count,
            "in_shelter": bool(cat["in_shelter"]),
            "appearance_seed": int(cat["cat_id"]),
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


@app.get("/")
@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


if __name__ == "__main__":
    port = int(os.getenv("SERVER_PORT", os.getenv("PORT", "8000")))
    uvicorn.run(app, host="0.0.0.0", port=port)
