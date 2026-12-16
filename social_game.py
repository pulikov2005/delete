"""Relationships, useful items, and non-combat group mini-games."""

from __future__ import annotations

import json
import html
import logging
import random
import re
import secrets
import sqlite3
import time
import unicodedata
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable
from zoneinfo import ZoneInfo

import game

GameSender = Callable[..., Any]
RELATIONSHIP_DAYS = 3
MAX_STAKE = 1000
STAKE_SETUP_TTL_SECONDS = 40
STAKE_PRESETS = (1, 5, 10, 20, 50, 100)
MARRIAGE_WAIT_DAYS = 7
MARRIAGE_TRUST_REQUIRED = 70
MARRIAGE_COST = 20
KITTEN_CHANCE = 0.30
ROBBERY_COST = 15
INVESTIGATION_COST = 7
ROBBERY_CHANCE = 0.70
INVESTIGATION_CHANCE = 0.50
ROBBERY_COOLDOWN_SECONDS = 7 * 24 * 60 * 60
THEFT_INVESTIGATION_SECONDS = 24 * 60 * 60
ROBBERY_MAX_STONES = 50
QUIZ_TIMEZONE = ZoneInfo("Asia/Yekaterinburg")
QUIZ_TIMES = ((10, 0), (15, 0), (20, 0))
QUIZ_POST_GRACE = timedelta(minutes=15)
QUIZ_DAILY_QUESTIONS = 3
KITTEN_RARITIES = (("common", 60), ("medium", 25), ("rare", 12), ("superrare", 3))
KITTEN_RARITY_NAMES = {
    "common": "обычный",
    "medium": "средней редкости",
    "rare": "очень редкий",
    "superrare": "суперредкий",
}
KITTEN_ABILITIES = {
    "common": "коллекционный, без игрового бонуса",
    "medium": "+1 настроение при кормлении",
    "rare": "коллекционный, без игрового бонуса",
    "superrare": "+1 камушек за первое задание дня",
}
FORTUNES_2027 = (
    "В 2027 году тебя ждёт приятная новость.",
    "Один смелый шаг откроет новую возможность.",
    "Важный разговор принесёт ясность.",
    "Старое увлечение вернётся с новой идеей.",
    "Твои старания заметят в нужный момент.",
    "Новое знакомство подарит повод улыбнуться.",
    "Ты найдёшь повод собой гордиться.",
    "Небольшая поездка запомнится надолго.",
    "Неожиданная помощь придёт вовремя.",
    "В новом году станет больше поводов для смеха.",
    "Одна мечта станет ближе, чем кажется.",
    "Тебя ждёт день, который захочется повторить.",
    "Хорошая идея появится в самый нужный момент.",
    "В 2027 году ты откроешь в себе новый талант.",
    "Доброе слово вернётся к тебе неожиданным образом.",
    "Ты встретишь человека, который вдохновит тебя.",
    "Впереди приятный сюрприз от старого знакомого.",
    "Терпение поможет получить желанный результат.",
    "В этом году у тебя будет больше уютных вечеров.",
    "Случайный выбор окажется удачным.",
    "Тебя ждёт маленькая победа с большим настроением.",
    "Новый проект принесёт интересные знакомства.",
    "Ты найдёшь время на то, что давно откладывал.",
    "Один добрый поступок украсит чей-то день.",
    "В 2027 году появится повод отпраздновать.",
    "Твоя настойчивость откроет нужную дверь.",
    "Впереди тёплая встреча и хороший разговор.",
    "Ты узнаешь приятную новость в неожиданном месте.",
    "Небольшое изменение сделает будни веселее.",
    "В этом году удастся исполнить давнее желание.",
    "Тебя ждёт день, полный приятных совпадений.",
    "Новая привычка принесёт больше лёгкости.",
    "Ты найдёшь отличный повод сказать себе «молодец».",
    "В 2027 году рядом окажутся нужные люди.",
    "Самый обычный день закончится чем-то хорошим.",
)

ITEMS = {
    "feeder": ("Автокормушка", 25, "вмещает запас корма до трёх дней"),
    "tree": ("Ёлочка", 20, "украшает профиль котика в Mini App"),
    "robbery": ("Устроить грабёж", ROBBERY_COST, "одна попытка"),
    "investigation": ("Провести расследование", INVESTIGATION_COST, "одна попытка"),
}
ITEM_INFO = {
    "feeder": "Автокормушка 1 уровня вмещает 3 рыбки. Пополняй её через инвентарь. Можно улучшить: 2 уровень — до 10 рыбок за 50 камушков, 3 уровень — до 30 рыбок ещё за 70 камушков. Одна рыбка автоматически расходуется за каждый день, когда ты сам не покормил котика.",
    "tree": "Ёлочка появится рядом с котиком в Mini App и в профиле для друзей. После покупки её можно включить или скрыть через инвентарь.",
    "robbery": "Раз в неделю можно кого-то обокрасть. При успехе (70%) котик заберёт 40% его камушков — максимум 50 — и до одной рыбки. Но учти: тебя могут поймать! Для полной анонимности покупка и выбор цели проходят в личке с ботом.",
    "investigation": "Обокрали, да? Вот шпана нынче пошла! Я могу предложить тебе своего хорошего адвоката… Возможно, он сможет помочь. В течение суток после кражи шанс раскрыть её — 50%. При успехе украденное вернётся, а виновник получит штраф до 4 камушков и запрет на грабёж на 7 дней.",
}
FEEDER_LEVEL_CAPACITY = {1: 3, 2: 10, 3: 30}
FEEDER_UPGRADE_COST = {2: 50, 3: 70}
ITEM_ALIASES = {
    "feeder": "feeder", "autofeeder": "feeder", "кормушка": "feeder", "автокормушка": "feeder",
    "robbery": "robbery", "грабеж": "robbery", "грабёж": "robbery", "rob": "robbery",
    "investigation": "investigation", "расследование": "investigation", "detective": "investigation",
}


def setup_db(db: sqlite3.Connection) -> None:
    db.executescript(
        """
        CREATE TABLE IF NOT EXISTS cat_items (
            cat_id INTEGER NOT NULL,
            item_key TEXT NOT NULL,
            quantity INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY(cat_id,item_key)
        );
        CREATE TABLE IF NOT EXISTS relationship_progress (
            chat_id INTEGER NOT NULL,
            user_a INTEGER NOT NULL,
            user_b INTEGER NOT NULL,
            day TEXT NOT NULL,
            a_action INTEGER NOT NULL DEFAULT 0,
            b_action INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY(chat_id,user_a,user_b,day)
        );
        CREATE TABLE IF NOT EXISTS relationships (
            chat_id INTEGER NOT NULL,
            user_a INTEGER NOT NULL,
            user_b INTEGER NOT NULL,
            status TEXT NOT NULL,
            trust INTEGER NOT NULL DEFAULT 100,
            created_on TEXT NOT NULL,
            ended_on TEXT,
            PRIMARY KEY(chat_id,user_a,user_b)
        );
        CREATE INDEX IF NOT EXISTS relationships_active_a
            ON relationships(chat_id,user_a,status);
        CREATE INDEX IF NOT EXISTS relationships_active_b
            ON relationships(chat_id,user_b,status);
        CREATE TABLE IF NOT EXISTS relationship_actions (
            chat_id INTEGER NOT NULL,
            user_id INTEGER NOT NULL,
            target_id INTEGER NOT NULL,
            day TEXT NOT NULL,
            action TEXT NOT NULL,
            PRIMARY KEY(chat_id,user_id,day,action)
        );
        CREATE TABLE IF NOT EXISTS marriages (
            chat_id INTEGER NOT NULL,
            user_a INTEGER NOT NULL,
            user_b INTEGER NOT NULL,
            status TEXT NOT NULL,
            proposed_by INTEGER NOT NULL,
            proposed_on TEXT NOT NULL,
            married_on TEXT,
            ended_on TEXT,
            PRIMARY KEY(chat_id,user_a,user_b)
        );
        CREATE TABLE IF NOT EXISTS marriage_weekly_rolls (
            chat_id INTEGER NOT NULL,
            user_a INTEGER NOT NULL,
            user_b INTEGER NOT NULL,
            week_index INTEGER NOT NULL,
            PRIMARY KEY(chat_id,user_a,user_b,week_index)
        );
        CREATE TABLE IF NOT EXISTS mini_kittens (
            kitten_id INTEGER PRIMARY KEY AUTOINCREMENT,
            chat_id INTEGER NOT NULL,
            user_a INTEGER NOT NULL,
            user_b INTEGER NOT NULL,
            name TEXT NOT NULL DEFAULT '',
            rarity TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending',
            created_on TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS mini_kittens_family
            ON mini_kittens(chat_id,user_a,user_b,status);
        CREATE TABLE IF NOT EXISTS active_kittens (
            chat_id INTEGER NOT NULL,
            user_id INTEGER NOT NULL,
            kitten_id INTEGER NOT NULL,
            PRIMARY KEY(chat_id,user_id)
        );
        CREATE TABLE IF NOT EXISTS miniapp_friendships (
            chat_id INTEGER NOT NULL,
            user_a INTEGER NOT NULL,
            user_b INTEGER NOT NULL,
            requested_by INTEGER NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending',
            created_at INTEGER NOT NULL,
            updated_at INTEGER NOT NULL,
            PRIMARY KEY(chat_id,user_a,user_b)
        );
        CREATE INDEX IF NOT EXISTS miniapp_friendships_inbox
            ON miniapp_friendships(chat_id,status,user_b,requested_by);
        CREATE TABLE IF NOT EXISTS miniapp_marriage_requests (
            request_id INTEGER PRIMARY KEY AUTOINCREMENT,
            chat_id INTEGER NOT NULL,
            applicant_id INTEGER NOT NULL,
            target_id INTEGER NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending',
            created_at INTEGER NOT NULL,
            responded_at INTEGER
        );
        CREATE INDEX IF NOT EXISTS miniapp_marriage_requests_inbox
            ON miniapp_marriage_requests(chat_id,status,target_id,applicant_id);
        CREATE TABLE IF NOT EXISTS miniapp_lawn_presence (
            chat_id INTEGER NOT NULL,
            user_id INTEGER NOT NULL,
            updated_at INTEGER NOT NULL,
            PRIMARY KEY(chat_id,user_id)
        );
        CREATE INDEX IF NOT EXISTS miniapp_lawn_presence_active
            ON miniapp_lawn_presence(chat_id,updated_at);
        CREATE TABLE IF NOT EXISTS miniapp_cat_visits (
            chat_id INTEGER NOT NULL,
            user_id INTEGER NOT NULL,
            last_opened_day TEXT NOT NULL,
            PRIMARY KEY(chat_id,user_id)
        );
        CREATE TABLE IF NOT EXISTS miniapp_daily_actions (
            chat_id INTEGER NOT NULL,
            user_id INTEGER NOT NULL,
            day TEXT NOT NULL,
            action TEXT NOT NULL,
            created_at INTEGER NOT NULL,
            PRIMARY KEY(chat_id,user_id,day,action)
        );
        CREATE TABLE IF NOT EXISTS miniapp_npc_progress (
            chat_id INTEGER NOT NULL,
            user_id INTEGER NOT NULL,
            npc_key TEXT NOT NULL,
            story_stage INTEGER NOT NULL DEFAULT 0,
            befriended INTEGER NOT NULL DEFAULT 0,
            last_talk_day TEXT NOT NULL DEFAULT '',
            PRIMARY KEY(chat_id,user_id,npc_key)
        );
        CREATE TABLE IF NOT EXISTS miniapp_decor_positions (
            cat_id INTEGER NOT NULL,
            item_key TEXT NOT NULL,
            scene TEXT NOT NULL,
            x REAL NOT NULL,
            y REAL NOT NULL,
            updated_at INTEGER NOT NULL,
            PRIMARY KEY(cat_id,item_key)
        );
        CREATE TABLE IF NOT EXISTS ttt_games (
            game_id INTEGER PRIMARY KEY AUTOINCREMENT,
            chat_id INTEGER NOT NULL,
            player_x INTEGER NOT NULL,
            player_o INTEGER NOT NULL,
            stake INTEGER NOT NULL,
            state TEXT NOT NULL,
            board TEXT NOT NULL DEFAULT '.........',
            turn_user INTEGER,
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS ttt_games_x_state
            ON ttt_games(chat_id,player_x,state);
        CREATE INDEX IF NOT EXISTS ttt_games_o_state
            ON ttt_games(chat_id,player_o,state);
        CREATE TABLE IF NOT EXISTS race_games (
            race_id INTEGER PRIMARY KEY AUTOINCREMENT,
            chat_id INTEGER NOT NULL,
            player_a INTEGER NOT NULL,
            player_b INTEGER NOT NULL,
            stake INTEGER NOT NULL,
            state TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS race_games_a_state
            ON race_games(chat_id,player_a,state);
        CREATE INDEX IF NOT EXISTS race_games_b_state
            ON race_games(chat_id,player_b,state);
        CREATE TABLE IF NOT EXISTS pending_game_stakes (
            setup_id INTEGER PRIMARY KEY AUTOINCREMENT,
            chat_id INTEGER NOT NULL,
            user_id INTEGER NOT NULL,
            target_id INTEGER NOT NULL,
            game_type TEXT NOT NULL,
            prompt_message_id INTEGER,
            expires_at INTEGER NOT NULL,
            UNIQUE(chat_id,user_id)
        );
        CREATE TABLE IF NOT EXISTS weekly_quests (
            cat_id INTEGER NOT NULL,
            week_start TEXT NOT NULL,
            kind TEXT NOT NULL,
            target INTEGER NOT NULL,
            progress INTEGER NOT NULL DEFAULT 0,
            completed INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY(cat_id,week_start)
        );
        CREATE TABLE IF NOT EXISTS weekly_stats (
            cat_id INTEGER NOT NULL,
            chat_id INTEGER NOT NULL,
            week_start TEXT NOT NULL,
            points INTEGER NOT NULL DEFAULT 0,
            messages INTEGER NOT NULL DEFAULT 0,
            care_done INTEGER NOT NULL DEFAULT 0,
            quiz_correct INTEGER NOT NULL DEFAULT 0,
            games_played INTEGER NOT NULL DEFAULT 0,
            games_won INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY(cat_id,week_start)
        );
        CREATE INDEX IF NOT EXISTS weekly_stats_chat
            ON weekly_stats(chat_id,week_start,points);
        CREATE TABLE IF NOT EXISTS quiz_sessions (
            chat_id INTEGER NOT NULL,
            cat_id INTEGER NOT NULL,
            day TEXT NOT NULL,
            questions_json TEXT NOT NULL,
            question_index INTEGER NOT NULL DEFAULT 0,
            score INTEGER NOT NULL DEFAULT 0,
            completed INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY(chat_id,cat_id,day)
        );
        CREATE TABLE IF NOT EXISTS daily_quiz_posts (
            post_id INTEGER PRIMARY KEY AUTOINCREMENT,
            chat_id INTEGER NOT NULL,
            day TEXT NOT NULL,
            slot INTEGER NOT NULL,
            question_index INTEGER NOT NULL,
            message_id INTEGER,
            winner_user_id INTEGER,
            status TEXT NOT NULL DEFAULT 'posting',
            created_at INTEGER NOT NULL,
            UNIQUE(chat_id,day,slot)
        );
        CREATE INDEX IF NOT EXISTS daily_quiz_posts_day
            ON daily_quiz_posts(chat_id,day,status,slot);
        CREATE TABLE IF NOT EXISTS daily_quiz_answers (
            post_id INTEGER NOT NULL,
            chat_id INTEGER NOT NULL,
            user_id INTEGER NOT NULL,
            cat_id INTEGER NOT NULL,
            choice INTEGER NOT NULL,
            correct INTEGER NOT NULL,
            answered_at INTEGER NOT NULL,
            PRIMARY KEY(post_id,user_id)
        );
        CREATE TABLE IF NOT EXISTS daily_quiz_results (
            chat_id INTEGER NOT NULL,
            user_id INTEGER NOT NULL,
            day TEXT NOT NULL,
            answered_count INTEGER NOT NULL DEFAULT 0,
            correct_count INTEGER NOT NULL DEFAULT 0,
            completed INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY(chat_id,user_id,day)
        );
        CREATE TABLE IF NOT EXISTS play_setups (
            setup_id INTEGER PRIMARY KEY AUTOINCREMENT,
            chat_id INTEGER NOT NULL,
            user_id INTEGER NOT NULL,
            game_type TEXT NOT NULL,
            stake INTEGER,
            board_size INTEGER NOT NULL DEFAULT 3,
            message_id INTEGER,
            created_at INTEGER NOT NULL,
            expires_at INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS public_game_lobbies (
            lobby_id INTEGER PRIMARY KEY AUTOINCREMENT,
            chat_id INTEGER NOT NULL,
            owner_id INTEGER NOT NULL,
            game_type TEXT NOT NULL,
            stake INTEGER NOT NULL,
            board_size INTEGER NOT NULL DEFAULT 3,
            status TEXT NOT NULL DEFAULT 'open',
            message_id INTEGER,
            created_at INTEGER NOT NULL,
            expires_at INTEGER NOT NULL
        );
        CREATE INDEX IF NOT EXISTS public_game_lobbies_open
            ON public_game_lobbies(chat_id,status,expires_at);
        CREATE TABLE IF NOT EXISTS logic_games (
            logic_id INTEGER PRIMARY KEY AUTOINCREMENT,
            chat_id INTEGER NOT NULL,
            player_a INTEGER NOT NULL,
            player_b INTEGER NOT NULL,
            stake INTEGER NOT NULL,
            question TEXT NOT NULL,
            answers_json TEXT NOT NULL,
            questions_json TEXT NOT NULL DEFAULT '[]',
            round_index INTEGER NOT NULL DEFAULT 1,
            score_a INTEGER NOT NULL DEFAULT 0,
            score_b INTEGER NOT NULL DEFAULT 0,
            message_id INTEGER,
            state TEXT NOT NULL DEFAULT 'active',
            created_at INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS dynamite_games (
            game_id INTEGER PRIMARY KEY AUTOINCREMENT,
            chat_id INTEGER NOT NULL,
            user_id INTEGER NOT NULL,
            day TEXT NOT NULL,
            bombs_json TEXT NOT NULL,
            opened_json TEXT NOT NULL DEFAULT '[]',
            state TEXT NOT NULL DEFAULT 'active',
            message_id INTEGER,
            created_at INTEGER NOT NULL,
            UNIQUE(chat_id,user_id,day)
        );
        CREATE TABLE IF NOT EXISTS crime_sessions (
            token TEXT PRIMARY KEY,
            chat_id INTEGER NOT NULL,
            owner_id INTEGER NOT NULL,
            item_key TEXT NOT NULL,
            created_at INTEGER NOT NULL,
            expires_at INTEGER NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending',
            paid INTEGER NOT NULL DEFAULT 1
        );
        CREATE TABLE IF NOT EXISTS theft_events (
            event_id INTEGER PRIMARY KEY AUTOINCREMENT,
            chat_id INTEGER NOT NULL,
            robber_id INTEGER NOT NULL,
            victim_id INTEGER NOT NULL,
            robber_cat_id INTEGER NOT NULL,
            victim_cat_id INTEGER NOT NULL,
            stolen_stones INTEGER NOT NULL,
            stolen_fish INTEGER NOT NULL,
            created_at INTEGER NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending',
            announce_at INTEGER NOT NULL DEFAULT 0,
            announced INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS robbery_cooldowns (
            chat_id INTEGER NOT NULL,
            user_id INTEGER NOT NULL,
            next_at INTEGER NOT NULL,
            PRIMARY KEY(chat_id,user_id)
        );
        CREATE TABLE IF NOT EXISTS target_robbery_cooldowns (
            chat_id INTEGER NOT NULL,
            user_id INTEGER NOT NULL,
            next_at INTEGER NOT NULL,
            PRIMARY KEY(chat_id,user_id)
        );
        """
    )
    item_columns = {row["name"] for row in db.execute("PRAGMA table_info(cat_items)").fetchall()}
    if "is_active" not in item_columns:
        db.execute("ALTER TABLE cat_items ADD COLUMN is_active INTEGER NOT NULL DEFAULT 0")
    ttt_columns = {row["name"] for row in db.execute("PRAGMA table_info(ttt_games)").fetchall()}
    crime_columns = {row["name"] for row in db.execute("PRAGMA table_info(crime_sessions)").fetchall()}
    for column, definition in (("paid", "INTEGER NOT NULL DEFAULT 1"),):
        if column not in crime_columns:
            db.execute(f"ALTER TABLE crime_sessions ADD COLUMN {column} {definition}")
    theft_columns = {row["name"] for row in db.execute("PRAGMA table_info(theft_events)").fetchall()}
    for column, definition in (
        ("announce_at", "INTEGER NOT NULL DEFAULT 0"),
        ("announced", "INTEGER NOT NULL DEFAULT 0"),
    ):
        if column not in theft_columns:
            db.execute(f"ALTER TABLE theft_events ADD COLUMN {column} {definition}")
    if "board_size" not in ttt_columns:
        db.execute("ALTER TABLE ttt_games ADD COLUMN board_size INTEGER NOT NULL DEFAULT 3")
    if "board_message_id" not in ttt_columns:
        db.execute("ALTER TABLE ttt_games ADD COLUMN board_message_id INTEGER")
    if "last_action_at" not in ttt_columns:
        db.execute("ALTER TABLE ttt_games ADD COLUMN last_action_at INTEGER NOT NULL DEFAULT 0")
    play_setup_columns = {row["name"] for row in db.execute("PRAGMA table_info(play_setups)").fetchall()}
    if "message_id" not in play_setup_columns:
        db.execute("ALTER TABLE play_setups ADD COLUMN message_id INTEGER")
    weekly_columns = {row["name"] for row in db.execute("PRAGMA table_info(weekly_stats)").fetchall()}
    if "games_won" not in weekly_columns:
        db.execute("ALTER TABLE weekly_stats ADD COLUMN games_won INTEGER NOT NULL DEFAULT 0")
    logic_columns = {row["name"] for row in db.execute("PRAGMA table_info(logic_games)").fetchall()}
    for column, definition in (
        ("questions_json", "TEXT NOT NULL DEFAULT '[]'"),
        ("round_index", "INTEGER NOT NULL DEFAULT 1"),
        ("score_a", "INTEGER NOT NULL DEFAULT 0"),
        ("score_b", "INTEGER NOT NULL DEFAULT 0"),
    ):
        if column not in logic_columns:
            db.execute(f"ALTER TABLE logic_games ADD COLUMN {column} {definition}")
    old_logic = db.execute(
        "SELECT logic_id,question,answers_json FROM logic_games WHERE questions_json='[]'"
    ).fetchall()
    for row in old_logic:
        db.execute(
            "UPDATE logic_games SET questions_json=? WHERE logic_id=?",
            (json.dumps([{"question": row["question"], "answers": json.loads(row["answers_json"])}], ensure_ascii=False), row["logic_id"]),
        )
    db.execute("UPDATE weekly_quests SET kind='games',target=2,progress=MIN(progress,2) WHERE kind='quiz' AND completed=0")
    db.execute(
        "UPDATE miniapp_decor_positions SET scene='home' "
        "WHERE item_key IN ('bed','frog','berry_bush','tree','feeder') AND scene='lawn'"
    )
    db.commit()


WEEKLY_QUESTS = {
    "messages": ("Напиши 25 сообщений в беседе", 25),
    "care": ("Выполни 3 выпавших ежедневных задания по уходу", 3),
    "games": ("Сыграй в 2 мини-игры", 2),
}
QUIZ_QUESTIONS = (
    ("Как называют детёныша кошки?", ("Котёнок", "Щенок", "Жеребёнок"), 1),
    ("Сколько лап у здоровой кошки?", ("Две", "Четыре", "Шесть"), 2),
    ("Что кошка обычно делает, когда ей спокойно и приятно?", ("Мурлычет", "Квакает", "Каркает"), 1),
    ("Как называется домик или место для кошачьего туалета?", ("Лоток", "Аквариум", "Клетка"), 1),
    ("Какой звук обычно издаёт кошка?", ("Мяу", "Гав", "Му"), 1),
    ("Что кошке удобно точить о когтеточку?", ("Когти", "Усы", "Хвост"), 1),
    ("Какой из этих продуктов лучше дать кошке как обычное питьё?", ("Свежую воду", "Газировку", "Кофе"), 1),
    ("Какая часть тела помогает кошке держать равновесие?", ("Хвост", "Ухо", "Нос"), 1),
    ("Когда кошки чаще всего видят в темноте лучше людей?", ("При слабом свете", "В полной темноте без света", "Никак"), 1),
    ("Как называется врач для животных?", ("Ветеринар", "Повар", "Пилот"), 1),
    ("Что кошке нужно для безопасной игры?", ("Игрушка", "Стекло", "Открытое окно"), 1),
    ("Какой орган кошка часто использует для умывания?", ("Язык", "Локоть", "Колено"), 1),
)

