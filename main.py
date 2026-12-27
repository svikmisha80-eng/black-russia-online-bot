import logging
import os
import re
from html import escape
from typing import Optional

import requests
from bs4 import BeautifulSoup
from telegram import (
    Update, InlineKeyboardButton, InlineKeyboardMarkup,
)
from telegram.constants import ParseMode
from telegram.ext import (
    Application, CommandHandler, CallbackQueryHandler, ContextTypes,
)

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
CHANNEL = os.getenv("REQUIRED_CHANNEL", "@promo_blackru").strip()
LIVE_URL = "https://livegg.io/mobile/black-russia/live/"
PAGE_SIZE = 12
logging.basicConfig(
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    level=logging.INFO,
)
log = logging.getLogger("black-russia-bot")

HTTP = requests.Session()
HTTP.headers.update({
    "User-Agent": "Mozilla/5.0 (compatible; BlackRussiaOnlineBot/1.0)",
    "Accept-Language": "ru,en;q=0.8",
})

def get_servers():
    """Read current server rows from LiveGG. Never invent fallback numbers."""
    response = HTTP.get(LIVE_URL, timeout=20)
    response.raise_for_status()
    soup = BeautifulSoup(response.text, "html.parser")
    text = re.sub(r"\s+", " ", soup.get_text(" ", strip=True))

    # LiveGG's server list contains NAME ONLINE / CAPACITY and optionally queue.
    pattern = re.compile(
        r"\b([A-Z][A-Z0-9_-]{1,24})\s+"
        r"([\d\s\u00a0,]+?)\s*/\s*([\d\s\u00a0,]+)"
        r"(?:\s+(?:queue|очередь)\s+([\d\s\u00a0,]+))?",
        re.IGNORECASE,
    )

    def number(value):
        return int(re.sub(r"[^\d]", "", value or "") or "0")

    rows = []
    seen = set()
    for match in pattern.finditer(text):
        name = match.group(1).upper()
        online = number(match.group(2))
        capacity = number(match.group(3))
        queue = number(match.group(4)) if match.group(4) else None

        # Filter out unrelated page statistics and impossible rows.
        if name in seen or not (0 <= online <= 10000 and 100 <= capacity <= 10000):
            continue
        if name in {"BLACK", "RUSSIA", "PLAYERS", "SERVERS"}:
            continue
        seen.add(name)
        rows.append({"name": name, "online": online,
                     "capacity": capacity, "queue": queue})

    if len(rows) < 20:
        raise RuntimeError(
            "LiveGG page format changed or server list could not be read "
            f"(parsed {len(rows)} rows)."
        )
    return rows

async def is_subscribed(update: Update, context: ContextTypes.DEFAULT_TYPE) -> bool:
    user = update.effective_user
    if not user:
        return False
    try:
        member = await context.bot.get_chat_member(CHANNEL, user.id)
        return member.status in ("creator", "administrator", "member") or (
            member.status == "restricted" and getattr(member, "is_member", False)
        )
    except Exception as exc:
        log.warning("Subscription check failed: %s", exc)
        return False

def subscribe_keyboard():
    channel_name = CHANNEL if CHANNEL.startswith("@") else CHANNEL
    url = f"https://t.me/{channel_name.lstrip('@')}"
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("📢 Подписаться на канал", url=url)],
        [InlineKeyboardButton("✅ Проверить подписку", callback_data="check_sub")],
    ])

async def require_subscription(update: Update, context: ContextTypes.DEFAULT_TYPE) -> bool:
    if await is_subscribed(update, context):
        return True
    message = (
        "🔒 <b>Для использования бота подпишись на канал.</b>\n"
        "После подписки нажми «Проверить подписку»."
    )
    if update.callback_query:
        await update.callback_query.answer()
        await update.callback_query.message.reply_text(
            message, parse_mode=ParseMode.HTML, reply_markup=subscribe_keyboard()
        )
    elif update.effective_message:
        await update.effective_message.reply_text(
            message, parse_mode=ParseMode.HTML, reply_markup=subscribe_keyboard()
        )
    return False

