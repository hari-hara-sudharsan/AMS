FROM python:3.12-slim

WORKDIR /app

# Install uv for fast dependency installation
RUN pip install uv --no-cache-dir

# Copy dependency manifest first (layer cache)
COPY pyproject.toml .

# Install production dependencies only (no dev extras)
RUN uv pip install --system --no-cache -e .

# Copy service source (all top-level modules — cherry-picking missed database.py,
# cache.py, refresh.py, read_model.py, compute_attribution.py, sync_metrics.py).
COPY *.py ./
COPY models/ models/
COPY routers/ routers/
COPY domains/ domains/

EXPOSE 8001

ENV PYTHONUNBUFFERED=1

CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8001"]
