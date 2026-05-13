FROM python:3.9-slim

WORKDIR /app

# התקנת דרישות
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# העתקת הקוד
COPY app.py .

# השורה שחסרה לך ומכשילה את ה-Deployment!
EXPOSE 8080

CMD ["python", "app.py"]
