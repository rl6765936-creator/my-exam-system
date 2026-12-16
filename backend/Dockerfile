# אותו קוד שרת לתהליך ה-API ולתהליך ה-Worker (אפיון טכנולוגי §2.1). ברירת המחדל: Worker.
FROM python:3.13-slim
WORKDIR /app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
CMD ["python", "-m", "app.worker"]
