"""Telegram bot: subscription gate, optional name, and case-based inbox."""

from __future__ import annotations

import asyncio
import logging
import os

from aiogram import Bot, Dispatcher, F
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.enums import ChatMemberStatus, ChatType
from aiogram.exceptions import TelegramAPIError
from aiogram.filters import CommandObject, CommandStart
from aiogram.types import (
    ChatMemberRestricted,
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
    WebAppInfo,
)
from dotenv import load_dotenv

load_dotenv()

import storage


logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger("vent_bot")


def required_env(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise RuntimeError(f"Не задана обязательная переменная {name} в настройках хостинга или .env")
    return value


BOT_TOKEN = required_env("BOT_TOKEN")
BOT_PROXY = os.getenv("BOT_PROXY", "").strip()
CHANNELS = [
    {
        "chat_id": required_env("CHANNEL_1_CHAT_ID"),
        "url": required_env("CHANNEL_1_URL"),
        "title": os.getenv("CHANNEL_1_TITLE", "Meowpsi").strip(),
        "username": "@meowpsi",
        "description": "психология простыми словами и котята",
    },
    {
        "chat_id": required_env("CHANNEL_2_CHAT_ID"),
        "url": required_env("CHANNEL_2_URL"),
        "title": os.getenv("CHANNEL_2_TITLE", "LearnKiti").strip(),
        "username": "@learnkiti",
        "description": "полезные подсказки и чатик с котятами, если будет одиноко",
    },
]
DALINK_URL = "https://dalink.to/talktome"
GAME_URL = os.getenv("GAME_URL", "").strip()

dp = Dispatcher()


def make_bot() -> Bot:
    session = AiohttpSession(proxy=BOT_PROXY) if BOT_PROXY else None
    return Bot(token=BOT_TOKEN, session=session)


def subscription_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=f"Подписаться: {channel['title']}", url=channel["url"])]
            for channel in CHANNELS
        ]
        + [[InlineKeyboardButton(text="Я подписался — проверить", callback_data="check_subscriptions")]]
    )


def name_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="Указать имя", callback_data="set_name")],
            [InlineKeyboardButton(text="Без имени", callback_data="skip_name")],
        ]
    )


def skip_name_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text="Без имени", callback_data="skip_name")]]
    )


def story_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text="Начать рассказ", callback_data="begin_story")]]
    )


def feedback_keyboard(conversation_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="Да", callback_data=f"feedback_relief:{conversation_id}:yes"),
         InlineKeyboardButton(text="Немного", callback_data=f"feedback_relief:{conversation_id}:a_little")],
        [InlineKeyboardButton(text="Пока нет", callback_data=f"feedback_relief:{conversation_id}:not_yet"),
         InlineKeyboardButton(text="Пропустить", callback_data=f"feedback_relief:{conversation_id}:skip")],
    ])


def rating_keyboard(conversation_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=f"⭐ {rating}", callback_data=f"feedback_rating:{conversation_id}:{rating}") for rating in range(1, 6)],
        [InlineKeyboardButton(text="Пропустить", callback_data=f"feedback_rating:{conversation_id}:skip")],
    ])


def feedback_reason_keyboard(conversation_id: int, *, asking: bool = False) -> InlineKeyboardMarkup:
    if asking:
        rows = [[InlineKeyboardButton(text="Не сейчас", callback_data=f"feedback_reason_skip:{conversation_id}")]]
    else:
        rows = [
            [InlineKeyboardButton(text="Что можно улучшить?", callback_data=f"feedback_why:{conversation_id}")],
            [InlineKeyboardButton(text="Не сейчас", callback_data=f"feedback_reason_skip:{conversation_id}")],
        ]
    return InlineKeyboardMarkup(inline_keyboard=rows)


def support_keyboard(conversation_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="Поддержать на DaLink", url=DALINK_URL)],
        [InlineKeyboardButton(text="Не сейчас", callback_data=f"support_done:{conversation_id}")],
    ])


