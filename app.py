import os
import logging
import threading
import asyncio
import httpx
import yfinance as yf
import signal
from flask import Flask
from telegram import Update
from telegram.ext import Application, MessageHandler, filters, ContextTypes, CommandHandler

# הגדרת לוגים
logging.basicConfig(format='%(asctime)s - %(name)s - %(levelname)s - %(message)s', level=logging.INFO)
logger = logging.getLogger(__name__)

# --- הגדרות סביבה ---
GITHUB_TOKEN = os.environ.get("GITHUB_TOKEN")
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY")
MISTRAL_API_KEY = os.environ.get("MISTRAL_API_KEY")
TELEGRAM_TOKEN = os.environ.get("TELEGRAM_TOKEN")
ADMIN_CHAT_ID = os.environ.get("CHAT_ID")

os.environ['YFINANCE_CACHE_DIR'] = '/tmp/yfinance_cache'

# --- שרת Flask ל-Health Check ---
flask_app = Flask(__name__)
@flask_app.route('/')
def health(): return "OK", 200
def run_flask(): flask_app.run(host='0.0.0.0', port=8080)

# --- מנוע ה-AI המשולש ---
async def ask_ai_async(sys_prompt, user_prompt):
    async with httpx.AsyncClient() as client:
        # 1. GitHub Models
        if GITHUB_TOKEN:
            try:
                resp = await client.post("https://models.inference.ai.azure.com/chat/completions", 
                    headers={"Authorization": f"Bearer {GITHUB_TOKEN}"}, 
                    json={"messages": [{"role":"system","content":sys_prompt}, {"role":"user","content":user_prompt}], "model":"gpt-4o-mini"}, timeout=10.0)
                if resp.status_code == 200: return resp.json()['choices'][0]['message']['content'].strip()
            except Exception as e: logger.warning(f"GitHub Fail: {e}")

        # 2. Gemini 1.5 Flash
        if GEMINI_API_KEY:
            try:
                url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-1.5-flash:generateContent?key={GEMINI_API_KEY}"
                res = await client.post(url, json={"contents": [{"parts": [{"text": f"{sys_prompt}\n\n{user_prompt}\nענה בעברית בלבד."}]}]}, timeout=10.0)
                if res.status_code == 200: return res.json()['candidates'][0]['content']['parts'][0]['text'].strip()
            except Exception as e: logger.warning(f"Gemini Fail: {e}")

        # 3. Mistral
        if MISTRAL_API_KEY:
            try:
                res = await client.post("https://api.mistral.ai/v1/chat/completions", 
                    headers={"Authorization": f"Bearer {MISTRAL_API_KEY}"}, 
                    json={"messages": [{"role":"system","content":sys_prompt}, {"role":"user","content":user_prompt}], "model":"mistral-small-latest"}, timeout=10.0)
                if res.status_code == 200: return res.json()['choices'][0]['message']['content'].strip()
            except Exception as e: logger.warning(f"Mistral Fail: {e}")

    return "⚠️ שירותי ה-AI בעומס. הנה הנתונים הטכניים:"

# --- לוגיקה פיננסית ---
async def generate_report(ticker):
    try:
        stock = yf.Ticker(ticker)
        hist = stock.history(period="1mo")
        if hist.empty or len(hist) < 2: return f"❌ לא נמצאו נתונים עבור {ticker}."
        
        curr_price = hist['Close'].iloc[-1]
        prev_price = hist['Close'].iloc[-2]
        change_pct = ((curr_price - prev_price) / prev_price) * 100
        
        # RSI Calculation
        delta = hist['Close'].diff()
        gain = (delta.where(delta > 0, 0)).rolling(window=14).mean()
        loss = (-delta.where(delta < 0, 0)).rolling(window=14).mean()
        rs = gain / loss
        rsi = 100 - (100 / (1 + rs)).iloc[-1]
        
        ai_analysis = await ask_ai_async("You are Jacob, a pro stock analyst. Hebrew only.", f"Analyze {ticker}. Price: {curr_price:.2f}, RSI: {rsi:.1f}.")
        
        return (f"📊 **דוח {ticker}**\n💰 מחיר: `{curr_price:.2f}`\n📈 שינוי: `{change_pct:+.2f}%`\n📏 RSI: `{rsi:.1f}`\n\n🔍 **ניתוח:**\n{ai_analysis}")
    except Exception as e:
        return f"שגיאה בעיבוד {ticker}: {e}"

async def handle_user_msg(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message or not update.message.text: return
    ticker = update.message.text.upper().strip()
    if len(ticker) > 6 or ticker.startswith('/'): return
    status_msg = await update.message.reply_text(f"⏳ מנתח את {ticker}...")
    report = await generate_report(ticker)
    await status_msg.edit_text(report, parse_mode="Markdown")

def main():
    threading.Thread(target=run_flask, daemon=True).start()
    app = Application.builder().token(TELEGRAM_TOKEN).build()
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_user_msg))
    app.add_handler(CommandHandler("start", lambda u, c: u.message.reply_text("שלח סימול מניה (כמו NVDA).")))
    
    logger.info("Bot starting...")
    app.run_polling(drop_pending_updates=True)

if __name__ == '__main__':
    main()
