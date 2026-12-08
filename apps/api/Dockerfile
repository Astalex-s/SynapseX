FROM python:3.12-slim-bookworm AS build
COPY --from=ghcr.io/astral-sh/uv:0.12.3 /uv /bin/uv
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-editable --no-install-project
COPY src ./src
RUN uv sync --locked --no-dev --no-editable

FROM python:3.12-slim-bookworm AS runtime
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY --from=build /app/.venv /app/.venv
COPY alembic.ini ./
COPY migrations ./migrations
RUN install -d -m 0700 -o 10001 -g 10001 /var/lib/synapsex/quarantine
USER 10001:10001
CMD ["/app/.venv/bin/python", "-m", "uvicorn", "synapsex.bootstrap.app:app", "--host", "0.0.0.0", "--port", "8000"]