def feedback_prompt_text() -> str:
    return "Как ты сейчас? Стало ли немного легче после разговора?"


def welcome_text() -> str:
    return (
        "Котёнок, привет! 🐾\n\n"
        "Если тебя что-то тревожит, здесь можно выговориться. Тебе ответит реальный человек из нашей команды — не нейросеть. Мы постараемся поддержать и помочь.\n\n"
        "Обычно мы отвечаем в течение 2–3 часов, иногда быстрее. При высокой нагрузке ответ может занять до суток.\n\n"
        "Чтобы продолжить, подпишись на два канала:\n"
        f"🐾 В {CHANNELS[0]['username']} — {CHANNELS[0]['description']}.\n"
        f"🐾 В {CHANNELS[1]['username']} — {CHANNELS[1]['description']}."
    )


def name_prompt() -> str:
    return "Спасибо, подписка подтверждена! 🐾\n\nКак к тебе обращаться? Можешь указать любое имя — либо выбрать «Без имени»."


def story_prompt(name: str | None = None, ticket_code: str | None = None) -> str:
    greeting = f"Спасибо, {name}! 🐾\n\n" if name else "Хорошо, без имени 🐾\n\n"
    ticket = f"\n\nТвой номер обращения: #{ticket_code}" if ticket_code else ""
    return (
        greeting
        + "Когда будешь готов(а), расскажи, что тебя беспокоит. Можно писать несколькими сообщениями или одним большим. "
        "Можно отправить картинки; голосовые пока не поддерживаются."
        + ticket
        + "\n\nПо вопросам: @pilot_kiti"
    )


async def check_membership(bot: Bot, user_id: int) -> bool:
    memberships = await asyncio.gather(
        *(bot.get_chat_member(chat_id=channel["chat_id"], user_id=user_id) for channel in CHANNELS)
    )
    for member in memberships:
        if member.status in {
            ChatMemberStatus.MEMBER,
            ChatMemberStatus.ADMINISTRATOR,
            ChatMemberStatus.CREATOR,
        }:
            continue
        if isinstance(member, ChatMemberRestricted) and member.is_member:
            continue
        return False
    return True


@dp.message(CommandStart())
async def start(message: Message, command: CommandObject) -> None:
    if message.from_user is None or message.chat.type != ChatType.PRIVATE:
        return
    source = (command.args or "").strip()[:64] or "direct"
    user = storage.ensure_user(message.from_user.id)
    storage.record_start(message.from_user.id, source)

    if GAME_URL:
        await message.answer(
            "Твой котик уже дома и ждёт прогулки 🌿\n\n"
            "Загляни к нему, познакомься с Барбарисиком и обустрой уютный уголок.",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="Открыть Котий уголок", web_app=WebAppInfo(url=GAME_URL))]
            ]),
        )
        return

    if not storage.is_verified(message.from_user.id):
        await message.answer(welcome_text(), reply_markup=subscription_keyboard())
        return

    step = storage.get_onboarding_step(message.from_user.id)
    if step == "awaiting_name_choice":
        await message.answer(name_prompt(), reply_markup=name_keyboard())
    elif step == "awaiting_name":
        await message.answer("Напиши имя или ник, как к тебе обращаться. Или выбери «Без имени».", reply_markup=skip_name_keyboard())
    elif step == "awaiting_story_button":
        conversation = storage.create_or_get_conversation(message.from_user.id)
        await message.answer(story_prompt(user.get("preferred_name"), conversation["ticket_code"]), reply_markup=story_keyboard())
    else:
        await message.answer(
            "Можешь написать новое сообщение сюда — команда обязательно ответит."
        )


