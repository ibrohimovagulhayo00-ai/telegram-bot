import json
import os
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from dotenv import load_dotenv
from google import genai
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import Application, CallbackQueryHandler, CommandHandler, ContextTypes

load_dotenv()

BOT_TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
GEMINI_API_KEY = os.environ["GEMINI_API_KEY"]
CHANNEL_ID = os.environ["CHANNEL_ID"]
ADMIN_ID = int(os.environ["ADMIN_ID"])

STATE_FILE = Path("state.json")
client = genai.Client(api_key=GEMINI_API_KEY)


def start_health_server() -> None:
    port = int(os.environ.get("PORT", "10000"))

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"OK")

        def log_message(self, format: str, *args) -> None:
            return

    server = HTTPServer(("0.0.0.0", port), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()


def load_state() -> dict:
    if STATE_FILE.exists():
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    return {
        "challenge_day": 1,
        "challenge_topic": "Kunlik rivojlanish",
        "news_drafts": [],
    }


def save_state(state: dict) -> None:
    STATE_FILE.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


def is_admin(update: Update) -> bool:
    return bool(update.effective_user and update.effective_user.id == ADMIN_ID)


def ask_gemini(prompt: str) -> str:
    response = client.models.generate_content(
        model="gemini-2.5-flash",
        contents=prompt,
    )
    return (response.text or "").strip()


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_admin(update) or not update.message:
        return
    keyboard = [
        [InlineKeyboardButton("🔥 Bugungi chelenj", callback_data="challenge_next")],
        [InlineKeyboardButton("📰 Yangiliklar ro'yxati", callback_data="news_fetch")],
    ]
    await update.message.reply_text(
        "Boshqaruv paneli tayyor. Nimadan boshlaymiz?",
        reply_markup=InlineKeyboardMarkup(keyboard),
    )


async def generate_challenge(message, context: ContextTypes.DEFAULT_TYPE) -> None:
    state = load_state()
    day = state["challenge_day"]
    topic = state["challenge_topic"]

    text = ask_gemini(
        f"O'zbek tilida {day}-kunlik chelenj vazifasi yoz. Mavzu: {topic}. "
        "Qisqa, aniq, motivatsion bo'lsin va oxirida ishtirokchilar uchun 1 ta savol qo'sh."
    )
    state["challenge_day"] = day + 1
    save_state(state)

    context.user_data["last_challenge"] = text
    keyboard = [[
        InlineKeyboardButton("📢 Kanalga chiqarish", callback_data="publish_challenge"),
    ]]
    await message.reply_text(text, reply_markup=InlineKeyboardMarkup(keyboard))


async def challenge_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_admin(update) or not update.message:
        return
    await generate_challenge(update.message, context)


async def fetch_news(message) -> None:
    raw = ask_gemini(
        "O'zbek tilida texnologiya va ta'lim bo'yicha 4 ta qisqa yangilik sarlavhasi va 2 qatorlik izohini "
        'JSON massiv ko\'rinishida qaytar: [{"title": "...", "summary": "..."}]. Faqat JSON yoz.'
    )
    cleaned = raw.removeprefix("```json").removeprefix("```").removesuffix("```").strip()
    items = json.loads(cleaned)

    state = load_state()
    state["news_drafts"] = items
    save_state(state)

    buttons = [
        [InlineKeyboardButton(f"{i+1}. {item['title'][:45]}", callback_data=f"pick_news:{i}")]
        for i, item in enumerate(items)
    ]
    await message.reply_text(
        "Kanalga chiqarish uchun yangilikni tanlang:",
        reply_markup=InlineKeyboardMarkup(buttons),
    )


async def news_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_admin(update) or not update.message:
        return
    await fetch_news(update.message)


async def on_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not query or not query.from_user or query.from_user.id != ADMIN_ID:
        return
    await query.answer()

    data = query.data or ""
    state = load_state()

    if data == "challenge_next":
        if query.message:
            await generate_challenge(query.message, context)
    elif data == "news_fetch":
        if query.message:
            await fetch_news(query.message)
    elif data == "publish_challenge":
        text = context.user_data.get("last_challenge")
        if text:
            await context.bot.send_message(chat_id=CHANNEL_ID, text=text)
            await query.edit_message_text(f"Kanalga yuborildi:\n\n{text}")
    elif data.startswith("pick_news:"):
        idx = int(data.split(":")[1])
        item = state["news_drafts"][idx]
        post = ask_gemini(
            f"Quyidagi yangilik asosida Telegram kanal uchun chiroyli, o'zbekcha post tayyorla:\n"
            f"Sarlavha: {item['title']}\nMazmuni: {item['summary']}"
        )
        context.user_data["pending_post"] = post
        keyboard = [[
            InlineKeyboardButton("✅ Kanalga joylash", callback_data="confirm_post"),
            InlineKeyboardButton("❌ Bekor qilish", callback_data="cancel_post"),
        ]]
        await query.edit_message_text(
            f"Ko'rib chiqing:\n\n{post}",
            reply_markup=InlineKeyboardMarkup(keyboard),
        )
    elif data == "confirm_post":
        post = context.user_data.get("pending_post")
        if post:
            await context.bot.send_message(chat_id=CHANNEL_ID, text=post)
            await query.edit_message_text(f"Post kanalga chiqarildi:\n\n{post}")
    elif data == "cancel_post":
        await query.edit_message_text("Bekor qilindi.")


def main() -> None:
    start_health_server()
    app = Application.builder().token(BOT_TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("challenge", challenge_cmd))
    app.add_handler(CommandHandler("news", news_cmd))
    app.add_handler(CallbackQueryHandler(on_callback))
    app.run_polling()


if __name__ == "__main__":
    main()
