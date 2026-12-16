"""Private web inbox with administrator and moderator accounts."""

from __future__ import annotations

import asyncio
import hmac
import io
import logging
import os
import re
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, quote

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from pydantic import BaseModel, Field

import storage
from game import init_game_storage, router as game_router


STATUS_VALUES = {"new", "in_progress", "waiting", "resolved", "archived"}
COOKIE_NAME = "vent_panel_session"
logger = logging.getLogger("vent_dashboard")
START_REMINDER_TEXT = (
    "Привет! Если тебе всё ещё нужна поддержка, команда ждёт тебя 🐾\n\n"
    "Чтобы написать нам, подпишись на два канала и нажми «Я подписался — проверить». "
    "Там выходят полезные материалы, а подписка помогает проекту расти.\n\n"
    "Если сейчас неудобно — возвращайся, когда будешь готов(а)."
)


class ReplyBody(BaseModel):
    text: str = Field(min_length=1, max_length=4000)


class StatusBody(BaseModel):
    status: str


class AssignBody(BaseModel):
    moderator_id: int | None


class BulkAssignBody(BaseModel):
    moderator_id: int
    count: int = Field(ge=1, le=500)


class SelectedAssignBody(BaseModel):
    moderator_id: int | None
    conversation_ids: list[int] = Field(min_length=1, max_length=500)


class SelectedStatusBody(BaseModel):
    status: str
    conversation_ids: list[int] = Field(min_length=1, max_length=500)


class ModeratorBody(BaseModel):
    username: str = Field(min_length=3, max_length=48)
    display_name: str = Field(min_length=1, max_length=80)
    password: str = Field(min_length=12, max_length=200)


class StartReminderBody(BaseModel):
    user_ids: list[int] = Field(min_length=1, max_length=500)
    message: str = Field(min_length=1, max_length=4096)
    send_now: bool = False
    scheduled_at: str | None = Field(default=None, max_length=64)
    include_subscription_buttons: bool = False


class CancelStartReminderBody(BaseModel):
    user_ids: list[int] = Field(min_length=1, max_length=500)


def reminder_keyboard(reminder_id: int | None = None) -> InlineKeyboardMarkup:
    rows = []
    for index, fallback_title in ((1, "канал 1"), (2, "канал 2")):
        url = os.getenv(f"CHANNEL_{index}_URL", "").strip()
        title = os.getenv(f"CHANNEL_{index}_TITLE", fallback_title).strip() or fallback_title
        if url:
            rows.append([InlineKeyboardButton(text=f"Подписаться: {title}", url=url)])
    callback_data = f"check_campaign_subscriptions:{reminder_id}" if reminder_id else "check_subscriptions"
    rows.append([InlineKeyboardButton(text="Я подписался — проверить", callback_data=callback_data)])
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def run_start_reminder_worker(bot: Bot) -> None:
    while True:
        for reminder in storage.claim_due_start_reminders():
            message_text = reminder["message"] or START_REMINDER_TEXT
            legacy_reminder = not reminder["message"]
            if legacy_reminder and not storage.start_reminder_eligible(reminder["user_id"]):
                storage.finish_start_reminder(reminder["id"], "skipped")
                continue
            try:
                sent = await bot.send_message(
                    chat_id=reminder["user_id"],
                    text=message_text,
                    reply_markup=reminder_keyboard(reminder["id"]) if (reminder["include_subscription_buttons"] or legacy_reminder) else None,
                )
            except Exception as exc:
                logger.warning("Не удалось отправить напоминание о старте (запись %s): %s", reminder["id"], exc)
                storage.finish_start_reminder(reminder["id"], "failed", str(exc))
            else:
                storage.finish_start_reminder(reminder["id"], "sent", telegram_message_id=sent.message_id)
                try:
                    storage.save_outreach_in_existing_conversation(
                        reminder["user_id"], message_text, sent.message_id, reminder["created_by"]
                    )
                except Exception as exc:
                    logger.warning("Не удалось сохранить исходящее сообщение в историю переписки: %s", exc)
        await asyncio.sleep(15)


def actor_for(request: Request) -> dict | None:
    token = request.cookies.get(COOKIE_NAME)
    return storage.get_panel_session(token) if token else None


def require_actor(request: Request) -> dict:
    actor = actor_for(request)
    if actor is None:
        raise HTTPException(status_code=401, detail="Войдите в панель")
    return actor


def require_admin(actor: dict) -> None:
    if actor["role"] != "admin":
        raise HTTPException(status_code=403, detail="Это действие доступно администратору")


def require_csrf(request: Request, actor: dict) -> None:
    supplied = request.headers.get("x-csrf-token", "")
    if not supplied or not hmac.compare_digest(supplied, actor["csrf_token"]):
        raise HTTPException(status_code=403, detail="Обновите страницу и повторите действие")


def accessible_conversation(conversation_id: int, actor: dict) -> dict:
    item = storage.get_conversation(conversation_id)
    if item is None or (actor["role"] == "moderator" and item["assigned_moderator_id"] != actor["id"]):
        raise HTTPException(status_code=404, detail="Обращение не найдено или не назначено вам")
    return item


def validated_date(value: str | None) -> str | None:
    if not value:
        return None
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        raise HTTPException(status_code=422, detail="Дата должна быть в формате ГГГГ-ММ-ДД")
    return value


