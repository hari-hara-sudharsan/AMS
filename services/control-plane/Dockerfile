FROM python:3.12-slim
WORKDIR /app
RUN pip install uv
COPY pyproject.toml .
# --no-dev + system: install into the system site-packages so CMD has alembic/uvicorn on PATH.
RUN uv pip install --system --no-cache .
COPY . .
EXPOSE 8003
CMD ["sh", "-c", "alembic -c migrations/alembic.ini upgrade head && uvicorn main:app --host 0.0.0.0 --port 8003 --workers 1"]
