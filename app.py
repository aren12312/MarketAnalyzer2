import os
import logging
import threading
import asyncio
import httpx
import yfinance as yf
import google.generativeai as genai
from flask import Flask
from telegram import Update
from telegram.ext import Application, MessageHandler, filters, ContextTypes, CommandHandler

# הגדרת לוגים
logging.basicConfig(format='%(asctime)s - %(name)s - %(levelname)s - %(message)s', level=logging.INFO)
logger = logging.getLogger(__name__)

# --- הגדרות סביבה ---
TELEGRAM_TOKEN = os.environ.get("TELEGRAM_TOKEN")
CHAT_ID = os.environ.get("CHAT_ID")
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY")
MISTRAL_API_KEY = os.environ.get("MISTRAL_API_KEY")

# הגדרת Gemini
if GEMINI_API_KEY:
    genai.configure(api_key=GEMINI_API_KEY)
    gemini_model = genai.GenerativeModel('gemini-1.5-flash')
    logger.info("Gemini AI configured.")
else:
    gemini_model = None
    logger.warning("GEMINI_API_KEY is missing.")

# פתרון הרשאות כתיבה
os.environ['YFINANCE_CACHE_DIR'] = '/tmp/py-yfinance'

# --- שרת HEALTH CHECK ---
flask_app = Flask(__name__)
@flask_app.route('/')
def health_check(): return "Bot Active", 200
def run_flask(): flask_app.run(host='0.0.0.0', port=8080)

# --- פונקציית AI משולבת (Gemini עם גיבוי) ---
async def ask_ai_async(system_prompt, user_prompt):
    # עדיפות ראשונה: Gemini
    if gemini_model:
        try:
            full_prompt = f"{system_prompt}\n\nUser Request: {user_prompt}"
            # הרצה סינכרונית בתוך loop אסינכרוני
            loop = asyncio.get_event_loop()
            response = await loop.run_in_executor(None, lambda: gemini_model.generate_content(full_prompt))
            if response and response.text:
                return response.text.strip()
        except Exception as e:
            logger.error(f"Gemini Error: {e}")

    # גיבוי: Mistral (אם קיים)
    if MISTRAL_API_KEY:
        try:
            headers = {"Authorization": f"Bearer {MISTRAL_API_KEY}", "Content-Type": "application/json"}
            data = {
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt}
                ],
                "model": "gpt-4o-mini",
                "temperature": 0.7
            }
            async with httpx.AsyncClient() as client:
                res = await client.post("https://models.inference.ai.azure.com/chat/completions", headers=headers, json=data, timeout=30.0)
                if res.status_code == 200:
                    return res.json()['choices'][0]['message']['content'].strip()
        except Exception as e:
            logger.error(f"Backup AI Error: {e}")

    return "מצטער, שירותי ה-AI אינם זמינים כרגע."

async def get_market_data(ticker_symbol):
    try:
        stock = yf.Ticker(ticker_symbol)
        hist = stock.history(period="2d")
        if hist.empty or len(hist) < 2: return None
        current = hist['Close'].iloc[-1]
        prev_close = hist['Close'].iloc[-2]
        change = ((current - prev_close) / prev_close) * 100
        return {"symbol": ticker_symbol, "price": current, "d_chg": change, "currency": stock.info.get('currency', 'USD')}
    except Exception as e:
        logger.error(f"Data Error {ticker_symbol}: {e}")
        return None

async def manual_report(update: Update, context: ContextTypes.DEFAULT_TYPE):
    ticker = update.message.text.upper().strip()
    if len(ticker) > 6 or ticker.startswith('/'): return
    msg = await update.message.reply_text(f"🔍 מנתח את {ticker} באמצעות Gemini...")
    data = await get_market_data(ticker)
    if not data:
        await msg.edit_text("לא נמצאו נתונים.")
        return
    analysis = await ask_ai_async("אתה אנליסט פיננסי מומחה. ענה בעברית בלבד.", f"נתח את המניה {ticker} במחיר {data['price']}.")
    await msg.edit_text(f"📊 **{ticker}**\nמחיר: {data['price']:.2f}\nשינוי: {data['d_chg']:.2f}%\n\n{analysis}", parse_mode="Markdown")

def main():
    threading.Thread(target=run_flask, daemon=True).start()
    if not TELEGRAM_TOKEN:
        logger.error("Missing TELEGRAM_TOKEN")
        return
    app = Application.builder().token(TELEGRAM_TOKEN).build()
    app.add_handler(CommandHandler("start", lambda u, c: u.message.reply_text("Jacob AI מוכן (Gemini Mode). שלח לי סימול מניה.")))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, manual_report))
    logger.info("Bot started.")
    app.run_polling(drop_pending_updates=True)

if __name__ == '__main__':
    main()