def create_app(bot: Bot, dispatcher) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        storage.init_db()
        init_game_storage()
        app.state.bot = bot
        polling = asyncio.create_task(
            dispatcher.start_polling(
                bot,
                handle_signals=False,
                close_bot_session=False,
                allowed_updates=dispatcher.resolve_used_update_types(),
            )
        )
        reminder_worker = asyncio.create_task(run_start_reminder_worker(bot))
        try:
            yield
        finally:
            reminder_worker.cancel()
            await asyncio.gather(reminder_worker, return_exceptions=True)
            try:
                if not polling.done():
                    try:
                        await dispatcher.stop_polling()
                    except RuntimeError:
                        polling.cancel()
                await asyncio.gather(polling, return_exceptions=True)
            finally:
                await bot.session.close()

    app = FastAPI(title="Talkitouttome Inbox", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    app.include_router(game_router)

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; img-src 'self' data:; media-src 'self'; "
            "style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline' https://telegram.org; "
            "connect-src 'self'; frame-ancestors 'none'"
        )
        return response

    @app.get("/", response_class=HTMLResponse)
    async def index(request: Request):
        actor = actor_for(request)
        return HTMLResponse(INDEX_HTML if actor else LOGIN_HTML)

    @app.post("/login")
    async def login(request: Request):
        form = parse_qs((await request.body()).decode("utf-8", errors="replace"))
        username = form.get("username", [""])[0].strip()
        password = form.get("password", [""])[0]
        actor = storage.authenticate_panel_user(username, password)
        if actor is None:
            return HTMLResponse(LOGIN_HTML.replace("<!--ERROR-->", "<p class='error'>Неверный логин или пароль.</p>"), status_code=401)
        token, _ = storage.create_panel_session(actor["id"])
        response = RedirectResponse("/", status_code=303)
        forwarded = request.headers.get("x-forwarded-proto", "")
        secure = request.url.scheme == "https" or forwarded.split(",")[0].strip() == "https"
        response.set_cookie(COOKIE_NAME, token, httponly=True, secure=secure, samesite="strict", max_age=43200, path="/")
        return response

    @app.post("/api/logout")
    async def logout(request: Request):
        actor = require_actor(request)
        require_csrf(request, actor)
        token = request.cookies.get(COOKIE_NAME, "")
        storage.delete_panel_session(token)
        response = Response(status_code=204)
        response.delete_cookie(COOKIE_NAME, path="/")
        return response

    @app.get("/api/me")
    async def me(request: Request):
        actor = require_actor(request)
        return {"id": actor["id"], "username": actor["username"], "display_name": actor["display_name"],
                "role": actor["role"], "csrf_token": actor["csrf_token"]}

    @app.get("/api/stats")
    async def stats(request: Request, start: str | None = None, end: str | None = None):
        actor = require_actor(request)
        require_admin(actor)
        return storage.get_stats(validated_date(start), validated_date(end))

    @app.get("/api/support-report")
    async def support_report(request: Request):
        actor = require_actor(request)
        require_admin(actor)
        return storage.get_support_report()

    @app.get("/api/start-users")
    async def start_users(request: Request, q: str = "", segment: str = "all"):
        actor = require_actor(request)
        require_admin(actor)
        if segment not in {"all", "waiting", "verified", "messaged"}:
            raise HTTPException(status_code=422, detail="Неизвестная аудитория")
        return storage.list_started_users(q[:160].strip() or None, segment=segment)

    @app.get("/api/outreach-campaigns")
    async def outreach_campaigns(request: Request):
        actor = require_actor(request)
        require_admin(actor)
        return storage.list_outreach_campaigns()

    @app.get("/api/outreach-campaigns/{campaign_id}")
    async def outreach_campaign(campaign_id: int, request: Request):
        actor = require_actor(request)
        require_admin(actor)
        campaign = storage.get_outreach_campaign(campaign_id)
        if campaign is None:
            raise HTTPException(status_code=404, detail="Рассылка не найдена")
        return campaign

    @app.get("/api/notifications")
    async def notifications(request: Request):
        actor = require_actor(request)
        return storage.list_incoming_activity(
            moderator_id=actor["id"] if actor["role"] == "moderator" else None
        )

    @app.post("/api/start-users/messages")
    async def queue_start_messages(payload: StartReminderBody, request: Request):
        actor = require_actor(request)
        require_csrf(request, actor)
        require_admin(actor)
        text = payload.message.strip()
        if not text:
            raise HTTPException(status_code=422, detail="Напишите сообщение")
        if payload.send_now:
            selected_time = datetime.now(timezone.utc).replace(microsecond=0)
        else:
            if not payload.scheduled_at:
                raise HTTPException(status_code=422, detail="Укажите дату и время отправки")
            try:
                selected_time = datetime.fromisoformat(payload.scheduled_at.replace("Z", "+00:00"))
            except ValueError as exc:
                raise HTTPException(status_code=422, detail="Укажите дату и время отправки") from exc
            if selected_time.tzinfo is None:
                raise HTTPException(status_code=422, detail="Время должно включать часовой пояс")
            selected_time = selected_time.astimezone(timezone.utc).replace(microsecond=0)
            if selected_time <= datetime.now(timezone.utc) + timedelta(minutes=1):
                raise HTTPException(status_code=422, detail="Выберите время хотя бы на минуту позже текущего")
        result = storage.queue_start_messages(
            payload.user_ids,
            text,
            selected_time.isoformat(),
            actor["id"],
            payload.include_subscription_buttons,
        )
        return {"ok": True, **result}

    @app.delete("/api/start-users/reminders")
    async def cancel_start_reminders(payload: CancelStartReminderBody, request: Request):
        actor = require_actor(request)
        require_csrf(request, actor)
        require_admin(actor)
        cancelled = storage.cancel_start_reminders(payload.user_ids, actor["id"])
        return {"ok": True, "cancelled": cancelled}

    @app.delete("/api/start-users/{user_id}")
    async def delete_started_user(user_id: int, request: Request):
        actor = require_actor(request)
        require_csrf(request, actor)
        require_admin(actor)
        if not storage.delete_user_data(user_id, actor["id"]):
            raise HTTPException(status_code=404, detail="Пользователь не найден")
        return {"ok": True}

    @app.get("/api/conversations")
    async def conversations(request: Request, status_filter: str = "all", q: str = ""):
        actor = require_actor(request)
        if status_filter not in STATUS_VALUES | {"all"}:
            raise HTTPException(status_code=422, detail="Неизвестный статус обращения")
        items = storage.list_conversations(
            status_filter=status_filter,
            query=q[:160].strip() or None,
            moderator_id=actor["id"] if actor["role"] == "moderator" else None,
            include_all=actor["role"] == "admin",
        )
        for item in items:
            item.pop("user_id", None)
        return items

    @app.get("/api/conversations/{conversation_id}")
    async def conversation(conversation_id: int, request: Request):
        actor = require_actor(request)
        item = accessible_conversation(conversation_id, actor)
        storage.mark_conversation_read(conversation_id)
        messages = []
        for row in storage.get_messages(conversation_id):
            messages.append({
                "id": row["id"], "direction": row["direction"], "message_type": row["message_type"],
                "body": row["body"], "file_name": row["file_name"], "mime_type": row["mime_type"],
                "has_file": bool(row["file_id"]), "created_at": row["created_at"],
                "sender_id": row["sender_id"], "sender_name": row["sender_name"], "sender_role": row["sender_role"],
                "deleted_at": row["deleted_at"], "telegram_deleted": bool(row["telegram_deleted"]),
                "delete_error": row["delete_error"],
            })
        item.pop("user_id", None)
        return {"conversation": item, "messages": messages}

    @app.delete("/api/conversations/{conversation_id}/user")
    async def delete_conversation_user(conversation_id: int, request: Request):
        actor = require_actor(request)
        require_csrf(request, actor)
        require_admin(actor)
        item = storage.get_conversation(conversation_id)
        if item is None:
            raise HTTPException(status_code=404, detail="Обращение не найдено")
        if not storage.delete_user_data(item["user_id"], actor["id"]):
            raise HTTPException(status_code=404, detail="Пользователь не найден")
        return {"ok": True}

    @app.post("/api/conversations/{conversation_id}/reply")
    async def reply(conversation_id: int, payload: ReplyBody, request: Request):
        actor = require_actor(request)
        require_csrf(request, actor)
        item = accessible_conversation(conversation_id, actor)
        text = payload.text.strip()
        if not text:
            raise HTTPException(status_code=422, detail="Напишите текст ответа")
        try:
            sent = await request.app.state.bot.send_message(chat_id=item["user_id"], text=text)
        except TelegramAPIError as exc:
            raise HTTPException(status_code=502, detail="Telegram не принял ответ. Возможно, пользователь заблокировал бота.") from exc
        storage.save_message(
            user_id=item["user_id"], direction="out", message_type="text", body=text,
            telegram_message_id=sent.message_id, conversation_id=conversation_id, sender_id=actor["id"],
        )
        storage.audit(actor["id"], "reply", f"sent message {sent.message_id}", conversation_id)
        return {"ok": True}

    @app.post("/api/conversations/{conversation_id}/status")
    async def set_status(conversation_id: int, payload: StatusBody, request: Request):
        actor = require_actor(request)
        require_csrf(request, actor)
        accessible_conversation(conversation_id, actor)
        if payload.status not in STATUS_VALUES:
            raise HTTPException(status_code=422, detail="Неизвестный статус")
        feedback = storage.mark_status(conversation_id, payload.status, actor["id"])
        feedback_sent = False
        if feedback:
            try:
                await request.app.state.bot.send_message(
                    chat_id=feedback["user_id"],
                    text="Как ты сейчас? Стало ли немного легче после разговора?",
                    reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                        [InlineKeyboardButton(text="Да", callback_data=f"feedback_relief:{conversation_id}:yes"),
                         InlineKeyboardButton(text="Немного", callback_data=f"feedback_relief:{conversation_id}:a_little")],
                        [InlineKeyboardButton(text="Пока нет", callback_data=f"feedback_relief:{conversation_id}:not_yet"),
                         InlineKeyboardButton(text="Пропустить", callback_data=f"feedback_relief:{conversation_id}:skip")],
                    ]),
                )
                feedback_sent = True
            except TelegramAPIError as exc:
                logger.warning("Не удалось отправить вопрос об оценке обращения %s: %s", conversation_id, exc)
        return {"ok": True, "feedback_sent": feedback_sent}

    @app.post("/api/conversations/{conversation_id}/assign")
    async def assign(conversation_id: int, payload: AssignBody, request: Request):
        actor = require_actor(request)
        require_csrf(request, actor)
        require_admin(actor)
        accessible_conversation(conversation_id, actor)
        if not storage.assign_conversation(conversation_id, payload.moderator_id, actor["id"]):
            raise HTTPException(status_code=422, detail="Не удалось назначить обращение. Проверьте профиль модератора.")
        return {"ok": True}

    @app.post("/api/assign/selected")
    async def assign_selected(payload: SelectedAssignBody, request: Request):
        actor = require_actor(request)
        require_csrf(request, actor)
        require_admin(actor)
        count = storage.assign_conversations(payload.conversation_ids, payload.moderator_id, actor["id"])
        return {"ok": True, "assigned": count}

    @app.post("/api/status/selected")
    async def status_selected(payload: SelectedStatusBody, request: Request):
        actor = require_actor(request)
        require_csrf(request, actor)
        require_admin(actor)
        if payload.status not in STATUS_VALUES:
            raise HTTPException(status_code=422, detail="Неизвестный статус")
        count = storage.mark_conversations_status(payload.conversation_ids, payload.status, actor["id"])
        return {"ok": True, "updated": count}

    @app.post("/api/assign/oldest")
    async def assign_oldest(payload: BulkAssignBody, request: Request):
        actor = require_actor(request)
        require_csrf(request, actor)
        require_admin(actor)
        count = storage.assign_oldest_unassigned(payload.count, payload.moderator_id, actor["id"])
        return {"ok": True, "assigned": count}

    @app.get("/api/moderators")
    async def moderators(request: Request):
        actor = require_actor(request)
        require_admin(actor)
        return storage.list_moderators()

    @app.post("/api/moderators")
    async def create_moderator(payload: ModeratorBody, request: Request):
        actor = require_actor(request)
        require_csrf(request, actor)
        require_admin(actor)
        username = payload.username.strip().lower()
        display_name = payload.display_name.strip()
        if not re.fullmatch(r"[a-z0-9_.-]{3,48}", username):
            raise HTTPException(status_code=422, detail="Логин: латинские буквы, цифры, точка, дефис или подчёркивание")
        if len(display_name) < 1:
            raise HTTPException(status_code=422, detail="Укажите имя модератора")
        try:
            new_id = storage.create_moderator(username, display_name, payload.password)
        except Exception as exc:
            if "UNIQUE" in str(exc).upper():
                raise HTTPException(status_code=409, detail="Такой логин уже существует") from exc
            raise
        storage.audit(actor["id"], "moderator_created", username)
        return {"ok": True, "id": new_id}

    @app.post("/api/moderators/{moderator_id}/active")
    async def change_moderator(moderator_id: int, request: Request, active: bool):
        actor = require_actor(request)
        require_csrf(request, actor)
        require_admin(actor)
        if moderator_id == actor["id"]:
            raise HTTPException(status_code=422, detail="Нельзя изменить собственный профиль этим действием")
        storage.set_moderator_active(moderator_id, active, actor["id"])
        return {"ok": True}

    @app.delete("/api/messages/{message_id}")
    async def delete_message(message_id: int, request: Request):
        actor = require_actor(request)
        require_csrf(request, actor)
        row = storage.get_message(message_id)
        if row is None:
            raise HTTPException(status_code=404, detail="Сообщение не найдено")
        accessible_conversation(row["conversation_id"], actor)
        if actor["role"] != "admin" and not (row["direction"] == "out" and row["sender_id"] == actor["id"]):
            raise HTTPException(status_code=403, detail="Модератор может удалить только свой ответ")
        if not row["telegram_message_id"]:
            raise HTTPException(status_code=409, detail="У Telegram нет идентификатора этого сообщения, его нельзя удалить оттуда")
        try:
            await request.app.state.bot.delete_message(chat_id=row["user_id"], message_id=row["telegram_message_id"])
        except TelegramAPIError as exc:
            error = str(exc)[:500]
            storage.mark_message_deleted(message_id, actor["id"], False, error)
            return {"ok": False, "telegram_deleted": False,
                    "detail": "Telegram не удалил сообщение. Обычно это происходит, когда прошло больше 48 часов. Оно осталось в Telegram; запись об ошибке сохранена."}
        storage.mark_message_deleted(message_id, actor["id"], True)
        return {"ok": True, "telegram_deleted": True}

    @app.get("/api/media/{message_id}")
    async def media(message_id: int, request: Request):
        actor = require_actor(request)
        item = storage.get_message_file(message_id)
        if item is None:
            raise HTTPException(status_code=404, detail="Файл не найден")
        accessible_conversation(item["conversation_id"], actor)
        message_row = storage.get_message(message_id)
        if message_row and message_row["deleted_at"]:
            raise HTTPException(status_code=404, detail="Сообщение удалено")
        try:
            telegram_file = await request.app.state.bot.get_file(item["file_id"])
            if not telegram_file.file_path:
                raise HTTPException(status_code=404, detail="Telegram не нашёл файл")
            stream = io.BytesIO()
            await request.app.state.bot.download_file(telegram_file.file_path, destination=stream)
        except TelegramAPIError as exc:
            raise HTTPException(status_code=502, detail="Не удалось загрузить файл из Telegram") from exc
        mime = item["mime_type"] or "application/octet-stream"
        if not re.fullmatch(r"[A-Za-z0-9!#$&^_.+-]+/[A-Za-z0-9!#$&^_.+-]+", mime):
            mime = "application/octet-stream"
        safe_inline = {"image/jpeg", "image/png", "image/gif", "image/webp", "audio/ogg", "audio/mpeg",
                       "audio/mp4", "audio/wav", "audio/x-wav", "video/mp4", "video/webm", "video/quicktime"}
        disposition = "inline" if mime.lower() in safe_inline else "attachment"
        safe_name = re.sub(r"[^A-Za-z0-9._ -]", "_", item["file_name"] or "telegram-file").strip(" .") or "telegram-file"
        headers = {"Content-Disposition": f"{disposition}; filename*=UTF-8''{quote(safe_name)}"}
        return Response(content=stream.getvalue(), media_type=mime, headers=headers)

    return app


