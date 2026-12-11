FROM python:3.13-slim
COPY --from=ghcr.io/astral-sh/uv:0.11.26 /uv /bin/uv

WORKDIR /app
ENV PATH="/app/.venv/bin:$PATH" \
    UV_PYTHON_DOWNLOADS=never \
    UV_LINK_MODE=copy \
    PYTHONUNBUFFERED=1

COPY pyproject.toml uv.lock README.md ./
RUN --mount=type=cache,target=/root/.cache/uv uv sync --locked --no-dev --no-install-project

COPY backend ./backend
COPY frokostordning.py main.py ./
RUN --mount=type=cache,target=/root/.cache/uv uv sync --locked --no-dev --no-editable

CMD ["python", "-m", "flask", "--app", "backend.api", "--no-debug", "run", "--host", "0.0.0.0", "--port", "5001", "--no-reload"]