LOGIC_QUESTIONS = (
    ("Продолжи ряд: 2, 4, 8, 16, ?", ("32", "тридцать два"), ("24", "32", "34", "36")),
    ("Сколько месяцев в году имеют 28 дней?", ("12", "двенадцать"), ("1", "2", "11", "12")),
    ("Что принадлежит тебе, но другие произносят это чаще тебя?", ("имя", "моё имя", "мое имя"), ("имя", "фамилия", "возраст", "адрес")),
    ("У стола четыре угла. Один угол отпилили. Сколько углов стало?", ("5", "пять"), ("3", "4", "5", "6")),
    ("Продолжи ряд Фибоначчи: 1, 1, 2, 3, 5, ?", ("8", "восемь"), ("7", "8", "9", "10")),
    ("Сколько будет 60 + 25?", ("85", "восемьдесят пять"), ("75", "80", "85", "95")),
    ("Что тяжелее: килограмм железа или килограмм пуха?", ("одинаково", "одинаковый вес", "одинаковый"), ("одинаково", "железо", "пух")),
    ("У двух отцов и двух сыновей три яблока, каждому досталось по одному. Сколько их было?", ("3", "три"), ("2", "3", "4", "6")),
    ("Какое число лишнее: 2, 4, 6, 9, 10?", ("9", "девять"), ("2", "6", "9", "10")),
    ("Столица Франции?", ("париж",), ("Париж", "Рим", "Мадрид", "Берлин")),
    ("Столица Японии?", ("токио",), ("Пекин", "Токио", "Сеул", "Осака")),
    ("Сколько сторон у шестиугольника?", ("6", "шесть"), ("5", "6", "7", "8")),
    ("Продолжи ряд: 1, 4, 9, 16, ?", ("25", "двадцать пять"), ("20", "24", "25", "36")),
    ("Что можно увидеть с закрытыми глазами?", ("сон", "сны"), ("сон", "звёзды", "комнату", "цвет")),
    ("В корзине 5 яблок. Как раздать их пяти детям, оставив одно яблоко в корзине?", ("отдать яблоко вместе с корзиной", "с корзиной", "корзину"), ("отдать по половине", "отдать яблоко вместе с корзиной", "одно оставить себе", "разрезать яблоки")),
    ("Может ли ноль быть чётным числом?", ("да", "может"), ("Да", "Нет")),
    ("Если сегодня понедельник, будет ли через 7 дней снова понедельник?", ("да", "будет"), ("Да", "Нет")),
)


def _week_start(day: date | None = None) -> date:
    day = day or game._today()
    return day - timedelta(days=day.weekday())


def _ensure_weekly_quest(db: sqlite3.Connection, cat: sqlite3.Row) -> sqlite3.Row:
    week = _week_start().isoformat()
    row = db.execute(
        "SELECT * FROM weekly_quests WHERE cat_id=? AND week_start=?",
        (cat["cat_id"], week),
    ).fetchone()
    if row:
        return row
    kind = random.choice(tuple(WEEKLY_QUESTS))
    target = WEEKLY_QUESTS[kind][1]
    db.execute(
        "INSERT OR IGNORE INTO weekly_quests(cat_id,week_start,kind,target) VALUES(?,?,?,?)",
        (cat["cat_id"], week, kind, target),
    )
    db.commit()
    return db.execute(
        "SELECT * FROM weekly_quests WHERE cat_id=? AND week_start=?",
        (cat["cat_id"], week),
    ).fetchone()


def weekly_status(db: sqlite3.Connection, chat_id: int, user_id: int) -> str:
    cat = _current_cat(db, chat_id, user_id)
    if not cat:
        return "Сначала заведи котика командой /cat Имя."
    quest = _ensure_weekly_quest(db, cat)
    title = WEEKLY_QUESTS[str(quest["kind"])][0]
    progress = min(int(quest["progress"]), int(quest["target"]))
    state = "✅ выполнено" if quest["completed"] else f"{progress}/{quest['target']}"
    stones = 10
    return (
        f"📅 Недельное задание: {title} — {state}.\n"
        f"Награда: +{stones} камушков. Сброс — в понедельник."
    )


def record_weekly_event(
    db: sqlite3.Connection,
    cat: sqlite3.Row,
    event: str,
    amount: int = 1,
    quiz_score: int = 0,
    winner: bool = False,
) -> bool:
    """Record weekly points and quest progress; return True on first quest completion."""
    amount = max(0, int(amount))
    if not amount:
        return False
    week = _week_start().isoformat()
    cat_id, chat_id = int(cat["cat_id"]), int(cat["chat_id"])
    _ensure_weekly_quest(db, cat)
    db.execute(
        "INSERT OR IGNORE INTO weekly_stats(cat_id,chat_id,week_start) VALUES(?,?,?)",
        (cat_id, chat_id, week),
    )
    stats = db.execute(
        "SELECT * FROM weekly_stats WHERE cat_id=? AND week_start=?", (cat_id, week)
    ).fetchone()
    points = 0
    if event == "messages":
        old = int(stats["messages"])
        new = old + amount
        points = new // 5 - old // 5
        db.execute(
            "UPDATE weekly_stats SET messages=?,points=points+? WHERE cat_id=? AND week_start=?",
            (new, points, cat_id, week),
        )
    elif event == "care":
        points = 3 * amount
        db.execute(
            "UPDATE weekly_stats SET care_done=care_done+?,points=points+? WHERE cat_id=? AND week_start=?",
            (amount, points, cat_id, week),
        )
    elif event == "quiz":
        correct = max(0, int(quiz_score))
        points = 2 * correct
        db.execute(
            "UPDATE weekly_stats SET quiz_correct=quiz_correct+?,points=points+? WHERE cat_id=? AND week_start=?",
            (correct, points, cat_id, week),
        )
    elif event == "games":
        points = 3 * amount + (2 if winner else 0)
        db.execute(
            "UPDATE weekly_stats SET games_played=games_played+?,games_won=games_won+?,points=points+? "
            "WHERE cat_id=? AND week_start=?",
            (amount, int(winner), points, cat_id, week),
        )
    else:
        return False
    quest = db.execute(
        "SELECT * FROM weekly_quests WHERE cat_id=? AND week_start=?", (cat_id, week)
    ).fetchone()
    newly_completed = False
    if not quest["completed"] and quest["kind"] == event:
        progress = min(int(quest["target"]), int(quest["progress"]) + amount)
        newly_completed = progress >= int(quest["target"])
        db.execute(
            "UPDATE weekly_quests SET progress=?,completed=? WHERE cat_id=? AND week_start=?",
            (progress, int(newly_completed), cat_id, week),
        )
        if newly_completed:
            fresh_cat = db.execute("SELECT * FROM cats WHERE cat_id=?", (cat_id,)).fetchone()
            game._add_progress(
                db, fresh_cat, xp=0, stones=10,
                stone_source="недельное задание", actor_id=int(fresh_cat["user_id"]),
            )
            db.execute(
                "UPDATE weekly_stats SET points=points+10 WHERE cat_id=? AND week_start=?",
                (cat_id, week),
            )
    db.commit()
    return newly_completed


def leaderboard(db: sqlite3.Connection, chat_id: int) -> str:
    rows = db.execute(
        "SELECT c.name,c.user_id,"
        "COALESCE(SUM(s.points),0) AS points,COALESCE(SUM(s.messages),0) AS messages,"
        "COALESCE(SUM(s.care_done),0) AS care_done,COALESCE(SUM(s.games_played),0) AS games_played "
        "FROM cats c LEFT JOIN weekly_stats s ON s.cat_id=c.cat_id AND s.chat_id=c.chat_id "
        "WHERE c.chat_id=? AND c.cat_id=("
        "SELECT MAX(c2.cat_id) FROM cats c2 WHERE c2.chat_id=c.chat_id AND c2.user_id=c.user_id) "
        "GROUP BY c.cat_id HAVING COALESCE(SUM(s.points),0)>0 "
        "ORDER BY points DESC,c.cat_id ASC LIMIT 10",
        (chat_id,),
    ).fetchall()
    if not rows:
        return "🏆 Таблица лидеров за всё время пока пуста. Начни с сообщений, ухода или мини-игры."
    lines = ["🏆 Таблица лидеров за всё время", "Очки и статистика не сбрасываются вместе с недельным заданием."]
    medals = ("🥇", "🥈", "🥉")
    lines.extend(
        f"{medals[index] if index < 3 else f'{index + 1}.'} "
        f"<a href=\"tg://user?id={int(row['user_id'])}\">{html.escape(str(row['name']))}</a> — "
        f"{row['points']} очк. · "
        f"{row['messages']} сообщ. · уход {row['care_done']} · игр {row['games_played']}"
        for index, row in enumerate(rows)
    )
    return "\n".join(lines)


def publish_due_quiz_questions(db: sqlite3.Connection, send: GameSender) -> None:
    """Post one shared daily question per group at each scheduled local time."""
    now = datetime.now(QUIZ_TIMEZONE)
    day = now.date().isoformat()
    slot: int | None = None
    for index, (hour, minute) in enumerate(QUIZ_TIMES):
        scheduled = datetime(now.year, now.month, now.day, hour, minute, tzinfo=QUIZ_TIMEZONE)
        if scheduled <= now < scheduled + QUIZ_POST_GRACE:
            slot = index
            break
    db.execute(
        "UPDATE daily_quiz_posts SET status='closed' WHERE status='open' AND day<>?",
        (day,),
    )
    db.commit()
    if slot is None:
        return

    groups = db.execute("SELECT DISTINCT chat_id FROM known_users WHERE chat_id<0").fetchall()
    for group in groups:
        chat_id = int(group["chat_id"])
        post = db.execute(
            "SELECT * FROM daily_quiz_posts WHERE chat_id=? AND day=? AND slot=?",
            (chat_id, day, slot),
        ).fetchone()
        if post and post["status"] in {"open", "failed", "closed"}:
            continue
        if post is None:
            used = {
                int(row["question_index"])
                for row in db.execute(
                    "SELECT question_index FROM daily_quiz_posts WHERE chat_id=? AND day=?",
                    (chat_id, day),
                ).fetchall()
            }
            available = [index for index in range(len(QUIZ_QUESTIONS)) if index not in used]
            question_index = random.choice(available or list(range(len(QUIZ_QUESTIONS))))
            cursor = db.execute(
                "INSERT INTO daily_quiz_posts(chat_id,day,slot,question_index,status,created_at) "
                "VALUES(?,?,?,?,?,?)",
                (chat_id, day, slot, question_index, "posting", int(time.time())),
            )
            post_id = int(cursor.lastrowid)
            db.commit()
        else:
            post_id = int(post["post_id"])
            question_index = int(post["question_index"])

        question, options, _ = QUIZ_QUESTIONS[question_index]
        hour, minute = QUIZ_TIMES[slot]
        text = (
            f"🐾 <b>Общая викторина · вопрос {slot + 1}/{QUIZ_DAILY_QUESTIONS}</b>\n"
            f"Сегодня в {hour:02d}:{minute:02d} по Екатеринбургу\n\n{question}\n\n"
            "На вопрос одна попытка; награду получает первый верный ответ. Выбери вариант кнопкой или ответь командой /answer 1, /answer 2 либо /answer 3."
        )
        keyboard = {
            "inline_keyboard": [
                [{"text": f"{choice}. {option}", "callback_data": f"cq:{post_id}:{choice}"}]
                for choice, option in enumerate(options, 1)
            ]
        }
        try:
            sent = send(chat_id, text, parse_mode="HTML", reply_markup=keyboard, auto_delete=False)
        except Exception:
            db.execute("UPDATE daily_quiz_posts SET status='failed' WHERE post_id=?", (post_id,))
            db.commit()
            logging.exception("Could not post daily quiz in chat %s", chat_id)
            continue
        message_id = sent.get("message_id") if isinstance(sent, dict) else None
        db.execute(
            "UPDATE daily_quiz_posts SET message_id=?,status='open' WHERE post_id=?",
            (message_id, post_id),
        )
        db.commit()


def _quiz_status(db: sqlite3.Connection, chat_id: int, user_id: int) -> str:
    cat = _current_cat(db, chat_id, user_id)
    if not cat:
        return "Сначала заведи котика командой /cat Имя."
    today = game._today().isoformat()
    result = db.execute(
        "SELECT answered_count,correct_count,completed FROM daily_quiz_results "
        "WHERE chat_id=? AND user_id=? AND day=?",
        (chat_id, user_id, today),
    ).fetchone()
    answered = int(result["answered_count"]) if result else 0
    correct = int(result["correct_count"]) if result else 0
    wins = int(db.execute(
        "SELECT COUNT(*) FROM daily_quiz_posts WHERE chat_id=? AND day=? AND winner_user_id=?",
        (chat_id, today, user_id),
    ).fetchone()[0])
    if result and result["completed"]:
        progress = f"Сегодня отвечено на все 3 вопроса: {correct}/3 верно; выиграно первым ответом: {wins}/3."
    else:
        progress = f"Сегодня отвечено: {answered}/3; верных ответов: {correct}; выиграно первым ответом: {wins}."
    schedule = ", ".join(f"{hour:02d}:{minute:02d}" for hour, minute in QUIZ_TIMES)
    return (
        f"🐾 Общая викторина беседы: три вопроса в день ({schedule}, Екатеринбург).\n"
        f"{progress}\nНажимай кнопки в сообщениях викторины или используй /answer 1, /answer 2, /answer 3."
    )


def _submit_quiz_answer(
    db: sqlite3.Connection,
    chat_id: int,
    user_id: int,
    post_id: int,
    choice: int,
) -> tuple[str, bool]:
    today = game._today().isoformat()
    post = db.execute(
        "SELECT * FROM daily_quiz_posts WHERE post_id=? AND chat_id=? AND day=? AND status='open'",
        (post_id, chat_id, today),
    ).fetchone()
    if not post:
        return "Этот вопрос уже закрыт или не найден.", False
    if choice not in (1, 2, 3):
        return "Выбери ответ от 1 до 3.", False
    cat = _current_cat(db, chat_id, user_id)
    if not cat:
        return "Сначала заведи котика командой /cat Имя.", False
    question, options, correct_choice = QUIZ_QUESTIONS[int(post["question_index"])]
    is_correct = choice == int(correct_choice)
    try:
        db.execute(
            "INSERT INTO daily_quiz_answers(post_id,chat_id,user_id,cat_id,choice,correct,answered_at) "
            "VALUES(?,?,?,?,?,?,?)",
            (post_id, chat_id, user_id, cat["cat_id"], choice, int(is_correct), int(time.time())),
        )
    except sqlite3.IntegrityError:
        return "Ты уже отвечал(а) на этот вопрос.", False
    db.execute(
        "INSERT INTO daily_quiz_results(chat_id,user_id,day,answered_count,correct_count) VALUES(?,?,?,1,?) "
        "ON CONFLICT(chat_id,user_id,day) DO UPDATE SET "
        "answered_count=answered_count+1,correct_count=correct_count+excluded.correct_count",
        (chat_id, user_id, today, int(is_correct)),
    )
    if is_correct:
        db.execute(
            "UPDATE daily_quiz_posts SET winner_user_id=? WHERE post_id=? AND winner_user_id IS NULL",
            (user_id, post_id),
        )
    db.commit()

    result = db.execute(
        "SELECT * FROM daily_quiz_results WHERE chat_id=? AND user_id=? AND day=?",
        (chat_id, user_id, today),
    ).fetchone()
    completed_now = int(result["answered_count"]) >= QUIZ_DAILY_QUESTIONS and not bool(result["completed"])
    quest_done = False
    first_correct = bool(
        is_correct
        and db.execute(
            "SELECT winner_user_id FROM daily_quiz_posts WHERE post_id=?",
            (post_id,),
        ).fetchone()["winner_user_id"] == user_id
    )
    if first_correct:
        game._add_progress(db, cat, xp=0, stones=2, stone_source="первая победа в викторине", actor_id=user_id)
    if completed_now:
        db.execute(
            "UPDATE daily_quiz_results SET completed=1 WHERE chat_id=? AND user_id=? AND day=? AND completed=0",
            (chat_id, user_id, today),
        )
        db.commit()
        wins = int(db.execute(
            "SELECT COUNT(*) FROM daily_quiz_posts WHERE chat_id=? AND day=? AND winner_user_id=?",
            (chat_id, today, user_id),
        ).fetchone()[0])
        quest_done = record_weekly_event(db, cat, "quiz", quiz_score=wins)

    if first_correct:
        response = "🏆 Первый правильный ответ! +2 камушка."
    elif is_correct:
        response = "✅ Верно, но награду за этот вопрос уже забрал первый ответивший."
    else:
        response = f"❌ Неверно. Правильный ответ: {options[int(correct_choice) - 1]}."
    if completed_now:
        wins = int(db.execute(
            "SELECT COUNT(*) FROM daily_quiz_posts WHERE chat_id=? AND day=? AND winner_user_id=?",
            (chat_id, today, user_id),
        ).fetchone()[0])
        response += f"\n📊 Дневной результат: {result['correct_count']}/3 верно, выиграно вопросов: {wins}/3."
        if quest_done:
            response += " Недельное задание выполнено!"
    return response, True


def _quiz_command(
    db: sqlite3.Connection,
    chat_id: int,
    user_id: int,
    command: str,
    args: list[str],
    send: GameSender,
) -> None:
    if command == "quiz":
        send(chat_id, _quiz_status(db, chat_id, user_id))
        return
    if not args or args[0] not in {"1", "2", "3"}:
        send(chat_id, "Выбери вариант: /answer 1, /answer 2 или /answer 3.")
        return
    today = game._today().isoformat()
    post = db.execute(
        "SELECT p.* FROM daily_quiz_posts p LEFT JOIN daily_quiz_answers a "
        "ON a.post_id=p.post_id AND a.user_id=? "
        "WHERE p.chat_id=? AND p.day=? AND p.status='open' AND a.post_id IS NULL "
        "ORDER BY p.slot DESC LIMIT 1",
        (user_id, chat_id, today),
    ).fetchone()
    if not post:
        send(chat_id, "Пока нет вопроса, на который ты ещё не ответил(а). Проверь расписание командой /quiz.")
        return
    response, _ = _submit_quiz_answer(db, chat_id, user_id, int(post["post_id"]), int(args[0]))
    send(chat_id, response)


def handle_quiz_callback(
    db: sqlite3.Connection,
    callback: dict[str, Any],
    send: GameSender,
    answer_callback: Callable[[str, str], Any],
) -> bool:
    data = str(callback.get("data", ""))
    if not data.startswith("cq:"):
        return False
    query_id = str(callback.get("id", ""))
    user_id = int(callback.get("from", {}).get("id", 0))
    message = callback.get("message", {})
    chat_id = int(message.get("chat", {}).get("id", 0))
    try:
        _, post_id_text, choice_text = data.split(":", 2)
        post_id, choice = int(post_id_text), int(choice_text)
        response, accepted = _submit_quiz_answer(db, chat_id, user_id, post_id, choice)
    except (ValueError, TypeError):
        response, accepted = "Не получилось прочитать ответ. Попробуй ещё раз.", False
    answer_callback(query_id, response[:190])
    if not accepted and response.startswith("Сначала заведи котика") and chat_id:
        send(chat_id, response)
    return True


def finalize_auto_feed(
    db: sqlite3.Connection, cat: sqlite3.Row, daily: sqlite3.Row
) -> sqlite3.Row:
    """Use one stored feeder fish at day end, before missed-care mood changes."""
    if daily["fed"]:
        return daily
    current = db.execute(
        "SELECT feeder_food,mood,in_shelter FROM cats WHERE cat_id=?", (cat["cat_id"],)
    ).fetchone()
    if not current or int(current["feeder_food"]) < 1 or int(current["in_shelter"] or 0):
        return daily
    mood_room = max(0, game._max_mood(cat) - int(current["mood"]))
    mood_added = min(mood_room, 3 + mood_bonus_for_cat(db, cat))
    db.execute(
        "UPDATE cats SET feeder_food=feeder_food-1,mood=mood+?,shelter_warning_at=NULL,"
        "shelter_warning_sent=0 WHERE cat_id=?",
        (mood_added, cat["cat_id"]),
    )
    task_needs_reward = daily["task"] == "feed" and not bool(daily["task_done"])
    db.execute(
        "UPDATE cat_days SET fed=1,task_done=CASE WHEN task='feed' THEN 1 ELSE task_done END "
        "WHERE cat_id=? AND day=?",
        (cat["cat_id"], daily["day"]),
    )
    if task_needs_reward:
        _extra_xp, extra_stones = task_bonus_for_cat(db, cat)
        game._add_progress(
            db, cat, xp=0, stones=2 + extra_stones,
            stone_source="ежедневное задание", actor_id=int(cat["user_id"]),
        )
        record_weekly_event(db, cat, "care")
    return db.execute(
        "SELECT * FROM cat_days WHERE cat_id=? AND day=?",
        (cat["cat_id"], daily["day"]),
    ).fetchone()


def _pair(user_a: int, user_b: int) -> tuple[int, int]:
    return (user_a, user_b) if user_a < user_b else (user_b, user_a)


def _current_cat(db: sqlite3.Connection, chat_id: int, user_id: int) -> sqlite3.Row | None:
    return game._current_cat(db, chat_id, user_id)


def _cat_for(db: sqlite3.Connection, chat_id: int, user_id: int) -> sqlite3.Row | None:
    cat, _, notices = game._prepare_cat(db, chat_id, user_id)
    return cat


def _known_user(db: sqlite3.Connection, chat_id: int, user_id: int) -> dict[str, Any] | None:
    row = db.execute(
        "SELECT user_id,username,first_name FROM known_users WHERE chat_id=? AND user_id=?",
        (chat_id, user_id),
    ).fetchone()
    if not row:
        return None
    return {"id": int(row["user_id"]), "username": row["username"], "first_name": row["first_name"]}


def _target(
    db: sqlite3.Connection, chat_id: int, message: dict[str, Any], args: list[str]
) -> dict[str, Any] | None:
    reply = message.get("reply_to_message", {}).get("from")
    if reply and reply.get("id"):
        return {
            "id": int(reply["id"]),
            "username": reply.get("username"),
            "first_name": reply.get("first_name", "участник"),
        }
    for arg in args:
        if not arg.startswith("@"):
            continue
        username = arg[1:].lower()
        row = db.execute(
            "SELECT user_id,username,first_name FROM known_users WHERE chat_id=? AND username=?",
            (chat_id, username),
        ).fetchone()
        if row:
            return {"id": int(row["user_id"]), "username": row["username"], "first_name": row["first_name"]}
    return None


FUN_TEXT_ALIASES = {
    "кинуть": "snowball",
    "поцеловать": "kiss",
    "шипперим": "ship",
    "шиппирим": "ship",
    "шип": "ship",
    "кусь": "bite",
    "погода": "weather",
    "гадание": "fortune",
}


def _fun_text_parts(text: str) -> tuple[str, list[str]] | None:
    parts = (text or "").strip().split()
    if not parts:
        return None
    word = parts[0].lstrip("!").strip(".,:;!?…").casefold().replace("ё", "е")
    aliases = {key.replace("ё", "е"): value for key, value in FUN_TEXT_ALIASES.items()}
    command = aliases.get(word)
    return (command, parts[1:]) if command else None


def is_fun_text_command(text: str) -> bool:
    """True for supported plain-text commands, regardless of capitalization."""
    return _fun_text_parts(text) is not None


def _fun_target_from_user(user: dict[str, Any]) -> dict[str, Any] | None:
    try:
        user_id = int(user.get("id", 0))
    except (TypeError, ValueError):
        return None
    if not user_id:
        return None
    return {
        "id": user_id,
        "username": user.get("username"),
        "first_name": user.get("first_name") or "участник",
    }