async def process_subscription_check(
    callback: CallbackQuery,
    bot: Bot,
    reminder_id: int | None = None,
) -> None:
    user_id = callback.from_user.id
    storage.ensure_user(user_id)
    if reminder_id is not None:
        storage.record_start_reminder_check(reminder_id, user_id)
    try:
        subscribed = await check_membership(bot, user_id)
    except TelegramAPIError:
        logger.exception("Не удалось проверить подписку пользователя")
        await callback.answer(
            "Проверка не сработала. Убедитесь, что бот добавлен администратором в оба канала.",
            show_alert=True,
        )
        return

    if subscribed:
        newly_verified = storage.mark_verified(user_id)
        if reminder_id is not None and newly_verified:
            storage.record_start_reminder_subscription(reminder_id, user_id)
        if callback.message:
            await callback.message.edit_text(name_prompt(), reply_markup=name_keyboard())
        await callback.answer("Подписка подтверждена")
    else:
        await callback.answer("Я пока не вижу подписку на оба канала.", show_alert=True)


@dp.callback_query(F.data == "check_subscriptions")
async def check_subscriptions(callback: CallbackQuery, bot: Bot) -> None:
    await process_subscription_check(callback, bot)


@dp.callback_query(F.data.startswith("check_campaign_subscriptions:"))
async def check_campaign_subscriptions(callback: CallbackQuery, bot: Bot) -> None:
    try:
        reminder_id = int((callback.data or "").split(":", 1)[1])
    except (IndexError, ValueError):
        await callback.answer("Не удалось определить сообщение. Открой бота через /start.", show_alert=True)
        return
    await process_subscription_check(callback, bot, reminder_id)


@dp.callback_query(F.data == "set_name")
async def set_name_start(callback: CallbackQuery) -> None:
    storage.set_onboarding_step(callback.from_user.id, "awaiting_name")
    if callback.message:
        await callback.message.edit_text(
            "Напиши имя или ник, как к тебе обращаться. Можно выбрать «Без имени».",
            reply_markup=skip_name_keyboard(),
        )
    await callback.answer()


@dp.callback_query(F.data == "skip_name")
async def skip_name(callback: CallbackQuery) -> None:
    storage.set_preferred_name(callback.from_user.id, None)
    storage.set_onboarding_step(callback.from_user.id, "awaiting_story_button")
    conversation = storage.create_or_get_conversation(callback.from_user.id)
    if callback.message:
        await callback.message.edit_text(story_prompt(ticket_code=conversation["ticket_code"]), reply_markup=story_keyboard())
    await callback.answer()


@dp.callback_query(F.data == "begin_story")
async def begin_story(callback: CallbackQuery) -> None:
    storage.set_onboarding_step(callback.from_user.id, "ready")
    if callback.message:
        name = (storage.get_user(callback.from_user.id) or {}).get("preferred_name")
        conversation = storage.create_or_get_conversation(callback.from_user.id)
        await callback.message.edit_text(story_prompt(name, conversation["ticket_code"]) + "\n\nПиши, когда будешь готов(а).")
    await callback.answer("Можно начинать")


def feedback_case_for_user(conversation_id: int, user_id: int) -> dict | None:
    return storage.get_feedback_case(conversation_id, user_id)


def support_eligible(conversation_id: int, user_id: int) -> bool:
    case = feedback_case_for_user(conversation_id, user_id)
    return bool(
        case
        and case.get("relief_answer") in {"yes", "a_little"}
        and case.get("specialist_rating") is not None
        and case["specialist_rating"] >= 4
        and case.get("feedback_completed_at")
    )


@dp.callback_query(F.data.startswith("feedback_relief:"))
async def feedback_relief(callback: CallbackQuery) -> None:
    try:
        _, conversation_id, answer = (callback.data or "").split(":", 2)
        conversation_id = int(conversation_id)
    except (ValueError, TypeError):
        await callback.answer("Не удалось сохранить ответ.", show_alert=True)
        return
    if not feedback_case_for_user(conversation_id, callback.from_user.id):
        await callback.answer("Этот вопрос уже недоступен.", show_alert=True)
        return
    if not storage.record_relief_answer(conversation_id, callback.from_user.id, answer):
        await callback.answer("Ответ уже сохранён.")
        return
    if callback.message:
        await callback.message.edit_text(
            "Оценишь, пожалуйста, ответ специалиста? Это необязательно.",
            reply_markup=rating_keyboard(conversation_id),
        )
    await callback.answer()