def main_keyboard():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("📊 Все серверы", callback_data="servers:0"),
         InlineKeyboardButton("🔄 Обновить", callback_data="servers:0")],
        [InlineKeyboardButton("🏆 Топ серверов", callback_data="top"),
         InlineKeyboardButton("🔎 Найти сервер", callback_data="find")],
        [InlineKeyboardButton("ℹ️ Помощь", callback_data="help")],
    ])

def render_servers(rows, page=0, title="📊 <b>BLACK RUSSIA — ОНЛАЙН</b>"):
    total_pages = max(1, (len(rows) + PAGE_SIZE - 1) // PAGE_SIZE)
    page = max(0, min(page, total_pages - 1))
    start = page * PAGE_SIZE
    chunk = rows[start:start + PAGE_SIZE]
    lines = [title, f"<i>Серверов: {len(rows)} · LiveGG</i>", ""]
    for row in chunk:
        line = (
            f"• <b>{escape(row['name'])}</b> — "
            f"{row['online']:,}".replace(",", " ") +
            f"/{row['capacity']:,}".replace(",", " ")
        )
        if row.get("queue") is not None:
            line += f" · очередь {row['queue']:,}".replace(",", " ")
        lines.append(line)
    lines += ["", f"<i>Страница {page + 1}/{total_pages} · источник обновляется примерно каждые 5 сек.</i>"]
    nav = []
    if page > 0:
        nav.append(InlineKeyboardButton("⬅️", callback_data=f"servers:{page-1}"))
    if page + 1 < total_pages:
        nav.append(InlineKeyboardButton("➡️", callback_data=f"servers:{page+1}"))
    keyboard = [nav] if nav else []
    keyboard.append([InlineKeyboardButton("🔄 Обновить", callback_data=f"servers:{page}")])
    keyboard.append([InlineKeyboardButton("🏠 Меню", callback_data="menu")])
    return "\n".join(lines), InlineKeyboardMarkup(keyboard)

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await require_subscription(update, context):
        return
    await update.effective_message.reply_text(
        "🚘 <b>BLACK RUSSIA ONLINE</b>\n"
        "Онлайн всех серверов, рейтинг и поиск.\n\n"
        "Выбери действие или используй /online.",
        parse_mode=ParseMode.HTML, reply_markup=main_keyboard()
    )

async def online(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await require_subscription(update, context):
        return
    await send_servers(update, context, 0)

async def send_servers(update, context, page=0, rows=None, title=None):
    try:
        rows = rows if rows is not None else get_servers()
        body, markup = render_servers(rows, page, title or "📊 <b>BLACK RUSSIA — ОНЛАЙН</b>")
        target = update.effective_message
        if update.callback_query:
            await update.callback_query.edit_message_text(
                body, parse_mode=ParseMode.HTML, reply_markup=markup
            )
        elif target:
            await target.reply_text(body, parse_mode=ParseMode.HTML, reply_markup=markup)
    except Exception as exc:
        log.exception("Online fetch failed")
        msg = (
            "⚠️ <b>Не удалось получить свежий онлайн.</b>\n"
            "Источник LiveGG временно недоступен или изменил формат. "
            "Попробуй обновить позже."
        )
        if update.callback_query:
            await update.callback_query.edit_message_text(
                msg, parse_mode=ParseMode.HTML,
                reply_markup=InlineKeyboardMarkup(
                    [[InlineKeyboardButton("🔄 Повторить", callback_data=f"servers:{page}")],
                     [InlineKeyboardButton("🏠 Меню", callback_data="menu")]]
                )
            )
        elif update.effective_message:
            await update.effective_message.reply_text(msg, parse_mode=ParseMode.HTML)

async def server(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await require_subscription(update, context):
        return
    if not context.args:
        await update.effective_message.reply_text(
            "Укажи название сервера: <code>/server Minsk</code>",
            parse_mode=ParseMode.HTML
        )
        return
    query = " ".join(context.args).casefold()
    try:
        rows = get_servers()
        found = [r for r in rows if query in r["name"].casefold()]
        if not found:
            await update.effective_message.reply_text("Сервер не найден. Проверь название.")
            return
        body, markup = render_servers(found, 0, "🔎 <b>РЕЗУЛЬТАТ ПОИСКА</b>")
        await update.effective_message.reply_text(body, parse_mode=ParseMode.HTML, reply_markup=markup)
    except Exception:
        await update.effective_message.reply_text("Не удалось получить данные. Попробуй позже.")

async def top(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await require_subscription(update, context):
        return
    try:
        rows = sorted(get_servers(), key=lambda r: r["online"], reverse=True)[:10]
        body, markup = render_servers(rows, 0, "🏆 <b>ТОП-10 СЕРВЕРОВ</b>")
        await update.effective_message.reply_text(body, parse_mode=ParseMode.HTML, reply_markup=markup)
    except Exception:
        await update.effective_message.reply_text("Не удалось получить рейтинг. Попробуй позже.")

async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await require_subscription(update, context):
        return
    await update.effective_message.reply_text(
        "<b>Команды бота</b>\n"
        "/start — меню\n/online — все серверы\n"
        "/server название — найти сервер\n/top — топ-10\n"
        "/check — проверить подписку\n/help — помощь",
        parse_mode=ParseMode.HTML, reply_markup=main_keyboard()
    )

async def check_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if await is_subscribed(update, context):
        await update.effective_message.reply_text("✅ Подписка подтверждена!", reply_markup=main_keyboard())
    else:
        await update.effective_message.reply_text(
            "❌ Подпишись на канал и нажми проверку.",
            reply_markup=subscribe_keyboard()
        )

async def callbacks(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    data = query.data or ""
    if data == "check_sub":
        if await is_subscribed(update, context):
            await query.answer("Подписка подтверждена!", show_alert=True)
            await query.message.reply_text(
                "✅ Доступ открыт. Выбирай действие:", reply_markup=main_keyboard()
            )
        else:
            await query.answer("Подписка пока не найдена. Подпишись и повтори.", show_alert=True)
        return
    if not await require_subscription(update, context):
        return
    if data == "menu":
        await query.answer()
        await query.edit_message_text(
            "🚘 <b>BLACK RUSSIA ONLINE</b>\nВыбери действие:",
            parse_mode=ParseMode.HTML, reply_markup=main_keyboard()
        )
    elif data.startswith("servers:"):
        await query.answer("Обновляю данные…")
        page = int(data.split(":", 1)[1])
        await send_servers(update, context, page)
    elif data == "top":
        await query.answer()
        try:
            rows = sorted(get_servers(), key=lambda r: r["online"], reverse=True)[:10]
            body, markup = render_servers(rows, 0, "🏆 <b>ТОП-10 СЕРВЕРОВ</b>")
            await query.edit_message_text(body, parse_mode=ParseMode.HTML, reply_markup=markup)
        except Exception:
            await query.edit_message_text("⚠️ Не удалось получить онлайн. Попробуй позже.")
    elif data == "find":
        await query.answer()
        await query.message.reply_text(
            "Напиши команду поиска, например: <code>/server Minsk</code>",
            parse_mode=ParseMode.HTML
        )
    elif data == "help":
        await query.answer()
        await query.message.reply_text(
            "/online — все серверы\n/server Minsk — поиск\n/top — топ-10\n/check — подписка",
            reply_markup=main_keyboard()
        )

async def post_init(app: Application):
    await app.bot.set_my_commands([
        ("start", "Главное меню"),
        ("online", "Онлайн всех серверов"),
        ("server", "Найти сервер"),
        ("top", "Топ серверов"),
        ("check", "Проверить подписку"),
        ("help", "Помощь"),
    ])

def main():
    if not BOT_TOKEN:
        raise RuntimeError("Не задан BOT_TOKEN в Railway Variables")
    app = Application.builder().token(BOT_TOKEN).post_init(post_init).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("online", online))
    app.add_handler(CommandHandler("server", server))
    app.add_handler(CommandHandler("top", top))
    app.add_handler(CommandHandler("help", help_command))
    app.add_handler(CommandHandler("check", check_command))
    app.add_handler(CallbackQueryHandler(callbacks))
    app.run_polling(drop_pending_updates=True)

if __name__ == "__main__":
    main()
