FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PATH="/app/.venv/bin:$PATH"

WORKDIR /app

COPY pyproject.toml uv.lock ./
RUN pip install uv==0.13.15 && uv sync --frozen --no-dev --no-install-project --no-cache

COPY alembic.ini ./
COPY apps/api ./apps/api
COPY packages ./packages
COPY services ./services
COPY migrations ./migrations

RUN uv sync --frozen --no-dev --no-editable --no-cache && \
    addgroup --system app && \
    adduser --system --ingroup app app

USER app

EXPOSE 8000

CMD ["uvicorn", "refundos_api.main:get_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]