LOGIN_HTML = r'''<!doctype html><html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Вход · Talkitouttome</title><style>
*{box-sizing:border-box}body{margin:0;min-height:100vh;display:grid;place-items:center;background:#f3f5f9;color:#172033;font:16px system-ui,-apple-system,"Segoe UI",sans-serif}.card{width:min(420px,calc(100% - 32px));background:white;border:1px solid #e1e5ed;border-radius:16px;padding:28px;box-shadow:0 12px 36px #15244312}h1{font-size:22px;margin:0 0 8px}.muted{color:#778198;margin:0 0 22px;font-size:14px}label{display:block;font-size:13px;font-weight:600;margin:14px 0 6px}input{width:100%;border:1px solid #dce1eb;border-radius:9px;padding:12px;font:inherit}button{margin-top:20px;width:100%;border:0;border-radius:9px;background:#625bd7;color:white;padding:12px;font-weight:700;font-size:15px;cursor:pointer}.error{color:#a32929;background:#fff0f0;padding:10px;border-radius:8px}</style></head><body><form class="card" method="post" action="/login"><h1>Закрытая панель</h1><p class="muted">Войдите по данным администратора или модератора.</p><!--ERROR--><label for="username">Логин</label><input id="username" name="username" autocomplete="username" required><label for="password">Пароль</label><input id="password" name="password" type="password" autocomplete="current-password" required><button>Войти</button></form></body></html>'''


