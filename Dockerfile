# ── Stage 1: Dashboard Builder ──
FROM node:20-alpine AS dashboard-builder
WORKDIR /dashboard
COPY dashboard/package.json dashboard/package-lock.json* ./
RUN npm ci --frozen-lockfile 2>/dev/null || npm install
COPY dashboard/ .
RUN npm run build

# ── Stage 2: Python Runtime ──
FROM python:3.12-slim AS runtime
LABEL org.opencontainers.image.title="TaskTraceAI"
LABEL org.opencontainers.image.description="Local-first AI operator for desktop and browser workflows with auditable traces"

RUN apt-get update && apt-get install -y --no-install-recommends \
    libgl1-mesa-glx libglib2.0-0 libsm6 libxext6 libxrender-dev libgomp1 \
    && rm -rf /var/lib/apt/lists/* \
    && pip install --no-cache-dir playwright \
    && playwright install-deps chromium \
    && playwright install chromium \
    && pip uninstall -y playwright

WORKDIR /app

# Install Python dependencies
COPY pyproject.toml README.md ./
COPY tasktraceai/ ./tasktraceai/
RUN pip install --no-cache-dir -e ".[local]"

# Copy pre-built dashboard
COPY --from=dashboard-builder /dashboard/out ./dashboard/out/

# Non-root user
RUN useradd --create-home --shell /bin/bash tasktraceai \
    && chown -R tasktraceai:tasktraceai /app
USER tasktraceai

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=10s --start-period=5s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/api/health')" || exit 1

ENTRYPOINT ["python", "-m", "tasktraceai.cli"]
CMD ["serve", "--host", "0.0.0.0", "--port", "8000"]
