FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

RUN groupadd --system app && useradd --system --gid app --home-dir /home/app --create-home app

COPY pyproject.toml ./
COPY alembic.ini ./
COPY src ./src
RUN pip install --upgrade pip && pip install . \
    && mkdir -p /app/secrets /app/traefik-dynamic \
    && chown -R app:app /app/secrets /app/traefik-dynamic
# New volumes on these two paths take their owner from here, so the app can write to them.

USER app
EXPOSE 8000

CMD ["uvicorn", "admin_api.main:app", "--host", "0.0.0.0", "--port", "8000"]
