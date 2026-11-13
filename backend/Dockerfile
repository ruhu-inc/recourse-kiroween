# Build from the backend directory. No credentials or developer files enter
# the context; the same image serves the API, worker and migration job.
FROM ghcr.io/astral-sh/uv:0.10.9 AS uv
FROM python:3.11-slim-bookworm AS build
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy
WORKDIR /app
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-dev --no-editable --no-install-project
COPY app ./app
RUN uv sync --frozen --no-dev --no-editable

FROM python:3.11-slim-bookworm AS runtime
# Safe by default: a service file that omits ENVIRONMENT runs as production.
# Local runs need -e ENVIRONMENT=development.
ENV ENVIRONMENT=production PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PATH="/app/.venv/bin:$PATH"
RUN groupadd --gid 10001 recourse \
    && useradd --uid 10001 --gid recourse --create-home --shell /usr/sbin/nologin recourse
WORKDIR /app
COPY --from=build /app/.venv /app/.venv
COPY alembic.ini ./
USER 10001:10001
EXPOSE 8080
CMD ["python", "-m", "app.server"]