def _fun_targets(
    db: sqlite3.Connection, chat_id: int, message: dict[str, Any]
) -> list[dict[str, Any]]:
    text = str(message.get("text", ""))
    found: list[dict[str, Any]] = []
    seen: set[int] = set()

    def add(user: dict[str, Any] | None) -> None:
        if not user:
            return
        user_id = int(user["id"])
        if user_id not in seen:
            seen.add(user_id)
            found.append(user)

    # Explicit mentions, including Telegram's clickable text mentions.
    for entity in message.get("entities", []) or []:
        if entity.get("type") == "text_mention":
            add(_fun_target_from_user(entity.get("user", {})))
    for username in re.findall(r"(?<![\w])@([A-Za-z0-9_]{3,})", text):
        row = db.execute(
            "SELECT user_id,username,first_name FROM known_users WHERE chat_id=? AND LOWER(username)=? LIMIT 1",
            (chat_id, username.casefold()),
        ).fetchone()
        if row:
            add({"id": int(row["user_id"]), "username": row["username"], "first_name": row["first_name"]})
    # Reply-to is a reliable target even when no username is visible.
    reply_user = (message.get("reply_to_message") or {}).get("from")
    add(_fun_target_from_user(reply_user or {}))
    return found


def _fun_user_link(user: dict[str, Any]) -> str:
    user_id = int(user["id"])
    visible = f"@{user['username']}" if user.get("username") else str(user.get("first_name") or "котик")
    return f'<a href="tg://user?id={user_id}">{html.escape(visible)}</a>'


def _weather_description(code: int) -> str:
    if code == 0:
        return "ясно"
    if code == 1:
        return "преимущественно ясно"
    if code == 2:
        return "переменная облачность"
    if code == 3:
        return "пасмурно"
    if code in (45, 48):
        return "туман"
    if code in (51, 53, 55, 56, 57):
        return "морось"
    if code in (61, 63, 65, 66, 67):
        return "дождь"
    if code in (71, 73, 75, 77):
        return "снег"
    if code in (80, 81, 82):
        return "ливневый дождь"
    if code in (85, 86):
        return "снегопад"
    if code in (95, 96, 99):
        return "гроза"
    return "переменная погода"


def _weather_command(chat_id: int, city: str, send: GameSender) -> None:
    if not city:
        send(chat_id, "Укажи город, например: /погода Екатеринбург или !Погода Казань.")
        return
    try:
        geocode_url = "https://geocoding-api.open-meteo.com/v1/search?" + urllib.parse.urlencode({
            "name": city, "count": 1, "language": "ru", "format": "json",
        })
        with urllib.request.urlopen(geocode_url, timeout=8) as response:
            places = json.loads(response.read().decode("utf-8")).get("results") or []
        if not places:
            send(chat_id, f"🌦 Не нашёл город «{city}». Проверь написание и попробуй ещё раз.")
            return
        place = places[0]
        forecast_url = "https://api.open-meteo.com/v1/forecast?" + urllib.parse.urlencode({
            "latitude": place["latitude"],
            "longitude": place["longitude"],
            "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max",
            "forecast_days": 2,
            "timezone": "auto",
        })
        with urllib.request.urlopen(forecast_url, timeout=8) as response:
            daily = json.loads(response.read().decode("utf-8")).get("daily", {})
        names = [place.get("name"), place.get("admin1"), place.get("country")]
        place_name = ", ".join(dict.fromkeys(name for name in names if name))
        lines = [f"🌦 Погода: {place_name}"]
        dates = daily.get("time", [])
        codes = daily.get("weather_code", [])
        highs = daily.get("temperature_2m_max", [])
        lows = daily.get("temperature_2m_min", [])
        rain = daily.get("precipitation_probability_max", [])
        for index, label in enumerate(("Сегодня", "Завтра")):
            if index >= len(dates):
                continue
            try:
                pretty_date = datetime.strptime(dates[index], "%Y-%m-%d").strftime("%d.%m")
                temperature = f"{round(lows[index])}…{round(highs[index])}°C"
                condition = _weather_description(int(codes[index]))
                rain_text = f", осадки до {rain[index]}%" if index < len(rain) and rain[index] is not None else ""
            except (IndexError, TypeError, ValueError):
                continue
            lines.append(f"{label} ({pretty_date}): {condition}, {temperature}{rain_text}.")
        if len(lines) > 1:
            lines.append("Источник: Open-Meteo.com · CC BY 4.0 · данные адаптированы: https://creativecommons.org/licenses/by/4.0/")
            send(chat_id, "\n".join(lines))
        else:
            send(chat_id, "🌦 Не удалось получить прогноз на эти даты.")
    except Exception as exc:
        logging.warning("Weather lookup failed for %r: %s", city, exc)
        send(chat_id, "🌦 Сейчас не удалось получить прогноз. Попробуй чуть позже.")


def handle_fun_text_message(
    db: sqlite3.Connection, message: dict[str, Any], send: GameSender
) -> bool:
    """Handle friendly commands sent as ordinary text or with a leading !."""
    parsed = _fun_text_parts(str(message.get("text", "")))
    if not parsed:
        return False
    command, args = parsed
    chat_id = int(message.get("chat", {}).get("id", 0))
    actor = _fun_target_from_user(message.get("from", {}))
    if not chat_id or not actor:
        return True
    if command == "fortune":
        send(chat_id, "🔮 Предсказание на 2027 год:\n" + random.choice(FORTUNES_2027))
        return True
    if command == "weather":
        _weather_command(chat_id, " ".join(args).strip(), send)
        return True

    targets = _fun_targets(db, chat_id, message)
    if command == "kiss":
        if not targets:
            send(chat_id, "Чтобы поцеловать котика, ответь на его сообщение или укажи @username: !поцеловать @username.")
            return True
        forwarded = dict(message)
        forwarded["reply_to_message"] = {"from": targets[0]}
        _relationship_command(db, forwarded, "kiss", [], send)
        return True

    if command == "ship":
        if len(targets) >= 2:
            pair = targets[:2]
        elif targets:
            pair = [actor, targets[0]]
        elif "меня" in str(message.get("text", "")).casefold():
            candidates = db.execute(
                "SELECT DISTINCT user_id FROM cats WHERE chat_id=? AND in_shelter=0 AND user_id<>?",
                (chat_id, int(actor["id"])),
            ).fetchall()
            if not candidates:
                send(chat_id, "Пока некого шипперить: нужен ещё один участник с котиком в беседе.")
                return True
            chosen = random.choice(candidates)
            selected = _known_user(db, chat_id, int(chosen["user_id"]))
            pair = [actor, selected] if selected else []
        else:
            send(chat_id, "Укажи двух участников: !шипперим @ник1 @ник2, или напиши !шип меня.")
            return True
        if len(pair) < 2 or int(pair[0]["id"]) == int(pair[1]["id"]):
            send(chat_id, "Нужно выбрать двух разных участников для шипперинга.")
            return True
        send(
            chat_id,
            f"💘 Котикам {_fun_user_link(pair[0])} и {_fun_user_link(pair[1])} вас выбрала судьба для построения отношений! Целуйтесь 😽",
            parse_mode="HTML",
        )
        return True

    if not targets:
        verb = "кинуть снежок" if command == "snowball" else "сделать кусь"
        alias = "!кинуть @username" if command == "snowball" else "!кусь @username"
        send(chat_id, f"Чтобы {verb}, ответь на сообщение участника или напиши {alias}.")
        return True
    target = targets[0]
    if int(target["id"]) == int(actor["id"]):
        send(chat_id, "Выбери другого участника — себя задевать не нужно.")
        return True
    if command == "snowball":
        location = random.choices(("в лапки", "в тело", "по голове"), weights=(40, 40, 20), k=1)[0]
        send(
            chat_id,
            f"❄️ {_fun_user_link(actor)} кинул снежок в {_fun_user_link(target)} и попал {location}!",
            parse_mode="HTML",
        )
    else:
        send(
            chat_id,
            f"😼 {_fun_user_link(actor)} сделал кусь {_fun_user_link(target)}! 🐾",
            parse_mode="HTML",
        )
    return True


def _display_user(db: sqlite3.Connection, chat_id: int, user_id: int) -> str:
    user = _known_user(db, chat_id, user_id)
    if not user:
        return "котик"
    if user.get("username"):
        return f"@{user['username']}"
    return str(user.get("first_name") or "котик")


def _active_relationship(db: sqlite3.Connection, chat_id: int, user_id: int) -> sqlite3.Row | None:
    return db.execute(
        "SELECT * FROM relationships WHERE chat_id=? AND status='active' AND (user_a=? OR user_b=?) "
        "ORDER BY created_on DESC LIMIT 1",
        (chat_id, user_id, user_id),
    ).fetchone()


def _partner_id(relation: sqlite3.Row, user_id: int) -> int:
    return int(relation["user_b"] if int(relation["user_a"]) == user_id else relation["user_a"])


def _active_marriage(db: sqlite3.Connection, chat_id: int, user_id: int) -> sqlite3.Row | None:
    return db.execute(
        "SELECT * FROM marriages WHERE chat_id=? AND status='married' AND (user_a=? OR user_b=?) "
        "ORDER BY married_on DESC LIMIT 1",
        (chat_id, user_id, user_id),
    ).fetchone()


def _family_kittens(db: sqlite3.Connection, chat_id: int, user_id: int) -> list[sqlite3.Row]:
    return db.execute(
        "SELECT * FROM mini_kittens WHERE chat_id=? AND (user_a=? OR user_b=?) ORDER BY kitten_id",
        (chat_id, user_id, user_id),
    ).fetchall()


def _pair_kittens(
    db: sqlite3.Connection, chat_id: int, user_a: int, user_b: int
) -> list[sqlite3.Row]:
    user_a, user_b = _pair(user_a, user_b)
    return db.execute(
        "SELECT * FROM mini_kittens WHERE chat_id=? AND user_a=? AND user_b=? ORDER BY kitten_id",
        (chat_id, user_a, user_b),
    ).fetchall()


def _kitten_ability(rarity: str) -> str:
    return KITTEN_ABILITIES.get(rarity, "без особого бонуса")


def task_bonus_for_cat(db: sqlite3.Connection, cat: sqlite3.Row) -> tuple[int, int]:
    row = db.execute(
        "SELECT k.rarity FROM active_kittens a JOIN mini_kittens k ON k.kitten_id=a.kitten_id "
        "WHERE a.chat_id=? AND a.user_id=? AND k.status='active' LIMIT 1",
        (cat["chat_id"], cat["user_id"]),
    ).fetchone()
    return (0, 1 if row and row["rarity"] == "superrare" else 0)


def mood_bonus_for_cat(db: sqlite3.Connection, cat: sqlite3.Row) -> int:
    row = db.execute(
        "SELECT k.rarity FROM active_kittens a JOIN mini_kittens k ON k.kitten_id=a.kitten_id "
        "WHERE a.chat_id=? AND a.user_id=? AND k.status='active' LIMIT 1",
        (cat["chat_id"], cat["user_id"]),
    ).fetchone()
    return 1 if row and row["rarity"] == "medium" else 0


