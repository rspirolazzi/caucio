FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

RUN groupadd --system app && useradd --system --gid app --no-create-home app

COPY pyproject.toml ./
COPY src ./src
RUN pip install .

USER app
EXPOSE 8000

CMD ["uvicorn", "channel_simulator.main:app", "--host", "0.0.0.0", "--port", "8000"]
