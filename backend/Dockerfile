FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
# 12 Dec 2026: DejaVu Sans prints the rupee sign in the PDFs (rules and regulations, bills) sent on WhatsApp.
RUN apt-get update && apt-get install -y --no-install-recommends fonts-dejavu-core && rm -rf /var/lib/apt/lists/*
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY alembic.ini .
COPY app ./app
RUN useradd --create-home appuser
USER appuser
EXPOSE 8010
# Migrations and seed use MIGRATION_DATABASE_URL; the API uses the runtime role (DATABASE_URL).
# B11: several worker processes; background jobs are safe to run in each (SKIP LOCKED, dedupe keys).
# Default: 4 workers with the real gateway; 1 with the Razorpay SIMULATOR, which keeps its test orders in memory.
# API_WORKERS overrides both (the load test runs with API_WORKERS=4).
# Production (APP_ENV=production): app.preflight stops the start if a development secret or test shortcut is set.
CMD ["sh", "-c", "python -m app.preflight && alembic upgrade head && python -m app.seed && W=${API_WORKERS:-$([ \"$PAYMENT_GATEWAY\" = razorpay ] && echo 4 || echo 1)} && exec uvicorn app.main:app --host 0.0.0.0 --port 8010 --workers $W"]
