FROM python:3.12-slim

WORKDIR /app

# Install uv for fast dependency installation
RUN pip install uv --no-cache-dir

# Copy dependency manifest first (layer cache)
COPY pyproject.toml .

# Install production dependencies only (no dev extras)
RUN uv pip install --system --no-cache -e .

# Copy service source. Previously enumerated per-directory (models/, routers/,
# rules/), which silently dropped discovery/ when it was added — a full copy
# (minus tests/ and caches, via .dockerignore) can't drift out of sync with new
# top-level modules the way an enumerated list can.
COPY . .

EXPOSE 8002

ENV PYTHONUNBUFFERED=1

# --workers 1 required: AsyncIOScheduler is process-local; multiple workers
# would fire every rule N times per cycle (RESEARCH.md Pitfall 2).
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8002", "--workers", "1"]
