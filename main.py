import os
import logging
import aiohttp
from bs4 import BeautifulSoup
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import Application, CommandHandler, CallbackQueryHandler, ContextTypes

BOT_TOKEN = os.getenv("BOT_TOKEN")
CHANNEL = os.getenv("CHANNEL", "@promo_blackru")
CHANNEL_URL = os.getenv("CHANNEL_URL", "https://t.me/promo_blackru")
ONLINE_URL = os.getenv("ONLINE_URL", "").strip()

logging.basicConfig(level=logging.INFO)
log = logging.getLogger(__name__)

JOIN_KEYBOARD = InlineKeyboardMarkup([
    [InlineKeyboardButton("📢 Подписаться на канал", url=CHANNEL_URL)],
    [InlineKeyboardButton("✅ Проверить подписку", callback_data="check_sub")]
])

async def is_subscribed(bot, user_id):
    try:
        member = await bot.get_chat_member(CHANNEL, user_id)
        return member.status in ("creator", "administrator", "member")
    except Exception:
        log.exception("Не удалось проверить подписку. Проверь, что бот администратор канала.")
        return False

async def gate(update, context):
    user = update.effective_user
    if not user or not await is_subscribed(context.bot, user.id):
        msg = "Для доступа подпишись на @promo_blackru и нажми «Проверить подписку»."
        if update.callback_query:
            await update.callback_query.message.reply_text(msg, reply_markup=JOIN_KEYBOARD)
        elif update.effective_message:
            await update.effective_message.reply_text(msg, reply_markup=JOIN_KEYBOARD)
        return False
    return True

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await gate(update, context): return
    await update.effective_message.reply_text(
        "Black Russia Online Bot\n\n/online — статистика серверов\n"
        "/server <название> — поиск сервера\n/top — топ онлайн\n/help — помощь"
    )

async def help_cmd(update, context):
    if not await gate(update, context): return
    await update.effective_message.reply_text("/online\n/server название\n/top")

async def get_page_text():
    if not ONLINE_URL:
        return None, "Добавь ONLINE_URL в Railway Variables — ссылку на страницу статистики."
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=20)) as s:
            async with s.get(ONLINE_URL) as r:
                if r.status != 200: return None, f"Страница вернула HTTP {r.status}"
                html = await r.text()
        soup = BeautifulSoup(html, "html.parser")
        return soup.get_text("\n", strip=True), None
    except Exception as e:
        return None, f"Не удалось загрузить статистику: {e}"

async def online(update, context):
    if not await gate(update, context): return
    text, error = await get_page_text()
    if error:
        await update.effective_message.reply_text(error)
    else:
        await update.effective_message.reply_text("Страница статистики (текст):\n\n" + text[:3800])

async def server(update, context):
    if not await gate(update, context): return
    if not context.args:
        await update.effective_message.reply_text("Пример: /server Alaska")
        return
    text, error = await get_page_text()
    if error:
        await update.effective_message.reply_text(error); return
    q = " ".join(context.args).lower()
    found = [line for line in text.splitlines() if q in line.lower()]
    await update.effective_message.reply_text("\n".join(found[:15]) if found else "Сервер не найден в тексте источника.")

async def top(update, context):
    if not await gate(update, context): return
    await update.effective_message.reply_text("Для /top нужно настроить парсер сайта статистики, чтобы извлекать названия и числа онлайна.")

async def check_sub(update, context):
    q = update.callback_query
    await q.answer()
    if await is_subscribed(context.bot, q.from_user.id):
        await q.message.reply_text("✅ Подписка подтверждена! Используй /online.")
    else:
        await q.message.reply_text("❌ Подписка не найдена. Подпишись и проверь снова.", reply_markup=JOIN_KEYBOARD)

def main():
    if not BOT_TOKEN: raise RuntimeError("Нужно добавить BOT_TOKEN в Railway Variables")
    app = Application.builder().token(BOT_TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("help", help_cmd))
    app.add_handler(CommandHandler("online", online))
    app.add_handler(CommandHandler("server", server))
    app.add_handler(CommandHandler("top", top))
    app.add_handler(CallbackQueryHandler(check_sub, pattern="^check_sub$"))
    app.run_polling()

if __name__ == "__main__":
    main()
