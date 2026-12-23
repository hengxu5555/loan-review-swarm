FROM node:22-bookworm-slim@sha256:be979e5523c76fa4d5ca4ebd3099078f220aa47ec39c48ad5b5df9314debd6eb AS frontend
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY web/index.html web/tsconfig.json web/vite.config.ts ./
COPY web/src ./src
RUN npm run build

FROM ghcr.io/astral-sh/uv:0.7.21@sha256:a64333b61f96312df88eafce95121b017cbff72033ab2dbc6398edb4f24a75dd AS uv
FROM python:3.11-slim-bookworm@sha256:ef56ae98435cc40d8a27020b0b32a9941515acd5840f0fba34858bb34dd362d1 AS backend-base
ARG INSTALL_TESSERACT=false
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    PATH=/app/.venv/bin:$PATH \
    LR_WEB_HOME=/app/var/web \
    LR_WEB_SAMPLES_DIR=/app/data/v2 \
    LR_WEB_REPORTS_DIR=/app/var/evaluations
WORKDIR /app
COPY --from=uv /uv /uvx /usr/local/bin/
RUN if [ "$INSTALL_TESSERACT" = "true" ]; then \
      apt-get update && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-chi-sim && \
      rm -rf /var/lib/apt/lists/*; \
    fi
COPY pyproject.toml uv.lock README.md LICENSE NOTICE THIRD_PARTY.md ./
RUN --mount=type=cache,target=/root/.cache/uv uv sync --frozen --no-dev --no-install-project
COPY src ./src
RUN --mount=type=cache,target=/root/.cache/uv uv sync --frozen --no-dev

# A clean checkout needs Docker only. This separate stage generates public
# synthetic cases; neither generator/answers nor local host data enter runtime.
FROM backend-base AS samples
COPY datagen/*.py ./datagen/
COPY datagen/blacklist.txt ./datagen/blacklist.txt
COPY datagen/scenarios/dev.yaml datagen/scenarios/evolution.yaml ./datagen/scenarios/
COPY scripts/container_samples.py ./scripts/container_samples.py
RUN python -m scripts.container_samples --out /sample-data

FROM backend-base AS runtime
COPY agents ./agents
COPY skills ./skills
COPY flows ./flows
COPY --from=samples /sample-data ./data/v2
COPY --from=frontend /web/dist ./web/dist
RUN groupadd --system loanreview && useradd --system --gid loanreview --home-dir /app/var loanreview && \
    mkdir -p /app/var /app/logs && chown loanreview:loanreview /app/var /app/logs
USER loanreview
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=45s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/v2/health', timeout=3)"
# The in-process scheduler owns the concurrency cap. Do not increase workers.
CMD ["uvicorn", "loanreview.web.app:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000", "--workers", "1", "--no-access-log"]
