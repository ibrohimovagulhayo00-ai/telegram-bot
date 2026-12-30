import json
import os

from dotenv import load_dotenv
from google import genai
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import Application, CallbackQueryHandler, CommandHandler, ContextTypes

load_dotenv()

TELEGRAM_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
CHANNEL_ID = os.getenv("CHANNEL_ID")
ADMIN_ID = int(os.getenv("ADMIN_ID", "0"))

client = genai.Client(api_key=GEMINI_API_KEY)
pending_posts: dict[str, str] = {}


def generate_posts(topic: str) -> list[str]:
    prompt = f"""
    Telegram kanal uchun "{topic}" mavzusida 3 ta qisqa, qiziqarli va foydali post (yoki yangilik) yozib ber.
    Talablar:
    - O'zbek tilida, ravon va zamonaviy uslubda bo'lsin.
    - Har bir postda mos emojilar va oxirida 2-3 ta xeshteg bo'lsin.
    - Javobni FAQAT JSON ro'yxat (array of strings) ko'rinishida qaytar. Boshqa hech qanday qo'shimcha gap yozma.
    Masalan: ["1-post matni", "2-post matni", "3-post matni"]
    """
    response = client.models.generate_content(
    model="gemini-3.5-flash-lite",
    contents=prompt,
)
    
    text = (response.text or "").strip()
    if text.startswith("```"):
        text = text.strip("`")
        if text.startswith("json"):
            text = text[4:].strip()
    posts = json.loads(text)
    if not isinstance(posts, list) or not posts:
        raise ValueError("Gemini kutilgan JSON ro'yxatni qaytarmadi.")
    return [str(p) for p in posts]


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user is None or update.effective_user.id != ADMIN_ID:
        return
    await update.message.reply_text(
        "Salom! Post variantlarini olish uchun /post [mavzu] deb yozing.\n"
        "Masalan: /post sun'iy intellekt yangiliklari"
    )


async def get_post_ideas(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user is None or update.effective_user.id != ADMIN_ID:
        return

    topic = " ".join(context.args) if context.args else "bugungi eng muhim texnologiya yangiliklari"
    wait_msg = await update.message.reply_text(f"⏳ «{topic}» bo‘yicha postlar tayyorlanmoqda...")

    try:
        posts = generate_posts(topic)
        await wait_msg.delete()

        for index, post_text in enumerate(posts, start=1):
            post_key = f"{update.message.message_id}_{index}"
            pending_posts[post_key] = post_text

            keyboard = [
                [
                    InlineKeyboardButton("✅ Kanalga joylash", callback_data=f"publish:{post_key}"),
                    InlineKeyboardButton("❌ O'chirish", callback_data=f"delete:{post_key}"),
                ]
            ]
            await update.message.reply_text(post_text, reply_markup=InlineKeyboardMarkup(keyboard))
    except Exception as e:
        await wait_msg.edit_text(f"Xatolik yuz berdi: {e}")


async def button_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    if query is None:
        return
    await query.answer()

    if query.from_user.id != ADMIN_ID:
        return

    action, post_key = query.data.split(":", 1)
    post_text = pending_posts.get(post_key)

    if action == "publish" and post_text:
        try:
            await context.bot.send_message(chat_id=CHANNEL_ID, text=post_text)
            pending_posts.pop(post_key, None)
            await query.edit_message_text(f"{post_text}\n\n✅ Kanalga joylandi!")
        except Exception as e:
            await query.message.reply_text(f"Kanalga yuborishda xato: {e}")
    elif action == "delete":
        pending_posts.pop(post_key, None)
        await query.message.delete()


def main():
    if not TELEGRAM_TOKEN or not GEMINI_API_KEY or not CHANNEL_ID or ADMIN_ID == 0:
        raise RuntimeError(".env faylida TELEGRAM_BOT_TOKEN, GEMINI_API_KEY, CHANNEL_ID yoki ADMIN_ID to'liq emas.")

    app = Application.builder().token(TELEGRAM_TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("post", get_post_ideas))
    app.add_handler(CallbackQueryHandler(button_handler))

    print("Bot ishga tushdi...", flush=True)
    app.run_polling()


if __name__ == "__main__":
    main()