INDEX_HTML = r'''<!doctype html><html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Обращения · Talkitouttome</title><style>
:root{font-family:Inter,-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;color:#172033;background:#f3f5f9;font-synthesis:none}*{box-sizing:border-box}body{margin:0}.wrap{max-width:1540px;margin:auto;padding:22px}header{display:flex;align-items:center;justify-content:space-between;gap:14px;margin-bottom:16px}h1{font-size:22px;margin:0}.muted,small{color:#778198}.headright{display:flex;align-items:center;gap:12px}.button,button,select,input,textarea{font:inherit}.button,button{cursor:pointer}.btn{border:1px solid #d8deea;background:white;border-radius:9px;padding:9px 13px;color:#38435a}.primary{border:0;background:#625bd7;color:white}.danger{color:#a32929;border-color:#efcaca}.tabs{display:flex;gap:8px;flex-wrap:wrap;margin-bottom:16px}.tab{border:1px solid #d8deea;background:white;border-radius:9px;padding:10px 15px;color:#455068}.tab.active{background:#625bd7;color:white;border-color:#625bd7}.panel{display:none}.panel.active{display:block}.stats{display:grid;grid-template-columns:repeat(auto-fit,minmax(145px,1fr));gap:11px;margin-bottom:14px}.card,.box{background:white;border:1px solid #e1e5ed;border-radius:13px;box-shadow:0 2px 9px #15244308}.card{padding:14px}.card label{display:block;font-size:12px;color:#778198;margin-bottom:7px}.card strong{font-size:24px}.hint{font-size:12px;color:#778198}.toolbar{display:flex;gap:8px;align-items:center;flex-wrap:wrap;padding:12px;background:white;border:1px solid #e1e5ed;border-radius:13px 13px 0 0}.toolbar input,.toolbar select,.field input,.field select,.field textarea{border:1px solid #dce1eb;border-radius:8px;padding:9px 10px;background:white}.search{flex:1;min-width:190px}.bulk{display:flex;gap:8px;align-items:center}.bulk input{width:80px}.layout{display:grid;grid-template-columns:minmax(310px,410px) minmax(0,1fr);gap:14px;min-height:590px}.box{overflow:hidden;display:flex;flex-direction:column}.box-title{padding:14px 16px;border-bottom:1px solid #edf0f5;font-weight:650;display:flex;justify-content:space-between;gap:12px;align-items:center}.list{overflow:auto;max-height:68vh}.item{padding:12px 14px;border:0;border-bottom:1px solid #f0f2f6;background:white;width:100%;text-align:left;cursor:pointer;color:inherit;display:block}.item:hover,.item.active{background:#f1f5ff}.itemtop{display:flex;align-items:center;gap:8px}.pick{margin:0 2px 0 0}.ticket{font-weight:700}.time{font-size:11px;color:#8790a2;margin-left:auto;white-space:nowrap}.preview{display:block;font-size:13px;color:#778198;margin-top:6px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.badge{display:inline-block;font-size:11px;background:#e9efff;color:#4859bd;padding:2px 7px;border-radius:10px;margin:5px 4px 0 0}.badge.new{background:#fff0dc;color:#9a5b00}.badge.waiting{background:#e6f6ef;color:#16794a}.badge.closed{background:#eeeef2;color:#667085}.unread{background:#ffe5e5;color:#aa3030}.empty{margin:auto;color:#8b94a5;text-align:center;padding:24px}.case-actions{display:flex;gap:8px;flex-wrap:wrap;padding:10px 14px;border-bottom:1px solid #edf0f5}.case-actions select{border:1px solid #dce1eb;border-radius:8px;padding:8px;max-width:210px}.messages{flex:1;overflow:auto;padding:18px;display:flex;flex-direction:column;gap:11px;min-height:350px}.bubble{max-width:min(82%,760px);padding:10px 12px;border-radius:13px;background:#f0f2f6;align-self:flex-start;white-space:pre-wrap;overflow-wrap:anywhere;line-height:1.45}.bubble.out{align-self:flex-end;background:#e8efff}.bubble time{display:block;font-size:10px;color:#818a9c;margin-top:6px}.kind,.sender{display:block;font-size:11px;color:#738098;margin-bottom:5px}.attachment{display:block;margin-top:8px;max-width:100%;color:#4859bd}.attachment img{display:block;max-width:min(100%,420px);max-height:420px;border-radius:8px}.attachment video{max-width:100%;max-height:400px}.attachment audio{max-width:100%}.deleted{opacity:.75;font-style:italic}.delete-msg{border:0;background:transparent;color:#a32929;font-size:11px;padding:4px 0 0;text-decoration:underline}.composer{padding:12px;border-top:1px solid #edf0f5;display:flex;gap:9px}.composer textarea{resize:vertical;min-height:46px;max-height:150px;flex:1;border:1px solid #dce1eb;border-radius:10px;padding:10px;outline-color:#6878db}.composer button:disabled{opacity:.55;cursor:wait}.notice{font-size:12px;color:#78839a;min-height:19px;padding:0 14px 9px}.content{padding:16px}.filters{display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:14px}.filters input{border:1px solid #dce1eb;border-radius:8px;padding:8px}.tablewrap{overflow:auto}.data{border-collapse:collapse;width:100%;background:white;border:1px solid #e1e5ed;border-radius:12px;overflow:hidden}.data th,.data td{text-align:left;padding:10px 12px;border-bottom:1px solid #edf0f5;font-size:13px}.data th{color:#68738a;background:#fafbfc}.mods-grid{display:grid;grid-template-columns:minmax(270px,400px) 1fr;gap:16px}.formcard{padding:16px;background:white;border:1px solid #e1e5ed;border-radius:12px}.formcard h3{margin:0 0 14px;font-size:16px}.field{display:grid;gap:6px;margin:10px 0}.field label{font-size:12px;color:#68738a}.field input{width:100%}.modrow{display:flex;justify-content:space-between;align-items:center;gap:10px;border-bottom:1px solid #edf0f5;padding:12px 0}.chart{overflow:auto}.note{margin:12px 0;color:#778198;font-size:12px}.status-label{font-size:12px;color:#778198}@media(max-width:900px){.wrap{padding:12px}.stats{grid-template-columns:repeat(2,1fr)}.layout{grid-template-columns:1fr}.list{max-height:35vh}.box{min-height:290px}.mods-grid{grid-template-columns:1fr}}@media(max-width:520px){.stats{grid-template-columns:repeat(2,minmax(0,1fr))}.headright{gap:5px}.userline{display:none}.bubble{max-width:94%}.bulk{width:100%}}
</style></head><body><main class="wrap">
<header><div><h1>Обращения</h1><small>Talkitouttome · закрытая панель</small></div><div class="headright"><span class="userline muted" id="whoami"></span><button class="btn" id="logout">Выйти</button></div></header>
<nav class="tabs"><button class="tab active" data-tab="inbox">Переписки</button><button class="tab" data-tab="stats" id="stats-tab">Статистика</button><button class="tab" data-tab="moderators" id="mods-tab">Модераторы</button></nav>
<section id="inbox" class="panel active">
  <div class="toolbar"><input id="search" class="search" placeholder="Поиск по номеру, имени и тексту переписки…"><select id="status-filter"><option value="all">Все статусы</option><option value="new">Новые</option><option value="in_progress">В работе</option><option value="waiting">Ждём ответа</option><option value="resolved">Решённые</option><option value="archived">Архив</option></select><button class="btn" id="refresh">Обновить</button><div class="bulk admin-only"><select id="bulk-moderator"><option value="">Выберите модератора…</option></select><button class="btn primary" id="assign-selected">Назначить выбранные</button><button class="btn danger" id="unassign-selected">Снять назначения</button><select id="bulk-status"><option value="">Новый статус…</option><option value="new">Новое</option><option value="in_progress">В работе</option><option value="waiting">Ждём ответа</option><option value="resolved">Решено / Готово</option><option value="archived">Архив</option></select><button class="btn" id="set-status-selected">Сменить статус</button><input id="bulk-count" type="number" min="1" max="500" value="5" title="Количество новых обращений"><button class="btn" id="assign-oldest">Раздать N новых</button></div></div>
  <div class="layout"><div class="box"><div class="box-title"><span>Список обращений</span><span class="muted" id="case-count"></span></div><div class="list" id="list"><div class="empty">Загрузка…</div></div></div>
  <div class="box"><div class="box-title"><span id="conversation-title">Выберите обращение</span><span class="status-label" id="case-meta"></span></div><div class="case-actions" id="case-actions" hidden><select id="case-status"><option value="new">Новое</option><option value="in_progress">В работе</option><option value="waiting">Ждём ответа</option><option value="resolved">Решено</option><option value="archived">Архив</option></select><button class="btn" id="save-status">Сохранить статус</button><span class="admin-only"><select id="case-moderator"><option value="">Без назначения</option></select><button class="btn" id="save-assignment">Назначить</button></span><button class="btn danger admin-only" id="delete-case-user" type="button">Удалить пользователя из базы</button></div><div class="messages" id="messages"><div class="empty">Выберите обращение слева, чтобы прочитать переписку</div></div><div class="notice" id="notice"></div><form class="composer" id="reply-form"><textarea id="reply-text" maxlength="4000" placeholder="Напишите ответ…" disabled></textarea><button class="btn primary" id="send" disabled>Ответить</button></form></div></div>
</section>
<section id="stats" class="panel"><div class="filters"><label>С даты <input id="date-start" type="date"></label><label>По дату <input id="date-end" type="date"></label><button class="btn primary" id="apply-dates">Показать</button></div><div class="stats"><div class="card"><label>Начали бота</label><strong id="started">—</strong></div><div class="card"><label>Подписку подтвердили</label><strong id="verified">—</strong><div class="hint" id="verified-rate"></div></div><div class="card"><label>Написали сообщение</label><strong id="messaged">—</strong><div class="hint" id="messaged-rate"></div></div><div class="card"><label>Обращения</label><strong id="case-total">—</strong></div><div class="card"><label>Повторные обращения</label><strong id="return-total">—</strong></div><div class="card"><label>Входящие сообщения</label><strong id="received">—</strong></div><div class="card"><label>Ответы команды</label><strong id="replied">—</strong></div></div><div class="card" style="margin-bottom:12px"><b>Текущие статусы обращений</b><div id="status-totals" class="note">—</div><div><b>Источники переходов</b><div id="sources" class="note">—</div></div></div><div class="card chart" style="margin-bottom:12px"><b>По дням за выбранный период</b><div class="tablewrap" id="daily"></div></div><div class="card chart"><b>Назначения и ответы по модераторам за выбранный период</b><div class="tablewrap" id="moderator-stats"></div></div><p class="note">Статистика считает запуски бота, подтверждение подписки при нажатии кнопки, обращения и сообщения. Число подписчиков самих каналов здесь не считается.</p></section>
<section id="moderators" class="panel"><div class="mods-grid"><form id="moderator-form" class="formcard"><h3>Создать профиль модератора</h3><div class="field"><label for="mod-username">Логин для входа</label><input id="mod-username" required minlength="3" maxlength="48" autocomplete="off" placeholder="Например, moderator1"></div><div class="field"><label for="mod-name">Имя в панели</label><input id="mod-name" required maxlength="80" placeholder="Например, Анна"></div><div class="field"><label for="mod-password">Временный пароль (не менее 12 символов)</label><input id="mod-password" required minlength="12" type="password" autocomplete="new-password"></div><button class="btn primary">Создать профиль</button><p class="note">Передайте логин и пароль только этому модератору. Он увидит только назначенные ему обращения. Пароль после создания не показывается.</p></form><div class="formcard"><h3>Доступ и нагрузка</h3><div id="moderator-list">Загрузка…</div><p class="note">Кнопка «Отключить» сразу завершит активные сеансы и снимет назначения. Назначенные обращения снова попадут в общий список.</p></div></div></section>
</main><script>
const $=id=>document.getElementById(id);let actor=null,csrf='',selected=null,conversations=[],moderators=[],currentCase=null;const statusText={new:'Новое',in_progress:'В работе',waiting:'Ждём ответа',resolved:'Решено',archived:'Архив'};
const fmt=v=>{if(!v)return '';const d=new Date(v);return isNaN(d)?'':d.toLocaleString('ru-RU',{day:'2-digit',month:'2-digit',hour:'2-digit',minute:'2-digit'})};
async function api(path,options={}){const headers={...(options.headers||{})};if(options.body&&!(options.body instanceof FormData))headers['Content-Type']='application/json';if(options.method&&options.method!=='GET'&&csrf)headers['X-CSRF-Token']=csrf;const response=await fetch(path,{...options,headers});if(response.status===204)return {};if(!response.ok){let msg='Не удалось выполнить запрос';try{msg=(await response.json()).detail||msg}catch{}throw new Error(msg)}return response.json()}
function labelFor(t){return ({photo:'Фото',voice:'Голосовое',audio:'Аудио',video:'Видео',video_note:'Видеосообщение',document:'Файл',animation:'Анимация',sticker:'Стикер',location:'Геопозиция',contact:'Контакт'})[t]||t||'Сообщение'}
function adminOnly(){document.querySelectorAll('.admin-only').forEach(x=>x.style.display=actor.role==='admin'?'':'none');$('stats-tab').style.display=actor.role==='admin'?'':'none';$('mods-tab').style.display=actor.role==='admin'?'':'none'}
function queryPath(){const p=new URLSearchParams();p.set('status_filter',$('status-filter').value);p.set('q',$('search').value.trim());return '/api/conversations?'+p.toString()}
function renderList(){const root=$('list');root.replaceChildren();$('case-count').textContent=conversations.length?String(conversations.length):'';if(!conversations.length){root.innerHTML='<div class="empty">По этому фильтру обращений нет</div>';return}for(const c of conversations){const row=document.createElement('div');row.className='item'+(selected===c.conversation_id?' active':'');const top=document.createElement('div');top.className='itemtop';if(actor.role==='admin'){const check=document.createElement('input');check.type='checkbox';check.className='pick case-pick';check.value=c.conversation_id;check.setAttribute('aria-label','Выбрать обращение');check.onclick=e=>e.stopPropagation();top.append(check)}const title=document.createElement('span');title.className='ticket';title.textContent=(c.preferred_name||'Без имени')+' · #'+c.ticket_code;const time=document.createElement('span');time.className='time';time.textContent=fmt(c.last_message_at||c.created_at);top.append(title,time);const preview=document.createElement('span');preview.className='preview';preview.textContent=c.last_body||labelFor(c.last_message_type);row.append(top,preview);const badges=document.createElement('span');const st=document.createElement('span');st.className='badge '+(c.status==='new'?'new':(['resolved','archived'].includes(c.status)?'closed':c.status==='waiting'?'waiting':''));st.textContent=statusText[c.status]||c.status;badges.append(st);if(c.is_returning){const r=document.createElement('span');r.className='badge';r.textContent='Повторное обращение';badges.append(r)}if(c.unread_count){const u=document.createElement('span');u.className='badge unread';u.textContent='Новых: '+c.unread_count;badges.append(u)}if(c.moderator_name){const m=document.createElement('span');m.className='badge';m.textContent='Модератор: '+c.moderator_name;badges.append(m)}row.append(badges);row.onclick=()=>openConversation(c.conversation_id);root.append(row)}}
function addAttachment(root,m){if(!m.has_file)return;const a=document.createElement('a');a.className='attachment';a.href='/api/media/'+m.id;a.target='_blank';a.rel='noopener';a.textContent=m.file_name||'Открыть вложение';const mime=(m.mime_type||'').toLowerCase();if(['image/jpeg','image/png','image/gif','image/webp'].includes(mime)){const img=document.createElement('img');img.src=a.href;img.alt=m.file_name||'Изображение';a.replaceChildren(img)}else if(['audio/ogg','audio/mpeg','audio/mp4','audio/wav','audio/x-wav'].includes(mime)){const player=document.createElement('audio');player.controls=true;player.src=a.href;a.replaceChildren(player)}else if(['video/mp4','video/webm','video/quicktime'].includes(mime)){const player=document.createElement('video');player.controls=true;player.src=a.href;a.replaceChildren(player)}root.append(a)}
function renderMessages(data){currentCase=data.conversation;const c=currentCase;$('conversation-title').textContent=(c.preferred_name||'Без имени')+' · #'+c.ticket_code+ (c.is_returning?' · повторное обращение':'');$('case-meta').textContent=statusText[c.status]||'';$('case-actions').hidden=false;$('case-status').value=c.status;$('case-status').disabled=false;$('case-moderator').value=c.assigned_moderator_id||'';$('save-assignment').disabled=actor.role!=='admin';$('case-moderator').disabled=actor.role!=='admin';$('reply-text').disabled=false;$('send').disabled=false;const root=$('messages'),nearBottom=root.scrollHeight-root.scrollTop-root.clientHeight<90;root.replaceChildren();for(const m of data.messages){const bubble=document.createElement('div');bubble.className='bubble '+(m.direction==='out'?'out':'in')+(m.deleted_at?' deleted':'');if(m.direction==='out'){const who=document.createElement('span');who.className='sender';who.textContent='Ответ'+(m.sender_name?' · '+m.sender_name:'');bubble.append(who)}if(m.deleted_at){const deleted=document.createElement('div');deleted.textContent=m.telegram_deleted?'Удалено в Telegram у пользователя.':'Удаление не подтверждено; сообщение осталось в Telegram.';bubble.append(deleted);if(actor.role==='admin'&&m.body){const copy=document.createElement('div');copy.textContent='Копия для администратора: '+m.body;bubble.append(copy)}}else{if(m.message_type!=='text'){const kind=document.createElement('span');kind.className='kind';kind.textContent=labelFor(m.message_type);bubble.append(kind)}if(m.body){const body=document.createElement('div');body.textContent=m.body;bubble.append(body)}addAttachment(bubble,m)}if(m.delete_error&&!m.deleted_at){const er=document.createElement('small');er.textContent='Удаление из Telegram не удалось: '+m.delete_error;bubble.append(er)}const time=document.createElement('time');time.textContent=fmt(m.created_at);bubble.append(time);if(!m.deleted_at&&(actor.role==='admin'||(m.direction==='out'&&m.sender_id===actor.id))){const del=document.createElement('button');del.className='delete-msg';del.textContent='Удалить в Telegram';del.onclick=()=>deleteMessage(m.id);bubble.append(del)}root.append(bubble)}if(!data.messages.length)root.innerHTML='<div class="empty">Пока нет сообщений</div>';if(nearBottom)root.scrollTop=root.scrollHeight}
async function loadList(){conversations=await api(queryPath());renderList()}
async function openConversation(id){selected=id;$('notice').textContent='';renderList();$('reply-text').disabled=true;$('send').disabled=true;try{const data=await api('/api/conversations/'+id);renderMessages(data);await loadList()}catch(e){$('notice').textContent=e.message}}
async function refreshAll(){try{await loadList();if(selected!==null&&conversations.some(c=>c.conversation_id===selected)){const data=await api('/api/conversations/'+selected);renderMessages(data)}else if(selected!==null){selected=null;$('conversation-title').textContent='Выберите обращение';$('case-meta').textContent='';$('case-actions').hidden=true;$('messages').innerHTML='<div class="empty">Обращение больше не отображается</div>'}}catch(e){$('notice').textContent=e.message}}
async function loadModerators(){if(actor.role!=='admin')return;moderators=await api('/api/moderators');for(const id of ['bulk-moderator','case-moderator']){const sel=$(id),old=sel.value;sel.replaceChildren();const first=document.createElement('option');first.value='';first.textContent=id==='case-moderator'?'Без назначения':'Модератор…';sel.append(first);for(const m of moderators.filter(x=>x.active)){const op=document.createElement('option');op.value=m.id;op.textContent=m.display_name+' · '+m.active_cases+' активных';sel.append(op)}if([...sel.options].some(o=>o.value===old))sel.value=old}const root=$('moderator-list');root.replaceChildren();if(!moderators.length){root.textContent='Профилей модераторов пока нет.';return}for(const m of moderators){const row=document.createElement('div');row.className='modrow';const info=document.createElement('div');const name=document.createElement('b');name.textContent=m.display_name;const detail=document.createElement('div');detail.className='hint';detail.textContent='@'+m.username+' · '+m.active_cases+' активных обращений · '+(m.active?'доступ включён':'доступ выключен');info.append(name,detail);const button=document.createElement('button');button.className='btn '+(m.active?'danger':'');button.textContent=m.active?'Отключить':'Включить';button.onclick=()=>changeModerator(m.id,!m.active);row.append(info,button);root.append(row)}}
async function changeModerator(id,active){if(!confirm(active?'Включить доступ этому модератору?':'Отключить модератора? Его сеансы завершатся, обращения вернутся в общий список.'))return;try{await api('/api/moderators/'+id+'/active?active='+active,{method:'POST',body:'{}'});await loadModerators();await refreshAll()}catch(e){alert(e.message)}}
async function deleteMessage(id){if(!confirm('Попробовать удалить это сообщение из Telegram у пользователя и скрыть его в панели? Telegram обычно разрешает удалять сообщения только в течение 48 часов.'))return;try{const r=await api('/api/messages/'+id,{method:'DELETE'});$('notice').textContent=r.ok?'Удалено из Telegram у пользователя.':r.detail;await openConversation(selected)}catch(e){$('notice').textContent=e.message}}
async function deleteUserRecords(userId, ticketCode, endpoint){if(!confirm('Удалить пользователя '+(ticketCode?'#'+ticketCode:'')+' из базы? Его профиль, все обращения, сообщения и данные рассылок исчезнут из панели и статистики. Это действие нельзя отменить. История сообщений в Telegram-чате у самого человека останется.'))return;try{await api(endpoint,{method:'DELETE'});$('notice').textContent='Данные пользователя удалены из базы и статистики. Чтобы пройти проверку заново, отправь боту /start.';if(endpoint.includes('/conversations/')){selected=null;currentCase=null;$('conversation-title').textContent='Выберите обращение';$('case-meta').textContent='';$('case-actions').hidden=true;$('messages').innerHTML='<div class="empty">Данные пользователя удалены</div>';$('reply-text').value='';$('reply-text').disabled=true;$('send').disabled=true;await loadList()}else{await loadStartUsers();if(!$('campaign-detail').hidden){$('campaign-detail').hidden=true;await loadOutreachCampaigns()}}}catch(e){$('notice').textContent=e.message}}
async function loadStats(){const start=$('date-start').value,end=$('date-end').value,p=new URLSearchParams();if(start)p.set('start',start);if(end)p.set('end',end);const d=await api('/api/stats?'+p.toString());$('started').textContent=d.started;$('verified').textContent=d.verified;$('messaged').textContent=d.messaged;$('case-total').textContent=d.cases;$('return-total').textContent=d.returning_cases;$('received').textContent=d.received;$('replied').textContent=d.replied;$('verified-rate').textContent=d.started?Math.round(d.verified*100/d.started)+'% от запусков':'';$('messaged-rate').textContent=d.verified?Math.round(d.messaged*100/d.verified)+'% от подтвердивших':'';const labels={new:'Новые',in_progress:'В работе',waiting:'Ждём ответа',resolved:'Решено',archived:'В архиве'};$('status-totals').textContent=Object.entries(labels).map(([key,label])=>label+': '+(d.statuses[key]||0)).join(' · ');$('sources').textContent=d.sources.length?d.sources.map(x=>`${x.source} — ${x.users}`).join(' · '):'За этот период переходов нет';const table=document.createElement('table');table.className='data';const head=document.createElement('thead');head.innerHTML='<tr><th>Дата</th><th>Запуски</th><th>Подписка</th><th>Обращения</th><th>Входящие</th><th>Ответы</th></tr>';table.append(head);const body=document.createElement('tbody');for(const day of d.daily){const tr=document.createElement('tr');for(const val of [day.day,day.starts,day.verified,day.cases,day.incoming,day.outgoing]){const td=document.createElement('td');td.textContent=val;tr.append(td)}body.append(tr)}table.append(body);$('daily').replaceChildren(table);const mt=document.createElement('table');mt.className='data';const mh=document.createElement('thead');mh.innerHTML='<tr><th>Модератор</th><th>Статус</th><th>Назначенные обращения</th><th>Ответы за период</th></tr>';mt.append(mh);const mb=document.createElement('tbody');for(const m of d.moderators){const tr=document.createElement('tr');for(const val of [m.display_name,m.active?'Доступ включён':'Отключён',m.assigned_cases,m.replies]){const td=document.createElement('td');td.textContent=val;tr.append(td)}mb.append(tr)}mt.append(mb);$('moderator-stats').replaceChildren(mt)}
document.querySelectorAll('.tab').forEach(b=>b.onclick=async()=>{document.querySelectorAll('.tab').forEach(x=>x.classList.toggle('active',x===b));document.querySelectorAll('.panel').forEach(x=>x.classList.toggle('active',x.id===b.dataset.tab));if(b.dataset.tab==='stats')try{await loadStats()}catch(e){alert(e.message)}if(b.dataset.tab==='moderators')await loadModerators()});
$('reply-form').addEventListener('submit',async e=>{e.preventDefault();const text=$('reply-text').value.trim();if(!text||selected===null)return;$('send').disabled=true;$('notice').textContent='Отправляю…';try{await api('/api/conversations/'+selected+'/reply',{method:'POST',body:JSON.stringify({text})});$('reply-text').value='';$('notice').textContent='Ответ отправлен';await refreshAll()}catch(err){$('notice').textContent=err.message}finally{$('send').disabled=false;$('reply-text').focus()}});
$('save-status').onclick=async()=>{if(selected===null)return;try{const r=await api('/api/conversations/'+selected+'/status',{method:'POST',body:JSON.stringify({status:$('case-status').value})});$('notice').textContent=r.feedback_sent?'Статус сохранён, вопрос отправлен пользователю':'Статус сохранён';await refreshAll()}catch(e){$('notice').textContent=e.message}};
$('delete-case-user').onclick=()=>{if(selected===null||!currentCase)return;deleteUserRecords(null,currentCase.ticket_code,'/api/conversations/'+selected+'/user')};
$('save-assignment').onclick=async()=>{if(actor.role!=='admin'||selected===null)return;try{const v=$('case-moderator').value;await api('/api/conversations/'+selected+'/assign',{method:'POST',body:JSON.stringify({moderator_id:v?Number(v):null})});$('notice').textContent='Назначение сохранено';await refreshAll()}catch(e){$('notice').textContent=e.message}};
$('assign-selected').onclick=async()=>{const ids=[...document.querySelectorAll('.case-pick:checked')].map(x=>Number(x.value)),moderator_id=Number($('bulk-moderator').value);if(!ids.length){alert('Сначала выделите обращения.');return}if(!moderator_id){alert('Выберите модератора. Чтобы снять назначения, используйте отдельную кнопку.');return}try{const r=await api('/api/assign/selected',{method:'POST',body:JSON.stringify({conversation_ids:ids,moderator_id})});$('notice').textContent='Назначено обращений: '+r.assigned;await refreshAll()}catch(e){$('notice').textContent=e.message}};
$('unassign-selected').onclick=async()=>{const conversation_ids=[...document.querySelectorAll('.case-pick:checked')].map(x=>Number(x.value));if(!conversation_ids.length){alert('Сначала выделите обращения.');return}if(!confirm('Снять назначения с '+conversation_ids.length+' выбранных обращений?'))return;try{const r=await api('/api/assign/selected',{method:'POST',body:JSON.stringify({conversation_ids,moderator_id:null})});$('notice').textContent='Снято назначений: '+r.assigned;await refreshAll()}catch(e){$('notice').textContent=e.message}};
$('set-status-selected').onclick=async()=>{const conversation_ids=[...document.querySelectorAll('.case-pick:checked')].map(x=>Number(x.value)),status=$('bulk-status').value;if(!conversation_ids.length){alert('Сначала выделите обращения.');return}if(!status){alert('Выберите новый статус.');return}const label=$('bulk-status').selectedOptions[0].textContent;if(!confirm('Поставить статус «'+label+'» у '+conversation_ids.length+' выбранных обращений?'))return;try{const r=await api('/api/status/selected',{method:'POST',body:JSON.stringify({conversation_ids,status})});$('notice').textContent='Статус изменён у обращений: '+r.updated;await refreshAll()}catch(e){$('notice').textContent=e.message}};
$('assign-oldest').onclick=async()=>{const moderator_id=Number($('bulk-moderator').value),count=Number($('bulk-count').value);if(!moderator_id){alert('Сначала выберите модератора.');return}try{const r=await api('/api/assign/oldest',{method:'POST',body:JSON.stringify({moderator_id,count})});$('notice').textContent='Назначено новых обращений: '+r.assigned;await refreshAll()}catch(e){$('notice').textContent=e.message}};
$('moderator-form').addEventListener('submit',async e=>{e.preventDefault();try{await api('/api/moderators',{method:'POST',body:JSON.stringify({username:$('mod-username').value,display_name:$('mod-name').value,password:$('mod-password').value})});e.target.reset();alert('Профиль создан. Передайте модератору логин и пароль.');await loadModerators()}catch(err){alert(err.message)}});
$('apply-dates').onclick=()=>loadStats().catch(e=>alert(e.message));$('refresh').onclick=refreshAll;$('search').addEventListener('input',()=>{clearTimeout(window.searchTimer);window.searchTimer=setTimeout(()=>loadList().catch(e=>$('notice').textContent=e.message),250)});$('status-filter').onchange=()=>loadList().catch(e=>$('notice').textContent=e.message);$('logout').onclick=async()=>{try{await api('/api/logout',{method:'POST'});location.reload()}catch(e){alert(e.message)}};
(async()=>{try{actor=await api('/api/me');csrf=actor.csrf_token;$('whoami').textContent=actor.display_name+' · '+(actor.role==='admin'?'администратор':'модератор');adminOnly();if(actor.role==='admin')await loadModerators();await refreshAll();const now=new Date(),then=new Date(now);then.setDate(now.getDate()-30);$('date-end').value=now.toISOString().slice(0,10);$('date-start').value=then.toISOString().slice(0,10);setInterval(refreshAll,10000)}catch(e){$('notice').textContent=e.message}})();
</script></body></html>'''