def _maybe_roll_kitten(
    db: sqlite3.Connection, chat_id: int, user_id: int, partner_id: int, send: GameSender
) -> None:
    marriage = _active_marriage(db, chat_id, user_id)
    if not marriage or _partner_id(marriage, user_id) != partner_id:
        return
    day = game._today()
    reciprocal = db.execute(
        "SELECT COUNT(*) FROM relationship_actions WHERE chat_id=? AND day=? AND action='kiss' "
        "AND ((user_id=? AND target_id=?) OR (user_id=? AND target_id=?))",
        (chat_id, day.isoformat(), user_id, partner_id, partner_id, user_id),
    ).fetchone()[0]
    if int(reciprocal) < 2:
        return
    kittens = int(db.execute(
        "SELECT COUNT(*) FROM mini_kittens WHERE chat_id=? AND user_a=? AND user_b=?",
        (chat_id, marriage["user_a"], marriage["user_b"]),
    ).fetchone()[0])
    if kittens >= 3:
        send(chat_id, "🐾 У вашей семьи уже есть три мини-котёнка — больше мест пока нет.")
        return
    married_on = date.fromisoformat(marriage["married_on"])
    week_index = max(0, (day - married_on).days // 7)
    cursor = db.execute(
        "INSERT OR IGNORE INTO marriage_weekly_rolls(chat_id,user_a,user_b,week_index) VALUES(?,?,?,?)",
        (chat_id, marriage["user_a"], marriage["user_b"], week_index),
    )
    if not cursor.rowcount:
        return
    if random.random() >= KITTEN_CHANCE:
        db.commit()
        send(chat_id, "🐾 На этой неделе мини-котёнок пока не появился. Попробуйте снова на следующей неделе.")
        return
    rarity = random.choices(
        [item[0] for item in KITTEN_RARITIES], weights=[item[1] for item in KITTEN_RARITIES], k=1
    )[0]
    db.execute(
        "INSERT INTO mini_kittens(chat_id,user_a,user_b,rarity,status,created_on) VALUES(?,?,?,?,?,?)",
        (chat_id, marriage["user_a"], marriage["user_b"], rarity, "pending", day.isoformat()),
    )
    db.commit()
    send(
        chat_id,
        f"🎉 В семье появился мини-котёнок редкости «{KITTEN_RARITY_NAMES[rarity]}»! "
        "Дайте ему имя командой /namekitten Имя — тогда он появится в /family.",
    )


def _marriage_command(
    db: sqlite3.Connection, message: dict[str, Any], command: str, args: list[str], send: GameSender
) -> None:
    chat_id = int(message["chat"]["id"])
    user_id = int(message.get("from", {}).get("id", 0))
    today = game._today()

    if command in {"marry", "acceptmarriage", "declinemarriage", "cancelmarriage"}:
        send(
            chat_id,
            "💍 Заявления и ответы теперь в Mini App: открой /cat → «Мой кот 2D» → «Котоуслуги» → «Моя семья».",
            reply_markup={"inline_keyboard": [[game._cat_2d_button(chat_id, user_id)]]},
        )
        return

    if command == "family":
        relation = _active_relationship(db, chat_id, user_id)
        marriage = _active_marriage(db, chat_id, user_id)
        partner_id: int | None = None
        if marriage:
            partner_id = _partner_id(marriage, user_id)
            status = f"💍 Вы в браке с {_display_user(db, chat_id, partner_id)} с {marriage['married_on']}."
        elif relation:
            partner_id = _partner_id(relation, user_id)
            days = max(0, (today - date.fromisoformat(relation["created_on"])).days)
            status = (
                f"💞 Вы в паре с {_display_user(db, chat_id, partner_id)} {days} дней. "
                "Заявление в ЗАГС можно подать через Котоуслуги за 10 камушков."
            )
        else:
            status = "Ты пока не в семье. Добавь друга в Котоуслугах и подай заявление в ЗАГС за 10 камушков."
        kittens = (
            _pair_kittens(db, chat_id, user_id, partner_id)
            if partner_id is not None
            else _family_kittens(db, chat_id, user_id)
        )
        active = db.execute(
            "SELECT kitten_id FROM active_kittens WHERE chat_id=? AND user_id=?",
            (chat_id, user_id),
        ).fetchone()
        count_text = f"Мини-котята в этой семье: {len(kittens)}/3" if partner_id is not None else f"Мини-котята в коллекции: {len(kittens)} (до 3 на пару)"
        lines = [f"🏠 Семья: {status}", count_text]
        for row in kittens:
            if row["status"] == "pending":
                lines.append(
                    f"• #{row['kitten_id']} ждёт имени — {KITTEN_RARITY_NAMES[row['rarity']].capitalize()}. "
                    "Завершить создание: /namekitten Имя"
                )
            else:
                selected = " · активен" if active and int(active["kitten_id"]) == int(row["kitten_id"]) else ""
                lines.append(
                    f"• #{row['kitten_id']} {row['name']} — {KITTEN_RARITY_NAMES[row['rarity']]}{selected}: "
                    f"{_kitten_ability(row['rarity'])}"
                )
        if not kittens:
            lines.append("Мини-котят пока нет.")
        send(chat_id, "\n".join(lines))
        return

    if command == "namekitten":
        kitten_id: int | None = int(args[0]) if args and args[0].isdigit() else None
        name_args = args[1:] if kitten_id is not None else args
        name = game._cat_name(name_args)
        if name is None:
            send(chat_id, "Назови мини-котёнка: /namekitten Имя. Если их несколько, укажи номер: /namekitten ID Имя.")
            return
        if kitten_id is None:
            pending = db.execute(
                "SELECT * FROM mini_kittens WHERE chat_id=? AND status='pending' AND (user_a=? OR user_b=?) "
                "ORDER BY kitten_id DESC LIMIT 1",
                (chat_id, user_id, user_id),
            ).fetchone()
        else:
            pending = db.execute(
                "SELECT * FROM mini_kittens WHERE chat_id=? AND kitten_id=? AND status='pending' AND (user_a=? OR user_b=?)",
                (chat_id, kitten_id, user_id, user_id),
            ).fetchone()
        if not pending:
            send(chat_id, "У вашей семьи нет мини-котёнка, который ждёт имени. Проверь /family.")
            return
        db.execute(
            "UPDATE mini_kittens SET name=?,status='active' WHERE kitten_id=?",
            (name, pending["kitten_id"]),
        )
        for parent_id in (int(pending["user_a"]), int(pending["user_b"])):
            db.execute(
                "INSERT OR IGNORE INTO active_kittens(chat_id,user_id,kitten_id) VALUES(?,?,?)",
                (chat_id, parent_id, pending["kitten_id"]),
            )
        db.commit()
        send(
            chat_id,
            f"🐱 Мини-котёнка назвали {name}! Редкость: {KITTEN_RARITY_NAMES[pending['rarity']]}. "
            f"Способность: {_kitten_ability(pending['rarity'])}. Выбрать активного: /activekitten {pending['kitten_id']}.",
        )
        return

    if command == "activekitten":
        if not args or not args[0].isdigit():
            send(chat_id, "Укажи номер мини-котёнка из /family, например /activekitten 2. Команда /activekitten 0 отключает бонус.")
            return
        kitten_id = int(args[0])
        if kitten_id == 0:
            db.execute("DELETE FROM active_kittens WHERE chat_id=? AND user_id=?", (chat_id, user_id))
            db.commit()
            send(chat_id, "Бонус мини-котёнка отключён.")
            return
        kitten = db.execute(
            "SELECT * FROM mini_kittens WHERE chat_id=? AND kitten_id=? AND status='active' AND (user_a=? OR user_b=?)",
            (chat_id, kitten_id, user_id, user_id),
        ).fetchone()
        if not kitten:
            send(chat_id, "Не нашёл такого мини-котёнка в твоей семье. Посмотри список: /family.")
            return
        db.execute(
            "INSERT INTO active_kittens(chat_id,user_id,kitten_id) VALUES(?,?,?) "
            "ON CONFLICT(chat_id,user_id) DO UPDATE SET kitten_id=excluded.kitten_id",
            (chat_id, user_id, kitten_id),
        )
        db.commit()
        send(chat_id, f"✨ Теперь активный мини-котёнок — {kitten['name']}. Способность: {_kitten_ability(kitten['rarity'])}.")
        return

    if command == "marry":
        target = _target(db, chat_id, message, args)
        if not target:
            send(chat_id, "Предложение можно сделать партнёру: /marry @username или ответом на его сообщение.")
            return
        target_id = int(target["id"])
        relation = _active_relationship(db, chat_id, user_id)
        if not relation or _partner_id(relation, user_id) != target_id:
            send(chat_id, "Сначала нужно быть парой с этим участником.")
            return
        days = (today - date.fromisoformat(relation["created_on"])).days
        if days < MARRIAGE_WAIT_DAYS or int(relation["trust"]) < MARRIAGE_TRUST_REQUIRED:
            send(
                chat_id,
                f"Для предложения нужно быть парой минимум {MARRIAGE_WAIT_DAYS} дней и иметь доверие "
                f"{MARRIAGE_TRUST_REQUIRED}/100. Сейчас: {max(0, days)} дней, доверие {relation['trust']}.",
            )
            return
        if _active_marriage(db, chat_id, user_id) or _active_marriage(db, chat_id, target_id):
            send(chat_id, "Один из вас уже состоит в браке.")
            return
        proposer_cat = _current_cat(db, chat_id, user_id)
        if not proposer_cat or int(proposer_cat["stones"]) < MARRIAGE_COST:
            send(chat_id, f"На предложение и свадьбу нужно накопить {MARRIAGE_COST} камушков.")
            return
        user_a, user_b = _pair(user_id, target_id)
        old = db.execute(
            "SELECT status,proposed_on FROM marriages WHERE chat_id=? AND user_a=? AND user_b=?",
            (chat_id, user_a, user_b),
        ).fetchone()
        if (
            old and old["status"] == "proposed"
            and (today - date.fromisoformat(old["proposed_on"])).days <= 3
        ):
            send(chat_id, "Предложение этой паре уже отправлено. Дождитесь ответа или отмените его командой /cancelmarriage.")
            return
        db.execute(
            "INSERT INTO marriages(chat_id,user_a,user_b,status,proposed_by,proposed_on) VALUES(?,?,?,'proposed',?,?) "
            "ON CONFLICT(chat_id,user_a,user_b) DO UPDATE SET status='proposed',proposed_by=excluded.proposed_by,proposed_on=excluded.proposed_on,married_on=NULL,ended_on=NULL",
            (chat_id, user_a, user_b, user_id, today.isoformat()),
        )
        db.commit()
        send(chat_id, f"💍 {_display_user(db, chat_id, user_id)} сделал(а) предложение {_display_user(db, chat_id, target_id)}! Ответь /acceptmarriage или /declinemarriage. Свадьба стоит по {MARRIAGE_COST} камушков каждому.")
        return

    if command in {"acceptmarriage", "declinemarriage"}:
        proposal = db.execute(
            "SELECT * FROM marriages WHERE chat_id=? AND status='proposed' AND (user_a=? OR user_b=?) "
            "ORDER BY proposed_on DESC LIMIT 1",
            (chat_id, user_id, user_id),
        ).fetchone()
        if not proposal or int(proposal["proposed_by"]) == user_id:
            send(chat_id, "Для тебя нет ожидающего предложения руки и сердца.")
            return
        if command == "declinemarriage":
            db.execute(
                "UPDATE marriages SET status='declined',ended_on=? WHERE chat_id=? AND user_a=? AND user_b=?",
                (today.isoformat(), chat_id, proposal["user_a"], proposal["user_b"]),
            )
            db.commit()
            send(chat_id, "Предложение отклонено. Отношения продолжаются.")
            return
        if (today - date.fromisoformat(proposal["proposed_on"])).days > 3:
            db.execute(
                "UPDATE marriages SET status='expired' WHERE chat_id=? AND user_a=? AND user_b=?",
                (chat_id, proposal["user_a"], proposal["user_b"]),
            )
            db.commit()
            send(chat_id, "Предложение уже истекло. Партнёр может сделать его снова.")
            return
        proposer = int(proposal["proposed_by"])
        relation = _active_relationship(db, chat_id, user_id)
        proposer_cat = _current_cat(db, chat_id, proposer)
        acceptor_cat = _current_cat(db, chat_id, user_id)
        if (
            not relation
            or _partner_id(relation, user_id) != proposer
            or (today - date.fromisoformat(relation["created_on"])).days < MARRIAGE_WAIT_DAYS
            or int(relation["trust"]) < MARRIAGE_TRUST_REQUIRED
        ):
            send(chat_id, "Условия предложения больше не выполнены. Проверьте статус пары через /family.")
            return
        if (
            not proposer_cat or not acceptor_cat
            or int(proposer_cat["stones"]) < MARRIAGE_COST
            or int(acceptor_cat["stones"]) < MARRIAGE_COST
        ):
            send(chat_id, f"Для свадьбы каждому нужно {MARRIAGE_COST} камушков. Пока предложение остаётся открытым.")
            return
        game.change_stones(db, proposer_cat, -MARRIAGE_COST, "свадьба", proposer)
        game.change_stones(db, acceptor_cat, -MARRIAGE_COST, "свадьба", user_id)
        db.execute(
            "UPDATE marriages SET status='married',married_on=?,ended_on=NULL WHERE chat_id=? AND user_a=? AND user_b=?",
            (today.isoformat(), chat_id, proposal["user_a"], proposal["user_b"]),
        )
        db.execute(
            "DELETE FROM marriage_weekly_rolls WHERE chat_id=? AND user_a=? AND user_b=?",
            (chat_id, proposal["user_a"], proposal["user_b"]),
        )
        db.commit()
        send(chat_id, f"💍🎉 {_display_user(db, chat_id, proposal['user_a'])} и {_display_user(db, chat_id, proposal['user_b'])} поженились! О семье: /family.")
        return

    if command == "cancelmarriage":
        proposal = db.execute(
            "SELECT * FROM marriages WHERE chat_id=? AND status='proposed' AND proposed_by=? ORDER BY proposed_on DESC LIMIT 1",
            (chat_id, user_id),
        ).fetchone()
        if not proposal:
            send(chat_id, "У тебя нет отправленного предложения, которое можно отменить.")
            return
        db.execute(
            "UPDATE marriages SET status='cancelled',ended_on=? WHERE chat_id=? AND user_a=? AND user_b=?",
            (today.isoformat(), chat_id, proposal["user_a"], proposal["user_b"]),
        )
        db.commit()
        send(chat_id, "Предложение отменено.")
        return

    if command == "divorce":
        marriage = _active_marriage(db, chat_id, user_id)
        if not marriage:
            send(chat_id, "Ты сейчас не состоишь в браке.")
            return
        db.execute(
            "UPDATE marriages SET status='divorced',ended_on=? WHERE chat_id=? AND user_a=? AND user_b=?",
            (today.isoformat(), chat_id, marriage["user_a"], marriage["user_b"]),
        )
        db.execute(
            "UPDATE relationships SET status='ended',ended_on=? WHERE chat_id=? AND user_a=? AND user_b=?",
            (today.isoformat(), chat_id, marriage["user_a"], marriage["user_b"]),
        )
        db.execute(
            "DELETE FROM relationship_progress WHERE chat_id=? AND user_a=? AND user_b=?",
            (chat_id, marriage["user_a"], marriage["user_b"]),
        )
        db.commit()
        send(chat_id, "💔 Вы развелись. Мини-котята остаются в семейном альбоме обоих родителей.")


def _ensure_pair_cats(
    db: sqlite3.Connection, chat_id: int, user_a: int, user_b: int, send: GameSender
) -> bool:
    missing: list[int] = []
    for user_id in (user_a, user_b):
        cat = _cat_for(db, chat_id, user_id)
        if not cat:
            missing.append(user_id)
    if missing:
        if user_a in missing:
            send(chat_id, "Сначала заведи своего котика командой /cat Имя.")
        else:
            send(chat_id, f"У {_display_user(db, chat_id, user_b)} пока нет котика. Ему нужно выполнить /cat Имя.")
        return False
    return True


def _relationship_command(
    db: sqlite3.Connection, message: dict[str, Any], command: str, args: list[str], send: GameSender
) -> None:
    chat_id = int(message["chat"]["id"])
    user_id = int(message.get("from", {}).get("id", 0))
    relation = _active_relationship(db, chat_id, user_id)
    if command == "breakup":
        if not relation:
            send(chat_id, "Сейчас ты ни с кем не в паре.")
            return
        if _active_marriage(db, chat_id, user_id):
            send(chat_id, "Вы в браке. Для расставания используйте /divorce.")
            return
        partner = _partner_id(relation, user_id)
        requested = _target(db, chat_id, message, args)
        if requested and int(requested["id"]) != partner:
            send(chat_id, "Укажи текущего партнёра ответом на его сообщение или оставь команду без цели.")
            return
        db.execute(
            "UPDATE relationships SET status='ended',ended_on=? WHERE chat_id=? AND user_a=? AND user_b=?",
            (game._today().isoformat(), chat_id, relation["user_a"], relation["user_b"]),
        )
        db.execute(
            "DELETE FROM relationship_progress WHERE chat_id=? AND user_a=? AND user_b=?",
            (chat_id, relation["user_a"], relation["user_b"]),
        )
        db.commit()
        send(
            chat_id,
            f"💔 {_display_user(db, chat_id, user_id)} и {_display_user(db, chat_id, partner)} решили расстаться. "
            "Каждый может начать новые отношения позже.",
        )
        return

    if command in {"relationship", "jealous"}:
        if relation:
            partner = _partner_id(relation, user_id)
            trust = int(relation["trust"])
            feeling = "Партнёр немного ревнует." if trust < 75 else "В паре всё спокойно."
            if command == "jealous":
                send(chat_id, f"💚 Доверие с {_display_user(db, chat_id, partner)}: {trust}/100. {feeling}")
            else:
                send(chat_id, f"💞 Ты в паре с {_display_user(db, chat_id, partner)}. Доверие: {trust}/100. {feeling}")
            return
        rows = db.execute(
            "SELECT user_a,user_b,COUNT(*) AS days FROM relationship_progress "
            "WHERE chat_id=? AND (user_a=? OR user_b=?) AND a_action=1 AND b_action=1 "
            "GROUP BY user_a,user_b ORDER BY days DESC LIMIT 5",
            (chat_id, user_id, user_id),
        ).fetchall()
        if not rows:
            send(chat_id, "Ты пока не в паре. Для взаимной симпатии используйте /kiss @username в разные дни.")
            return
        progress = [
            f"{_display_user(db, chat_id, int(row['user_b'] if int(row['user_a']) == user_id else row['user_a']))}: "
            f"{min(RELATIONSHIP_DAYS, int(row['days']))}/{RELATIONSHIP_DAYS} взаимных дней"
            for row in rows
        ]
        send(chat_id, "💌 Путь к отношениям\n" + "\n".join(progress))
        return

    target = _target(db, chat_id, message, args)
    if not target:
        send(chat_id, "Ответь на сообщение участника или укажи @username, например /kiss @username.")
        return
    target_id = int(target["id"])
    if target_id == user_id:
        send(chat_id, "Себя целовать не нужно — найди котика для взаимной симпатии.")
        return
    if not _ensure_pair_cats(db, chat_id, user_id, target_id, send):
        return

    if command == "hug":
        if not relation or _partner_id(relation, user_id) != target_id:
            send(chat_id, "Обнимашки доступны партнёру. Для начала отношений используйте взаимные /kiss.")
            return
        day = game._today().isoformat()
        try:
            db.execute(
                "INSERT INTO relationship_actions(chat_id,user_id,target_id,day,action) VALUES(?,?,?,?,?)",
                (chat_id, user_id, target_id, day, "hug"),
            )
        except sqlite3.IntegrityError:
            send(chat_id, "Сегодня ты уже отправлял обнимашки этому котику.")
            return
        cat = _current_cat(db, chat_id, user_id)
        boost = 10
        db.execute(
            "UPDATE relationships SET trust=MIN(100,trust+?) WHERE chat_id=? AND user_a=? AND user_b=?",
            (boost, chat_id, relation["user_a"], relation["user_b"]),
        )
        db.commit()
        send(chat_id, f"🤗 {_display_user(db, chat_id, user_id)} обнял(а) партнёра. Доверие выросло на {boost}.")
        return

    # A kiss outside an active couple builds reciprocal affection. If the sender
    # already has a partner, it counts as a breach of trust instead.
    relation = _active_relationship(db, chat_id, user_id)
    if relation:
        partner = _partner_id(relation, user_id)
        if partner == target_id:
            day = game._today().isoformat()
            try:
                db.execute(
                    "INSERT INTO relationship_actions(chat_id,user_id,target_id,day,action) VALUES(?,?,?,?,?)",
                    (chat_id, user_id, target_id, day, "kiss"),
                )
            except sqlite3.IntegrityError:
                send(chat_id, "Ты уже выражал чувства партнёру сегодня.")
                return
            db.execute(
                "UPDATE relationships SET trust=MIN(100,trust+5) WHERE chat_id=? AND user_a=? AND user_b=?",
                (chat_id, relation["user_a"], relation["user_b"]),
            )
            db.commit()
            send(chat_id, f"💞 {_display_user(db, chat_id, user_id)} отправил(а) партнёру воздушный поцелуй. Доверие +5.")
            _maybe_roll_kitten(db, chat_id, user_id, target_id, send)
            return
        day = game._today().isoformat()
        try:
            db.execute(
                "INSERT INTO relationship_actions(chat_id,user_id,target_id,day,action) VALUES(?,?,?,?,?)",
                (chat_id, user_id, target_id, day, "jealousy"),
            )
        except sqlite3.IntegrityError:
            send(chat_id, "Сегодня ревность уже разгоралась; повторно доверие не меняется.")
            return
        trust = max(0, int(relation["trust"]) - 25)
        status = "ended" if trust == 0 else "active"
        db.execute(
            "UPDATE relationships SET trust=?,status=?,ended_on=CASE WHEN ?='ended' THEN ? ELSE ended_on END "
            "WHERE chat_id=? AND user_a=? AND user_b=?",
            (trust, status, status, day, chat_id, relation["user_a"], relation["user_b"]),
        )
        if status == "ended":
            db.execute(
                "UPDATE marriages SET status='divorced',ended_on=? WHERE chat_id=? AND user_a=? AND user_b=? AND status='married'",
                (day, chat_id, relation["user_a"], relation["user_b"]),
            )
        db.commit()
        if status == "ended":
            send(chat_id, f"😿 Поцелуй на стороне разрушил доверие. {_display_user(db, chat_id, user_id)} и {_display_user(db, chat_id, partner)} расстались.")
        else:
            send(chat_id, f"😾 {_display_user(db, chat_id, partner)} ревнует: доверие снизилось до {trust}/100. /hug поможет помириться.")
        return

    target_relation = _active_relationship(db, chat_id, target_id)
    if target_relation:
        send(chat_id, f"У {_display_user(db, chat_id, target_id)} уже есть партнёр.")
        return

    user_a, user_b = _pair(user_id, target_id)
    day = game._today().isoformat()
    db.execute(
        "INSERT OR IGNORE INTO relationship_progress(chat_id,user_a,user_b,day) VALUES(?,?,?,?)",
        (chat_id, user_a, user_b, day),
    )
    col = "a_action" if user_id == user_a else "b_action"
    cursor = db.execute(
        f"UPDATE relationship_progress SET {col}=1 WHERE chat_id=? AND user_a=? AND user_b=? AND day=? AND {col}=0",
        (chat_id, user_a, user_b, day),
    )
    if not cursor.rowcount:
        send(chat_id, "Сегодня ты уже выражал(а) симпатию этому котику.")
        return
    db.commit()
    progress = db.execute(
        "SELECT COUNT(*) FROM relationship_progress WHERE chat_id=? AND user_a=? AND user_b=? "
        "AND a_action=1 AND b_action=1",
        (chat_id, user_a, user_b),
    ).fetchone()[0]
    this_day = db.execute(
        "SELECT a_action,b_action FROM relationship_progress WHERE chat_id=? AND user_a=? AND user_b=? AND day=?",
        (chat_id, user_a, user_b, day),
    ).fetchone()
    if int(progress) >= RELATIONSHIP_DAYS:
        if _active_relationship(db, chat_id, user_id) or _active_relationship(db, chat_id, target_id):
            send(chat_id, "Сначала нужно завершить текущие отношения.")
            return
        db.execute(
            "INSERT INTO relationships(chat_id,user_a,user_b,status,trust,created_on) VALUES(?,?,?,'active',100,?) "
            "ON CONFLICT(chat_id,user_a,user_b) DO UPDATE SET status='active',trust=100,created_on=excluded.created_on,ended_on=NULL",
            (chat_id, user_a, user_b, day),
        )
        db.execute(
            "DELETE FROM relationship_progress WHERE chat_id=? AND user_a=? AND user_b=?",
            (chat_id, user_a, user_b),
        )
        db.commit()
        send(chat_id, f"💞 {_display_user(db, chat_id, user_a)} и {_display_user(db, chat_id, user_b)} стали парой! Команда /relationship покажет статус.")
    elif this_day["a_action"] and this_day["b_action"]:
        send(chat_id, f"💞 Взаимная симпатия! Уже {progress}/{RELATIONSHIP_DAYS} дней. Продолжайте в разные дни, чтобы стать парой.")
    else:
        send(chat_id, f"💌 Симпатия отправлена {_display_user(db, chat_id, target_id)}. Для пары нужны взаимные действия в разные дни: {progress}/{RELATIONSHIP_DAYS} взаимных дней.")


def _item_key(name: str) -> str | None:
    return ITEM_ALIASES.get(name.casefold())


def _item_count(db: sqlite3.Connection, cat_id: int, item_key: str) -> int:
    row = db.execute(
        "SELECT quantity FROM cat_items WHERE cat_id=? AND item_key=?",
        (cat_id, item_key),
    ).fetchone()
    return int(row["quantity"]) if row else 0


def _tree_visible(db: sqlite3.Connection, cat_id: int) -> bool:
    row = db.execute(
        "SELECT is_active FROM cat_items WHERE cat_id=? AND item_key='tree' AND quantity>0",
        (cat_id,),
    ).fetchone()
    return bool(row and row["is_active"])


def _feeder_capacity(cat: sqlite3.Row) -> int:
    level = min(3, max(1, int(cat["feeder_level"] or 1)))
    return FEEDER_LEVEL_CAPACITY[level]


def _upgrade_feeder(
    db: sqlite3.Connection, user_id: int, cat: sqlite3.Row, target_level: int,
) -> str:
    if not _item_count(db, int(cat["cat_id"]), "feeder"):
        return "Сначала купи автокормушку в магазине котика."
    current_level = min(3, max(1, int(cat["feeder_level"] or 1)))
    if target_level != current_level + 1 or target_level not in FEEDER_UPGRADE_COST:
        return f"Сейчас у котика автокормушка {current_level} уровня. Улучшать можно по порядку до 3 уровня."
    cost = FEEDER_UPGRADE_COST[target_level]
    if not game.change_stones(
        db, cat, -cost, "улучшение автокормушки", user_id,
        f"уровень {current_level} → {target_level}",
    ):
        return f"Для улучшения до {target_level} уровня нужно {cost} камушков. Сейчас у котика {cat['stones']}."
    db.execute("UPDATE cats SET feeder_level=? WHERE cat_id=?", (target_level, cat["cat_id"]))
    db.commit()
    capacity = FEEDER_LEVEL_CAPACITY[target_level]
    return f"⬆️ Автокормушка улучшена до {target_level} уровня! Теперь она вмещает {capacity} рыбок. Потрачено {cost} камушков."


def _purchase_item(
    db: sqlite3.Connection, user_id: int,
    cat: sqlite3.Row, item_key: str,
) -> str:
    title, cost, _detail = ITEMS[item_key]
    if item_key in {"feeder", "tree"} and _item_count(db, int(cat["cat_id"]), item_key):
        if item_key == "feeder":
            return "У котика уже есть автокормушка. Пополнить её можно в разделе «Инвентарь» команды /cat."
        return "У котика уже есть ёлочка. Показывай или скрывай её через инвентарь команды /cat."
    if int(cat["stones"]) < cost:
        return f"{title} стоит {cost} камушков, сейчас у котика {cat['stones']}."
    game.change_stones(db, cat, -cost, "покупка предмета", user_id, title)
    db.execute(
        "INSERT INTO cat_items(cat_id,item_key,quantity) VALUES(?,?,1) "
        "ON CONFLICT(cat_id,item_key) DO UPDATE SET quantity=quantity+1",
        (cat["cat_id"], item_key),
    )
    db.commit()
    if item_key == "tree":
        return f"🎄 Ёлочка куплена! Потрачено {cost} камушков. Включить её можно в инвентаре команды /cat."
    return f"🛍️ Куплено: {title}. Потрачено {cost} камушков."


def _shop_page(
    db: sqlite3.Connection, cat: sqlite3.Row, user_id: int,
) -> tuple[str, dict[str, Any]]:
    lines = [f"🛒 Магазин котика {cat['name']}", f"Баланс: 🪨 {cat['stones']} камушков"]
    buttons: list[list[dict[str, str]]] = []
    for key, (title, cost, _detail) in ITEMS.items():
        quantity = _item_count(db, int(cat["cat_id"]), key)
        stock = " · уже есть" if key in {"feeder", "tree"} and quantity else ""
        buttons.append([{
            "text": f"{title} · {cost} 🪨{stock}",
            "callback_data": f"shop:item:{user_id}:{key}",
        }])
    buttons.append([{"text": "🐱 Назад к котику", "callback_data": f"cat:profile:{user_id}"}])
    return "\n\n".join(lines), {"inline_keyboard": buttons}


def _shop_item_page(
    db: sqlite3.Connection, cat: sqlite3.Row, user_id: int, item_key: str,
    bot_username: str = "",
) -> tuple[str, dict[str, Any]]:
    title, cost, _detail = ITEMS[item_key]
    quantity = _item_count(db, int(cat["cat_id"]), item_key)
    unique_item = item_key in {"feeder", "tree"}
    state = "\nУже есть у котика." if unique_item and quantity else ""
    text = (
        f"🛍️ {title}\nЦена: {cost} камушков\n"
        f"Баланс котика: {cat['stones']} камушков\n\n{ITEM_INFO[item_key]}{state}"
    )
    buttons: list[list[dict[str, str]]] = []
    if not (unique_item and quantity):
        if item_key == "robbery" and bot_username:
            token = _create_crime_session(
                db, int(cat["chat_id"]), user_id, item_key, paid=False,
            )
            buttons.append([{
                "text": "🔒 Купить в личке с ботом",
                "url": f"https://t.me/{bot_username}?start=crime_{token}",
            }])
        else:
            buttons.append([{"text": f"Купить · {cost} 🪨", "callback_data": f"shop:buy:{user_id}:{item_key}"}])
    buttons.extend([
        [{"text": "← К предметам", "callback_data": f"shop:open:{user_id}"}],
        [{"text": "🐱 Назад к котику", "callback_data": f"cat:profile:{user_id}"}],
    ])
    return text, {"inline_keyboard": buttons}


def _refill_feeder(db: sqlite3.Connection, cat: sqlite3.Row) -> str:
    if not _item_count(db, int(cat["cat_id"]), "feeder"):
        return "У котика пока нет автокормушки. Её можно купить в магазине из /cat."
    capacity = _feeder_capacity(cat)
    room = max(0, capacity - int(cat["feeder_food"]))
    load = min(room, int(cat["fish"]))
    if load < 1:
        if room < 1:
            return f"Автокормушка уже полная: {capacity}/{capacity} рыбок."
        return "Для автокормушки нужна рыбка. Рыбки пополняются за обычные сообщения в беседе."
    db.execute(
        "UPDATE cats SET fish=fish-?,feeder_food=feeder_food+? WHERE cat_id=?",
        (load, load, cat["cat_id"]),
    )
    db.commit()
    return f"🤖 Автокормушка пополнена на {load} {_count_form(load, 'день', 'дня', 'дней')}: теперь в ней {int(cat['feeder_food']) + load}/{capacity} рыбок."


def _inventory_page(db: sqlite3.Connection, cat: sqlite3.Row, user_id: int) -> tuple[str, dict[str, Any]]:
    rows = db.execute(
        "SELECT item_key,quantity FROM cat_items WHERE cat_id=? AND quantity>0 ORDER BY item_key",
        (cat["cat_id"],),
    ).fetchall()
    lines = [f"🎒 Инвентарь {cat['name']}", f"🐟 Рыбки: {int(cat['fish'])}/12"]
    if rows:
        lines.extend(f"• {ITEMS[row['item_key']][0]} × {row['quantity']}" for row in rows if row["item_key"] in ITEMS)
    else:
        lines.append("Пока здесь пусто.")
    buttons: list[list[dict[str, str]]] = []
    if _item_count(db, int(cat["cat_id"]), "feeder"):
        level = min(3, max(1, int(cat["feeder_level"] or 1)))
        capacity = _feeder_capacity(cat)
        lines.append(
            f"🤖 Автокормушка · уровень {level}: {int(cat['feeder_food'])}/{capacity} рыбок "
            f"(до {capacity} дней без ручного кормления)"
        )
        buttons.append([{"text": "🤖 Пополнить автокормушку", "callback_data": f"shop:refill:{user_id}"}])
        if level < 3:
            next_level = level + 1
            cost = FEEDER_UPGRADE_COST[next_level]
            buttons.append([{
                "text": f"⬆️ Улучшить до {next_level} уровня · {cost} 🪨",
                "callback_data": f"shop:upgrade:{user_id}:{next_level}",
            }])
    if _item_count(db, int(cat["cat_id"]), "tree"):
        visible = _tree_visible(db, int(cat["cat_id"]))
        lines.append(f"🎄 Ёлочка: {'показывается в Mini App' if visible else 'скрыта'}")
        buttons.append([{
            "text": "🙈 Скрыть ёлочку" if visible else "🎄 Показать ёлочку",
            "callback_data": f"shop:tree:{user_id}",
        }])
    buttons.extend([
        [{"text": "🛒 Магазин", "callback_data": f"shop:open:{user_id}"}],
        [{"text": "🐱 Назад к котику", "callback_data": f"cat:profile:{user_id}"}],
    ])
    return "\n".join(lines), {"inline_keyboard": buttons}


def _item_command(
    db: sqlite3.Connection, message: dict[str, Any], command: str, args: list[str], send: GameSender
) -> None:
    chat_id = int(message["chat"]["id"])
    user_id = int(message.get("from", {}).get("id", 0))
    cat, _, notices = game._prepare_cat(db, chat_id, user_id)
    game._send_notices(send, chat_id, notices)
    if not cat:
        send(chat_id, "Сначала заведи котика командой /cat Имя.")
        return
    if command == "items":
        rows = db.execute(
            "SELECT item_key,quantity FROM cat_items WHERE cat_id=? AND quantity>0 ORDER BY item_key",
            (cat["cat_id"],),
        ).fetchall()
        lines = [f"🎒 Вещи {cat['name']}:"]
        if rows:
            lines.extend(f"• {ITEMS[row['item_key']][0]} × {row['quantity']}" for row in rows if row["item_key"] in ITEMS)
        else:
            lines.append("Пока пусто.")
        if _item_count(db, int(cat["cat_id"]), "feeder"):
            lines.append(
                f"Автокормушка {int(cat['feeder_level'] or 1)} уровня загружена: "
                f"{cat['feeder_food']}/{_feeder_capacity(cat)} рыбок."
            )
        send(chat_id, "\n".join(lines))
        return
    if not args:
        send(chat_id, "Выбери предмет кнопкой в магазине карточки /cat.")
        return
    key = _item_key(args[0])
    if not key:
        send(chat_id, "Не знаю такой предмет. Посмотри ассортимент в магазине в карточке /cat.")
        return
    if command == "buy":
        send(chat_id, "Открой /cat → Магазин, выбери товар, прочитай карточку и купи его кнопкой.")
        return

    quantity = _item_count(db, int(cat["cat_id"]), key)
    if quantity < 1:
        send(chat_id, "У котика нет этого предмета. Посмотри ассортимент в магазине в карточке /cat.")
        return
    if key == "feeder":
        send(chat_id, _refill_feeder(db, cat))
        return
    if key in {"robbery", "investigation"}:
        send(chat_id, "Открой карточку /cat → Магазин и выбери предмет кнопкой.")
        return
def _eligible_robbery_targets(
    db: sqlite3.Connection, chat_id: int, owner_id: int, now: int | None = None,
) -> list[sqlite3.Row]:
    now = int(now or time.time())
    return db.execute(
        "SELECT c.*,u.username,u.first_name FROM cats c "
        "LEFT JOIN known_users u ON u.chat_id=c.chat_id AND u.user_id=c.user_id "
        "LEFT JOIN target_robbery_cooldowns r ON r.chat_id=c.chat_id AND r.user_id=c.user_id "
        "WHERE c.chat_id=? AND c.user_id<>? AND c.cat_id=("
        "SELECT MAX(c2.cat_id) FROM cats c2 WHERE c2.chat_id=c.chat_id AND c2.user_id=c.user_id) "
        "AND c.in_shelter=0 AND (c.stones>0 OR c.fish>0) AND COALESCE(r.next_at,0)<=? "
        "ORDER BY c.stones DESC,c.cat_id ASC LIMIT 20",
        (chat_id, owner_id, now),
    ).fetchall()


def _pending_thefts(
    db: sqlite3.Connection, chat_id: int, victim_id: int, now: int | None = None,
) -> list[sqlite3.Row]:
    now = int(now or time.time())
    return db.execute(
        "SELECT * FROM theft_events WHERE chat_id=? AND victim_id=? AND status='pending' "
        "AND created_at>? ORDER BY created_at DESC LIMIT 10",
        (chat_id, victim_id, now - THEFT_INVESTIGATION_SECONDS),
    ).fetchall()


def _user_mention(db: sqlite3.Connection, chat_id: int, user_id: int) -> str:
    user = _known_user(db, chat_id, user_id)
    label = f"@{user['username']}" if user and user.get("username") else (
        user.get("first_name") if user else "участник"
    )
    return f'<a href="tg://user?id={user_id}">{html.escape(str(label))}</a>'


def _count_form(number: int, one: str, few: str, many: str) -> str:
    last_two = number % 100
    if 11 <= last_two <= 14:
        return many
    last = number % 10
    if last == 1:
        return one
    if 2 <= last <= 4:
        return few
    return many


def _next_theft_notice_time(now: int) -> int:
    local_now = datetime.fromtimestamp(now, QUIZ_TIMEZONE)
    next_notice = local_now.replace(hour=10, minute=0, second=0, microsecond=0)
    if next_notice <= local_now:
        next_notice += timedelta(days=1)
    return int(next_notice.timestamp())


def _theft_notice_text(db: sqlite3.Connection, row: sqlite3.Row) -> str:
    victim = _user_mention(db, int(row["chat_id"]), int(row["victim_id"]))
    if row["status"] == "revealed":
        return f"🌙 Ночью пытались обокрасть котика {victim}, но адвокат вернул пропажу."
    stolen: list[str] = []
    stones = int(row["stolen_stones"])
    fish = int(row["stolen_fish"])
    if stones:
        stolen.append(f"{stones} {_count_form(stones, 'камушек', 'камушка', 'камушков')}")
    if fish:
        stolen.append(f"{fish} {_count_form(fish, 'рыбку', 'рыбки', 'рыбок')}")
    return f"🌙 Этой ночью обокрали котика {victim}. У него украли {' и '.join(stolen) or 'ничего'}!"


def publish_due_theft_announcements(db: sqlite3.Connection, send: GameSender) -> None:
    """Publish anonymous successful-theft notices at 10:00 Yekaterinburg time."""
    rows = db.execute(
        "SELECT * FROM theft_events WHERE announce_at>0 AND announce_at<=? AND announced=0 "
        "ORDER BY announce_at,event_id LIMIT 100",
        (int(time.time()),),
    ).fetchall()
    for row in rows:
        send(int(row["chat_id"]), _theft_notice_text(db, row), parse_mode="HTML")
        db.execute("UPDATE theft_events SET announced=1 WHERE event_id=?", (row["event_id"],))
        db.commit()


def _create_crime_session(
    db: sqlite3.Connection, chat_id: int, owner_id: int, item_key: str,
    paid: bool = True,
) -> str:
    token = secrets.token_urlsafe(9)
    now = int(time.time())
    db.execute(
        "INSERT INTO crime_sessions(token,chat_id,owner_id,item_key,created_at,expires_at,status,paid) "
        "VALUES(?,?,?,?,?,?,'pending',?)",
        (token, chat_id, owner_id, item_key, now, now + THEFT_INVESTIGATION_SECONDS, int(paid)),
    )
    return token


def start_crime_session(
    db: sqlite3.Connection, token: str, user_id: int, private_chat_id: int, send: GameSender,
) -> bool:
    session = db.execute(
        "SELECT * FROM crime_sessions WHERE token=? AND owner_id=? AND status='pending'",
        (token, user_id),
    ).fetchone()
    if not session or int(session["expires_at"]) <= int(time.time()):
        send(private_chat_id, "Эта покупка уже устарела. Открой /cat в беседе и начни заново.")
        return True
    chat_id = int(session["chat_id"])
    rows: list[sqlite3.Row]
    buttons: list[list[dict[str, str]]] = []
    if session["item_key"] == "robbery":
        rows = _eligible_robbery_targets(db, chat_id, user_id)
        if not rows:
            db.execute("UPDATE crime_sessions SET status='cancelled' WHERE token=?", (token,))
            if int(session["paid"]):
                cat = _current_cat(db, chat_id, user_id)
                if cat:
                    game.change_stones(
                        db, cat, ITEMS["robbery"][1], "возврат: нет доступных целей", user_id,
                        ITEMS["robbery"][0],
                    )
                db.commit()
                send(private_chat_id, "Подходящих целей нет. Камушки за покупку возвращены.")
            else:
                db.commit()
                send(private_chat_id, "Сейчас нет подходящих целей. Попробуй позже из магазина беседы.")
            return True
        if not int(session["paid"]):
            now = int(time.time())
            cat = _current_cat(db, chat_id, user_id)
            cooldown = db.execute(
                "SELECT next_at FROM robbery_cooldowns WHERE chat_id=? AND user_id=?",
                (chat_id, user_id),
            ).fetchone()
            if cooldown and int(cooldown["next_at"]) > now:
                db.execute("UPDATE crime_sessions SET status='cancelled' WHERE token=?", (token,))
                db.commit()
                send(private_chat_id, "Грабёж доступен раз в 7 дней. Камушки не списаны.")
                return True
            if not cat or int(cat["in_shelter"] or 0) or int(cat["stones"]) < ITEMS["robbery"][1]:
                db.execute("UPDATE crime_sessions SET status='cancelled' WHERE token=?", (token,))
                db.commit()
                send(private_chat_id, "Не хватает камушков или котик сейчас в приюте. Покупка не совершена.")
                return True
            game.change_stones(
                db, cat, -ITEMS["robbery"][1], "покупка предмета", user_id, ITEMS["robbery"][0],
            )
            db.execute("UPDATE crime_sessions SET paid=1 WHERE token=?", (token,))
            db.commit()
        title = "🎭 Выбери цель для грабежа. Успех — 70%; попытка стоит 15 камушков. Выбор виден только тебе."
        for row in rows:
            name = str(row["username"] or row["first_name"] or row["name"])
            buttons.append([{
                "text": f"{name[:24]} · 🪨 {int(row['stones'])}",
                "callback_data": f"crime:target:{token}:{int(row['user_id'])}",
            }])
    else:
        rows = _pending_thefts(db, chat_id, user_id)
        title = "🔎 Выбери недавнюю пропажу для расследования. Шанс раскрыть её — 50%."
        for row in rows:
            stamp = datetime.fromtimestamp(int(row["created_at"]), QUIZ_TIMEZONE).strftime("%d.%m %H:%M")
            buttons.append([{
                "text": f"Кража {stamp} · {int(row['stolen_stones'])} 🪨",
                "callback_data": f"crime:event:{token}:{int(row['event_id'])}",
            }])
    if not rows:
        db.execute("UPDATE crime_sessions SET status='cancelled' WHERE token=?", (token,))
        cat = _current_cat(db, chat_id, user_id)
        if cat and int(session["paid"]):
            item_key = str(session["item_key"])
            game.change_stones(
                db, cat, ITEMS[item_key][1], "возврат: нет доступных целей", user_id,
                ITEMS[item_key][0],
            )
        db.commit()
        send(private_chat_id, "Подходящих целей или краж нет. Камушки за предмет возвращены.")
        return True
    buttons.append([{"text": "Отмена", "callback_data": f"crime:cancel:{token}"}])
    send(private_chat_id, title, reply_markup={"inline_keyboard": buttons}, auto_delete=False)
    return True


def resolve_expired_thefts(db: sqlite3.Connection, send: GameSender) -> None:
    """Release successful robbery proceeds when the 24-hour investigation window closes."""
    cutoff = int(time.time()) - THEFT_INVESTIGATION_SECONDS
    rows = db.execute(
        "SELECT * FROM theft_events WHERE status='pending' AND created_at<=?",
        (cutoff,),
    ).fetchall()
    for row in rows:
        robber = db.execute("SELECT * FROM cats WHERE cat_id=?", (row["robber_cat_id"],)).fetchone()
        if robber and int(row["stolen_stones"]):
            game.change_stones(
                db, robber, int(row["stolen_stones"]), "грабёж: добыча", int(row["robber_id"]),
                f"кража #{row['event_id']}",
            )
        if robber and int(row["stolen_fish"]):
            db.execute(
                "UPDATE cats SET fish=MIN(12,fish+?) WHERE cat_id=?",
                (int(row["stolen_fish"]), robber["cat_id"]),
            )
        db.execute("UPDATE theft_events SET status='expired' WHERE event_id=?", (row["event_id"],))
        db.commit()


def handle_crime_callback(
    db: sqlite3.Connection,
    callback: dict[str, Any],
    send: GameSender,
    answer_callback: Callable[[str, str], Any],
) -> bool:
    data = str(callback.get("data", ""))
    if not data.startswith("crime:"):
        return False
    query_id = str(callback.get("id", ""))
    user_id = int(callback.get("from", {}).get("id", 0))
    parts = data.split(":")
    if len(parts) < 3:
        answer_callback(query_id, "Кнопка устарела.")
        return True
    action, token = parts[1], parts[2]
    session = db.execute(
        "SELECT * FROM crime_sessions WHERE token=? AND owner_id=? AND status='pending'",
        (token, user_id),
    ).fetchone()
    if not session or int(session["expires_at"]) <= int(time.time()):
        answer_callback(query_id, "Покупка устарела. Открой магазин ещё раз.")
        return True
    chat_id = int(session["chat_id"])
    if action == "cancel":
        db.execute("UPDATE crime_sessions SET status='cancelled' WHERE token=?", (token,))
        owner_cat = _current_cat(db, chat_id, user_id)
        if owner_cat and int(session["paid"]):
            refund = ITEMS[str(session["item_key"])][1]
            game.change_stones(
                db, owner_cat, refund, "возврат неиспользованного предмета", user_id,
                ITEMS[str(session["item_key"])][0],
            )
        db.commit()
        answer_callback(query_id, "Выбор отменён." if not int(session["paid"]) else "Выбор отменён, камушки возвращены.")
        return True
    if action == "target" and session["item_key"] == "robbery":
        try:
            target_id = int(parts[3])
        except (IndexError, ValueError):
            answer_callback(query_id, "Цель не найдена.")
            return True
        now = int(time.time())
        cooldown = db.execute(
            "SELECT next_at FROM robbery_cooldowns WHERE chat_id=? AND user_id=?",
            (chat_id, user_id),
        ).fetchone()
        if cooldown and int(cooldown["next_at"]) > now:
            db.execute("UPDATE crime_sessions SET status='cancelled' WHERE token=?", (token,))
            robber_cat = _current_cat(db, chat_id, user_id)
            if robber_cat and int(session["paid"]):
                game.change_stones(
                    db, robber_cat, ITEMS["robbery"][1], "возврат: грабёж уже использован", user_id,
                    ITEMS["robbery"][0],
                )
            db.commit()
            answer_callback(query_id, "Грабёж доступен раз в 7 дней.")
            return True
        target = next(
            (row for row in _eligible_robbery_targets(db, chat_id, user_id, now)
             if int(row["user_id"]) == target_id),
            None,
        )
        robber = _current_cat(db, chat_id, user_id)
        if not target or not robber or int(robber["in_shelter"] or 0):
            db.execute("UPDATE crime_sessions SET status='cancelled' WHERE token=?", (token,))
            if robber and int(session["paid"]):
                game.change_stones(
                    db, robber, ITEMS["robbery"][1], "возврат: цель недоступна", user_id,
                    ITEMS["robbery"][0],
                )
            db.commit()
            answer_callback(query_id, "Цель недоступна. Камушки за покупку возвращены.")
            return True
        db.execute("UPDATE crime_sessions SET status='used' WHERE token=?", (token,))
        if random.random() >= ROBBERY_CHANCE:
            db.execute(
                "INSERT INTO robbery_cooldowns(chat_id,user_id,next_at) VALUES(?,?,?) "
                "ON CONFLICT(chat_id,user_id) DO UPDATE SET next_at=excluded.next_at",
                (chat_id, user_id, now + ROBBERY_COOLDOWN_SECONDS),
            )
            db.commit()
            answer_callback(query_id, "Грабёж не удался. Попытка израсходована.")
            send(int(callback.get("message", {}).get("chat", {}).get("id", 0)), "🙀 План сорвался: котик ничего не украл.")
            return True
        loot_stones = min(ROBBERY_MAX_STONES, int(target["stones"]) * 40 // 100)
        loot_fish = min(1, int(target["fish"]), max(0, game.MAX_FISH - int(robber["fish"])))
        if loot_stones < 1 and loot_fish < 1:
            db.execute("UPDATE crime_sessions SET status='cancelled' WHERE token=?", (token,))
            game.change_stones(
                db, robber, ITEMS["robbery"][1], "возврат: нечего украсть", user_id,
                ITEMS["robbery"][0],
            )
            db.commit()
            answer_callback(query_id, "У цели нечего забрать. Камушки за покупку возвращены.")
            return True
        db.execute(
            "INSERT INTO robbery_cooldowns(chat_id,user_id,next_at) VALUES(?,?,?) "
            "ON CONFLICT(chat_id,user_id) DO UPDATE SET next_at=excluded.next_at",
            (chat_id, user_id, now + ROBBERY_COOLDOWN_SECONDS),
        )
        game.change_stones(
            db, target, -loot_stones, "грабёж: пропажа",
            actor_id=0, details="ночная кража",
        )
        db.execute(
            "UPDATE cats SET fish=fish-? WHERE cat_id=?",
            (loot_fish, target["cat_id"]),
        )
        db.execute(
            "INSERT INTO theft_events(chat_id,robber_id,victim_id,robber_cat_id,victim_cat_id,"
            "stolen_stones,stolen_fish,created_at,status,announce_at) VALUES(?,?,?,?,?,?,?,?,'pending',?)",
            (chat_id, user_id, target_id, robber["cat_id"], target["cat_id"], loot_stones, loot_fish,
             now, _next_theft_notice_time(now)),
        )
        db.execute(
            "INSERT INTO target_robbery_cooldowns(chat_id,user_id,next_at) VALUES(?,?,?) "
            "ON CONFLICT(chat_id,user_id) DO UPDATE SET next_at=excluded.next_at",
            (chat_id, target_id, now + ROBBERY_COOLDOWN_SECONDS),
        )
        db.commit()
        private_chat_id = int(callback.get("message", {}).get("chat", {}).get("id", 0))
        answer_callback(query_id, "План удался. В беседе об этом никто не узнает.")
        send(
            private_chat_id,
            "😼 План удался. В беседе появится только анонимное сообщение в 10:00 по Екатеринбургу. "
            "Добыча перейдёт котику через сутки, если адвокат не раскроет кражу.",
        )
        return True
    if action == "event" and session["item_key"] == "investigation":
        try:
            event_id = int(parts[3])
        except (IndexError, ValueError):
            answer_callback(query_id, "Кража не найдена.")
            return True
        theft = db.execute(
            "SELECT * FROM theft_events WHERE event_id=? AND chat_id=? AND victim_id=? AND status='pending' "
            "AND created_at>?",
            (event_id, chat_id, user_id, int(time.time()) - THEFT_INVESTIGATION_SECONDS),
        ).fetchone()
        if not theft:
            answer_callback(query_id, "Срок расследования истёк или кража уже закрыта.")
            return True
        db.execute("UPDATE crime_sessions SET status='used' WHERE token=?", (token,))
        if random.random() < INVESTIGATION_CHANCE:
            victim = db.execute("SELECT * FROM cats WHERE cat_id=?", (theft["victim_cat_id"],)).fetchone()
            robber = db.execute("SELECT * FROM cats WHERE cat_id=?", (theft["robber_cat_id"],)).fetchone()
            if victim:
                if int(theft["stolen_stones"]):
                    game.change_stones(
                        db, victim, int(theft["stolen_stones"]), "расследование: возврат камушков",
                        user_id, f"кража #{event_id}",
                    )
                if int(theft["stolen_fish"]):
                    db.execute(
                        "UPDATE cats SET fish=MIN(12,fish+?) WHERE cat_id=?",
                        (int(theft["stolen_fish"]), victim["cat_id"]),
                    )
            fine = min(4, int(robber["stones"])) if robber else 0
            if robber and victim and fine:
                game.change_stones(db, robber, -fine, "штраф за грабёж", user_id, f"кража #{event_id}")
                game.change_stones(db, victim, fine, "штраф за грабёж", user_id, f"кража #{event_id}")
            db.execute("UPDATE theft_events SET status='revealed' WHERE event_id=?", (event_id,))
            db.execute(
                "INSERT INTO robbery_cooldowns(chat_id,user_id,next_at) VALUES(?,?,?) "
                "ON CONFLICT(chat_id,user_id) DO UPDATE SET next_at=MAX(next_at,excluded.next_at)",
                (chat_id, int(theft["robber_id"]), int(time.time()) + ROBBERY_COOLDOWN_SECONDS),
            )
            db.commit()
            robber_name = _user_mention(db, chat_id, int(theft["robber_id"]))
            send(
                int(callback.get("message", {}).get("chat", {}).get("id", 0)),
                f"🕵️ Адвокат раскрыл кражу: это был котик {robber_name}. Добыча вернулась, "
                f"штраф — {fine} {_count_form(fine, 'камушек', 'камушка', 'камушков')}; "
                "грабёж для него закрыт на 7 дней. В беседе имя не появится.",
                parse_mode="HTML",
            )
            answer_callback(query_id, "Кража раскрыта, добыча возвращена!")
        else:
            robber = db.execute("SELECT * FROM cats WHERE cat_id=?", (theft["robber_cat_id"],)).fetchone()
            if robber and int(theft["stolen_stones"]):
                game.change_stones(
                    db, robber, int(theft["stolen_stones"]), "грабёж: добыча", int(theft["robber_id"]),
                    f"кража #{event_id}",
                )
            if robber and int(theft["stolen_fish"]):
                db.execute(
                    "UPDATE cats SET fish=MIN(12,fish+?) WHERE cat_id=?",
                    (int(theft["stolen_fish"]), robber["cat_id"]),
                )
            db.execute("UPDATE theft_events SET status='missed' WHERE event_id=?", (event_id,))
            db.commit()
            answer_callback(query_id, "След потерян. Камушки и рыбка пропали.")
        return True
    answer_callback(query_id, "Это действие недоступно для этой покупки.")
    return True


def handle_shop_callback(
    db: sqlite3.Connection,
    callback: dict[str, Any],
    send: GameSender,
    answer_callback: Callable[[str, str], Any],
    edit_message: Callable[..., Any],
    bot_username: str = "",
) -> bool:
    data = str(callback.get("data", ""))
    if not data.startswith("shop:"):
        return False
    query_id = str(callback.get("id", ""))
    user_id = int(callback.get("from", {}).get("id", 0))
    message = callback.get("message", {})
    chat_id = int(message.get("chat", {}).get("id", 0))
    message_id = int(message.get("message_id", 0))
    try:
        parts = data.split(":")
        action = parts[1]
        owner_id = int(parts[2])
        item_key = parts[3] if len(parts) > 3 else ""
    except (IndexError, TypeError, ValueError):
        answer_callback(query_id, "Кнопка магазина устарела. Открой /cat ещё раз.")
        return True
    if user_id != owner_id:
        answer_callback(query_id, "Магазин открыт для владельца котика.")
        return True
    cat, _daily, notices = game._prepare_cat(db, chat_id, user_id)
    game._send_notices(send, chat_id, notices)
    if not cat:
        answer_callback(query_id, "Сначала создай котика командой /cat ИМЯ.")
        return True
    if int(cat["in_shelter"] or 0):
        answer_callback(query_id, "Магазин откроется после выкупа котика из приюта.")
        return True
    if action == "inventory":
        text, markup = _inventory_page(db, cat, user_id)
        edit_message(chat_id, message_id, text, markup)
        answer_callback(query_id, "Инвентарь")
        return True
    if action == "tree":
        if not _item_count(db, int(cat["cat_id"]), "tree"):
            answer_callback(query_id, "Сначала купи ёлочку в магазине.")
            return True
        visible = not _tree_visible(db, int(cat["cat_id"]))
        db.execute(
            "UPDATE cat_items SET is_active=? WHERE cat_id=? AND item_key='tree' AND quantity>0",
            (int(visible), cat["cat_id"]),
        )
        db.commit()
        text, markup = _inventory_page(db, cat, user_id)
        edit_message(chat_id, message_id, text, markup)
        answer_callback(query_id, "Ёлочка показывается в Mini App." if visible else "Ёлочка скрыта.")
        return True
    if action == "refill":
        result = _refill_feeder(db, cat)
        cat = game._current_cat(db, chat_id, user_id)
        text, markup = _inventory_page(db, cat, user_id)
        edit_message(chat_id, message_id, f"{result}\n\n{text}", markup)
        answer_callback(query_id, result[:190])
        return True
    if action == "upgrade":
        try:
            target_level = int(item_key)
        except ValueError:
            answer_callback(query_id, "Не получилось определить уровень улучшения.")
            return True
        result = _upgrade_feeder(db, user_id, cat, target_level)
        cat = game._current_cat(db, chat_id, user_id)
        text, markup = _inventory_page(db, cat, user_id)
        edit_message(chat_id, message_id, f"{result}\n\n{text}", markup)
        answer_callback(query_id, result[:190])
        return True
    if action == "buy":
        if item_key not in ITEMS:
            answer_callback(query_id, "Неизвестный товар.")
            return True
        if item_key == "robbery":
            answer_callback(query_id, "Открой карточку «Устроить грабёж» и нажми «Купить в личке с ботом».")
            return True
        if item_key == "investigation":
            cost = ITEMS[item_key][1]
            if int(cat["stones"]) < cost:
                answer_callback(query_id, f"Не хватает камушков: нужно {cost}.")
                return True
            if not _pending_thefts(db, chat_id, user_id):
                answer_callback(query_id, "За последние сутки у твоего котика не было краж.")
                return True
            game.change_stones(db, cat, -cost, "покупка предмета", user_id, ITEMS[item_key][0])
            token = _create_crime_session(db, chat_id, user_id, item_key)
            db.commit()
            cat = game._current_cat(db, chat_id, user_id)
            detail_text, detail_markup = _shop_item_page(db, cat, user_id, item_key, bot_username)
            edit_message(chat_id, message_id, f"✅ Предмет оплачен.\n\n{detail_text}", detail_markup)
            private = db.execute("SELECT chat_id FROM private_chats WHERE user_id=?", (user_id,)).fetchone()
            if private:
                start_crime_session(db, token, user_id, int(private["chat_id"]), send)
            else:
                link = f"https://t.me/{bot_username}?start=crime_{token}" if bot_username else ""
                markup = {"inline_keyboard": [[{"text": "Открыть личку с ботом", "url": link}]]} if link else None
                send(
                    chat_id,
                    "Чтобы выбрать цель, сначала открой личный диалог с ботом и нажми Start.",
                    reply_markup=markup,
                    auto_delete=False,
                )
            answer_callback(query_id, "Оплачено. Продолжи выбор в личке с ботом.")
            return True
        result = _purchase_item(db, user_id, cat, item_key)
        cat = game._current_cat(db, chat_id, user_id)
        detail_text, detail_markup = _shop_item_page(db, cat, user_id, item_key)
        edit_message(chat_id, message_id, f"{result}\n\n{detail_text}", detail_markup)
        answer_callback(query_id, result[:190])
        return True
    elif action == "item":
        if item_key not in ITEMS:
            answer_callback(query_id, "Неизвестный товар.")
            return True
        text, markup = _shop_item_page(db, cat, user_id, item_key, bot_username)
        db.commit()
        edit_message(chat_id, message_id, text, markup)
        answer_callback(query_id, "Описание предмета")
        return True
    elif action == "open":
        answer_text = "Магазин котика"
    else:
        answer_callback(query_id, "Раздел магазина не найден. Открой /cat ещё раз.")
        return True
    text, markup = _shop_page(db, cat, user_id)
    edit_message(chat_id, message_id, text, markup)
    answer_callback(query_id, answer_text[:190])
    return True


def _has_open_game(db: sqlite3.Connection, chat_id: int, user_id: int) -> bool:
    ttt = db.execute(
        "SELECT 1 FROM ttt_games WHERE chat_id=? AND state IN ('pending','active') AND (player_x=? OR player_o=?) LIMIT 1",
        (chat_id, user_id, user_id),
    ).fetchone()
    race = db.execute(
        "SELECT 1 FROM race_games WHERE chat_id=? AND state='pending' AND (player_a=? OR player_b=?) LIMIT 1",
        (chat_id, user_id, user_id),
    ).fetchone()
    logic = db.execute(
        "SELECT 1 FROM logic_games WHERE chat_id=? AND state='active' AND (player_a=? OR player_b=?) LIMIT 1",
        (chat_id, user_id, user_id),
    ).fetchone()
    lobby = db.execute(
        "SELECT 1 FROM public_game_lobbies WHERE chat_id=? AND owner_id=? AND status='open' AND expires_at>? LIMIT 1",
        (chat_id, user_id, int(time.time())),
    ).fetchone()
    return bool(ttt or race or logic or lobby)


def _game_cats_for_challenge(
    db: sqlite3.Connection,
    chat_id: int,
    user_id: int,
    target_id: int,
    send: GameSender,
) -> tuple[sqlite3.Row, sqlite3.Row] | None:
    if target_id == user_id:
        send(chat_id, "Для игры нужен соперник.")
        return None
    if not _ensure_pair_cats(db, chat_id, user_id, target_id, send):
        return None
    if _has_open_game(db, chat_id, user_id) or _has_open_game(db, chat_id, target_id):
        send(chat_id, "Один из игроков уже ждёт приглашение или играет в другую партию.")
        return None
    cat_a = _current_cat(db, chat_id, user_id)
    cat_b = _current_cat(db, chat_id, target_id)
    if not cat_a or not cat_b:
        return None
    if min(int(cat_a["stones"]), int(cat_b["stones"])) < 1:
        send(chat_id, "У обоих игроков должен быть хотя бы 1 камушек для ставки.")
        return None
    return cat_a, cat_b


def _start_game_invitation(
    db: sqlite3.Connection,
    chat_id: int,
    user_id: int,
    target_id: int,
    game_type: str,
    stake: int,
    send: GameSender,
) -> bool:
    if not 1 <= stake <= MAX_STAKE:
        send(chat_id, f"Ставка должна быть от 1 до {MAX_STAKE} камушков.")
        return False
    cats = _game_cats_for_challenge(db, chat_id, user_id, target_id, send)
    if not cats:
        return False
    if any(int(cat["stones"]) < stake for cat in cats):
        send(chat_id, "У обоих игроков должно хватать камушков на выбранную ставку.")
        return False

    if game_type == "ttt":
        db.execute(
            "INSERT INTO ttt_games(chat_id,player_x,player_o,stake,state,created_at) VALUES(?,?,?,?,?,?)",
            (chat_id, user_id, target_id, stake, "pending", datetime.now(timezone.utc).isoformat()),
        )
        text = (
            f"❎⭕ {_display_user(db, chat_id, user_id)} вызывает {_display_user(db, chat_id, target_id)} "
            f"на крестики-нолики. Ставка: {stake} камушков с каждого. Ответь /accept или /decline."
        )
    elif game_type == "race":
        db.execute(
            "INSERT INTO race_games(chat_id,player_a,player_b,stake,state,created_at) VALUES(?,?,?,?,?,?)",
            (chat_id, user_id, target_id, stake, "pending", datetime.now(timezone.utc).isoformat()),
        )
        text = (
            f"🏁 {_display_user(db, chat_id, user_id)} вызывает {_display_user(db, chat_id, target_id)} "
            f"на котогонку! Ставка — {stake} камушков с каждого. Ответь /accept или /decline."
        )
    else:
        return False
    db.commit()
    send(chat_id, text)
    return True


def _begin_stake_setup(
    db: sqlite3.Connection,
    chat_id: int,
    user_id: int,
    target_id: int,
    game_type: str,
    send: GameSender,
) -> None:
    cats = _game_cats_for_challenge(db, chat_id, user_id, target_id, send)
    if not cats:
        return
    max_available = min(MAX_STAKE, int(cats[0]["stones"]), int(cats[1]["stones"]))
    now = int(time.time())
    db.execute("DELETE FROM pending_game_stakes WHERE expires_at<=?", (now,))
    db.execute("DELETE FROM pending_game_stakes WHERE chat_id=? AND user_id=?", (chat_id, user_id))
    cursor = db.execute(
        "INSERT INTO pending_game_stakes(chat_id,user_id,target_id,game_type,expires_at) VALUES(?,?,?,?,?)",
        (chat_id, user_id, target_id, game_type, now + STAKE_SETUP_TTL_SECONDS),
    )
    setup_id = int(cursor.lastrowid)
    db.commit()

    keyboard_rows = []
    available_presets = [value for value in STAKE_PRESETS if value <= max_available]
    for start in range(0, len(available_presets), 3):
        keyboard_rows.append(
            [
                {"text": f"🪨 {value}", "callback_data": f"gs:{setup_id}:s:{value}"}
                for value in available_presets[start:start + 3]
            ]
        )
    keyboard_rows.append([{"text": "Отмена", "callback_data": f"gs:{setup_id}:x"}])
    game_name = "крестики-нолики" if game_type == "ttt" else "котогонку"
    text = (
        f"🎲 Выбери ставку на {game_name} с {_display_user(db, chat_id, target_id)} кнопкой "
        f"или отправь её числом от 1 до {max_available}. С каждого игрока спишется одинаковая сумма."
    )
    try:
        sent = send(chat_id, text, reply_markup={"inline_keyboard": keyboard_rows})
    except Exception:
        db.execute("DELETE FROM pending_game_stakes WHERE setup_id=?", (setup_id,))
        db.commit()
        raise
    prompt_message_id = sent.get("message_id") if isinstance(sent, dict) else None
    if prompt_message_id:
        db.execute(
            "UPDATE pending_game_stakes SET prompt_message_id=? WHERE setup_id=?",
            (int(prompt_message_id), setup_id),
        )
        db.commit()


def handle_game_stake_callback(
    db: sqlite3.Connection,
    callback: dict[str, Any],
    send: GameSender,
    answer_callback: Callable[[str, str], Any],
) -> bool:
    data = str(callback.get("data", ""))
    if not data.startswith("gs:"):
        return False
    query_id = str(callback.get("id", ""))
    user_id = int(callback.get("from", {}).get("id", 0))
    chat_id = int(callback.get("message", {}).get("chat", {}).get("id", 0))
    try:
        parts = data.split(":")
        setup_id = int(parts[1])
        action = parts[2]
        stake = int(parts[3]) if action == "s" and len(parts) == 4 else 0
    except (IndexError, ValueError):
        answer_callback(query_id, "Не получилось прочитать выбор ставки.")
        return True

    setup = db.execute(
        "SELECT * FROM pending_game_stakes WHERE setup_id=? AND chat_id=?",
        (setup_id, chat_id),
    ).fetchone()
    if not setup:
        answer_callback(query_id, "Время выбора ставки истекло. Запусти команду ещё раз.")
        return True
    if int(setup["user_id"]) != user_id:
        answer_callback(query_id, "Эта настройка игры предназначена другому участнику.")
        return True
    if int(setup["expires_at"]) <= int(time.time()):
        db.execute("DELETE FROM pending_game_stakes WHERE setup_id=?", (setup_id,))
        db.commit()
        answer_callback(query_id, "Время выбора ставки истекло. Запусти команду ещё раз.")
        return True
    if action == "x":
        db.execute("DELETE FROM pending_game_stakes WHERE setup_id=?", (setup_id,))
        db.commit()
        answer_callback(query_id, "Вызов отменён.")
        return True
    if action != "s" or stake < 1 or stake > MAX_STAKE:
        answer_callback(query_id, "Такой ставки нет. Выбери кнопку ещё раз.")
        return True

    started = _start_game_invitation(
        db,
        chat_id,
        user_id,
        int(setup["target_id"]),
        str(setup["game_type"]),
        stake,
        send,
    )
    if started:
        db.execute("DELETE FROM pending_game_stakes WHERE setup_id=?", (setup_id,))
        db.commit()
        answer_callback(query_id, "Вызов отправлен!")
    else:
        answer_callback(query_id, "Проверь сообщение бота и попробуй другую ставку.")
    return True


def handle_pending_game_stake(db: sqlite3.Connection, message: dict[str, Any], send: GameSender) -> bool:
    chat_id = int(message.get("chat", {}).get("id", 0))
    user = message.get("from", {})
    user_id = int(user.get("id", 0))
    if not chat_id or not user_id or user.get("is_bot"):
        return False
    setup = db.execute(
        "SELECT * FROM pending_game_stakes WHERE chat_id=? AND user_id=?",
        (chat_id, user_id),
    ).fetchone()
    if not setup:
        return False

    text = str(message.get("text", "")).strip()
    replied_to_prompt = (
        int(message.get("reply_to_message", {}).get("message_id", 0))
        == int(setup["prompt_message_id"] or 0)
    )
    if not text.isdigit() and not replied_to_prompt:
        return False
    if int(setup["expires_at"]) <= int(time.time()):
        db.execute("DELETE FROM pending_game_stakes WHERE setup_id=?", (setup["setup_id"],))
        db.commit()
        send(chat_id, "Время выбора ставки истекло. Открой /play или запусти /race ещё раз.")
        return True
    if not text.isdigit():
        send(chat_id, f"Отправь ставку целым числом от 1 до {MAX_STAKE}, например 10.")
        return True
    stake = int(text)
    if not 1 <= stake <= MAX_STAKE:
        send(chat_id, f"Ставка должна быть целым числом от 1 до {MAX_STAKE}. Попробуй ещё раз.")
        return True

    started = _start_game_invitation(
        db,
        chat_id,
        user_id,
        int(setup["target_id"]),
        str(setup["game_type"]),
        stake,
        send,
    )
    if started:
        db.execute("DELETE FROM pending_game_stakes WHERE setup_id=?", (setup["setup_id"],))
        db.commit()
    return True


def _game_for_user(db: sqlite3.Connection, chat_id: int, user_id: int, state: str) -> sqlite3.Row | None:
    return db.execute(
        "SELECT * FROM ttt_games WHERE chat_id=? AND state=? AND (player_x=? OR player_o=?) "
        "ORDER BY game_id DESC LIMIT 1",
        (chat_id, state, user_id, user_id),
    ).fetchone()


def _board_text(board: str) -> str:
    cells = [mark if mark != "." else str(index + 1) for index, mark in enumerate(board)]
    return "\n".join((" | ".join(cells[0:3]), "---------", " | ".join(cells[3:6]), "---------", " | ".join(cells[6:9])))


def _winner(board: str) -> str | None:
    lines = ((0, 1, 2), (3, 4, 5), (6, 7, 8), (0, 3, 6), (1, 4, 7), (2, 5, 8), (0, 4, 8), (2, 4, 6))
    for a, b, c in lines:
        if board[a] != "." and board[a] == board[b] == board[c]:
            return board[a]
    return None


def _settle_game(db: sqlite3.Connection, row: sqlite3.Row, winner_id: int | None, send: GameSender, reason: str = "") -> None:
    chat_id = int(row["chat_id"])
    stake = int(row["stake"])
    if winner_id is None:
        for user_id in (int(row["player_x"]), int(row["player_o"])):
            cat = _current_cat(db, chat_id, user_id)
            if cat:
                game.change_stones(db, cat, stake, "возврат ставки: крестики-нолики", details="ничья")
        text = f"🤝 Ничья! Камушки возвращены игрокам: по {stake} каждому."
    else:
        winner_cat = _current_cat(db, chat_id, winner_id)
        if winner_cat:
            game.change_stones(db, winner_cat, stake * 2, "победа: крестики-нолики", winner_id)
        loser_id = int(row["player_o"] if winner_id == int(row["player_x"]) else row["player_x"])
        text = f"🏆 {_display_user(db, chat_id, winner_id)} выиграл(а) {stake * 2} камушков у {_display_user(db, chat_id, loser_id)}!"
    db.execute("UPDATE ttt_games SET state='finished',turn_user=NULL WHERE game_id=?", (row["game_id"],))
    db.commit()
    quest_messages: list[str] = []
    for player_id in (int(row["player_x"]), int(row["player_o"])):
        cat = _current_cat(db, chat_id, player_id)
        if cat and record_weekly_event(db, cat, "games", winner=winner_id == player_id):
            quest_messages.append(f"📅 Недельное задание {cat['name']} выполнено! Награда добавлена.")
    if reason:
        text += f" {reason}"
    if quest_messages:
        text += "\n" + "\n".join(quest_messages)
    send(chat_id, text)


def _ttt_command(
    db: sqlite3.Connection, message: dict[str, Any], command: str, args: list[str], send: GameSender,
    edit_message: Callable[..., Any] | None = None,
) -> None:
    chat_id = int(message["chat"]["id"])
    user_id = int(message.get("from", {}).get("id", 0))
    if command == "cancelgame":
        pending_setup = db.execute(
            "DELETE FROM pending_game_stakes WHERE chat_id=? AND user_id=?",
            (chat_id, user_id),
        )
        if pending_setup.rowcount:
            db.commit()
            send(chat_id, "Настройка ставки отменена.")
            return
    if command == "cancelgame":
        row = db.execute(
            "SELECT * FROM ttt_games WHERE chat_id=? AND state='pending' AND player_x=? ORDER BY game_id DESC LIMIT 1",
            (chat_id, user_id),
        ).fetchone()
        if row:
            db.execute("UPDATE ttt_games SET state='cancelled' WHERE game_id=?", (row["game_id"],))
            db.commit()
            send(chat_id, "Приглашение отменено. Камушки не списывались.")
            return
        race = db.execute(
            "SELECT * FROM race_games WHERE chat_id=? AND state='pending' AND player_a=? ORDER BY race_id DESC LIMIT 1",
            (chat_id, user_id),
        ).fetchone()
        if race:
            db.execute("UPDATE race_games SET state='cancelled' WHERE race_id=?", (race["race_id"],))
            db.commit()
            send(chat_id, "Вызов на котогонку отменён. Камушки не списывались.")
            return
        if not row:
            send(chat_id, "У тебя нет ожидающего приглашения, которое можно отменить.")
            return

    if command in {"accept", "decline"}:
        row = db.execute(
            "SELECT * FROM ttt_games WHERE chat_id=? AND state='pending' AND player_o=? ORDER BY game_id DESC LIMIT 1",
            (chat_id, user_id),
        ).fetchone()
        if not row:
            _race_invitation_reply(db, chat_id, user_id, command, send)
            return
        if command == "decline":
            db.execute("UPDATE ttt_games SET state='declined' WHERE game_id=?", (row["game_id"],))
            db.commit()
            send(chat_id, f"Приглашение от {_display_user(db, chat_id, int(row['player_x']))} отклонено. Камушки не списывались.")
            return
        stake = int(row["stake"])
        player_x = int(row["player_x"])
        cat_x = _current_cat(db, chat_id, player_x)
        cat_o = _current_cat(db, chat_id, user_id)
        if not cat_x or not cat_o or int(cat_x["stones"]) < stake or int(cat_o["stones"]) < stake:
            db.execute("UPDATE ttt_games SET state='declined' WHERE game_id=?", (row["game_id"],))
            db.commit()
            send(chat_id, "Приглашение закрыто: одному из игроков уже не хватает камушков на ставку.")
            return
        game.change_stones(db, cat_x, -stake, "ставка: крестики-нолики", player_x)
        game.change_stones(db, cat_o, -stake, "ставка: крестики-нолики", user_id)
        db.execute(
            "UPDATE ttt_games SET state='active',board='.........',turn_user=? WHERE game_id=?",
            (player_x, row["game_id"]),
        )
        db.commit()
        send(chat_id, f"🎮 Партия началась! {_display_user(db, chat_id, player_x)} — X, ты — O. Ход X. Чтобы поставить знак, напиши /move номер клетки.\n{_board_text('.........')}")
        return

    if command == "resign":
        row = _game_for_user(db, chat_id, user_id, "active")
        if not row:
            logic = db.execute(
                "SELECT * FROM logic_games WHERE chat_id=? AND state='active' AND (player_a=? OR player_b=?) "
                "ORDER BY logic_id DESC LIMIT 1",
                (chat_id, user_id, user_id),
            ).fetchone()
            if logic:
                winner_id = int(logic["player_b"] if user_id == int(logic["player_a"]) else logic["player_a"])
                winner_cat = _current_cat(db, chat_id, winner_id)
                if winner_cat:
                    game.change_stones(db, winner_cat, int(logic["stake"]) * 2, "победа: логическая дуэль", winner_id, "соперник покинул игру")
                db.execute("UPDATE logic_games SET state='finished' WHERE logic_id=?", (logic["logic_id"],))
                db.execute(
                    "UPDATE public_game_lobbies SET status='finished' WHERE chat_id=? AND message_id=? AND status='active'",
                    (chat_id, logic["message_id"]),
                )
                db.commit()
                if edit_message:
                    edit_message(
                        chat_id, int(logic["message_id"] or 0),
                        f"🏁 {_display_user(db, chat_id, user_id)} покинул логическую дуэль. "
                        f"Победил {_display_user(db, chat_id, winner_id)} и получает {int(logic['stake']) * 2} камушков.",
                        {"inline_keyboard": []},
                    )
                    _schedule_game_cleanup(db, chat_id, int(logic["message_id"] or 0))
                send(chat_id, "Ты покинул логическую дуэль.")
                for player_id in (int(logic["player_a"]), int(logic["player_b"])):
                    participant = _current_cat(db, chat_id, player_id)
                    if participant:
                        record_weekly_event(db, participant, "games", winner=player_id == winner_id)
                return
            send(chat_id, "У тебя сейчас нет активной партии.")
            return
        winner_id = int(row["player_o"] if user_id == int(row["player_x"]) else row["player_x"])
        _settle_game(db, row, winner_id, send, "Соперник завершил партию досрочно.")
        if row["board_message_id"] and edit_message:
            db.execute(
                "UPDATE public_game_lobbies SET status='finished' WHERE chat_id=? AND message_id=? AND status='active'",
                (chat_id, row["board_message_id"]),
            )
            db.commit()
            final_row = db.execute("SELECT * FROM ttt_games WHERE game_id=?", (row["game_id"],)).fetchone()
            edit_message(
                chat_id, int(row["board_message_id"]),
                _ttt_status(db, final_row) + f"\n\nПартия завершена досрочно. Победил {_display_user(db, chat_id, winner_id)}.",
                {"inline_keyboard": []},
            )
            _schedule_game_cleanup(db, chat_id, int(row["board_message_id"]))
        return

    row = _game_for_user(db, chat_id, user_id, "active")
    if not row:
        send(chat_id, "У тебя сейчас нет активной партии.")
        return
    if row["board_message_id"]:
        send(chat_id, "В этой партии ход делается нажатием на клетку в сообщении с игровым полем.")
        return
    if int(row["turn_user"] or 0) != user_id:
        send(chat_id, "Сейчас ход соперника.")
        return
    if not args or not args[0].isdigit() or not 1 <= int(args[0]) <= 9:
        send(chat_id, "Укажи номер пустой клетки от 1 до 9: /move 5.")
        return
    index = int(args[0]) - 1
    board = str(row["board"])
    if board[index] != ".":
        send(chat_id, "Эта клетка уже занята. Выбери свободную.")
        return
    mark = "X" if user_id == int(row["player_x"]) else "O"
    board = board[:index] + mark + board[index + 1:]
    winner_mark = _winner(board)
    if winner_mark:
        winner_id = int(row["player_x"] if winner_mark == "X" else row["player_o"])
        db.execute("UPDATE ttt_games SET board=? WHERE game_id=?", (board, row["game_id"]))
        db.commit()
        send(chat_id, f"{_board_text(board)}")
        _settle_game(db, row, winner_id, send)
    elif "." not in board:
        db.execute("UPDATE ttt_games SET board=? WHERE game_id=?", (board, row["game_id"]))
        db.commit()
        send(chat_id, _board_text(board))
        _settle_game(db, row, None, send)
    else:
        next_user = int(row["player_o"] if user_id == int(row["player_x"]) else row["player_x"])
        db.execute("UPDATE ttt_games SET board=?,turn_user=? WHERE game_id=?", (board, next_user, row["game_id"]))
        db.commit()
        send(chat_id, f"{_board_text(board)}\nХод: {_display_user(db, chat_id, next_user)}.")


def _race_invitation_reply(
    db: sqlite3.Connection, chat_id: int, user_id: int, command: str, send: GameSender
) -> None:
    row = db.execute(
        "SELECT * FROM race_games WHERE chat_id=? AND state='pending' AND player_b=? ORDER BY race_id DESC LIMIT 1",
        (chat_id, user_id),
    ).fetchone()
    if not row:
        send(chat_id, "Для тебя нет ожидающего игрового приглашения.")
        return
    if command == "decline":
        db.execute("UPDATE race_games SET state='declined' WHERE race_id=?", (row["race_id"],))
        db.commit()
        send(chat_id, f"Вызов на котогонку от {_display_user(db, chat_id, int(row['player_a']))} отклонён. Камушки не списывались.")
        return
    stake = int(row["stake"])
    player_a = int(row["player_a"])
    player_b = int(row["player_b"])
    cat_a = _current_cat(db, chat_id, player_a)
    cat_b = _current_cat(db, chat_id, player_b)
    if not cat_a or not cat_b or int(cat_a["stones"]) < stake or int(cat_b["stones"]) < stake:
        db.execute("UPDATE race_games SET state='declined' WHERE race_id=?", (row["race_id"],))
        db.commit()
        send(chat_id, "Вызов закрыт: одному из игроков уже не хватает камушков на ставку.")
        return
    score_a = random.randint(1, 12)
    score_b = random.randint(1, 12)
    game.change_stones(db, cat_a, -stake, "ставка: котогонка", player_a)
    game.change_stones(db, cat_b, -stake, "ставка: котогонка", player_b)
    winner_id: int | None = None
    if score_a == score_b:
        game.change_stones(db, cat_a, stake, "возврат ставки: котогонка", details="ничья")
        game.change_stones(db, cat_b, stake, "возврат ставки: котогонка", details="ничья")
        result = f"🤝 Ничья в котогонке! Камушки возвращены. Счёт: {score_a}:{score_b}."
    else:
        winner_id = player_a if score_a > score_b else player_b
        winner_cat_id = cat_a["cat_id"] if score_a > score_b else cat_b["cat_id"]
        winner_cat = cat_a if score_a > score_b else cat_b
        game.change_stones(db, winner_cat, stake * 2, "победа: котогонка", winner_id)
        result = (
            f"🏁 {_display_user(db, chat_id, winner_id)} выиграл(а) котогонку и получает "
            f"{stake * 2} камушков! Счёт: {score_a}:{score_b}."
        )
    db.execute("UPDATE race_games SET state='finished' WHERE race_id=?", (row["race_id"],))
    db.commit()
    quest_messages: list[str] = []
    for player_id in (player_a, player_b):
        participant_cat = _current_cat(db, chat_id, player_id)
        if participant_cat and record_weekly_event(db, participant_cat, "games", winner=winner_id == player_id):
            quest_messages.append(f"📅 Недельное задание {participant_cat['name']} выполнено! Награда добавлена.")
    if quest_messages:
        result += "\n" + "\n".join(quest_messages)
    send(chat_id, result)


def _race_command(
    db: sqlite3.Connection, message: dict[str, Any], args: list[str], send: GameSender
) -> None:
    chat_id = int(message["chat"]["id"])
    user_id = int(message.get("from", {}).get("id", 0))
    target = _target(db, chat_id, message, args)
    if not target:
        send(chat_id, "Ответь командой /race на сообщение соперника, чтобы выбрать ставку кнопкой или числом.")
        return
    target_id = int(target["id"])
    stake = next((int(arg) for arg in args if arg.isdigit()), None)
    if stake is None:
        _begin_stake_setup(db, chat_id, user_id, target_id, "race", send)
        return
    db.execute("DELETE FROM pending_game_stakes WHERE chat_id=? AND user_id=?", (chat_id, user_id))
    db.commit()
    _start_game_invitation(db, chat_id, user_id, target_id, "race", stake, send)


PLAY_NAMES = {"ttt": "крестики-нолики", "race": "котогонка", "logic": "логическая дуэль"}
PLAY_STAKES = (1, 5, 10, 20, 50, 100, 200, 500, 1000)
PLAY_SETUP_TTL = 5 * 60
PUBLIC_LOBBY_TTL = 15 * 60
PUBLIC_LOGIC_TTL = 10 * 60
PUBLIC_TTT_TURN_TTL = 30 * 60


def _play_keyboard(rows: list[list[dict[str, str]]]) -> dict[str, Any]:
    return {"inline_keyboard": rows}


def _edit_game_message(
    edit_message: Callable[..., Any], chat_id: int, message_id: int, text: str,
    keyboard: dict[str, Any] | None = None,
) -> None:
    edit_message(chat_id, message_id, text, keyboard)


def _schedule_game_cleanup(db: sqlite3.Connection, chat_id: int, message_id: int, delay: int = 120) -> None:
    exists = db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='auto_delete_messages'"
    ).fetchone()
    if not exists:
        return
    db.execute(
        "INSERT OR REPLACE INTO auto_delete_messages(chat_id,message_id,delete_at,attempts) VALUES(?,?,?,0)",
        (chat_id, message_id, int(time.time()) + delay),
    )
    db.commit()


def cancel_games_for_shelter(db: sqlite3.Connection, chat_id: int, user_id: int) -> None:
    """Cancel pending or active wagers when a participant's cat enters the shelter."""
    ttt_rows = db.execute(
        "SELECT * FROM ttt_games WHERE chat_id=? AND state IN ('pending','active') "
        "AND (player_x=? OR player_o=?)",
        (chat_id, user_id, user_id),
    ).fetchall()
    for row in ttt_rows:
        if row["state"] == "active":
            for participant_id in (int(row["player_x"]), int(row["player_o"])):
                participant = _current_cat(db, chat_id, participant_id)
                if participant:
                    game.change_stones(
                        db, participant, int(row["stake"]), "возврат ставки: котик в приюте",
                        details="крестики-нолики отменены",
                    )
        db.execute("UPDATE ttt_games SET state='cancelled_shelter',turn_user=NULL WHERE game_id=?", (row["game_id"],))
        if row["board_message_id"]:
            db.execute(
                "UPDATE public_game_lobbies SET status='cancelled' WHERE chat_id=? AND message_id=?",
                (chat_id, row["board_message_id"]),
            )
            _schedule_game_cleanup(db, chat_id, int(row["board_message_id"]))

    logic_rows = db.execute(
        "SELECT * FROM logic_games WHERE chat_id=? AND state='active' AND (player_a=? OR player_b=?)",
        (chat_id, user_id, user_id),
    ).fetchall()
    for row in logic_rows:
        for participant_id in (int(row["player_a"]), int(row["player_b"])):
            participant = _current_cat(db, chat_id, participant_id)
            if participant:
                game.change_stones(
                    db, participant, int(row["stake"]), "возврат ставки: котик в приюте",
                    details="логическая дуэль отменена",
                )
        db.execute("UPDATE logic_games SET state='cancelled_shelter' WHERE logic_id=?", (row["logic_id"],))
        if row["message_id"]:
            db.execute(
                "UPDATE public_game_lobbies SET status='cancelled' WHERE chat_id=? AND message_id=?",
                (chat_id, row["message_id"]),
            )
            _schedule_game_cleanup(db, chat_id, int(row["message_id"]))

    race_rows = db.execute(
        "SELECT * FROM race_games WHERE chat_id=? AND state='pending' AND (player_a=? OR player_b=?)",
        (chat_id, user_id, user_id),
    ).fetchall()
    for row in race_rows:
        db.execute("UPDATE race_games SET state='cancelled_shelter' WHERE race_id=?", (row["race_id"],))

    db.execute(
        "UPDATE public_game_lobbies SET status='cancelled' WHERE chat_id=? AND status='open' AND owner_id=?",
        (chat_id, user_id),
    )
    db.execute(
        "DELETE FROM pending_game_stakes WHERE chat_id=? AND (user_id=? OR target_id=?)",
        (chat_id, user_id, user_id),
    )
    db.commit()


def _user_has_active_game(db: sqlite3.Connection, chat_id: int, user_id: int) -> bool:
    checks = (
        ("SELECT 1 FROM ttt_games WHERE chat_id=? AND state IN ('pending','active') AND (player_x=? OR player_o=?) LIMIT 1", (chat_id, user_id, user_id)),
        ("SELECT 1 FROM race_games WHERE chat_id=? AND state='pending' AND (player_a=? OR player_b=?) LIMIT 1", (chat_id, user_id, user_id)),
        ("SELECT 1 FROM logic_games WHERE chat_id=? AND state='active' AND (player_a=? OR player_b=?) LIMIT 1", (chat_id, user_id, user_id)),
        ("SELECT 1 FROM dynamite_games WHERE chat_id=? AND user_id=? AND state='active' LIMIT 1", (chat_id, user_id)),
    )
    return any(db.execute(sql, params).fetchone() for sql, params in checks)


def _minigame_king_line(db: sqlite3.Connection, chat_id: int, weekly: bool) -> str:
    if weekly:
        rows = db.execute(
            "SELECT c.user_id,SUM(s.games_won) AS wins FROM cats c "
            "JOIN weekly_stats s ON s.cat_id=c.cat_id AND s.chat_id=c.chat_id AND s.week_start=? "
            "WHERE c.chat_id=? AND c.cat_id=(SELECT MAX(c2.cat_id) FROM cats c2 "
            "WHERE c2.chat_id=c.chat_id AND c2.user_id=c.user_id) "
            "GROUP BY c.cat_id HAVING SUM(s.games_won)>0 ORDER BY wins DESC,c.cat_id LIMIT 1",
            (_week_start().isoformat(), chat_id),
        ).fetchone()
        label = "Король мини-игр этой недели"
    else:
        rows = db.execute(
            "SELECT c.user_id,SUM(s.games_won) AS wins FROM cats c "
            "JOIN weekly_stats s ON s.cat_id=c.cat_id AND s.chat_id=c.chat_id "
            "WHERE c.chat_id=? AND c.cat_id=(SELECT MAX(c2.cat_id) FROM cats c2 "
            "WHERE c2.chat_id=c.chat_id AND c2.user_id=c.user_id) "
            "GROUP BY c.cat_id HAVING SUM(s.games_won)>0 ORDER BY wins DESC,c.cat_id LIMIT 1",
            (chat_id,),
        ).fetchone()
        label = "Рекорд за всё время"
    if not rows:
        return f"👑 {label}: пока нет побед."
    return f"👑 {label}: {_user_mention(db, chat_id, int(rows['user_id']))} — {int(rows['wins'])}."


def _play_menu(db: sqlite3.Connection, chat_id: int, user_id: int, send: GameSender) -> None:
    cat = _current_cat(db, chat_id, user_id)
    if not cat:
        send(chat_id, "Сначала заведи котика командой /cat ИМЯ.")
        return
    kings = _minigame_king_line(db, chat_id, True) + "\n" + _minigame_king_line(db, chat_id, False)
    active_dynamite = db.execute(
        "SELECT 1 FROM dynamite_games WHERE chat_id=? AND user_id=? AND state='active' LIMIT 1",
        (chat_id, user_id),
    ).fetchone()
    if active_dynamite:
        send(
            chat_id,
            f"{kings}\n\n💣 У тебя есть незаконченная игра. Нажми кнопку, чтобы открыть поле снова.",
            reply_markup=_play_keyboard([[
                {"text": "💣 Продолжить «Динамит»", "callback_data": f"dyna:start:{user_id}"},
            ]]),
            parse_mode="HTML",
            auto_delete_after=PLAY_SETUP_TTL,
        )
        return
    if _user_has_active_game(db, chat_id, user_id):
        send(chat_id, "Сначала закончи свою текущую игру.")
        return
    if int(cat["in_shelter"] or 0):
        send(
            chat_id,
            f"{kings}\n\n🏡 Котик в приюте. Другие игры пока закрыты; сыграй в «Динамит», чтобы собрать выкуп.",
            reply_markup=_play_keyboard([[
                {"text": "💣 Динамит · бесплатно", "callback_data": f"dyna:start:{user_id}"},
            ]]),
            parse_mode="HTML",
            auto_delete_after=PLAY_SETUP_TTL,
        )
        return
    send(
        chat_id,
        f"🎮 Игры котика {html.escape(str(cat['name']))}\n{kings}\n\nВыбери игру:",
        reply_markup=_play_keyboard([
            [{"text": "❎⭕ Крестики-нолики", "callback_data": f"pm:game:{user_id}:ttt"}],
            [{"text": "🏁 Котогонка", "callback_data": f"pm:game:{user_id}:race"}],
            [{"text": "💡 Логическая дуэль", "callback_data": f"pm:game:{user_id}:logic"}],
            [{"text": "💣 Динамит · бесплатно", "callback_data": f"dyna:start:{user_id}"}],
        ]),
        parse_mode="HTML",
        auto_delete_after=PLAY_SETUP_TTL,
    )


def _dynamite_adjacent_count(bombs: set[int], index: int) -> int:
    row, col = divmod(index, 4)
    return sum(
        nr * 4 + nc in bombs
        for nr in range(max(0, row - 1), min(4, row + 2))
        for nc in range(max(0, col - 1), min(4, col + 2))
        if (nr, nc) != (row, col)
    )


def _dynamite_view(row: sqlite3.Row) -> tuple[str, dict[str, Any] | None]:
    bombs = {int(index) for index in json.loads(str(row["bombs_json"]))}
    opened = {int(index) for index in json.loads(str(row["opened_json"]))}
    state = str(row["state"])
    if state == "won":
        text = "💣 Динамит: победа! Ты нашёл пять безопасных клеток. Награда: +1 камушек."
    elif state == "lost":
        text = "💥 Бум! Ты нашёл бомбу. Попытка на сегодня закончилась."
    else:
        text = (
            "💣 Динамит · поле 4×4\n"
            "Открой пять безопасных клеток. Число показывает, сколько бомб рядом.\n"
            f"Безопасно открыто: {len(opened)}/5. Одна попытка в день."
        )
    board: list[list[dict[str, str]]] = []
    number_emoji = ("▫️", "1️⃣", "2️⃣", "3️⃣")
    for r in range(4):
        cells: list[dict[str, str]] = []
        for c in range(4):
            index = r * 4 + c
            if index in opened:
                count = _dynamite_adjacent_count(bombs, index)
                label = number_emoji[min(count, len(number_emoji) - 1)]
            elif state in {"won", "lost"} and index in bombs:
                label = "💣"
            elif state in {"won", "lost"}:
                label = "⬜"
            else:
                label = "⬛"
            button = {"text": label}
            if state == "active":
                button["callback_data"] = f"dyna:cell:{row['game_id']}:{index}"
            cells.append(button)
        board.append(cells)
    return text, {"inline_keyboard": board} if state == "active" else None


def _start_dynamite(
    db: sqlite3.Connection,
    callback: dict[str, Any],
    answer_callback: Callable[[str, str], Any],
    edit_message: Callable[..., Any],
) -> bool:
    data = str(callback.get("data", ""))
    query_id = str(callback.get("id", ""))
    try:
        owner_id = int(data.split(":", 2)[2])
    except (IndexError, ValueError):
        answer_callback(query_id, "Кнопка игры устарела. Открой /play ещё раз.")
        return True
    user_id = int(callback.get("from", {}).get("id", 0))
    message = callback.get("message", {})
    chat_id = int(message.get("chat", {}).get("id", 0))
    message_id = int(message.get("message_id", 0))
    if user_id != owner_id:
        answer_callback(query_id, "Эту игру запустил другой участник.")
        return True
    cat = _current_cat(db, chat_id, user_id)
    if not cat:
        answer_callback(query_id, "Сначала заведи котика командой /cat ИМЯ.")
        return True
    today = game._today().isoformat()
    existing = db.execute(
        "SELECT * FROM dynamite_games WHERE chat_id=? AND user_id=? AND day=?",
        (chat_id, user_id, today),
    ).fetchone()
    if existing and existing["state"] != "active":
        answer_callback(query_id, "Ты уже использовал попытку в «Динамите» сегодня.")
        return True
    if existing:
        game_row = existing
    else:
        other_active = db.execute(
            "SELECT 1 FROM ttt_games WHERE chat_id=? AND state IN ('pending','active') AND (player_x=? OR player_o=?) "
            "UNION ALL SELECT 1 FROM race_games WHERE chat_id=? AND state='pending' AND (player_a=? OR player_b=?) "
            "UNION ALL SELECT 1 FROM logic_games WHERE chat_id=? AND state='active' AND (player_a=? OR player_b=?) LIMIT 1",
            (chat_id, user_id, user_id, chat_id, user_id, user_id, chat_id, user_id, user_id),
        ).fetchone()
        if other_active:
            answer_callback(query_id, "Сначала закончи текущую игру.")
            return True
        bombs = random.sample(range(16), 2)
        cursor = db.execute(
            "INSERT INTO dynamite_games(chat_id,user_id,day,bombs_json,opened_json,state,message_id,created_at) "
            "VALUES(?,?,?,?,'[]','active',?,?)",
            (chat_id, user_id, today, json.dumps(bombs), message_id, int(time.time())),
        )
        db.commit()
        game_row = db.execute("SELECT * FROM dynamite_games WHERE game_id=?", (cursor.lastrowid,)).fetchone()
    if int(game_row["message_id"] or 0) != message_id:
        db.execute("UPDATE dynamite_games SET message_id=? WHERE game_id=?", (message_id, game_row["game_id"]))
        db.commit()
        game_row = db.execute("SELECT * FROM dynamite_games WHERE game_id=?", (game_row["game_id"],)).fetchone()
    text, markup = _dynamite_view(game_row)
    _edit_game_message(edit_message, chat_id, message_id, text, markup)
    answer_callback(query_id, "Игра началась!")
    return True


def handle_dynamite_callback(
    db: sqlite3.Connection,
    callback: dict[str, Any],
    send: GameSender,
    answer_callback: Callable[[str, str], Any],
    edit_message: Callable[..., Any],
) -> bool:
    data = str(callback.get("data", ""))
    if not data.startswith("dyna:"):
        return False
    if data.startswith("dyna:start:"):
        return _start_dynamite(db, callback, answer_callback, edit_message)
    query_id = str(callback.get("id", ""))
    user_id = int(callback.get("from", {}).get("id", 0))
    message = callback.get("message", {})
    chat_id = int(message.get("chat", {}).get("id", 0))
    message_id = int(message.get("message_id", 0))
    try:
        _, action, game_id_text, index_text = data.split(":", 3)
        game_id, index = int(game_id_text), int(index_text)
    except (ValueError, TypeError):
        answer_callback(query_id, "Ход устарел. Открой /play ещё раз.")
        return True
    if action != "cell" or index not in range(16):
        answer_callback(query_id, "Такой клетки нет.")
        return True
    row = db.execute(
        "SELECT * FROM dynamite_games WHERE game_id=? AND chat_id=? AND user_id=? AND state='active'",
        (game_id, chat_id, user_id),
    ).fetchone()
    if not row:
        answer_callback(query_id, "Игра завершена или принадлежит другому участнику.")
        return True
    if int(row["message_id"] or 0) != message_id:
        answer_callback(query_id, "Это поле устарело. Используй последнее поле игры.")
        return True
    opened = {int(value) for value in json.loads(str(row["opened_json"]))}
    if index in opened:
        answer_callback(query_id, "Эта клетка уже открыта.")
        return True
    bombs = {int(value) for value in json.loads(str(row["bombs_json"]))}
    cat = _current_cat(db, chat_id, user_id)
    if not cat:
        answer_callback(query_id, "Котик не найден.")
        return True
    if index in bombs:
        db.execute("UPDATE dynamite_games SET state='lost' WHERE game_id=?", (game_id,))
        result = "Бомба!"
    else:
        opened.add(index)
        new_state = "won" if len(opened) >= 5 else "active"
        db.execute(
            "UPDATE dynamite_games SET opened_json=?,state=? WHERE game_id=?",
            (json.dumps(sorted(opened)), new_state, game_id),
        )
        result = "Победа! +1 камушек." if new_state == "won" else "Безопасно!"
        if new_state == "won":
            game.change_stones(db, cat, 1, "победа: Динамит", user_id)
            record_weekly_event(db, cat, "games", winner=True)
    if index in bombs:
        record_weekly_event(db, cat, "games", winner=False)
    db.commit()
    game_row = db.execute("SELECT * FROM dynamite_games WHERE game_id=?", (game_id,)).fetchone()
    text, markup = _dynamite_view(game_row)
    _edit_game_message(edit_message, chat_id, message_id, text, markup or {"inline_keyboard": []})
    if game_row["state"] in {"won", "lost"}:
        _schedule_game_cleanup(db, chat_id, message_id)
    answer_callback(query_id, result)
    return True


def _normalize_answer(value: str) -> str:
    value = unicodedata.normalize("NFKC", value).casefold().replace("ё", "е")
    value = "".join(char if char.isalnum() or char.isspace() else " " for char in value)
    return " ".join(value.split())


def _logic_choices(question: str, answers: list[str], entry: dict[str, Any] | None = None) -> list[str]:
    if entry and entry.get("choices"):
        return [str(choice) for choice in entry["choices"]]
    normalized_question = _normalize_answer(question)
    for bank_question, _accepted, choices in LOGIC_QUESTIONS:
        if _normalize_answer(bank_question) == normalized_question:
            return list(choices)
    # Old in-progress games may predate the saved choice list. Keep them playable.
    fallback = [str(answer) for answer in answers]
    for candidate in ("Да", "Нет", "Не знаю", "Попробуй подумать"):
        if len(fallback) >= 4:
            break
        if _normalize_answer(candidate) not in {_normalize_answer(item) for item in fallback}:
            fallback.append(candidate)
    return fallback


def _logic_prompt_text(
    question: str, answers: list[str], entry: dict[str, Any] | None, round_index: int,
) -> str:
    choices = _logic_choices(question, answers, entry)
    options = "\n".join(f"{index + 1}. {choice}" for index, choice in enumerate(choices))
    return (
        f"💡 Раунд {round_index}/5\n❔ {question}\n\n"
        f"Варианты ответа:\n{options}\n\n"
        "Нажми номер варианта или напиши ответ в чат. Очко получает первый верно ответивший."
    )


def _logic_markup(row: sqlite3.Row) -> dict[str, Any]:
    question_set = json.loads(str(row["questions_json"]))
    index = max(0, int(row["round_index"]) - 1)
    entry = question_set[index] if index < len(question_set) else None
    choices = _logic_choices(
        str(row["question"]), json.loads(str(row["answers_json"])), entry,
    )
    rows = []
    for start in range(0, len(choices), 2):
        rows.append([
            {"text": str(choice_index + 1), "callback_data": f"lg:{row['logic_id']}:{choice_index}"}
            for choice_index, _choice in list(enumerate(choices))[start:start + 2]
        ])
    return _play_keyboard(rows)


def _ttt_lines(size: int) -> list[tuple[int, ...]]:
    needed = size if size == 3 else 4
    lines: list[tuple[int, ...]] = []
    for row in range(size):
        for col in range(size):
            if col + needed <= size:
                lines.append(tuple(row * size + col + offset for offset in range(needed)))
            if row + needed <= size:
                lines.append(tuple((row + offset) * size + col for offset in range(needed)))
            if row + needed <= size and col + needed <= size:
                lines.append(tuple((row + offset) * size + col + offset for offset in range(needed)))
            if row + needed <= size and col - needed + 1 >= 0:
                lines.append(tuple((row + offset) * size + col - offset for offset in range(needed)))
    return lines


def _ttt_winner(board: str, size: int) -> str | None:
    for line in _ttt_lines(size):
        mark = board[line[0]]
        if mark != "." and all(board[index] == mark for index in line):
            return mark
    return None


def _ttt_markup(row: sqlite3.Row) -> dict[str, Any]:
    size = int(row["board_size"] or 3)
    board = str(row["board"])
    symbols = {"X": "❌", "O": "⭕", ".": "▫️"}
    rows = []
    for r in range(size):
        rows.append([
            {"text": symbols[board[r * size + c]], "callback_data": f"pm:cell:{row['game_id']}:{r * size + c}"}
            for c in range(size)
        ])
    return _play_keyboard(rows)


def _ttt_status(db: sqlite3.Connection, row: sqlite3.Row) -> str:
    turn = int(row["turn_user"] or 0)
    text = (
        f"❎⭕ Крестики-нолики {row['board_size']}×{row['board_size']} · ставка {row['stake']} камушков с каждого\n"
        f"❌ {_display_user(db, int(row['chat_id']), int(row['player_x']))} против "
        f"⭕ {_display_user(db, int(row['chat_id']), int(row['player_o']))}"
    )
    if turn:
        text += f"\nХод: {_display_user(db, int(row['chat_id']), turn)}"
    return text


def _publish_public_lobby(
    db: sqlite3.Connection, setup: sqlite3.Row, send: GameSender,
    edit_message: Callable[..., Any],
) -> bool:
    chat_id, user_id = int(setup["chat_id"]), int(setup["user_id"])
    cat = _current_cat(db, chat_id, user_id)
    if not cat or int(cat["stones"]) < int(setup["stake"]):
        send(chat_id, "Не хватает камушков на такую ставку.")
        return False
    if _user_has_active_game(db, chat_id, user_id):
        send(chat_id, "У тебя уже есть незавершённая игра.")
        return False
    open_lobby = db.execute(
        "SELECT 1 FROM public_game_lobbies WHERE chat_id=? AND owner_id=? AND status='open' AND expires_at>? LIMIT 1",
        (chat_id, user_id, int(time.time())),
    ).fetchone()
    if open_lobby:
        send(chat_id, "У тебя уже есть открытый игровой вызов.")
        return False
    now = int(time.time())
    cursor = db.execute(
        "INSERT INTO public_game_lobbies(chat_id,owner_id,game_type,stake,board_size,status,message_id,created_at,expires_at) "
        "VALUES(?,?,?,?,?,'open',?,?,?)",
        (chat_id, user_id, setup["game_type"], int(setup["stake"]), int(setup["board_size"]), setup["message_id"], now, now + PUBLIC_LOBBY_TTL),
    )
    lobby_id = int(cursor.lastrowid)
    db.execute("DELETE FROM play_setups WHERE setup_id=?", (setup["setup_id"],))
    db.commit()
    game_label = PLAY_NAMES[str(setup["game_type"])]
    options = f" · поле {setup['board_size']}×{setup['board_size']}" if setup["game_type"] == "ttt" else ""
    text = (
        f"🐱 Котёнок {cat['name']} запустил игру «{game_label}»{options}!\n"
        f"Ставка: {setup['stake']} камушков с каждого. Кто желает — присоединяйтесь!\n"
        "Первый участник, нажавший кнопку, станет соперником. Вызов действует 15 минут."
    )
    message_id = int(setup["message_id"] or 0)
    try:
        _edit_game_message(
            edit_message, chat_id, message_id, text,
            _play_keyboard([
                [{"text": "🐾 Присоединиться", "callback_data": f"pm:join:{lobby_id}"}],
                [{"text": "Отменить свой вызов", "callback_data": f"pm:cancel_lobby:{lobby_id}"}],
            ]),
        )
        _schedule_game_cleanup(db, chat_id, message_id, PUBLIC_LOBBY_TTL + 120)
    except Exception:
        db.execute("UPDATE public_game_lobbies SET status='failed' WHERE lobby_id=?", (lobby_id,))
        db.commit()
        raise
    return True


def _handle_join_lobby(
    db: sqlite3.Connection, lobby: sqlite3.Row, user_id: int, send: GameSender,
    edit_message: Callable[..., Any], answer_callback: Callable[[str, str], Any], query_id: str,
) -> None:
    chat_id = int(lobby["chat_id"])
    owner_id = int(lobby["owner_id"])
    message_id = int(lobby["message_id"] or 0)
    if int(lobby["expires_at"]) <= int(time.time()):
        db.execute("UPDATE public_game_lobbies SET status='expired' WHERE lobby_id=?", (lobby["lobby_id"],))
        db.commit()
        answer_callback(query_id, "Время игры вышло. Создай новое приглашение через /play.")
        _edit_game_message(edit_message, chat_id, message_id, "⌛ Время ожидания соперника истекло.", {"inline_keyboard": []})
        return
    if str(lobby["status"]) != "open":
        answer_callback(query_id, "В эту игру уже присоединились.")
        return
    if user_id == owner_id:
        answer_callback(query_id, "Это твоя игра — дождись соперника!")
        return
    owner_cat = _current_cat(db, chat_id, owner_id)
    player_cat = _current_cat(db, chat_id, user_id)
    if not owner_cat or not player_cat:
        answer_callback(query_id, "Обоим игрокам сначала нужно создать котика командой /cat ИМЯ.")
        return
    if int(owner_cat["in_shelter"] or 0) or int(player_cat["in_shelter"] or 0):
        answer_callback(query_id, "Котик одного из участников сейчас в приюте.")
        return
    stake = int(lobby["stake"])
    if int(owner_cat["stones"]) < stake or int(player_cat["stones"]) < stake:
        answer_callback(query_id, "Одному из игроков не хватает камушков на ставку.")
        return
    if _user_has_active_game(db, chat_id, user_id) or _user_has_active_game(db, chat_id, owner_id):
        answer_callback(query_id, "Один из игроков уже участвует в другой игре.")
        return
    game_type = str(lobby["game_type"])
    game.change_stones(db, owner_cat, -stake, f"ставка: {PLAY_NAMES[game_type]}", owner_id)
    game.change_stones(db, player_cat, -stake, f"ставка: {PLAY_NAMES[game_type]}", user_id)
    db.execute("UPDATE public_game_lobbies SET status='active' WHERE lobby_id=? AND status='open'", (lobby["lobby_id"],))
    if game_type == "ttt":
        size = int(lobby["board_size"])
        cursor = db.execute(
            "INSERT INTO ttt_games(chat_id,player_x,player_o,stake,state,board,turn_user,created_at,board_size,board_message_id,last_action_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            (chat_id, owner_id, user_id, stake, "active", "." * (size * size), owner_id, datetime.now(timezone.utc).isoformat(), size, message_id, int(time.time())),
        )
        game_row = db.execute("SELECT * FROM ttt_games WHERE game_id=?", (cursor.lastrowid,)).fetchone()
        db.commit()
        _edit_game_message(edit_message, chat_id, message_id, _ttt_status(db, game_row), _ttt_markup(game_row))
        _schedule_game_cleanup(db, chat_id, message_id, PUBLIC_TTT_TURN_TTL + 120)
    elif game_type == "race":
        score_a = random.randint(1, 12)
        score_b = random.randint(1, 12)
        if score_a == score_b:
            game.change_stones(db, owner_cat, stake, f"возврат ставки: {PLAY_NAMES[game_type]}", details="ничья")
            game.change_stones(db, player_cat, stake, f"возврат ставки: {PLAY_NAMES[game_type]}", details="ничья")
            result = f"🤝 Котогонка закончилась вничью! Ставки возвращены. Счёт: {score_a}:{score_b}."
        else:
            winner_id, winner_cat = (owner_id, owner_cat) if score_a > score_b else (user_id, player_cat)
            game.change_stones(db, winner_cat, stake * 2, f"победа: {PLAY_NAMES[game_type]}")
            result = f"🏁 {_display_user(db, chat_id, winner_id)} выиграл котогонку и получает {stake * 2} камушков! Счёт: {score_a}:{score_b}."
        db.execute("UPDATE public_game_lobbies SET status='finished' WHERE lobby_id=?", (lobby["lobby_id"],))
        db.commit()
        _edit_game_message(edit_message, chat_id, message_id, result, {"inline_keyboard": []})
        _schedule_game_cleanup(db, chat_id, message_id)
        for participant_id in (owner_id, user_id):
            participant_cat = _current_cat(db, chat_id, participant_id)
            if participant_cat:
                record_weekly_event(db, participant_cat, "games", winner=participant_id == winner_id if score_a != score_b else False)
    else:
        question_set = random.sample(LOGIC_QUESTIONS, k=min(5, len(LOGIC_QUESTIONS)))
        question, answers, choices = question_set[0]
        db.execute(
            "INSERT INTO logic_games(chat_id,player_a,player_b,stake,question,answers_json,questions_json,round_index,score_a,score_b,message_id,state,created_at) "
            "VALUES(?,?,?,?,?,?,?,1,0,0,?,'active',?)",
            (
                chat_id, owner_id, user_id, stake, question,
                json.dumps(answers, ensure_ascii=False),
                json.dumps(
                    [{"question": q, "answers": a, "choices": choices} for q, a, choices in question_set],
                    ensure_ascii=False,
                ),
                message_id, int(time.time()),
            ),
        )
        db.commit()
        game_row = db.execute(
            "SELECT * FROM logic_games WHERE chat_id=? AND message_id=? AND state='active' ORDER BY logic_id DESC LIMIT 1",
            (chat_id, message_id),
        ).fetchone()
        _edit_game_message(
            edit_message, chat_id, message_id,
            f"💡 Логическая дуэль · раунд 1/5\nСтавка: {stake} камушков с каждого.\n"
            + _logic_prompt_text(question, answers, question_set[0], 1),
            _logic_markup(game_row) if game_row else {"inline_keyboard": []},
        )
    answer_callback(query_id, "Игра началась!")


def handle_play_callback(
    db: sqlite3.Connection,
    callback: dict[str, Any],
    send: GameSender,
    answer_callback: Callable[[str, str], Any],
    edit_message: Callable[..., Any],
) -> bool:
    data = str(callback.get("data", ""))
    if not data.startswith("pm:"):
        return False
    user_id = int(callback.get("from", {}).get("id", 0))
    message = callback.get("message", {})
    chat_id = int(message.get("chat", {}).get("id", 0))
    message_id = int(message.get("message_id", 0))
    query_id = str(callback.get("id", ""))
    try:
        parts = data.split(":")
        action = parts[1]
        if action not in {"cancel", "cancel_lobby"}:
            cat = _current_cat(db, chat_id, user_id)
            if cat and int(cat["in_shelter"] or 0):
                answer_callback(query_id, "Котик в приюте. Доступен только «Динамит».")
                return True
        if action == "game":
            menu_owner = int(parts[2])
            game_type = parts[3]
            if menu_owner != user_id:
                answer_callback(query_id, "Это меню открыл другой участник. Запусти своё командой /play.")
                return True
            if game_type not in PLAY_NAMES:
                raise ValueError
            cat = _current_cat(db, chat_id, user_id)
            if not cat:
                answer_callback(query_id, "Сначала заведи котика командой /cat ИМЯ.")
                return True
            if _user_has_active_game(db, chat_id, user_id):
                answer_callback(query_id, "Сначала закончи свою текущую игру.")
                return True
            db.execute("DELETE FROM play_setups WHERE chat_id=? AND user_id=?", (chat_id, user_id))
            cursor = db.execute(
                "INSERT INTO play_setups(chat_id,user_id,game_type,message_id,created_at,expires_at) VALUES(?,?,?,?,?,?)",
                (chat_id, user_id, game_type, message_id, int(time.time()), int(time.time()) + PLAY_SETUP_TTL),
            )
            db.commit()
            setup_id = int(cursor.lastrowid)
            balance = int(cat["stones"])
            choices = [value for value in PLAY_STAKES if value <= min(balance, MAX_STAKE)]
            if balance and balance <= MAX_STAKE and balance not in choices:
                choices.append(balance)
            if not choices:
                answer_callback(query_id, "Сначала заработай хотя бы 1 камушек на рыбалке или за задание.")
                db.execute("DELETE FROM play_setups WHERE setup_id=?", (setup_id,))
                db.commit()
                return True
            buttons = [[{"text": f"🪨 {value}", "callback_data": f"pm:stake:{setup_id}:{value}"} for value in choices[i:i + 3]] for i in range(0, len(choices), 3)]
            buttons.append([{"text": "Отмена", "callback_data": f"pm:cancel:{setup_id}"}])
            _edit_game_message(edit_message, chat_id, message_id, f"{PLAY_NAMES[game_type].capitalize()}\nВыбери ставку с каждого игрока:", _play_keyboard(buttons))
            answer_callback(query_id, "Выбери ставку")
            return True
        if action == "stake":
            setup_id, stake = int(parts[2]), int(parts[3])
            setup = db.execute("SELECT * FROM play_setups WHERE setup_id=? AND chat_id=?", (setup_id, chat_id)).fetchone()
            if not setup or int(setup["user_id"]) != user_id or int(setup["expires_at"]) <= int(time.time()):
                answer_callback(query_id, "Настройка устарела. Запусти /play ещё раз.")
                return True
            cat = _current_cat(db, chat_id, user_id)
            if not cat or stake < 1 or stake > min(MAX_STAKE, int(cat["stones"])):
                answer_callback(query_id, "Ставка превышает твой баланс.")
                return True
            db.execute("UPDATE play_setups SET stake=? WHERE setup_id=?", (stake, setup_id))
            db.commit()
            setup = db.execute("SELECT * FROM play_setups WHERE setup_id=?", (setup_id,)).fetchone()
            if setup["game_type"] == "ttt":
                _edit_game_message(edit_message, chat_id, message_id, f"Ставка: {stake} камушков с каждого. Выбери размер поля:", _play_keyboard([
                    [{"text": "3 × 3", "callback_data": f"pm:size:{setup_id}:3"}, {"text": "4 × 4", "callback_data": f"pm:size:{setup_id}:4"}],
                    [{"text": "Отмена", "callback_data": f"pm:cancel:{setup_id}"}],
                ]))
                answer_callback(query_id, "Выбери поле")
            else:
                created = _publish_public_lobby(db, setup, send, edit_message)
                answer_callback(query_id, "Игра создана" if created else "Не удалось открыть игру")
            return True
        if action == "size":
            setup_id, size = int(parts[2]), int(parts[3])
            setup = db.execute("SELECT * FROM play_setups WHERE setup_id=? AND chat_id=?", (setup_id, chat_id)).fetchone()
            if not setup or int(setup["user_id"]) != user_id or size not in (3, 4):
                answer_callback(query_id, "Настройка устарела или недоступна.")
                return True
            db.execute("UPDATE play_setups SET board_size=? WHERE setup_id=?", (size, setup_id))
            db.commit()
            setup = db.execute("SELECT * FROM play_setups WHERE setup_id=?", (setup_id,)).fetchone()
            created = _publish_public_lobby(db, setup, send, edit_message)
            answer_callback(query_id, "Игра создана" if created else "Не удалось открыть игру")
            return True
        if action == "cancel":
            setup_id = int(parts[2])
            db.execute("DELETE FROM play_setups WHERE setup_id=? AND user_id=?", (setup_id, user_id))
            db.commit()
            _edit_game_message(edit_message, chat_id, message_id, "Настройка игры отменена.", {"inline_keyboard": []})
            answer_callback(query_id, "Отменено")
            return True
        if action == "join":
            lobby_id = int(parts[2])
            lobby = db.execute("SELECT * FROM public_game_lobbies WHERE lobby_id=? AND chat_id=?", (lobby_id, chat_id)).fetchone()
            if not lobby or lobby["status"] != "open":
                answer_callback(query_id, "В эту игру уже нельзя присоединиться.")
                return True
            _handle_join_lobby(db, lobby, user_id, send, edit_message, answer_callback, query_id)
            return True
        if action == "cancel_lobby":
            lobby_id = int(parts[2])
            lobby = db.execute(
                "SELECT * FROM public_game_lobbies WHERE lobby_id=? AND chat_id=? AND status='open'",
                (lobby_id, chat_id),
            ).fetchone()
            if not lobby:
                answer_callback(query_id, "Этот вызов уже закрыт.")
                return True
            if int(lobby["owner_id"]) != user_id:
                answer_callback(query_id, "Отменить вызов может только запустивший его участник.")
                return True
            db.execute("UPDATE public_game_lobbies SET status='cancelled' WHERE lobby_id=?", (lobby_id,))
            db.commit()
            _edit_game_message(edit_message, chat_id, message_id, "Вызов отменён. Камушки не списывались.", {"inline_keyboard": []})
            _schedule_game_cleanup(db, chat_id, message_id)
            answer_callback(query_id, "Вызов отменён")
            return True
        if action == "cell":
            game_id, index = int(parts[2]), int(parts[3])
            row = db.execute("SELECT * FROM ttt_games WHERE game_id=? AND chat_id=? AND state='active'", (game_id, chat_id)).fetchone()
            if not row:
                answer_callback(query_id, "Эта партия уже завершена.")
                return True
            if user_id not in (int(row["player_x"]), int(row["player_o"])):
                answer_callback(query_id, "Ты не участник этой партии.")
                return True
            if int(row["turn_user"] or 0) != user_id:
                answer_callback(query_id, "Сейчас ход соперника.")
                return True
            board = str(row["board"])
            size = int(row["board_size"] or 3)
            if index < 0 or index >= len(board) or board[index] != ".":
                answer_callback(query_id, "Эта клетка уже занята.")
                return True
            mark = "X" if user_id == int(row["player_x"]) else "O"
            board = board[:index] + mark + board[index + 1:]
            winner_mark = _ttt_winner(board, size)
            next_user = int(row["player_o"] if user_id == int(row["player_x"]) else row["player_x"])
            if winner_mark or "." not in board:
                winner_id = int(row["player_x"] if winner_mark == "X" else row["player_o"]) if winner_mark else None
                if winner_id is None:
                    for participant_id in (int(row["player_x"]), int(row["player_o"])):
                        participant = _current_cat(db, chat_id, participant_id)
                        if participant:
                            game.change_stones(db, participant, int(row["stake"]), "возврат ставки: крестики-нолики", details="ничья")
                    result = f"\n\n🤝 Ничья! По {row['stake']} камушков возвращены игрокам."
                else:
                    winner_cat = _current_cat(db, chat_id, winner_id)
                    if winner_cat:
                        game.change_stones(db, winner_cat, int(row["stake"]) * 2, "победа: крестики-нолики")
                    result = f"\n\n🏆 Победил {_display_user(db, chat_id, winner_id)}! Получено {int(row['stake']) * 2} камушков."
                db.execute("UPDATE ttt_games SET board=?,state='finished',turn_user=NULL,last_action_at=? WHERE game_id=?", (board, int(time.time()), game_id))
                db.execute(
                    "UPDATE public_game_lobbies SET status='finished' WHERE chat_id=? AND message_id=? AND status='active'",
                    (chat_id, row["board_message_id"]),
                )
                db.commit()
                final_row = db.execute("SELECT * FROM ttt_games WHERE game_id=?", (game_id,)).fetchone()
                _edit_game_message(edit_message, chat_id, int(row["board_message_id"] or message_id), _ttt_status(db, final_row) + result, {"inline_keyboard": []})
                _schedule_game_cleanup(db, chat_id, int(row["board_message_id"] or message_id))
                for player_id in (int(row["player_x"]), int(row["player_o"])):
                    participant = _current_cat(db, chat_id, player_id)
                    if participant:
                        record_weekly_event(db, participant, "games", winner=winner_id == player_id if winner_id else False)
            else:
                db.execute("UPDATE ttt_games SET board=?,turn_user=?,last_action_at=? WHERE game_id=?", (board, next_user, int(time.time()), game_id))
                db.commit()
                updated = db.execute("SELECT * FROM ttt_games WHERE game_id=?", (game_id,)).fetchone()
                _edit_game_message(edit_message, chat_id, int(row["board_message_id"] or message_id), _ttt_status(db, updated), _ttt_markup(updated))
                _schedule_game_cleanup(db, chat_id, int(row["board_message_id"] or message_id), PUBLIC_TTT_TURN_TTL + 120)
            answer_callback(query_id, "Ход принят")
            return True
    except (IndexError, TypeError, ValueError):
        answer_callback(query_id, "Кнопка игры устарела. Запусти /play ещё раз.")
        return True
    return True


def handle_logic_answer(
    db: sqlite3.Connection, message: dict[str, Any], send: GameSender,
    edit_message: Callable[..., Any],
) -> bool:
    user = message.get("from", {})
    chat_id = int(message.get("chat", {}).get("id", 0))
    user_id = int(user.get("id", 0))
    text = _normalize_answer(str(message.get("text", "")))
    if not text or not user_id or not chat_id:
        return False
    row = db.execute(
        "SELECT * FROM logic_games WHERE chat_id=? AND state='active' AND (player_a=? OR player_b=?) "
        "ORDER BY logic_id DESC LIMIT 1",
        (chat_id, user_id, user_id),
    ).fetchone()
    if not row:
        return False
    answers = json.loads(str(row["answers_json"]))
    if text not in {_normalize_answer(str(answer)) for answer in answers}:
        return False
    score_a = int(row["score_a"]) + int(user_id == int(row["player_a"]))
    score_b = int(row["score_b"]) + int(user_id == int(row["player_b"]))
    round_index = int(row["round_index"])
    question_set = json.loads(str(row["questions_json"]))
    is_final = score_a >= 3 or score_b >= 3 or round_index >= len(question_set)
    if is_final:
        if score_a == score_b:
            for player_id in (int(row["player_a"]), int(row["player_b"])):
                participant = _current_cat(db, chat_id, player_id)
                if participant:
                    game.change_stones(db, participant, int(row["stake"]), "возврат ставки: логическая дуэль", details="ничья")
            result = f"🤝 Логическая дуэль закончилась вничью {score_a}:{score_b}. Ставки возвращены. Ответ: {answers[0]}"
            winner_id = None
        else:
            winner_id = int(row["player_a"] if score_a > score_b else row["player_b"])
            winner_cat = _current_cat(db, chat_id, winner_id)
            if winner_cat:
                game.change_stones(db, winner_cat, int(row["stake"]) * 2, "победа: логическая дуэль", winner_id)
            result = (
                f"🏆 {_display_user(db, chat_id, winner_id)} выиграл логическую дуэль со счётом {score_a}:{score_b} "
                f"и получает {int(row['stake']) * 2} камушков. Ответ: {answers[0]}"
            )
        db.execute("UPDATE logic_games SET score_a=?,score_b=?,state='finished' WHERE logic_id=?", (score_a, score_b, row["logic_id"]))
        db.execute(
            "UPDATE public_game_lobbies SET status='finished' WHERE chat_id=? AND message_id=? AND status='active'",
            (chat_id, row["message_id"]),
        )
        db.commit()
        edit_message(chat_id, int(row["message_id"] or 0), f"💡 Логическая дуэль завершена · {score_a}:{score_b}\n{result}", {"inline_keyboard": []})
        _schedule_game_cleanup(db, chat_id, int(row["message_id"] or 0))
        for player_id in (int(row["player_a"]), int(row["player_b"])):
            participant = _current_cat(db, chat_id, player_id)
            if participant:
                record_weekly_event(db, participant, "games", winner=winner_id == player_id if winner_id else False)
    else:
        next_round = round_index + 1
        next_question = question_set[round_index]
        next_answers = next_question["answers"]
        db.execute(
            "UPDATE logic_games SET question=?,answers_json=?,round_index=?,score_a=?,score_b=? WHERE logic_id=?",
            (
                next_question["question"], json.dumps(next_answers, ensure_ascii=False),
                next_round, score_a, score_b, row["logic_id"],
            ),
        )
        db.commit()
        edit_message(
            chat_id, int(row["message_id"] or 0),
            f"✅ Раунд {round_index}/5 завершён: {_display_user(db, chat_id, user_id)} получает очко.\n"
            f"Счёт: {score_a}:{score_b}\n\n"
            + _logic_prompt_text(next_question["question"], next_answers, next_question, next_round),
            _logic_markup(db.execute("SELECT * FROM logic_games WHERE logic_id=?", (row["logic_id"],)).fetchone()),
        )
    return True


def handle_logic_callback(
    db: sqlite3.Connection,
    callback: dict[str, Any],
    send: GameSender,
    answer_callback: Callable[[str, str], Any],
    edit_message: Callable[..., Any],
) -> bool:
    data = str(callback.get("data", ""))
    if not data.startswith("lg:"):
        return False
    query_id = str(callback.get("id", ""))
    user_id = int(callback.get("from", {}).get("id", 0))
    chat_id = int(callback.get("message", {}).get("chat", {}).get("id", 0))
    try:
        _, game_text, choice_text = data.split(":", 2)
        logic_id, choice_index = int(game_text), int(choice_text)
    except (ValueError, TypeError):
        answer_callback(query_id, "Эта кнопка устарела. Запусти новую игру через /play.")
        return True
    row = db.execute(
        "SELECT * FROM logic_games WHERE logic_id=? AND chat_id=? AND state='active'",
        (logic_id, chat_id),
    ).fetchone()
    if not row:
        answer_callback(query_id, "Этот раунд уже завершён.")
        return True
    if user_id not in (int(row["player_a"]), int(row["player_b"])):
        answer_callback(query_id, "Отвечать в этой дуэли могут только её участники.")
        return True
    question_set = json.loads(str(row["questions_json"]))
    round_index = max(0, int(row["round_index"]) - 1)
    entry = question_set[round_index] if round_index < len(question_set) else None
    answers = json.loads(str(row["answers_json"]))
    choices = _logic_choices(str(row["question"]), answers, entry)
    if choice_index < 0 or choice_index >= len(choices):
        answer_callback(query_id, "Вариант ответа не найден. Нажми кнопку ещё раз.")
        return True
    selected = choices[choice_index]
    if _normalize_answer(selected) not in {_normalize_answer(str(answer)) for answer in answers}:
        answer_callback(query_id, "Не тот вариант — попробуй ещё раз!")
        return True
    accepted = handle_logic_answer(
        db,
        {"chat": {"id": chat_id}, "from": {"id": user_id}, "text": selected},
        send,
        edit_message,
    )
    answer_callback(query_id, "Верно! Очко засчитано." if accepted else "Раунд уже изменился.")
    return True


def expire_public_games(db: sqlite3.Connection, edit_message: Callable[..., Any]) -> None:
    """Refund stakes and close public games that have stalled."""
    now = int(time.time())
    logic_rows = db.execute(
        "SELECT * FROM logic_games WHERE state='active' AND created_at<=?",
        (now - PUBLIC_LOGIC_TTL,),
    ).fetchall()
    for row in logic_rows:
        chat_id = int(row["chat_id"])
        for player_id in (int(row["player_a"]), int(row["player_b"])):
            cat = _current_cat(db, chat_id, player_id)
            if cat:
                game.change_stones(db, cat, int(row["stake"]), "возврат ставки: логическая дуэль", details="время вышло")
        db.execute("UPDATE logic_games SET state='expired' WHERE logic_id=?", (row["logic_id"],))
        db.execute(
            "UPDATE public_game_lobbies SET status='expired' WHERE chat_id=? AND message_id=? AND status='active'",
            (chat_id, row["message_id"]),
        )
        db.commit()
        edit_message(
            chat_id, int(row["message_id"] or 0),
            "⌛ Логическая дуэль завершилась по времени. Ставки возвращены.",
            {"inline_keyboard": []},
        )
        _schedule_game_cleanup(db, chat_id, int(row["message_id"] or 0))

    ttt_rows = db.execute(
        "SELECT * FROM ttt_games WHERE state='active' AND board_message_id IS NOT NULL"
    ).fetchall()
    for row in ttt_rows:
        last_action = int(row["last_action_at"] or 0)
        if not last_action:
            try:
                last_action = int(datetime.fromisoformat(str(row["created_at"])).timestamp())
            except (TypeError, ValueError):
                last_action = now
        if last_action > now - PUBLIC_TTT_TURN_TTL:
            continue
        chat_id = int(row["chat_id"])
        for player_id in (int(row["player_x"]), int(row["player_o"])):
            cat = _current_cat(db, chat_id, player_id)
            if cat:
                game.change_stones(db, cat, int(row["stake"]), "возврат ставки: крестики-нолики", details="время вышло")
        db.execute("UPDATE ttt_games SET state='expired',turn_user=NULL,last_action_at=? WHERE game_id=?", (now, row["game_id"]))
        db.execute(
            "UPDATE public_game_lobbies SET status='expired' WHERE chat_id=? AND message_id=? AND status='active'",
            (chat_id, row["board_message_id"]),
        )
        db.commit()
        final_row = db.execute("SELECT * FROM ttt_games WHERE game_id=?", (row["game_id"],)).fetchone()
        edit_message(
            chat_id, int(row["board_message_id"]),
            _ttt_status(db, final_row) + "\n\n⌛ Партия завершилась по времени. Ставки возвращены.",
            {"inline_keyboard": []},
        )
        _schedule_game_cleanup(db, chat_id, int(row["board_message_id"]))


def handle_command(
    db: sqlite3.Connection,
    message: dict[str, Any],
    command: str,
    args: list[str],
    send: GameSender,
    edit_message: Callable[..., Any] | None = None,
) -> bool:
    chat_id = int(message.get("chat", {}).get("id", 0))
    user_id = int(message.get("from", {}).get("id", 0))
    if command == "гадание":
        send(chat_id, "🔮 Предсказание на 2027 год:\n" + random.choice(FORTUNES_2027))
        return True
    if command == "погода":
        _weather_command(chat_id, " ".join(args).strip(), send)
        return True
    cat = _current_cat(db, chat_id, user_id) if chat_id and user_id else None
    restricted_commands = {
        "weekly", "leaderboard", "quiz", "answer", "family", "marry", "acceptmarriage",
        "declinemarriage", "cancelmarriage", "divorce", "namekitten", "activekitten",
        "kiss", "hug", "relationship", "jealous", "breakup", "buy", "items", "use",
        "race", "accept", "decline", "cancelgame", "move", "resign",
    }
    if cat and int(cat["in_shelter"] or 0) and command in restricted_commands:
        send(chat_id, "🏡 Котик в приюте. Пока доступны /cat, /fishing и мини-игра «Динамит».")
        return True
    if command in {"weekly", "leaderboard", "quiz", "answer", "play"}:
        if command == "weekly":
            send(chat_id, weekly_status(db, chat_id, user_id))
        elif command == "leaderboard":
            send(chat_id, leaderboard(db, chat_id), parse_mode="HTML")
        elif command == "play":
            _play_menu(db, chat_id, user_id, send)
        elif command in {"quiz", "answer"}:
            send(chat_id, "Общая викторина пока приостановлена.")
        else:
            _quiz_command(db, chat_id, user_id, command, args, send)
    elif command in {
        "family", "marry", "acceptmarriage", "declinemarriage", "cancelmarriage",
        "divorce", "namekitten", "activekitten",
    }:
        _marriage_command(db, message, command, args, send)
    elif command in {"kiss", "hug", "relationship", "jealous", "breakup"}:
        _relationship_command(db, message, command, args, send)
    elif command in {"buy", "items", "use"}:
        _item_command(db, message, command, args, send)
    elif command == "race":
        _race_command(db, message, args, send)
    elif command in {"accept", "decline", "cancelgame", "move", "resign"}:
        _ttt_command(db, message, command, args, send, edit_message)
    else:
        return False
    return True
