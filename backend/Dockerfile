FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY alembic.ini .
COPY app ./app
RUN useradd --create-home appuser
USER appuser
EXPOSE 8010
# Migrations and seed use MIGRATION_DATABASE_URL; the API uses the runtime role (DATABASE_URL).
CMD ["sh", "-c", "alembic upgrade head && python -m app.seed && uvicorn app.main:app --host 0.0.0.0 --port 8010"]