INDEX_HTML = INDEX_HTML.replace(
    "</style></head>",
    "</style><style>"
    ".layout{height:min(78vh,900px);min-height:560px}"
    ".messages{min-height:0}" 
    ".bubble{max-width:min(92%,1000px)}"
    ".composer textarea{resize:none;max-height:220px;overflow-y:auto}"
    ".reply-composer{flex:1;min-width:0;position:relative}.reply-composer textarea{display:block;width:100%;padding-right:48px}.emoji-control{position:absolute;right:8px;bottom:8px}.emoji-toggle{border:0;background:transparent;border-radius:8px;padding:4px 6px;font-size:21px;line-height:1}.emoji-toggle:disabled{opacity:.4;cursor:not-allowed}.emoji-picker{display:none;position:absolute;right:0;bottom:calc(100% + 8px);width:min(320px,80vw);padding:9px;background:#fff;border:1px solid #e1e5ed;border-radius:12px;box-shadow:0 8px 28px #15244324;grid-template-columns:repeat(8,minmax(0,1fr));gap:3px;z-index:20}.emoji-control:hover .emoji-picker,.emoji-control.open .emoji-picker{display:grid}.emoji-choice{border:0;background:transparent;border-radius:7px;padding:5px 2px;font-size:20px;line-height:1}.emoji-choice:hover,.emoji-choice:focus{background:#f1f5ff}"
    ".start-table{min-width:900px}.start-table td{vertical-align:top}"
    ".start-note{padding:0 14px 12px;color:#778198;font-size:12px}"
    ".start-toolbar{border-radius:0;border-left:0;border-right:0;align-items:end}"
    ".start-toolbar label{display:grid;gap:5px;font-size:12px;color:#68738a}"
    ".start-toolbar input[type=datetime-local]{border:1px solid #dce1eb;border-radius:8px;padding:9px 10px}"
    ".start-status{white-space:nowrap}.start-actions{display:flex;gap:8px;flex-wrap:wrap}"
    ".start-composer{padding:12px 14px;display:grid;gap:7px;border-bottom:1px solid #edf0f5}.start-composer>label{font-size:13px;font-weight:650}"
    ".start-composer textarea{width:100%;min-height:90px;max-height:240px;resize:vertical;border:1px solid #dce1eb;border-radius:9px;padding:10px;font:inherit;line-height:1.4}"
    ".emoji-toolbar{display:flex;gap:6px;flex-wrap:wrap}.emoji-insert{min-width:38px;padding:6px 8px;font-size:18px;line-height:1;border:1px solid #e1e5ed;border-radius:8px;background:white}"
    ".start-options{display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap}.start-options label{display:flex;align-items:center;gap:7px;font-size:12px;color:#68738a}"
    ".campaign-detail{margin-top:14px}.campaign-detail .box-title{padding:0 0 10px;margin-bottom:10px}.campaign-message{white-space:pre-wrap;overflow-wrap:anywhere;color:#455068;padding-bottom:12px}"
    ".notify-toggle{display:flex;align-items:center;gap:6px;font-size:12px;color:#68738a;white-space:nowrap}.notify-toggle input{margin:0}"
    "@media(max-width:900px){.layout{height:auto;min-height:0}.layout>.box:first-child{min-height:280px}.layout>.box:last-child{height:min(72vh,760px);min-height:440px}}"
    "@media(max-width:520px){.headright{flex-wrap:wrap;justify-content:flex-end}.notify-toggle{white-space:normal;font-size:11px}}"
    "</style></head>",
    1,
)
INDEX_HTML = INDEX_HTML.replace(
    '<button class="tab" data-tab="stats" id="stats-tab">',
    '<button class="tab admin-only" data-tab="starts" id="starts-tab">Рассылка</button><button class="tab admin-only" data-tab="outreach-reports" id="outreach-reports-tab">Результаты рассылок</button><button class="tab" data-tab="stats" id="stats-tab">',
    1,
)
INDEX_HTML = INDEX_HTML.replace(
    '<span class="userline muted" id="whoami"></span><button class="btn" id="logout">Выйти</button>',
    '<span class="userline muted" id="whoami"></span><label class="notify-toggle"><input id="notifications-toggle" type="checkbox"> Уведомлять о новых сообщениях</label><button class="btn" id="logout">Выйти</button>',
    1,
)
INDEX_HTML = INDEX_HTML.replace(
    '<button class="btn primary" id="apply-dates">Показать</button></div>',
    '<button class="btn primary" id="apply-dates">Показать</button><span id="stats-period" class="hint"></span></div>',
    1,
)
INDEX_HTML = INDEX_HTML.replace(
    '<b>Текущие статусы обращений</b>',
    '<b>Статусы обращений, созданных за выбранный период</b>',
    1,
)
INDEX_HTML = INDEX_HTML.replace(
    '<section id="moderators" class="panel">',
    """<section id="starts" class="panel admin-only"><div class="box"><div class="box-title"><span>Аудитория: все, кто нажал «Старт»</span><span class="muted" id="start-count"></span></div><div class="toolbar start-toolbar"><input id="starts-search" class="search" placeholder="Поиск по коду, имени или Telegram ID…"><div class="start-actions"><button class="btn" id="refresh-starts">Обновить список</button><button class="btn primary" id="send-start-now">Отправить выбранным сейчас</button><button class="btn" id="schedule-start-messages">Запланировать отправку</button><button class="btn danger" id="cancel-reminders">Отменить запланированные</button></div><label>Время отправки (часовой пояс устройства)<input id="reminder-at" type="datetime-local"></label></div><div class="start-composer"><label for="outreach-text">Текст сообщения</label><textarea id="outreach-text" maxlength="4096" placeholder="Напиши сообщение для выбранных людей…"></textarea><div class="start-options"><label><input id="include-sub-buttons" type="checkbox"> Добавить кнопки каналов и проверки подписки</label><span id="selected-start-count" class="hint">Выбрано: 0</span></div></div><div class="start-note">Здесь отображаются все пользователи, которые хотя бы раз нажали «Старт». Отметь получателей в списке. Можно отправить сейчас или выбрать время; сообщение доставляется в Telegram от имени бота.</div><div class="tablewrap" id="start-users"><div class="empty">Загрузка…</div></div><div class="notice" id="start-notice"></div></div></section>
<section id="moderators" class="panel">""",
    1,
)
INDEX_HTML = INDEX_HTML.replace(
    '<section id="moderators" class="panel">',
    '''<section id="outreach-reports" class="panel admin-only"><div class="content"><h2>Результаты рассылок</h2><p class="note">Здесь видно, кому сообщение отправлено, кто нажал кнопку проверки подписки, подтвердил подписку через неё и кто ответил после сообщения. Telegram не сообщает боту о простом прочтении сообщения.</p><div class="toolbar"><button class="btn" id="refresh-campaigns">Обновить отчёты</button></div><div class="tablewrap" id="campaign-list"><div class="empty">Загрузка…</div></div><div class="card campaign-detail" id="campaign-detail" hidden><div class="box-title"><span id="campaign-detail-title">Получатели рассылки</span><button class="btn" id="close-campaign-detail">Скрыть</button></div><div class="campaign-message" id="campaign-message"></div><div class="tablewrap" id="campaign-recipients"></div></div></div></section><section id="moderators" class="panel">''',
    1,
)
INDEX_HTML = INDEX_HTML.replace(
    "document.querySelectorAll('.tab').forEach",
    """function fullTime(v){if(!v)return '—';const d=new Date(v);return isNaN(d)?'—':d.toLocaleString('ru-RU',{day:'2-digit',month:'2-digit',year:'numeric',hour:'2-digit',minute:'2-digit'})}
function startState(u){if(u.verified)return 'Подписка подтверждена';if(u.incoming_count)return 'Уже написал(а)';if(u.returned_since_start)return 'Возвращался в бота';return 'Ждёт подписки'}
function reminderState(u){const status=u.reminder_status;if(!status)return 'Ещё не отправляли';if(status==='scheduled')return 'Запланировано: '+fullTime(u.reminder_scheduled_at);if(status==='sending')return 'Отправляется…';if(status==='sent')return 'Отправлено: '+fullTime(u.reminder_sent_at);if(status==='cancelled')return 'Отменено';if(status==='skipped')return 'Пропущено';if(status==='failed')return 'Ошибка отправки';return status}
function updateStartSelectionCount(){const count=document.querySelectorAll('.start-pick:checked').length;$('selected-start-count').textContent='Выбрано: '+count}
async function loadStartUsers(){if(actor.role!=='admin')return;const q=$('starts-search').value.trim();const users=await api('/api/start-users?q='+encodeURIComponent(q));$('start-count').textContent=users.length?String(users.length):'';const root=$('start-users');root.replaceChildren();if(!users.length){root.innerHTML='<div class="empty">Пока нет запусков бота</div>';updateStartSelectionCount();return}const table=document.createElement('table');table.className='data start-table';const head=document.createElement('thead');head.innerHTML='<tr><th><input id="select-all-starts" type="checkbox" aria-label="Выбрать всех в списке"></th><th>Пользователь</th><th>Нажал «Старт»</th><th>Последняя активность</th><th>Статус</th><th>Последнее сообщение панели</th><th>Действия</th></tr>';table.append(head);const body=document.createElement('tbody');for(const u of users){const tr=document.createElement('tr'),pickCell=document.createElement('td'),pick=document.createElement('input');pick.type='checkbox';pick.className='start-pick';pick.value=u.user_id;pick.onchange=updateStartSelectionCount;pickCell.append(pick);tr.append(pickCell);const identity=document.createElement('td'),name=document.createElement('b'),ticket=document.createElement('div');name.textContent=u.preferred_name||'Без имени';ticket.className='hint';ticket.textContent='#'+u.ticket_code;identity.append(name,ticket);tr.append(identity);for(const value of [fullTime(u.started_at),fullTime(u.last_activity_at)]){const td=document.createElement('td');td.textContent=value;tr.append(td)}const state=document.createElement('td');state.className='start-status';state.textContent=startState(u);tr.append(state);const reminder=document.createElement('td');reminder.textContent=reminderState(u);if(u.last_outgoing_text){const preview=document.createElement('div');preview.className='hint';preview.textContent=u.last_outgoing_text;reminder.append(preview)}if(u.reminder_error)reminder.title=u.reminder_error;tr.append(reminder);const actions=document.createElement('td'),remove=document.createElement('button');remove.type='button';remove.className='btn danger';remove.textContent='Удалить';remove.onclick=()=>deleteUserRecords(u.user_id,u.ticket_code,'/api/start-users/'+u.user_id);actions.append(remove);tr.append(actions);body.append(tr)}table.append(body);root.append(table);$('select-all-starts').onchange=e=>{document.querySelectorAll('.start-pick').forEach(x=>x.checked=e.target.checked);updateStartSelectionCount()};updateStartSelectionCount()}
function defaultReminderTime(){const d=new Date();d.setDate(d.getDate()+1);d.setHours(12,0,0,0);$('reminder-at').value=new Date(d.getTime()-d.getTimezoneOffset()*60000).toISOString().slice(0,16)}
function resizeComposer(){const field=$('reply-text');field.style.height='auto';field.style.height=Math.min(field.scrollHeight,220)+'px'}
function localDate(d){return d.getFullYear()+'-'+String(d.getMonth()+1).padStart(2,'0')+'-'+String(d.getDate()).padStart(2,'0')}
function reportTable(headers){const table=document.createElement('table');table.className='data';const head=document.createElement('thead'),tr=document.createElement('tr');for(const label of headers){const th=document.createElement('th');th.textContent=label;tr.append(th)}head.append(tr);table.append(head);const body=document.createElement('tbody');table.append(body);return {table,body}}
function reportCell(row,value){const td=document.createElement('td');if(value instanceof Node)td.append(value);else td.textContent=value===null||value===undefined||value===''?'—':String(value);row.append(td)}
async function loadOutreachCampaigns(){const root=$('campaign-list');const campaigns=await api('/api/outreach-campaigns');root.replaceChildren();if(!campaigns.length){root.innerHTML='<div class="empty">Рассылок пока нет</div>';return}const {table,body}=reportTable(['Отправка','Сообщение','Получателей','Отправлено','Нажали проверку','Подписались','Ответили','']);for(const c of campaigns){const row=document.createElement('tr'),view=document.createElement('button');view.className='btn';view.textContent='Получатели';view.onclick=()=>loadOutreachCampaign(c.id).catch(e=>alert(e.message));reportCell(row,fullTime(c.created_at));reportCell(row,c.message);reportCell(row,c.recipients);reportCell(row,c.sent);reportCell(row,c.check_clicked);reportCell(row,c.subscribed);reportCell(row,c.replied);reportCell(row,view);body.append(row)}root.append(table)}
async function loadOutreachCampaign(id){const c=await api('/api/outreach-campaigns/'+id);$('campaign-detail').hidden=false;$('campaign-detail-title').textContent='Рассылка #'+c.id+' · '+fullTime(c.created_at);$('campaign-message').textContent=c.message;const root=$('campaign-recipients'),{table,body}=reportTable(['Получатель','Отправка','Нажал кнопку проверки','Подписка подтверждена','Ответил после отправки']);for(const user of c.recipients){const row=document.createElement('tr'),identity=document.createElement('span');identity.textContent=(user.preferred_name||'Без имени')+' · #'+user.ticket_code;let delivery=user.status==='sent'?'Отправлено: '+fullTime(user.sent_at):user.status==='failed'?'Ошибка отправки: '+(user.error||''):user.status==='cancelled'?'Отменено':user.status==='skipped'?'Пропущено':user.status==='sending'?'Отправляется…':'Запланировано: '+fullTime(user.scheduled_at);reportCell(row,identity);reportCell(row,delivery);reportCell(row,user.check_clicked_at?fullTime(user.check_clicked_at):'—');reportCell(row,user.subscription_confirmed_at?fullTime(user.subscription_confirmed_at):'—');reportCell(row,user.first_reply_at?fullTime(user.first_reply_at):'—');body.append(row)}root.replaceChildren(table);$('campaign-detail').scrollIntoView({behavior:'smooth',block:'start'})}
let notificationBaseline=new Map(),notificationsPrimed=false,notificationsBusy=false;
async function pollNotifications(){if(notificationsBusy)return;notificationsBusy=true;try{const items=await api('/api/notifications'),next=new Map();for(const item of items){const id=Number(item.conversation_id),latest=Number(item.latest_message_id),previous=notificationBaseline.get(id);next.set(id,latest);if(notificationsPrimed&&item.unread_count>0&&(previous===undefined||latest>previous))showIncomingNotification(item)}notificationBaseline=next;notificationsPrimed=true}catch(e){console.warn('Не удалось обновить уведомления',e)}finally{notificationsBusy=false}}
function showIncomingNotification(item){const toggle=$('notifications-toggle');if(!toggle.checked||!('Notification'in window)||Notification.permission!=='granted')return;if(document.visibilityState==='visible'&&$('inbox').classList.contains('active')&&selected===Number(item.conversation_id))return;const note=new Notification('Новое сообщение в панели',{body:'Обращение #'+item.ticket_code,tag:'conversation-'+item.conversation_id});note.onclick=()=>{window.focus();document.querySelector('.tab[data-tab="inbox"]').click();openConversation(Number(item.conversation_id));note.close()}}
async function setNotificationsEnabled(enabled){const toggle=$('notifications-toggle');if(!enabled){localStorage.setItem('ventInboxNotifications','false');toggle.checked=false;return}if(!('Notification'in window)){alert('Этот браузер не поддерживает уведомления.');toggle.checked=false;return}let permission=Notification.permission;if(permission==='default')permission=await Notification.requestPermission();if(permission!=='granted'){alert('Разреши уведомления для этого сайта в браузере и включи переключатель снова.');toggle.checked=false;localStorage.setItem('ventInboxNotifications','false');return}localStorage.setItem('ventInboxNotifications','true');toggle.checked=true}
function initializeNotifications(){const toggle=$('notifications-toggle');toggle.checked=localStorage.getItem('ventInboxNotifications')==='true'&&('Notification'in window)&&Notification.permission==='granted';toggle.onchange=()=>setNotificationsEnabled(toggle.checked)}
function insertReplyEmoji(emoji){const field=$('reply-text');if(field.disabled)return;const start=field.selectionStart??field.value.length,end=field.selectionEnd??start;if(field.value.length-(end-start)+emoji.length>field.maxLength)return;field.value=field.value.slice(0,start)+emoji+field.value.slice(end);const cursor=start+emoji.length;field.focus();field.setSelectionRange(cursor,cursor);resizeComposer()}
function initializeReplyEmojiPicker(){const control=$('reply-emoji-control'),toggle=$('reply-emoji-toggle'),picker=$('reply-emoji-picker'),emojis=['😀','😃','😄','😁','😆','😂','🤣','😊','🙂','🙃','😉','😍','🥰','😘','😎','🤔','🥺','😢','😭','😔','😞','😕','😠','😡','🤗','🫂','🙏','❤️','🧡','💛','💚','💙','💜','🖤','🤍','💔','💕','💖','💗','💞','💓','💝','💘','✨','🎉','👍','👎','👏','🐾'];for(const emoji of emojis){const choice=document.createElement('button');choice.type='button';choice.className='emoji-choice';choice.textContent=emoji;choice.title=emoji;choice.setAttribute('aria-label',emoji);choice.onclick=()=>insertReplyEmoji(emoji);picker.append(choice)}toggle.onclick=e=>{e.stopPropagation();const open=!control.classList.contains('open');control.classList.toggle('open',open);toggle.setAttribute('aria-expanded',String(open))};document.addEventListener('click',e=>{if(!control.contains(e.target)){control.classList.remove('open');toggle.setAttribute('aria-expanded','false')}});document.addEventListener('keydown',e=>{if(e.key==='Escape'){control.classList.remove('open');toggle.setAttribute('aria-expanded','false')}})}
document.querySelectorAll('.tab').forEach""",
    1,
)
INDEX_HTML = INDEX_HTML.replace(
    "if(b.dataset.tab==='moderators')await loadModerators()",
    "if(b.dataset.tab==='moderators')await loadModerators();if(b.dataset.tab==='starts')await loadStartUsers();if(b.dataset.tab==='outreach-reports')await loadOutreachCampaigns()",
    1,
)
INDEX_HTML = INDEX_HTML.replace(
    "$('reply-form').addEventListener('submit'",
    """$('starts-search').addEventListener('input',()=>{clearTimeout(window.startsTimer);window.startsTimer=setTimeout(()=>loadStartUsers().catch(e=>$('start-notice').textContent=e.message),250)});$('refresh-starts').onclick=()=>loadStartUsers().catch(e=>$('start-notice').textContent=e.message);async function sendStartMessage(sendNow){const user_ids=[...document.querySelectorAll('.start-pick:checked')].map(x=>Number(x.value)),message=$('outreach-text').value.trim(),value=$('reminder-at').value;if(!user_ids.length){$('start-notice').textContent='Выбери получателей в списке.';return}if(!message){$('start-notice').textContent='Напиши текст сообщения.';return}if(!sendNow&&!value){$('start-notice').textContent='Укажи время отправки.';return}const localTime=value?new Date(value):new Date();if(!confirm((sendNow?'Отправить сейчас':'Запланировать отправку')+' сообщения для '+user_ids.length+' человек'+(sendNow?'?':' на '+localTime.toLocaleString('ru-RU')+'?')))return;try{const result=await api('/api/start-users/messages',{method:'POST',body:JSON.stringify({user_ids,message,send_now:sendNow,scheduled_at:sendNow?null:localTime.toISOString(),include_subscription_buttons:$('include-sub-buttons').checked})});$('start-notice').textContent='Поставлено в очередь: '+result.queued+' · пропущено: '+result.skipped;$('outreach-text').value='';await loadStartUsers()}catch(e){$('start-notice').textContent=e.message}}$('send-start-now').onclick=()=>sendStartMessage(true);$('schedule-start-messages').onclick=()=>sendStartMessage(false);$('cancel-reminders').onclick=async()=>{const user_ids=[...document.querySelectorAll('.start-pick:checked')].map(x=>Number(x.value));if(!user_ids.length){$('start-notice').textContent='Выбери получателей, чтобы отменить запланированные сообщения.';return}try{const result=await api('/api/start-users/reminders',{method:'DELETE',body:JSON.stringify({user_ids})});$('start-notice').textContent='Отменено запланированных сообщений: '+result.cancelled;await loadStartUsers()}catch(e){$('start-notice').textContent=e.message}};$('reply-text').addEventListener('input',resizeComposer);defaultReminderTime();initializeNotifications();
$('reply-form').addEventListener('submit'""",
    1,
)
INDEX_HTML = INDEX_HTML.replace(
    "$('reply-text').value='';$('notice').textContent='Ответ отправлен'",
    "$('reply-text').value='';resizeComposer();$('notice').textContent='Ответ отправлен'",
    1,
)
INDEX_HTML = INDEX_HTML.replace(
    "const d=await api('/api/stats?'+p.toString());$('started')",
    "if(start&&end&&start>end)throw new Error('Дата начала периода не может быть позже даты окончания');const d=await api('/api/stats?'+p.toString());$('stats-period').textContent=start||end?'Период: '+(start?start.split('-').reverse().join('.'):'…')+' — '+(end?end.split('-').reverse().join('.'):'…'):'Период: всё время';$('started')",
    1,
)
INDEX_HTML = INDEX_HTML.replace(
    "await refreshAll();const now=new Date(),then=new Date(now);then.setDate(now.getDate()-30);$('date-end').value=now.toISOString().slice(0,10);$('date-start').value=then.toISOString().slice(0,10);setInterval(refreshAll,10000)",
    "await refreshAll();await pollNotifications();const now=new Date(),then=new Date(now);then.setDate(now.getDate()-30);$('date-end').value=localDate(now);$('date-start').value=localDate(then);setInterval(()=>{refreshAll();pollNotifications()},10000)",
    1,
)
INDEX_HTML = INDEX_HTML.replace(
    "$('apply-dates').onclick=()=>loadStats().catch(e=>alert(e.message));",
    "$('apply-dates').onclick=async()=>{const b=$('apply-dates');b.disabled=true;b.textContent='Загружаю…';try{await loadStats()}catch(e){alert(e.message)}finally{b.disabled=false;b.textContent='Показать'}};",
    1,
)
INDEX_HTML = re.sub(
    r"\$\('starts-search'\)\.addEventListener\('input'.*?defaultReminderTime\(\);",
    lambda _: """$('starts-search').addEventListener('input',()=>{clearTimeout(window.startsTimer);window.startsTimer=setTimeout(()=>loadStartUsers().catch(e=>$('start-notice').textContent=e.message),250)});$('refresh-starts').onclick=()=>loadStartUsers().catch(e=>$('start-notice').textContent=e.message);async function sendStartMessage(sendNow){const user_ids=[...document.querySelectorAll('.start-pick:checked')].map(x=>Number(x.value)),message=$('outreach-text').value.trim(),value=$('reminder-at').value;if(!user_ids.length){$('start-notice').textContent='Выбери получателей в списке.';return}if(!message){$('start-notice').textContent='Напиши текст сообщения.';return}if(!sendNow&&!value){$('start-notice').textContent='Укажи дату и время отправки.';return}const localTime=value?new Date(value):new Date();if(!confirm((sendNow?'Отправить сейчас':'Запланировать отправку')+' сообщения для '+user_ids.length+' человек'+(sendNow?'?':' на '+localTime.toLocaleString('ru-RU')+'?')))return;try{const result=await api('/api/start-users/messages',{method:'POST',body:JSON.stringify({user_ids,message,send_now:sendNow,scheduled_at:sendNow?null:localTime.toISOString(),include_subscription_buttons:$('include-sub-buttons').checked})});$('start-notice').textContent='Поставлено в очередь: '+result.queued+' · пропущено: '+result.skipped;$('outreach-text').value='';await loadStartUsers()}catch(e){$('start-notice').textContent=e.message}}$('send-start-now').onclick=()=>sendStartMessage(true);$('schedule-start-messages').onclick=()=>sendStartMessage(false);$('cancel-reminders').onclick=async()=>{const user_ids=[...document.querySelectorAll('.start-pick:checked')].map(x=>Number(x.value));if(!user_ids.length){$('start-notice').textContent='Выбери получателей, чтобы отменить запланированные сообщения.';return}try{const result=await api('/api/start-users/reminders',{method:'DELETE',body:JSON.stringify({user_ids})});$('start-notice').textContent='Отменено запланированных сообщений: '+result.cancelled;await loadStartUsers()}catch(e){$('start-notice').textContent=e.message}};$('reply-text').addEventListener('input',resizeComposer);defaultReminderTime();initializeNotifications();""",
    INDEX_HTML,
    count=1,
)
INDEX_HTML = INDEX_HTML.replace(
    '<span>Аудитория: все, кто нажал «Старт»</span>',
    '<span id="start-audience-title">Аудитория: все, кто нажал «Старт»</span>',
    1,
)
INDEX_HTML = INDEX_HTML.replace(
    '<input id="starts-search" class="search" placeholder="Поиск по коду, имени или Telegram ID…"><div class="start-actions">',
    '<input id="starts-search" class="search" placeholder="Поиск по коду, имени или Telegram ID…"><select id="start-segment"><option value="all">Все, кто нажал «Старт»</option><option value="waiting">Ждут подписки</option><option value="verified">Подтвердили подписку</option><option value="messaged">Уже писали</option></select><div class="start-actions">',
    1,
)
INDEX_HTML = INDEX_HTML.replace(
    "const users=await api('/api/start-users?q='+encodeURIComponent(q));",
    "const segment=$('start-segment').value;$('start-audience-title').textContent='Аудитория: '+$('start-segment').selectedOptions[0].textContent.toLowerCase();const users=await api('/api/start-users?q='+encodeURIComponent(q)+'&segment='+encodeURIComponent(segment));",
    1,
)
INDEX_HTML = INDEX_HTML.replace(
    "$('refresh-starts').onclick=()=>loadStartUsers().catch(e=>$('start-notice').textContent=e.message);",
    "$('start-segment').onchange=()=>loadStartUsers().catch(e=>$('start-notice').textContent=e.message);",
    1,
)
INDEX_HTML = INDEX_HTML.replace(
    "initializeNotifications();",
    "initializeNotifications();$('refresh-campaigns').onclick=()=>loadOutreachCampaigns().catch(e=>alert(e.message));$('close-campaign-detail').onclick=()=>{$('campaign-detail').hidden=true};",
    1,
)
INDEX_HTML = INDEX_HTML.replace(
    "'Поставлено в очередь: '+result.queued+' · пропущено: '+result.skipped",
    "result.campaign_id?'Создана рассылка #'+result.campaign_id+' · в очереди: '+result.queued+' · пропущено: '+result.skipped:'Не поставлено в очередь · пропущено: '+result.skipped",
    1,
)
INDEX_HTML = INDEX_HTML.replace(
    "['Отправка','Сообщение','Получателей','Отправлено','Нажали проверку','Подписались','Ответили','']",
    "['Время отправки','Сообщение','Получателей','Отправлено','Ошибки','Нажали проверку','Подписались','Ответили','']",
    1,
)
INDEX_HTML = INDEX_HTML.replace(
    "reportCell(row,fullTime(c.created_at));reportCell(row,c.message);reportCell(row,c.recipients);reportCell(row,c.sent);reportCell(row,c.check_clicked);",
    "reportCell(row,fullTime(c.scheduled_at));reportCell(row,c.message);reportCell(row,c.recipients);reportCell(row,c.sent);reportCell(row,c.failed);reportCell(row,c.check_clicked);",
    1,
)
INDEX_HTML = INDEX_HTML.replace(
    "reportCell(row,c.message);reportCell(row,c.recipients);",
    "reportCell(row,String(c.message||'').slice(0,140));reportCell(row,c.recipients);",
    1,
)
INDEX_HTML = INDEX_HTML.replace(
    "'Рассылка #'+c.id+' · '+fullTime(c.created_at)",
    "'Рассылка #'+c.id+' · время отправки: '+fullTime(c.scheduled_at)",
    1,
)
INDEX_HTML = INDEX_HTML.replace(
    'Добавить кнопки каналов и проверки подписки</label>',
    'Добавить кнопки каналов и проверки подписки (для учёта подписки)</label>',
    1,
)
INDEX_HTML = INDEX_HTML.replace(
    '<textarea id="outreach-text" maxlength="4096" placeholder="Напиши сообщение для выбранных людей…"></textarea>',
    '<textarea id="outreach-text" maxlength="4096" placeholder="Напиши сообщение для выбранных людей…"></textarea><div class="emoji-toolbar" aria-label="Быстрые эмодзи"><button type="button" class="emoji-insert" data-emoji="❤️" title="Сердце">❤️</button><button type="button" class="emoji-insert" data-emoji="🩷" title="Розовое сердце">🩷</button><button type="button" class="emoji-insert" data-emoji="💛" title="Жёлтое сердце">💛</button><button type="button" class="emoji-insert" data-emoji="💙" title="Синее сердце">💙</button><button type="button" class="emoji-insert" data-emoji="🤍" title="Белое сердце">🤍</button><button type="button" class="emoji-insert" data-emoji="😊" title="Улыбка">😊</button><button type="button" class="emoji-insert" data-emoji="🙂" title="Спокойная улыбка">🙂</button><button type="button" class="emoji-insert" data-emoji="😢" title="Грустно">😢</button><button type="button" class="emoji-insert" data-emoji="😔" title="Печаль">😔</button><button type="button" class="emoji-insert" data-emoji="🫂" title="Объятия">🫂</button><button type="button" class="emoji-insert" data-emoji="🐾" title="Лапки">🐾</button><button type="button" class="emoji-insert" data-emoji="🙏" title="Поддержка">🙏</button><button type="button" class="emoji-insert" data-emoji="✨" title="Искры">✨</button></div>',
    1,
)
INDEX_HTML = INDEX_HTML.replace(
    "defaultReminderTime();",
    "defaultReminderTime();document.querySelectorAll('.emoji-insert').forEach(button=>button.addEventListener('click',()=>{const field=$('outreach-text'),emoji=button.dataset.emoji,start=field.selectionStart??field.value.length,end=field.selectionEnd??start;if(field.value.length-(end-start)+emoji.length>field.maxLength)return;field.value=field.value.slice(0,start)+emoji+field.value.slice(end);const cursor=start+emoji.length;field.focus();field.setSelectionRange(cursor,cursor)}));initializeReplyEmojiPicker();",
    1,
)
INDEX_HTML = INDEX_HTML.replace(
    '<form class="composer" id="reply-form"><textarea id="reply-text" maxlength="4000" placeholder="Напишите ответ…" disabled></textarea><button class="btn primary" id="send" disabled>Ответить</button></form>',
    '<form class="composer" id="reply-form"><div class="reply-composer"><textarea id="reply-text" maxlength="4000" placeholder="Напишите ответ…" disabled></textarea><div class="emoji-control" id="reply-emoji-control"><button type="button" class="emoji-toggle" id="reply-emoji-toggle" aria-label="Вставить эмодзи" aria-expanded="false" disabled>☺️</button><div class="emoji-picker" id="reply-emoji-picker" role="group" aria-label="Выберите эмодзи"></div></div></div><button class="btn primary" id="send" disabled>Ответить</button></form>',
    1,
)
INDEX_HTML = INDEX_HTML.replace(
    "$('reply-text').disabled=false;$('send').disabled=false;",
    "$('reply-text').disabled=false;$('reply-emoji-toggle').disabled=false;$('send').disabled=false;",
    1,
)
INDEX_HTML = INDEX_HTML.replace(
    "$('reply-text').disabled=true;$('send').disabled=true;",
    "$('reply-text').disabled=true;$('reply-emoji-toggle').disabled=true;$('send').disabled=true;",
    1,
)
INDEX_HTML = INDEX_HTML.replace(
    '<button class="tab admin-only" data-tab="outreach-reports" id="outreach-reports-tab">Результаты рассылок</button>',
    '<button class="tab admin-only" data-tab="outreach-reports" id="outreach-reports-tab">Результаты рассылок</button><button class="tab admin-only" data-tab="support" id="support-tab">Отзывы</button>',
    1,
)
INDEX_HTML = INDEX_HTML.replace(
    '<section id="moderators" class="panel">',
    '''<section id="support" class="panel admin-only"><div class="content"><h2>Отзывы</h2><p class="note">Здесь видны ответы по кнопкам, оценки и пояснения пользователей. При оценке 3 и ниже бот предлагает необязательно рассказать, что можно улучшить.</p><div class="toolbar"><button class="btn" id="refresh-support">Обновить</button></div><h3>Оценки специалистов</h3><div class="tablewrap" id="support-moderators"><div class="empty">Загрузка…</div></div><h3>Ответы пользователей</h3><div class="tablewrap" id="support-ratings"><div class="empty">Загрузка…</div></div><div class="notice" id="support-notice"></div></div></section><section id="moderators" class="panel">''',
    1,
)
INDEX_HTML = INDEX_HTML.replace(
    "document.querySelectorAll('.tab').forEach(b=>b.onclick=async()=>",
    """function reliefLabel(v){return ({yes:'Да, стало легче',a_little:'Немного',not_yet:'Пока нет',skip:'Пропустил(а)'})[v]||'—'}
async function loadSupportReport(){const d=await api('/api/support-report');const mods=$('support-moderators'),ratings=$('support-ratings');mods.replaceChildren();ratings.replaceChildren();const mt=reportTable(['Специалист','Средняя оценка','Оценок','Ответили «Да/Немного»']);for(const x of d.moderators){const tr=document.createElement('tr');reportCell(tr,x.display_name);reportCell(tr,x.average_rating===null?'—':Number(x.average_rating).toFixed(2));reportCell(tr,x.rating_count);reportCell(tr,x.felt_better||0);mt.body.append(tr)}mods.append(mt.table);if(!d.moderators.length)mods.innerHTML='<div class=\"empty\">Оценок пока нет</div>';const rt=reportTable(['Обращение','Имя','Стало легче?','Оценка','Пояснение пользователя','Специалист','Дата']);for(const x of d.ratings){const tr=document.createElement('tr');reportCell(tr,'#'+x.ticket_code);reportCell(tr,x.preferred_name||'Без имени');reportCell(tr,reliefLabel(x.relief_answer));reportCell(tr,x.specialist_rating===null?(x.feedback_completed_at?'Пропущена':'Пока не ответил(а)'):x.specialist_rating+' / 5');reportCell(tr,x.feedback_note?(x.feedback_note_status==='free_text'?'Ответ вне кнопки: ':'Пояснение к оценке: ')+x.feedback_note:(x.feedback_note_status==='skipped'?'Пояснение пропущено':'—'));reportCell(tr,x.moderator_name||'Не назначен');reportCell(tr,fullTime(x.feedback_completed_at||x.feedback_note_at||x.feedback_requested_at));rt.body.append(tr)}ratings.append(rt.table);if(!d.ratings.length)ratings.innerHTML='<div class=\"empty\">Ответов пока нет</div>'}
document.querySelectorAll('.tab').forEach(b=>b.onclick=async()=>""",
    1,
)
INDEX_HTML = INDEX_HTML.replace(
    "if(b.dataset.tab==='outreach-reports')await loadOutreachCampaigns()",
    "if(b.dataset.tab==='outreach-reports')await loadOutreachCampaigns();if(b.dataset.tab==='support')await loadSupportReport()",
    1,
)
INDEX_HTML = INDEX_HTML.replace(
    "$('reply-form').addEventListener('submit'",
    "$('refresh-support').onclick=()=>loadSupportReport().catch(e=>$('support-notice').textContent=e.message);$('reply-form').addEventListener('submit'",
    1,
)