@dp.callback_query(F.data.startswith("feedback_rating:"))
async def feedback_rating(callback: CallbackQuery) -> None:
    try:
        _, conversation_id, raw_rating = (callback.data or "").split(":", 2)
        conversation_id = int(conversation_id)
        rating = None if raw_rating == "skip" else int(raw_rating)
    except (ValueError, TypeError):
        await callback.answer("Не удалось сохранить оценку.", show_alert=True)
        return
    result = storage.record_specialist_rating(conversation_id, callback.from_user.id, rating)
    if result is None:
        await callback.answer("Оценка уже сохранена или вопрос недоступен.", show_alert=True)
        return
    if callback.message:
        if result["show_support"]:
            await callback.message.edit_text(
                "Спасибо, что поделился(ась) 💙 Наша помощь остаётся бесплатной. "
                "Если захочешь поддержать проект — вот ссылка, это необязательно. "
                "Если DaLink не открывается, попробуй отключить VPN.\n\n"
                "Если станет хуже или снова понадобится поддержка, обязательно напиши нам!",
                reply_markup=support_keyboard(conversation_id),
            )
        elif result.get("ask_reason"):
            await callback.message.edit_text(
                "Спасибо за честную оценку 💙 Если захочешь, подскажи, что можно улучшить. Это необязательно.\n\n"
                "Если станет хуже или снова понадобится поддержка, обязательно напиши нам!",
                reply_markup=feedback_reason_keyboard(conversation_id),
            )
        else:
            await callback.message.edit_text(
                "Спасибо, что ответил(а). Мы учтём твой отзыв 💙\n\n"
                "Если станет хуже или снова понадобится поддержка, обязательно напиши нам!"
            )
    await callback.answer("Спасибо за ответ")


@dp.callback_query(F.data.startswith("feedback_why:"))
async def feedback_why(callback: CallbackQuery) -> None:
    try:
        conversation_id = int((callback.data or "").split(":", 1)[1])
    except (ValueError, IndexError):
        await callback.answer("Не удалось открыть вопрос.", show_alert=True)
        return
    if not storage.request_feedback_reason(conversation_id, callback.from_user.id):
        await callback.answer("Этот вопрос уже закрыт или пояснение сохранено.", show_alert=True)
        return
    if callback.message:
        await callback.message.edit_text(
            "Если захочешь, напиши, чего тебе не хватило или что стоило бы изменить. Это необязательно.\n\n"
            "Если снова понадобится поддержка, обязательно напиши нам!",
            reply_markup=feedback_reason_keyboard(conversation_id, asking=True),
        )
    await callback.answer()


@dp.callback_query(F.data.startswith("feedback_reason_skip:"))
async def feedback_reason_skip(callback: CallbackQuery) -> None:
    try:
        conversation_id = int((callback.data or "").split(":", 1)[1])
    except (ValueError, IndexError):
        await callback.answer()
        return
    if not storage.skip_feedback_reason(conversation_id, callback.from_user.id):
        await callback.answer("Пояснение уже сохранено или вопрос закрыт.")
        return
    if callback.message:
        await callback.message.edit_text(
            "Спасибо, что ответил(а). Мы учтём твой отзыв 💙\n\n"
            "Если станет хуже или снова понадобится поддержка, обязательно напиши нам!"
        )
    await callback.answer()


