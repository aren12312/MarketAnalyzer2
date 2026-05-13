import os
import logging
import threading
import asyncio
import httpx
import yfinance as yf
from flask import Flask
from telegram import Update
from telegram.ext import Application, MessageHandler, filters, ContextTypes, CommandHandler

# הגדרת לוגים - חשוב לניפוי שגיאות בסיסטם
logging.basicConfig(format='%(asctime)s - %(name)s - %(levelname)s - %(message)s', level=logging.INFO)
logger = logging.getLogger(__name__)

# --- הגדרות סביבה (משוך מה-Secrets שהגדרת) ---
# וודא שהשמות ב-Back4app תואמים בדיוק לאלו:
MISTRAL_API_KEY = os.environ.get("MISTRAL_API_KEY") 
TELEGRAM_TOKEN = os.environ.get("TELEGRAM_TOKEN")
CHAT_ID = os.environ.get("CHAT_ID")
AI_ENDPOINT = "https://models.inference.ai.azure.com/chat/completions"

# פתרון הרשאות כתיבה לסביבות ענן
os.environ['YFINANCE_CACHE_DIR'] = '/tmp/py-yfinance'

# --- שרת HEALTH CHECK (למניעת 502 Bad Gateway) ---
flask_app = Flask(__name__)

@flask_app.route('/')
def health_check():
    return "Bot Active and Listening", 200

def run_flask():
    # הרצה על פורט 8080 כפי שהגדרת בממשק
    logger.info("Starting Flask server on port 8080...")
    flask_app.run(host='0.0.0.0', port=8080)

# --- פונקציות AI ושוק ההון ---
async def ask_ai_async(system_prompt, user_prompt):
    if not MISTRAL_API_KEY: 
        return "שגיאה: חסר MISTRAL_API_KEY במשתני הסביבה"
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
            response = await client.post(AI_ENDPOINT, headers=headers, json=data, timeout=30.0)
            if response.status_code == 200:
                return response.json()['choices'][0]['message']['content'].strip()
            return f"ניתוח לא זמין (קוד {response.status_code})"
    except Exception as e:
        logger.error(f"AI Error: {e}")
        return "שגיאה בתקשורת עם ה-AI."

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

# --- ניהול הבוט ---
async def manual_report(update: Update, context: ContextTypes.DEFAULT_TYPE):
    ticker = update.message.text.upper().strip()
    if len(ticker) > 6 or ticker.startswith('/'): return
    msg = await update.message.reply_text(f"🔍 מנתח את {ticker}...")
    data = await get_market_data(ticker)
    if not data:
        await msg.edit_text("לא נמצאו נתונים.")
        return
    analysis = await ask_ai_async("Professional analyst. Hebrew only.", f"Analyze {ticker} at {data['price']}.")
    await msg.edit_text(f"📊 **{ticker}**\nמחיר: {data['price']:.2f}\nשינוי: {data['d_chg']:.2f}%\n\n{analysis}", parse_mode="Markdown")

def main():
    # 1. הפעלת שרת ה-Health Check בנפרד
    threading.Thread(target=run_flask, daemon=True).start()
    
    if not TELEGRAM_TOKEN:
        logger.error("CRITICAL: TELEGRAM_TOKEN is missing!")
        return

    # 2. הגדרת הבוט
    app = Application.builder().token(TELEGRAM_TOKEN).build()
    app.add_handler(CommandHandler("start", lambda u, c: u.message.reply_text("האנליסט רץ.")))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, manual_report))
    
    logger.info("Bot is starting polling...")
    app.run_polling(drop_pending_updates=True)

if __name__ == '__main__':
    main()
