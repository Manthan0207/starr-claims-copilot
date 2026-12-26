FROM node:22-alpine AS web
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.9 /uv /bin/uv
ENV UV_COMPILE_BYTECODE=1 PYTHONUNBUFFERED=1 PATH="/srv/backend/.venv/bin:$PATH"
WORKDIR /srv/backend
COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project --no-cache
COPY backend/ ./
COPY --from=web /web/dist /srv/frontend/dist
RUN useradd --system claims && mkdir -p /srv/.data && chown claims /srv/.data
USER claims
EXPOSE 8000
CMD ["sh", "-c", "python -m app.setup && uvicorn app.main:app --host 0.0.0.0 --port 8000 --proxy-headers"]