@dp.callback_query(F.data.startswith("support_done:"))
async def support_done(callback: CallbackQuery) -> None:
    try:
        conversation_id = int((callback.data or "").split(":", 1)[1])
    except (ValueError, IndexError):
        await callback.answer()
        return
    if not support_eligible(conversation_id, callback.from_user.id):
        await callback.answer("Этот вариант сейчас недоступен.", show_alert=True)
        return
    storage.close_feedback_support_prompt(conversation_id, callback.from_user.id)
    if callback.message:
        await callback.message.edit_text(
            "Спасибо, что поделился(ась) 💙 Если станет хуже или снова понадобится поддержка, обязательно напиши нам!"
        )
    await callback.answer()


def extract_message(message: Message) -> dict[str, str | None]:
    item: dict[str, str | None] = {
        "message_type": str(message.content_type),
        "body": message.text or message.caption,
        "file_id": None,
        "file_name": None,
        "mime_type": None,
    }
    if message.photo:
        item.update(file_id=message.photo[-1].file_id, file_name="photo.jpg", mime_type="image/jpeg")
    return item


@dp.message(F.chat.type == ChatType.PRIVATE)
async def user_message(message: Message) -> None:
    if message.from_user is None:
        return
    user_id = message.from_user.id
    storage.ensure_user(user_id)
    storage.record_user_activity(user_id)
    if not storage.is_verified(user_id):
        await message.answer(welcome_text(), reply_markup=subscription_keyboard())
        return

    step = storage.get_onboarding_step(user_id)
    if step == "awaiting_name_choice":
        if message.text:
            name = message.text.strip()[:64]
            storage.set_preferred_name(user_id, name or None)
            storage.set_onboarding_step(user_id, "awaiting_story_button")
            conversation = storage.create_or_get_conversation(user_id)
            await message.answer(story_prompt(name or None, conversation["ticket_code"]), reply_markup=story_keyboard())
        else:
            await message.answer(name_prompt(), reply_markup=name_keyboard())
        return

    if step == "awaiting_name":
        if not message.text or not message.text.strip():
            await message.answer("Имя можно отправить текстом или выбрать «Без имени».", reply_markup=skip_name_keyboard())
            return
        name = message.text.strip()[:64]
        storage.set_preferred_name(user_id, name or None)
        storage.set_onboarding_step(user_id, "awaiting_story_button")
        conversation = storage.create_or_get_conversation(user_id)
        await message.answer(story_prompt(name or None, conversation["ticket_code"]), reply_markup=story_keyboard())
        return

    if step == "awaiting_story_button":
        # If the person starts writing without pressing the button, treat it as the story.
        storage.set_onboarding_step(user_id, "ready")

    if message.voice or message.audio or message.video_note:
        await message.answer("Пока голосовые не поддерживаются. Напиши текстом или отправь картинку.")
        return
    if not message.text and not message.photo:
        await message.answer("Пока принимаются текстовые сообщения и картинки. Голосовые и другие файлы пока не поддерживаются.")
        return

    conversation = storage.create_or_get_conversation(user_id)
    is_first = not storage.get_messages(conversation["id"])
    item = extract_message(message)
    feedback_note_saved = storage.record_pending_feedback_text(user_id, item["body"] or "")
    storage.save_message(
        user_id=user_id,
        direction="in",
        message_type=item["message_type"] or "unknown",
        body=item["body"],
        file_id=item["file_id"],
        file_name=item["file_name"],
        mime_type=item["mime_type"],
        telegram_message_id=message.message_id,
        conversation_id=conversation["id"],
    )
    if is_first:
        confirmation = (
            "Спасибо, записал(а) твой ответ к отзыву — команда его увидит 💙\n\n"
            if feedback_note_saved else "Спасибо, сообщение сохранено 🐾\n"
        )
        await message.answer(
            f"{confirmation}Номер обращения: #{conversation['ticket_code']}\n\n"
            "Можно добавить ещё сообщения; ответ придёт сюда. Если станет хуже, обязательно напиши нам!"
        )
