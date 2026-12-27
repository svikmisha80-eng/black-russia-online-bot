import os
import re
import asyncio
from datetime import datetime

import requests
from bs4 import BeautifulSoup
from aiogram import Bot, Dispatcher, Router
from aiogram.filters import CommandStart, Command
from aiogram.types import Message, InlineKeyboardMarkup, InlineKeyboardButton, CallbackQuery
from aiogram.utils.keyboard import InlineKeyboardBuilder
from dotenv import load_dotenv

load_dotenv()
TOKEN = os.getenv("BOT_TOKEN")
SOURCE_URL = "https://livegg.io/mobile/black-russia/live/"
router = Router()

def fetch_status():
    """Парсит страницу мониторинга LiveGG. Если сайт изменит формат, обновите regex ниже."""
    headers = {"User-Agent": "Mozilla/5.0 (compatible; BROnlineTelegramBot/1.0)"}
    response = requests.get(SOURCE_URL, headers=headers, timeout=20)
    response.raise_for_status()
    soup = BeautifulSoup(response.text, "html.parser")
    text = soup.get_text(" ", strip=True)
    total_match = re.search(r"(?:Игроков сейчас|Players now)\s*([\d\s\u00a0]+)", text, re.I)
    total = int(re.sub(r"\D", "", total_match.group(1))) if total_match else None

    # Формат строки на странице: SERVER 123/ 1 300 (возможна очередь)
    pattern = re.compile(
        r"\b([A-Z][A-Z0-9_-]{1,})\s+([\d\s\u00a0]+)\s*/\s*([\d\s\u00a0]+)"
        r"(?:\s*(?:очередь|queue)\s*([\d\s\u00a0]+))?",
        re.I
    )
    servers = []
    seen = set()
    for match in pattern.finditer(text):
        name = match.group(1).upper()
        online = int(re.sub(r"\D", "", match.group(2)))
        capacity = int(re.sub(r"\D", "", match.group(3)))
        queue = int(re.sub(r"\D", "", match.group(4))) if match.group(4) else 0
        if name in seen or online > 5000 or capacity not in (1000, 1300, 1500, 2000):
            continue
        seen.add(name)
        servers.append({"name": name, "online": online, "capacity": capacity, "queue": queue})
    if not servers:
        raise RuntimeError("Не удалось распознать список серверов на странице мониторинга.")
    servers.sort(key=lambda s: s["online"], reverse=True)
    return total, servers

def menu():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📊 Онлайн всех серверов", callback_data="all")],
        [InlineKeyboardButton(text="🔥 Топ-10 по онлайну", callback_data="top")],
        [InlineKeyboardButton(text="🔎 Найти сервер", callback_data="search")],
        [InlineKeyboardButton(text="🌐 Открыть мониторинг", url=SOURCE_URL)]
    ])

def format_servers(servers, total=None, title="📊 BLACK RUSSIA — ОНЛАЙН"):
    lines = [f"<b>{title}</b>"]
    if total is not None:
        lines.append(f"👥 Общий онлайн: <b>{total:,}</b>".replace(",", " "))
    lines.append("")
    for s in servers:
        percent = round(s["online"] / s["capacity"] * 100) if s["capacity"] else 0
        marker = "🔴" if percent >= 95 else "🟢"
        line = f"{marker} <b>{s['name']}</b> — {s['online']:,}/{s['capacity']:,} ({percent}%)".replace(",", " ")
        if s["queue"]:
            line += f" | ⏳ очередь: {s['queue']:,}".replace(",", " ")
        lines.append(line)
    lines += ["", f"🕒 Обновлено: {datetime.now().strftime('%H:%M:%S')}", "Источник: LiveGG"]
    return "\n".join(lines)

@router.message(CommandStart())
async def start(message: Message):
    await message.answer(
        "Привет! 👋\\nЯ показываю онлайн серверов <b>BLACK RUSSIA</b>.\\n"
        "Нажми кнопку ниже, чтобы посмотреть статистику.",
        reply_markup=menu(), parse_mode="HTML"
    )

@router.message(Command("online"))
async def online_command(message: Message):
    await send_status(message, "all")

async def send_status(target, mode):
    try:
        total, servers = await asyncio.to_thread(fetch_status)
        if mode == "top":
            servers = servers[:10]
        text = format_servers(servers, total, "🔥 ТОП-10 СЕРВЕРОВ" if mode == "top" else "📊 ОНЛАЙН ВСЕХ СЕРВЕРОВ")
        if isinstance(target, Message):
            await target.answer(text, reply_markup=menu(), parse_mode="HTML")
        else:
            await target.message.edit_text(text, reply_markup=menu(), parse_mode="HTML")
            await target.answer("Обновлено!")
    except Exception as exc:
        error = "Не удалось получить онлайн. Источник мог быть временно недоступен или поменять формат."
        if isinstance(target, Message):
            await target.answer(error, reply_markup=menu())
        else:
            await target.message.edit_text(error, reply_markup=menu())
            await target.answer("Ошибка", show_alert=True)
        print("Fetch error:", repr(exc))

@router.callback_query(lambda c: c.data in ("all", "top"))
async def status_callback(callback: CallbackQuery):
    await send_status(callback, callback.data)

@router.callback_query(lambda c: c.data == "search")
async def search_callback(callback: CallbackQuery):
    await callback.message.answer("Напиши название или номер сервера, например: <b>ALYASKA</b> или <b>94</b>.", parse_mode="HTML")
    await callback.answer()

@router.message()
async def search_server(message: Message):
    query = (message.text or "").strip().upper()
    if not query or query.startswith("/"):
        return
    try:
        total, servers = await asyncio.to_thread(fetch_status)
        found = [s for s in servers if query in s["name"]]
        if query.isdigit():
            # Нумерация может отличаться от списка мониторинга, поэтому поиск по номеру не обещает точного соответствия.
            await message.answer("Поиск по номеру сервера пока не поддерживается источником онлайн-данных. Введи название, например MINSK или ALYASKA.", reply_markup=menu())
            return
        if found:
            await message.answer(format_servers(found, None, "🔎 РЕЗУЛЬТАТ ПОИСКА"), reply_markup=menu(), parse_mode="HTML")
        else:
            await message.answer("Сервер не найден. Проверь название или нажми «Онлайн всех серверов».", reply_markup=menu())
    except Exception:
        await message.answer("Не удалось выполнить поиск: источник онлайн временно недоступен.", reply_markup=menu())

async def main():
    if not TOKEN:
        raise RuntimeError("Укажи BOT_TOKEN в файле .env")
    bot = Bot(TOKEN)
    dp = Dispatcher()
    dp.include_router(router)
    print("Black Russia online bot started")
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
